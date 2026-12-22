"""ИИ-извлечение данных из приложенных документов.

Дополняет консервативный regex-парсер (parsers/extractor.py) семантикой:
LLM читает текст справок/актов/протоколов и возвращает структурированный
JSON, где у КАЖДОГО значения есть цитата-источник. Значения попадают в
ReportContext только вместе с провенансом (файл + цитата), чтобы эколог
видел, что принято и откуда взято.

Правило слияния то же, что у regex-парсера: не перезаписывать непустое.
Конфликты (ИИ увидел другое значение) не применяются, а показываются.
"""
from __future__ import annotations

import json
import re
import threading
from collections import Counter
from ecodoc.core.waste_agg import norm_fkko
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from ecodoc.ai.config import AIConfig, load_config
from ecodoc.ai.providers import AIError, chat_with_fallback
from ecodoc.core.models import NVOSObject, ReportContext, WasteFlow
from ecodoc.core.num import plain as _num_plain
from ecodoc.parsers.text_extract import ExtractedDoc

_CHUNK = 14000  # символов текста документа на один запрос к модели

SYSTEM = """Ты — ассистент инженера-эколога РФ. Извлеки из фрагмента документа
данные для экологической отчётности. Верни СТРОГО один JSON-объект без
пояснений и без markdown. Схема (все поля необязательны, пропускай пустые):
{
 "doc_type": "справка об утилизации|акт|протокол КХА|биотестирование|договор|устав|иное",
 "organization": {"name":"", "short_name":"", "inn":"", "kpp":"", "ogrn":"",
                  "address":"", "director_name":"", "phone":"", "email":""},
 "parties": [{"role":"заказчик|исполнитель|подрядчик|поставщик|покупатель|арендатор|арендодатель|иное",
              "name":"", "short_name":"", "inn":"", "kpp":"", "ogrn":"", "address":"",
              "director_name":"", "phone":"", "email":"", "bank":""}],
 "objects": [{"code":"XX-XXXX-XXXXXX-Б (только реальный код НВОС, иначе пусто)", "name":"", "address":"", "category":"",
              "cadastral":"кадастровый № участка", "permit_number":"№ разрешения на строительство",
              "permit_date":"", "permit_valid_until":"", "developer":"застройщик"}],
 "wastes": [{"fkko":"11 цифр", "name":"", "hazard_class":1-5,
             "generated":"т", "transferred":"т", "used":"т", "neutralized":"т"}],
 "pollutants_air": [{"code":"0301", "name":"", "stage":"строительство|эксплуатация",
                     "source_number":"№ ИЗАВ (6503), если строка таблицы относится к одному источнику",
                     "g_s":"г/с (максимальный разовый выброс)",
                     "t_year":"т/год или т за период (валовый выброс)",
                     "mass_norm":"т/год (ПДВ) — ТОЛЬКО тонны, не г/с",
                     "mass_limit":"т/год (ВСВ)"}],
 "pollutants_water": [{"code":"", "name":"", "mass_norm":"т/год (НДС)",
                       "mass_limit":"т/год (ВСС)"}],
 "disposal_acts": [{"date":"ДД.ММ.ГГГГ", "counterparty":"", "inn":"",
                    "license":"лицензия получателя", "carrier":"перевозчик",
                    "carrier_license":"лицензия перевозчика", "fkko":"", "waste_name":"",
                    "mass_t":"", "volume_m3":"", "density":"т/м3", "hazard_class":1-5,
                    "operation":"утилизация|обезвреживание|размещение|хранение|обработка"}],
 "waste_passports": [{"fkko":"11 цифр", "name":"", "hazard_class":1-5,
                      "origin":"происхождение/технологический процесс",
                      "aggregate_state":"агрегатное состояние и физическая форма",
                      "components":[{"name":"компонент состава", "percent":""}]}],
 "emission_sources": [{"number":"№ источника", "name":"", "kind":"организованный|неорганизованный",
                       "stage":"строительство|эксплуатация",
                       "pollutants":[{"code":"", "name":"", "g_s":"г/с", "t_year":"т/год"}]}],
 "lab_results": [{"kind":"КХА|биотест|хим", "protocol_no":"", "date":"",
                  "lab":"", "object":"", "substances":[{"name":"", "value":"", "unit":""}]}],
 "oos_wastes": [{"stage":"строительство|эксплуатация", "fkko":"11 цифр", "name":"",
                 "hazard_class":1-5, "mass_t":"т (за период строительства или т/год)",
                 "volume_m3":"", "density":"т/м3", "source_process":"откуда образуется",
                 "handling":"куда передаётся"}],
 "quotes": {"<путь.к.полю>": "дословная короткая цитата из текста"}
}
Правила: числа — строками с точкой; массы в тоннах (переведи из кг: /1000);
не выдумывай — включай только то, что явно есть в тексте; для каждого
заполненного поля добавь запись в quotes (например "organization.inn",
"wastes[0].generated", "disposal_acts[0].mass_t").

РЕКВИЗИТЫ ОРГАНИЗАЦИИ. Блок organization заполняй ТОЛЬКО из документов самой
организации: устав, выписка/лист записи ЕГРЮЛ (ЕГРИП), карточка предприятия,
свидетельство о постановке объекта НВОС на учёт, декларация о плате, отчёт
ПЭК. В ДОГОВОРАХ реквизиты сторон (раздел «Юридические адреса и реквизиты
сторон», «Адреса и реквизиты», «Подписи сторон») клади в parties — по одной
записи на сторону с её ролью (Заказчик, Исполнитель, Подрядчик…) и ВСЕМ, что
там есть: ИНН, КПП, ОГРН, юридический адрес, телефон, e-mail, руководитель.
В organization из договора ничего не клади. Реквизиты проектировщика,
заказчика проекта, экспертов, лаборатории, полигона — не organization.

ОТХОДЫ В ПРОЕКТНОЙ ДОКУМЕНТАЦИИ (раздел ООС/ПМООС, ПНООЛР, инвентаризация):
таблицы «Отходы, образующиеся при строительстве» и «…при эксплуатации» — каждую
строку клади в oos_wastes со stage (строительство/эксплуатация), кодом ФККО,
наименованием, классом, массой в тоннах и объёмом в м³ (если даны оба —
оба; плотность т/м³ — если указана), процессом образования и способом
обращения. Это нормативы: по ним потом сверяются справки-акты. Строки с
компонентным составом (%) отходов дополнительно клади в waste_passports.
Проценты состава — числа в % масс. (не мг/кг); если в документе мг/кг —
переведи (÷10000) и укажи unit не надо, только percent.

ЧТО НЕ ЯВЛЯЕТСЯ ЗАГРЯЗНЯЮЩИМ ВЕЩЕСТВОМ (не клади в pollutants_air/water):
 • работы, процессы и оборудование — «сварочные работы», «работа
   строительной техники», «движение автотранспорта», «укладка асфальта»,
   названия труб, цехов и участков: если в таблице это столбец «источник
   выброса», его место в emission_sources, а не в перечне веществ;
 • группы суммации (коды 6000–6999, названия вида «азота диоксид, серы
   диоксид») — это сочетания веществ, а не вещества;
 • виды сточных вод — «хозяйственно-бытовые сточные воды», «поверхностные
   (ливневые) стоки», «производственные сточные воды», «канализация»: это
   потоки водоотведения, они измеряются объёмом (м³), а не массой вещества.

СРЕДА. pollutants_air — только выбросы В АТМОСФЕРУ (тома ПДВ/НДВ, разделы
ООС, инвентаризация выбросов). pollutants_water — только сбросы В ВОДНЫЕ
ОБЪЕКТЫ или в канализацию (тома НДС, договоры водоотведения, протоколы
сточной воды). Четырёхзначные коды вида 0301, 0337, 2908 — это коды
перечня веществ АТМОСФЕРНОГО воздуха: в pollutants_water их не ставь.
Если из документа не ясно, к какой среде относится вещество, — не угадывай,
пропусти его.

МАССА, А НЕ НОРМАТИВ. В mass_norm/mass_limit клади фактический или
нормативный ВЫБРОС/СБРОС в тоннах за год. В таблицах перечней веществ
рядом стоят колонки «ПДК», «ОБУВ», «класс опасности», «г/с» — их в массу
не бери. Если в строке есть только ПДК и нет массы за год — пропусти
вещество, оставив его без масс, но не подставляй ПДК.

ЕДИНИЦЫ ВЫБРОСОВ. В таблицах веществ и источников две разные колонки:
«г/с» (максимальный разовый выброс, мощность) и «т/год» («т/период», «т/г»,
валовый выброс). Это РАЗНЫЕ величины, не переводи одну в другую и не путай:
значение из колонки «г/с» клади только в g_s, из колонки «т/год» — только в
t_year (у pollutants_air то же число продублируй в mass_norm). Если в строке
есть только г/с — оставь t_year и mass_norm пустыми. Никогда не клади г/с в
mass_norm: с массы считается плата.

СТАДИЯ ВЫБРОСОВ. Раздел ООС описывает ДВЕ стадии: период строительства
(строительная техника, земляные и сварочные работы, проезд грузовиков по
стройплощадке) и период эксплуатации построенного объекта (котельная,
паркинг, вентиляция, кухня, бассейн, мастерские). У каждого источника в
emission_sources и у каждой строки pollutants_air укажи stage —
«строительство» или «эксплуатация» — по заголовку раздела/таблицы, из
которого взята строка. Одно вещество в обеих стадиях — две строки.

Таблица ООС «источник — вещество — г/с — т» (приложение с расчётом по
каждому ИЗАВ: сварочный пост, укладка асфальта): её строки клади в
pollutants источника в emission_sources, а если она читается отдельно от
перечня источников — в pollutants_air с source_number (№ ИЗАВ), чтобы
вещества не потерялись у источника. Устаревшую строку-дубль «0401
Углеводороды» с теми же г/с и т, что у керосина 2732 или другого
вещества, не клади.

ИСТОЧНИКИ ВЫБРОСОВ — НЕ ИСТОЧНИКИ ШУМА. В emission_sources клади только
источники выбросов загрязняющих веществ в атмосферу (ИЗА/ИЗАВ, номера
0001–5999 — организованные, 6001–9999 — неорганизованные), у которых в
документе перечислены вещества с г/с или т/год. Источники шума («ИШ»,
«Точечный ИШ», «ИШ-1»), расчётные точки, перечни строительной техники с
уровнями звука (дБА) из тома «Защита от шума» / акустического расчёта —
это НЕ emission_sources: пропусти их, а в doc_type укажи «акустический
расчёт». Источник без единого вещества в emission_sources не клади.

ПРОЕКТНАЯ ДОКУМЕНТАЦИЯ. В разделе ООС/ПМООС, ПНООЛР, инвентаризации есть
таблица характеристики отходов: код ФККО, наименование, класс опасности,
агрегатное состояние, компонентный состав в % — каждую её строку клади в
waste_passports с components (name, percent), origin и aggregate_state;
норматив образования (т/год, м³) — ТОЛЬКО в oos_wastes (mass_t, volume_m3):
это проектный норматив, а не факт; в wastes.generated клади только
фактически образованное из журналов/отчётов. Реквизиты проектной
организации, заказчика, экспертов, подписантов проекта в organization НЕ
клади: organization — только для документа самой организации (устав,
ЕГРЮЛ, карточка предприятия, свидетельство НВОС, декларация, договор с её
стороны)."""


@dataclass
class Accepted:
    """Принятое значение — для отчёта «что принято и откуда взято»."""
    field: str
    value: str
    src: str        # имя файла
    quote: str = ""


@dataclass
class Conflict:
    field: str
    current: str
    proposed: str
    src: str


@dataclass
class Rejected:
    """Значение, не принятое в базу (мусор), либо принятое с оговоркой.

    Пользователь должен видеть, что программа отбросила и почему — молча
    выкидывать данные из документов нельзя."""
    field: str
    value: str
    reason: str
    src: str = ""


@dataclass
class ExtractionReport:
    accepted: list[Accepted] = field(default_factory=list)
    conflicts: list[Conflict] = field(default_factory=list)
    # не пущено в базу (не вещество, кода нет в ФККО) и принято с оговоркой
    rejected: list = field(default_factory=list)
    doubts: list = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    used_model: str = ""
    configured: str = ""       # что выбрано в настройках (если ответила другая — скажем)
    # Х-318 (волна ЗП-6): «провайдер/модель» → число разобранных ею фрагментов
    # (целые и половины); used_model — модель большинства фрагментов
    used_models: Counter = field(default_factory=Counter)
    # F:AI-F7 (волна ЗП-6): предупреждения приёма, которые не ошибки ИИ и не
    # потеря данных («⚠ Отчётный год НЕ задан…») — строкой «⚠» в конце отчёта,
    # не в блоке «Ошибки ИИ и разбора» и не в его счётчике
    warnings: list[str] = field(default_factory=list)
    # файлы, которые ИИ НЕ проанализировал (провайдер упал/не настроен) —
    # intake не удаляет их исходники, чтобы анализ можно было повторить
    failed_files: set = field(default_factory=set)
    # лист-источник для каждой цитаты: {имя файла: {путь поля: {page, exact}}}
    pages: dict = field(default_factory=dict)
    # диапазон листов каждого чанка: {метка чанка: (первый, последний)}
    page_span: dict = field(default_factory=dict)
    # ПЛ-37 (P6-36): фрагменты, которые ИИ НЕ обработал — {file, pages: (первый,
    # последний) | None, kind: «ИИ не ответил» | «ответ ИИ не разобран» | «ИИ не
    # настроен», reason: причина человеческим языком (без тела ответа сервера,
    # адресов и текста исключения — полный текст в errors), models: [модели]}.
    # errors и failed_files — как прежде (их читают чекер и приём)
    unprocessed: list = field(default_factory=list)
    # ПЛ-68 (P9-5): модели, которые по фрагментам партии не ответили или не
    # спрашивались — по записи на модель: {model, reason, count, total, answered:
    # [модели, разобравшие эти фрагменты], unanswered, cooldown: «отложена на 2
    # мин» | '', selected: выбрана в настройках, deferred: только очередь лимита}
    skipped: list = field(default_factory=list)
    # «повторно спрошено K фрагментов в конце партии, ответ получен на M» | ''
    retry_note: str = ""

    def skipped_summary(self) -> list[dict]:
        """Пропуски моделей структурой для окна приёма: [{model, reason, count}]."""
        return [{"model": s["model"], "reason": s["reason"], "count": s["count"]}
                for s in self.skipped]

    def skipped_lines(self) -> list[str]:
        """По строке на модель, которая не ответила (ПЛ-68): «выбранная X не
        ответила на 31 фрагмент из 45: лимит или квота исчерпана (HTTP 429) —
        отложена на 2 мин; фрагменты разобраны Y» и строка повтора в конце
        партии."""
        out = []
        for s in self.skipped:
            who = "выбранная" if s.get("selected") else "запасная"
            n, total = s["count"], s.get("total") or s["count"]
            what = (f"не спрашивалась по {n} фрагм." if s.get("deferred")
                    else f"не ответила на {n} {_frag_word(n)}")
            line = f"  ⚠ {who} {s['model']} {what} из {total}: {s['reason']}"
            if s.get("cooldown"):
                line += f" — {s['cooldown']}"
            if s.get("answered"):
                line += "; фрагменты разобраны " + ", ".join(s["answered"])
            if s.get("unanswered"):
                line += f"; без ответа остались {s['unanswered']} (см. «ОТЧЁТ ПРИЁМА НЕПОЛНЫЙ»)"
            out.append(line)
        if self.retry_note:
            out.append(f"  ↻ {self.retry_note}")
        return out

    def incomplete_lines(self) -> list[str]:
        """Пометка «⚠ ОТЧЁТ ПРИЁМА НЕПОЛНЫЙ …» (первая строка — итог, далее по
        строке на файл: листы и причина); [] — ИИ обработал всё."""
        if not self.unprocessed:
            return []
        by_file: dict[str, dict] = {}
        for u in self.unprocessed:
            rec = by_file.setdefault(str(u.get("file") or "—"), {"pages": [], "reasons": []})
            pg = u.get("pages")
            if pg:
                a, b = pg
                rec["pages"].append(f"{a}" if a == b else f"{a}–{b}")
            if u.get("reason") and u["reason"] not in rec["reasons"]:
                rec["reasons"].append(str(u["reason"]))
        out = [f"⚠ ОТЧЁТ ПРИЁМА НЕПОЛНЫЙ: ИИ не обработал {len(self.unprocessed)} фрагм. "
               f"в {len(by_file)} файл.:"]
        for name, rec in by_file.items():
            pages = rec["pages"]
            where = ""
            if pages:
                word = "лист" if len(pages) == 1 and "–" not in pages[0] else "листы"
                where = f" ({word} {', '.join(pages)})"
            out.append(f"   • {name}{where} — {'; '.join(rec['reasons']) or 'ИИ не ответил'}")
        return out

    def render(self) -> str:
        lines = ["── ИИ-анализ: что принято и откуда взято ──"]
        # ПЛ-37: сразу под заголовком — пометка о неполном отчёте (строки «  ✖ …»
        # в конце блока — без изменений: по ним работает check_txs)
        lines.extend(self.incomplete_lines())
        # Х-318 (волна ЗП-6): фрагменты разобраны несколькими моделями — каждая
        # с числом фрагментов («gemini/… — 53, ovh/gpt-oss-120b — 7»); «выбранная
        # не ответила, сработала запасная» — только если выбранная модель не
        # разобрала ни одного фрагмента (было: по модели последнего фрагмента —
        # ложное «не ответила», когда запасная разобрала лишь последний)
        used = {m: n for m, n in (self.used_models or {}).items() if m and n}
        if len(used) > 1:
            line = "Модель: " + ", ".join(f"{m} — {n}" for m, n in
                                          sorted(used.items(), key=lambda kv: -kv[1]))
            if self.configured and self.configured not in used:
                line += (f" (в настройках выбрана {self.configured} — она не "
                         f"ответила, сработали запасные)")
            lines.append(line)
        elif self.used_model or used:
            shown = next(iter(used), "") or self.used_model
            line = f"Модель: {shown}"
            if self.configured and self.configured != shown:
                line += (f" (в настройках выбрана {self.configured} — она не "
                         f"ответила, сработала запасная)")
            lines.append(line)
        # ПЛ-68: какая модель не ответила, почему, на сколько отложена и кто
        # разобрал её фрагменты; повтор в конце партии
        lines.extend(self.skipped_lines())
        for a in self.accepted:
            q = f'  ← «{a.quote[:90]}»' if a.quote else ""
            lines.append(f"  ✓ {a.field} = {a.value}   [{a.src}]{q}")
        if not self.accepted:
            lines.append("  (новых значений не принято)")
        # одинаковый конфликт из многих файлов (реквизиты контрагента в каждом
        # договоре/ДС) сворачиваем в одну строку — не спамим отчёт
        cgroups: dict[tuple, list[str]] = {}
        for c in self.conflicts:
            cgroups.setdefault((c.field, c.current, c.proposed), []).append(c.src)
        for (fld, cur, prop), srcs in cgroups.items():
            srcs = list(dict.fromkeys(srcs))
            if len(srcs) == 1:
                where = f"в документе {srcs[0]}"
            else:
                sample = ", ".join(srcs[:2]) + (", …" if len(srcs) > 2 else "")
                where = f"в {len(srcs)} документах ({sample})"
            lines.append(f"  ⚠ РАСХОЖДЕНИЕ {human_field(fld)}: в базе «{cur}», "
                         f"{where} — «{prop}» (в базу не записано — решите, "
                         f"какое верно)")
        # не пущенное в базу — показываем всегда: пользователь должен видеть,
        # что программа отбросила и почему (а не гадать, куда делись строки)
        if self.rejected:
            rgroups: dict[str, list[str]] = {}
            for r in self.rejected:
                rgroups.setdefault(r.reason, []).append(f"{r.field}: {r.value}")
            lines.append(f"── Не принято в базу: {len(self.rejected)} "
                         f"позиц. (мусор в исходных документах) ──")
            for reason, items in rgroups.items():
                shown = "; ".join(items[:4]) + ("; …" if len(items) > 4 else "")
                lines.append(f"  ✖ {reason}")
                lines.append(f"     {len(items)}: {shown}")
        if self.doubts:
            lines.append(f"── Принято, но проверьте: {len(self.doubts)} ──")
            # F:AI-F12 (волна ЗП-6): сведения о самом разборе («ответ модели: …» —
            # фрагмент разобран половинами, повтор на следующей модели, служебные
            # поля) — первыми: в большом томе (108 сомнений) они уходили за
            # предел 12 строк и в отчёт приёма не попадали; печатаются все, вне
            # предела, прочие сомнения — первые 12, как прежде
            about = [d for d in self.doubts if str(d.field).startswith("ответ модели:")]
            rest = [d for d in self.doubts if not str(d.field).startswith("ответ модели:")]
            for d in about + rest[:12]:
                lines.append(f"  ? {d.field}: {d.value} — {d.reason}")
            if len(rest) > 12:
                lines.append(f"  … ещё {len(rest) - 12}")
        # Х-303 (волна ЗП-5): ошибки ИИ и разбора — своим блоком с заголовком и
        # счётчиком; раньше «✖ <файл>: JSON не дала ни одна модель…» печатались в
        # хвосте последнего блока («Не принято в базу» без счётчика «N:» или
        # «Принято, но проверьте»), и инвариант «принято + отклонено + сомнения =
        # пришло» читался неверно. Формат строк «  ✖ …» — прежний (check_txs);
        # заголовок читает чекер (_AI_HEAD_RX, зона ZT) — текст не менять
        if self.errors:
            lines.append(f"── Ошибки ИИ и разбора: {len(self.errors)} "
                         f"(данные этих листов в базу не попали) ──")
        # одинаковые ошибки (напр. «все провайдеры недоступны» на каждый файл)
        # сворачиваем в одну строку со счётчиком — не спамим отчёт
        groups: dict[str, list[str]] = {}
        for e in self.errors:
            src, _, msg = e.partition(": ")
            key = msg or e
            groups.setdefault(key, []).append(src if msg else "")
        for msg, srcs in groups.items():
            srcs = [s for s in srcs if s]
            if len(srcs) > 2:
                lines.append(f"  ✖ {msg} — {len(srcs)} файлов "
                             f"({srcs[0]}, {srcs[1]}, …)")
            elif srcs:
                for s in srcs:
                    lines.append(f"  ✖ {s}: {msg}")
            else:
                lines.append(f"  ✖ {msg}")
        for w in self.warnings:
            w = str(w)
            lines.append("  " + (w if w.startswith("⚠") else f"⚠ {w}"))
        return "\n".join(lines)

    def sections(self) -> dict:
        """Тот же отчёт, но разложенный по разделам базы — Организация /
        Объект / Отходы / Выбросы / Сбросы / Прочее (для GUI: эколог попросил
        «разделить по отходам/воздух/сброс», а не сплошной текст)."""
        out: dict = {}

        def bucket(name):
            return out.setdefault(name, {"accepted": [], "conflicts": [],
                                         "rejected": [], "doubts": []})
        for a in self.accepted:
            bucket(section_of_field(a.field))["accepted"].append(
                {"field": human_field(a.field), "value": str(a.value)[:200],
                 "src": a.src, "quote": (a.quote or "")[:120]})
        for c in self.conflicts:
            bucket(section_of_field(c.field))["conflicts"].append(
                {"field": human_field(c.field), "current": str(c.current)[:120],
                 "proposed": str(c.proposed)[:120], "src": c.src})
        for r in self.rejected:
            bucket(section_of_field(r.field))["rejected"].append(
                {"field": human_field(r.field), "value": str(r.value)[:160],
                 "reason": r.reason, "src": r.src})
        for d in self.doubts:
            bucket(section_of_field(d.field))["doubts"].append(
                {"field": human_field(d.field), "value": str(d.value)[:160],
                 "reason": d.reason, "src": d.src})
        return out


_ATTR_HUMAN = {"mass_norm": "масса в пределах норматива, т/год",
               "mass_limit": "масса в пределах лимита (ВСВ/ВСС), т/год",
               "mass_over": "масса сверх лимита, т/год",
               "generated": "образовано, т", "transferred": "передано, т",
               "used": "утилизировано, т", "neutralized": "обезврежено, т",
               "name": "наименование", "short_name": "краткое наименование",
               "inn": "ИНН", "kpp": "КПП", "ogrn": "ОГРН", "okpo": "ОКПО",
               "oktmo": "ОКТМО", "okved": "ОКВЭД", "address": "адрес",
               "director_name": "руководитель", "phone": "телефон",
               "email": "e-mail", "code": "код", "license": "лицензия",
               "carrier_license": "лицензия перевозчика", "category": "категория"}


def human_field(field: str) -> str:
    """«вещество 0349.mass_norm» → «вещество 0349: масса в пределах норматива, т/год»."""
    f = str(field or "")
    if f.startswith("organization."):
        return "организация: " + _ATTR_HUMAN.get(f[13:], f[13:])
    if "." in f and not f.endswith(")"):
        head, _, attr = f.rpartition(".")
        if attr in _ATTR_HUMAN:
            return f"{head}: {_ATTR_HUMAN[attr]}"
    return f


def section_of_field(field: str) -> str:
    f = str(field or "").lower()
    if f.startswith("organization") or f.startswith("организация"):
        return "Организация"
    if f.startswith("objects") or f.startswith("объект"):
        return "Объект"
    if "(вода)" in f or "pollutants[water" in f or "сброс" in f:
        return "Сбросы"
    if "вещество" in f or "источник выбросов" in f or "pollutants[air" in f or "выброс" in f:
        return "Выбросы"
    if any(s in f for s in ("waste", "отход", "акт", "паспорт", "состав",
                            "движение", "по кварталам", "протокол")):
        return "Отходы"
    return "Прочее"


def _parse_json(text: str) -> dict:
    """Достать JSON из ответа модели (модели любят обрамлять ```json)."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("пустой ответ модели")
    text = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if m:
        text = m.group(1)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("в ответе модели нет JSON")
    return json.loads(text[start:end + 1])


class NoJsonError(ValueError):
    """Ни одна модель цепочки не дала разбираемого JSON по фрагменту (Х-53а).
    tried — [(«провайдер/модель», причина)] в порядке попыток.

    Волна ЗП-6: отказ остальных моделей цепочки (после негодного ответа) не
    теряется. skipped — [(модель, причина)] этого отказа (поле skipped отказа
    цепочки); truncated — причина «ответ обрезан пределом длины ответа (…)»,
    если цепочку оборвала обрезка ответа (providers.truncation_reason, AI-R1:
    фрагмент дробится на половины); transient — хоть одна из остальных моделей
    не ответила временно (providers.transient_failure: обрыв, тайм-аут, 5xx,
    очередь лимита — Х-314: фрагмент идёт в повтор конца партии, где та
    модель может ответить).

    Волна ЗП-9: skipped и transient — по отказам моделей во ВСЕХ запросах
    этого chat_json (и в том, на который ответила модель с негодным JSON), без
    моделей из tried: временный отказ модели, стоявшей в цепочке раньше,
    делает фрагмент «временным» так же, как отказ стоящей позже."""

    def __init__(self, message: str, tried: list, skipped: list | None = None,
                 truncated: str = "", transient: bool = False):
        super().__init__(message)
        self.tried = list(tried)
        self.skipped = list(skipped or [])
        self.truncated = truncated or ""
        self.transient = bool(transient)


def _chars_word(n: int) -> str:
    """«знак» / «знака» / «знаков» после числа n."""
    n = abs(int(n))
    if n % 10 == 1 and n % 100 != 11:
        return "знак"
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return "знака"
    return "знаков"


def _json_problem(e: Exception, size: int | None = None) -> str:
    """Причина для отчёта: «в ответе нет JSON» / «JSON с ошибкой разбора (…)».
    size — длина ответа в знаках (Х-316, волна ЗП-6): по отчёту видно, обрыв
    это или мусор (сам текст ответа не печатается)."""
    tail = f"ответ {size} {_chars_word(size)}" if size else ""
    if isinstance(e, json.JSONDecodeError):
        return f"JSON с ошибкой разбора ({e}" + (f"; {tail}" if tail else "") + ")"
    msg = str(e)
    got = {"в ответе модели нет JSON": "в ответе нет JSON",
           "пустой ответ модели": "пустой ответ"}.get(msg, msg)
    if tail and got != "пустой ответ":
        got += f" ({tail})"
    return got


# ПЛ-68: модели, пропущенные последним chat_json потока (см. take_json_skipped)
_JSON_TLS = threading.local()


def take_json_skipped() -> list:
    """Пропущенные модели последнего chat_json в этом потоке —
    [(модель, причина)] — и очистить. При подменённом chat_json — []."""
    out = list(getattr(_JSON_TLS, "skipped", None) or [])
    _JSON_TLS.skipped = []
    return out


def chat_json(cfg: AIConfig, system: str, user: str,
              skipped: list | None = None) -> tuple[dict, str, list]:
    """Запрос к модели с разбором ответа как JSON: (данные, «провайдер/модель»,
    пробовались) — пробовались: [(модель, причина)] моделей, чей ответ не
    разобрался, прежде чем ответила эта.

    Х-53а (перепрогон объекта Б 13.11.2026): фрагмент, на который модель
    ответила без JSON («0000-ООС.pdf (листы 216–228): в ответе модели нет JSON»)
    или JSON с ошибкой разбора («акт отходов 2 кв 26.docx: Expecting ','
    delimiter: line 55 column 6»), оставался без анализа, хотя в цепочке были
    другие модели: chat_with_fallback идёт дальше по цепочке только при отказе
    ПРОВАЙДЕРА. Теперь негодный ответ — тоже повод спросить следующую модель
    цепочки (основная → запасные из настроек): запрос повторяется с цепочкой,
    начинающейся за ответившей моделью. «Без анализа» (NoJsonError) — только
    когда JSON не дала ни одна; пробовавшиеся модели названы в сообщении.
    Отказ провайдеров до первого ответа — AIError, как прежде.

    skipped (ПЛ-68) — список, куда дописываются модели, которые не ответили или
    не спрашивались ([(модель, причина)] — providers.take_skipped после каждого
    запроса; при подменённом chat_with_fallback — ничего). Те же записи этого
    вызова — take_json_skipped() в том же потоке (analyze_docs берёт их так, а
    не аргументом: подмена chat_json в тестах — с прежней подписью)."""
    from ecodoc.ai import providers as _prov

    _JSON_TLS.skipped = []                      # записи этого вызова — с нуля

    def ask(c: AIConfig):
        _prov.take_skipped()                    # чужое от прошлого запроса потока — не наше
        try:
            return chat_with_fallback(c, system, user)
        finally:
            got = _prov.take_skipped()
            _JSON_TLS.skipped = list(getattr(_JSON_TLS, "skipped", None) or []) + got
            if skipped is not None:
                skipped.extend(got)

    chain = [{"provider": cfg.provider, "model": cfg.model}] + [
        dict(f) for f in (cfg.fallbacks or []) if isinstance(f, dict) and f.get("provider")]

    def lab(a: dict) -> str:
        return f"{a.get('provider', '')}/{a.get('model', '') or ''}"

    tried: list[tuple[str, str]] = []
    cur, pos, rest_err, rest_exc = cfg, 0, "", None
    while True:
        try:
            answer, model = ask(cur)
        except AIError as e:
            if not tried:
                raise
            rest_err = str(e)               # остальные модели цепочки не ответили
            rest_exc = e                    # волна ЗП-6: сам отказ — с полем skipped
            break
        try:
            data = _parse_json(answer)
            if not isinstance(data, dict):
                raise ValueError("ответ модели — не объект JSON")
            return data, model, tried
        except ValueError as e:             # json.JSONDecodeError — его подкласс
            if any(m == model for m, _why in tried):
                break                       # та же модель ответила снова — по кругу не ходим
            tried.append((model, _json_problem(e, len(answer) if isinstance(answer, str) else None)))
        # место ответившей модели в цепочке: дальше — только следующие за ней
        idx = next((i for i in range(pos, len(chain)) if lab(chain[i]) == model), None)
        if idx is None:
            # модель у провайдера взята по умолчанию (ollama) — узнаём по провайдеру
            prov = str(model).split("/", 1)[0]
            idx = next((i for i in range(pos, len(chain)) if chain[i].get("provider") == prov), pos)
        pos = idx + 1
        done = {m for m, _why in tried}
        while pos < len(chain) and lab(chain[pos]) in done:
            pos += 1
        if pos >= len(chain):
            break
        cur = AIConfig(**{**cfg.__dict__, "provider": chain[pos]["provider"],
                          "model": chain[pos].get("model", "") or "", "fallbacks": chain[pos + 1:]})
    listed = "; ".join(f"{m} — {why}" for m, why in tried)
    # Волна ЗП-9 (REV7-AI-1): отказы моделей цепочки по этому фрагменту — записи
    # skipped ВСЕХ запросов этого вызова (и того, на который ответила модель с
    # негодным JSON: стоявшая раньше неё модель могла не ответить по 503 или
    # обрыву) и отказа остальных после негодного ответа; модели, давшие негодный
    # JSON (tried), — не здесь. Было: только отказ после негодного ответа — 503
    # основной модели, за которым запасная дала негодный JSON, оставлял фрагмент
    # «ответ ИИ не разобран» без повтора с ложным «других моделей в цепочке нет»
    rest_skipped = [(str(s[0]), str(s[1])) for s in (getattr(rest_exc, "skipped", None) or [])
                    if isinstance(s, (tuple, list)) and len(s) > 1]
    bad_models = {str(m) for m, _why in tried}
    all_sk: list[tuple] = []
    for s in list(getattr(_JSON_TLS, "skipped", None) or []) + rest_skipped:
        if not (isinstance(s, (tuple, list)) and len(s) > 1):
            continue
        s = (str(s[0]), str(s[1]))
        if s[0] in bad_models or s[0].rstrip("/") in bad_models or s in all_sk:
            continue
        all_sk.append(s)
    early = [s for s in all_sk if s not in rest_skipped]
    early_txt = "; ".join(f"{m} — {w}" for m, w in early)
    if not rest_err and early_txt:
        rest_err = early_txt
    elif rest_err and early_txt:
        rest_err = f"{early_txt}; {rest_err}"
    if len(tried) == 1 and not rest_err:
        why = tried[0][1]
        if why.startswith("в ответе нет JSON"):
            why = "в ответе модели нет JSON" + why[len("в ответе нет JSON"):]
        others = ("других моделей в цепочке нет" if len(chain) == 1
                  else "остальные модели цепочки ответа не дали")
        msg = f"{why} (модель {tried[0][0]}; {others} — фрагмент остался без анализа)"
    else:
        msg = ("JSON не дала ни одна модель цепочки — фрагмент остался без анализа; пробовались: " + listed
               + (f"; остальные модели цепочки не ответили ({rest_err})" if rest_err else ""))
    # Волна ЗП-6. AI-R1: если остальные модели не ответили потому, что ответ
    # обрезан пределом длины (в блоке truncation_stops_chain — цепочка оборвана
    # ради дробления), признак обрезки не теряется: _split_why дробит фрагмент,
    # _failure называет обрезку (было: NoJsonError «в ответе нет JSON», фрагмент
    # больше 2 листов оставался без анализа, третья модель не спрашивалась).
    # Х-314: отказ остальных сохраняется; хоть одна из них не ответила временно
    # (обрыв, тайм-аут, 5xx, очередь лимита — по каждой модели в skipped) —
    # фрагмент идёт в повтор конца партии (обрезка и долгие отказы временными не
    # считаются, но и не отменяют признак). Волна ЗП-9 (REV7-AI-1): по записям
    # всех запросов этого вызова (all_sk), а не только отказа после негодного
    # ответа — итог не зависит от порядка моделей в цепочке.
    truncated = _prov.truncation_reason(rest_exc) if rest_exc is not None else ""
    transient = any(_prov.transient_failure(s) for s in all_sk)
    if not transient and not rest_skipped and rest_exc is not None:
        transient = _prov.transient_failure(rest_exc)
    raise NoJsonError(msg, tried, skipped=all_sk, truncated=truncated, transient=transient)


AI_NO_ANSWER = "ИИ не ответил"
AI_BAD_ANSWER = "ответ ИИ не разобран"
# Волна ЗП-9 (М7-33): ни одна модель не ответила, и отказ не временный (ключ,
# оплата, суточная квота, фрагмент больше предела, модель не выбрана) — не
# «ответ ИИ не разобран» (ответа не было) и не AI_NO_ANSWER (в повтор конца
# партии такой фрагмент не идёт: ответ был бы тем же)
AI_REFUSED = "ИИ не ответил (отказ провайдера, без повтора)"
AI_NOT_SET = "ИИ не настроен"
# ПЛ-68: сколько секунд на партию можно ждать конца остывания перед повтором
# фрагментов, на которые не ответил ни один провайдер
RETRY_WAIT_MAX = 90
# сколько раз за повтор в конце партии спрашивается один фрагмент (четвёртый
# заход ПЛ-68: без ответа — снова в конец очереди повтора, пока есть бюджет)
RETRY_TRIES = 3
# сколько секунд на партию потоки пула могут ждать пробного запроса к модели,
# отложенной по 429 «в минуту» (проба — раз в окно лимита, 60 с: две пробы и
# запас); дольше — фрагмент в повтор в конце партии
POOL_WAIT_MAX = 150


# причины providers.failure_reason, за которыми текст отказа не распознан: вид
# отказа неизвестен — модель из повтора конца партии не исключается
_UNKNOWN_FAILURES = frozenset({"отказ провайдера", "неожиданный ответ провайдера", ""})


def _may_answer_later(rec) -> bool:
    """Запись отказа модели (модель, причина) — модель может ответить при
    повторе: отказ временный (providers.transient_failure: обрыв, тайм-аут, 5xx,
    очередь лимита) или его вид не распознан (_UNKNOWN_FAILURES). Негодный JSON,
    обрезка, «ушла в рассуждения», фильтр, пустой ответ, ключ, оплата, суточная
    квота — нет (волна ЗП-7, общее правило повтора).

    Волна ЗП-9 (REV7-AI-2): нераспознанный отказ с кодом — «отказ провайдера
    (HTTP 418)» (providers.failure_reason дописывает код) — тоже не распознан:
    код в скобках при сравнении снимается (было: правило работало только для
    отказа без кода, неизвестный 4xx сразу давал «ответ ИИ не разобран» без
    повтора). Ключ, оплата, доступ, слишком большой запрос (401, 402, 403, 413)
    распознаны — их фраза не из _UNKNOWN_FAILURES."""
    from ecodoc.ai import providers as _prov
    if _prov.transient_failure(rec):
        return True
    why = rec[1] if isinstance(rec, (tuple, list)) and len(rec) > 1 else rec
    return re.sub(r"\s*\(HTTP \d{3}\)$", "", str(why or "").strip()).strip() in _UNKNOWN_FAILURES


def _model_answered(why) -> bool:
    """Отказ модели (причина записи skipped) — после её ответа: ушла в
    рассуждения, ответ остановлен фильтром, пустой ответ, ответ обрезан
    пределом длины (модель ответила, ответ негоден); False — ответа не было
    (ключ, оплата, квота, предел запроса, сеть, сервер). Волна ЗП-9 (М7-33)."""
    from ecodoc.ai import providers as _prov
    low = str(why or "").lower()
    return any(w in low for w in (_prov.REASONING_EMPTY, _prov.FILTERED_REASON, "пустой ответ",
                                  _prov.TRUNCATED_REASON, "ответ не json", "ответ оборвался"))


def _skipped_reason(err, skipped: list) -> str:
    """Причина фрагмента без анализа по отказу цепочки err и его записям
    skipped [(модель, причина)] — волна ЗП-9 (М7-33): одна модель —
    ai_failure_reason(err), как прежде; несколько — каждая своей причиной
    («A — модель ушла в рассуждения (…); B — пустой ответ модели»), а не только
    последняя ошибка цепочки."""
    first: dict[str, str] = {}
    for m, w in skipped:
        first.setdefault(str(m), str(w))
    if len(first) <= 1:
        return ai_failure_reason(err)
    return "; ".join(f"{m} — {w}" for m, w in first.items())


def _frag_word(n: int) -> str:
    """«фрагмент» / «фрагмента» / «фрагментов» после числа n."""
    n = abs(int(n))
    if n % 10 == 1 and n % 100 != 11:
        return "фрагмент"
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return "фрагмента"
    return "фрагментов"


def _skipped_summary(results: list, skips: dict, chain: list, configured: str,
                     since: float) -> list[dict]:
    """Пропуски моделей по партии (ПЛ-68) — по записи на модель (порядок
    цепочки): на скольких фрагментах не ответила, главная причина (и вторая,
    если причин несколько), кто эти фрагменты разобрал, сколько осталось без
    ответа, на сколько отложена (providers.cooldown_note, отложена в этой
    партии)."""
    from collections import Counter
    from ecodoc.ai import providers as _prov
    agg: dict[str, dict] = {}
    for r in results:
        label, model, err = r[0], r[4], r[5]
        answered = "" if err else str(model or "")
        seen: set = set()
        for m, why in skips.get(label) or []:
            m = str(m).rstrip("/")
            if m in seen or (answered and m == answered):
                continue
            seen.add(m)
            rec = agg.setdefault(m, {"reasons": Counter(), "count": 0, "answered": [], "unanswered": 0})
            rec["count"] += 1
            # «очередь лимита … (ждать 50 с)» — одна причина при любом числе секунд
            # (четвёртый заход: лимит из заголовков — уступки очереди на каждом фрагменте)
            rec["reasons"][re.sub(r" \(ждать \d+ с\)", "", str(why))] += 1
            if answered:
                if answered not in rec["answered"]:
                    rec["answered"].append(answered)
            else:
                rec["unanswered"] += 1
    order = {m: i for i, m in enumerate(chain)}
    out = []
    for m in sorted(agg, key=lambda x: (order.get(x, len(order)), x)):
        rec = agg[m]
        top = rec["reasons"].most_common()
        reason = top[0][0] + (f"; также: {top[1][0]} ({top[1][1]})" if len(top) > 1 else "")
        out.append({"model": m, "reason": reason, "count": rec["count"], "total": len(results),
                    "answered": rec["answered"], "unanswered": rec["unanswered"],
                    "cooldown": _prov.cooldown_note(m, since), "selected": m == configured,
                    "deferred": all(w.startswith("очередь лимита") for w in rec["reasons"])})
    return out


def ai_failure_reason(err) -> str:
    """Причина, по которой фрагмент остался без анализа, — человеческим языком
    (ПЛ-37, P6-36): по коду ответа и виду сбоя, без тела ответа сервера,
    адресов со строкой запроса и текста исключения Python (полный текст — в
    ExtractionReport.errors). «Все провайдеры недоступны. Последняя ошибка: …»
    — по последней ошибке цепочки."""
    s = str(err or "")
    last = s.split("Последняя ошибка:", 1)[-1]
    low = last.lower()
    from ecodoc.ai import providers as _prov
    # код и из «HTTP Error 401» (так пишет urllib) — одно правило с
    # providers._code_of (волна ЗП-10)
    m = _prov.HTTP_CODE_RE.search(last)
    code = int(m.group(1)) if m else 0
    # сертификат сервера не принят — своя причина с подсказкой (providers.
    # CERT_REASON), а не «ИИ не ответил»
    cert = _prov._cert_reason(low)
    if cert:
        return cert
    # ПЛ-68 (третий заход): запрос больше предела модели (Groq 413 «Request too
    # large … TPM») — не лимит запросов: ждать бесполезно, нужен меньший фрагмент
    # или другая модель (providers.too_big_reason)
    if code == 413 or "больше предела модели" in low or "request too large" in low:
        return f"фрагмент больше предела модели{f' (HTTP {code})' if code else ''}"
    if code == 429 or "rate limit" in low or "лимит запрос" in low:
        return "лимит запросов провайдера исчерпан (HTTP 429)"
    if code in (401, 403) or "не задан api-ключ" in low or "не задан " in low and "ключ" in low:
        return f"ключ провайдера не принят или не задан{f' (HTTP {code})' if code else ''}"
    if code >= 500:
        return f"сервер провайдера ответил ошибкой (HTTP {code})"
    if code:
        return f"провайдер отклонил запрос (HTTP {code})"
    # ревью ЗП-5 (зона PR, точечная правка в зоне AI): отказы Х-305 «ответ обрезан
    # пределом длины ответа» и Х-214 «обрыв потока» печатались «ИИ не ответил»;
    # «обрыв потока после N кусков (… Remote end closed connection …)» — не «сервер
    # недоступен»: сервер отвечал, поток оборвался посередине
    from ecodoc.ai import providers as _prov
    if _prov.TRUNCATED_REASON in low:
        return _prov.TRUNCATED_REASON
    if _prov.STREAM_BROKEN in low:
        return f"ответ оборван ({_prov.STREAM_BROKEN})"
    if _prov.REASONING_EMPTY in low or _prov.FILTERED_REASON in low:
        # волна ЗП-7 (REV6-AI-3, N-1, SEAM6-3): «модель ушла в рассуждения (0
        # знаков при max_tokens N)», «ответ остановлен фильтром модели (SAFETY)»
        # — фраза providers.failure_reason с уточнением в скобках (было: «ИИ не
        # ответил» в строке «⚠ ОТЧЁТ ПРИЁМА НЕПОЛНЫЙ»)
        return _prov.failure_reason(last.strip())
    if re.search(r"ответ оборвался|не-json ответ|incompleteread|expecting|delimiter|line \d+ column|"
                 r"json с ошибкой|unterminated|extra data|invalid control", low):
        return "ответ оборван или испорчен"
    if re.search(r"нет json|пустой ответ|не объект json|json не дала", low):
        return "ответ без данных (не JSON)"
    if "ии не настроен" in low:
        return "ИИ не настроен (Сервис → Выбор ИИ)"
    # волна ЗП-7 (N-1): отказ без HTTP-кода — та же фраза, что у providers.
    # failure_reason в строке ✖ и в записях skipped («обрыв соединения»
    # (WinError 10054, SSL EOF), «не ответил вовремя» (WinError 10060, тайм-аут),
    # «сервер недоступен»); было: «сервер недоступен» по слову «сетев». Общий
    # «отказ провайдера» (и «нет ключа» по слову «не задан» — модель не задана)
    # фразы не даёт — прежние правила ниже
    # волна ЗП-9 (H-9): «не задана модель — пропущен» (звено цепочки без
    # модели) — фраза providers.NO_MODEL_REASON «не выбрана модель (Сервис →
    # Выбор ИИ)», а не «сервер недоступен»: из правила ниже убрано
    if re.search(r"не (?:задан|выбран)[аоы]?\s+(?:имя\s+)?модел|модел[ьи]\s+не (?:задан|выбран)", low):
        return _prov.NO_MODEL_REASON
    why = _prov.failure_reason(last.strip())
    if why == "нет ключа" and _prov._KEY_NOT_SET_RE.search(low):
        # «gemini: не задан GEMINI_API_KEY», «cloudflare: не задан ID аккаунта»
        # — та же причина, что у «не задан API-ключ» (было: «ИИ не ответил»,
        # а в записях пропусков — «нет ключа»); «запрос отклонён (ключ или
        # модель)» сюда не попадает
        return "ключ провайдера не принят или не задан"
    if why and why not in ("отказ провайдера", "нет ключа"):
        return why
    if re.search(r"недоступ|сетев|пропущен после недавнего сбоя|timed? ?out|тайм-?аут|connection|"
                 r"не вошла", low):
        return "сервер недоступен"
    return "ИИ не ответил"


def _dec(v) -> Decimal | None:
    try:
        d = Decimal(str(v).replace(",", ".").replace(" ", ""))
    except (InvalidOperation, ValueError):
        return None
    if d.is_finite() and d.as_tuple().exponent > 0:
        # число пришло записью с экспонентой («3.5E+2», «1E+2» — так печатает
        # Decimal.normalize() круглые числа): в базу и в отчёт — обычной записью
        # (350, 100), иначе str(масса) печатал бы «3.5E+2 т» (Х-53г)
        try:
            d = d.quantize(Decimal(1))
        except InvalidOperation:
            pass                            # число длиннее точности контекста — как есть
    return d


def _plain_num(v) -> str:
    """Число для строки отчёта: обычной записью, без экспоненты и хвостовых
    нулей («{v:g}» давал «1.23457e+06» у сумм от миллиона и округлял до шести
    значащих цифр — Х-53г)."""
    try:
        d = Decimal(str(round(v, 9) if isinstance(v, float) else v))
    except (InvalidOperation, ValueError, OverflowError):
        return str(v)
    if not d.is_finite():
        return str(v)
    s = format(d, "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return "0" if s in ("", "-0") else s


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", str(s)).strip().lower().replace("ё", "е")


def page_chunks(doc) -> list[tuple[str, int, int]]:
    """Текст документа → чанки для модели, нарезанные ПО СТРАНИЦАМ.

    Возвращает [(текст, первая страница, последняя страница)] — 1-based.
    Границы чанка совпадают с границами страниц, поэтому лист-источник
    известен всегда, даже если модель не вернула цитату. Страница длиннее
    лимита режется внутри себя (обе части ссылаются на неё же).
    """
    pages = [p for p in (getattr(doc, "pages", None) or [doc.text])]
    out: list[tuple[str, int, int]] = []
    buf: list[str] = []
    first = 0
    for i, page in enumerate(pages, 1):
        if not (page or "").strip():
            continue
        if len(page) > _CHUNK:                      # огромная страница — режем
            if buf:
                out.append(("\n".join(buf), first, i - 1))
                buf, first = [], 0
            for j in range(0, len(page), _CHUNK):
                out.append((page[j:j + _CHUNK], i, i))
            continue
        size = sum(len(b) + 1 for b in buf)
        if buf and size + len(page) > _CHUNK:
            out.append(("\n".join(buf), first, i - 1))
            buf, first = [], 0
        if not buf:
            first = i
        buf.append(page)
    if buf:
        out.append(("\n".join(buf), first, len(pages)))
    return out or [(doc.text, 1, max(1, len(pages)))]


def page_of_quote(pages: list[str], quote: str,
                  span: tuple[int, int]) -> tuple[int, bool]:
    """(номер листа 1-based, точно ли найдено) для цитаты внутри диапазона.

    Если цитаты нет в тексте (или модель её сочинила) — возвращаем первый лист
    чанка: он всё равно верен, просто менее точен."""
    lo, hi = max(1, span[0]), min(len(pages), span[1]) if pages else span[1]
    q = _norm(quote or "")
    if q:
        for i in range(lo, hi + 1):
            if q in _norm(pages[i - 1]):
                return i, True
    return lo, False


def _verify_quotes(quotes: dict, chunk: str) -> dict:
    """Цитата легитимна, только если реально встречается в тексте документа.

    Модель может «сочинить» цитату — тогда помечаем её, чтобы эколог не
    принял значение за подтверждённое.
    """
    norm_chunk = _norm(chunk)
    out = {}
    for key, q in (quotes or {}).items():
        q = str(q or "")
        if q and _norm(q) not in norm_chunk:
            q += "  ⚠ЦИТАТА НЕ НАЙДЕНА В ТЕКСТЕ — проверьте!"
        out[key] = q
    return out


_PROJECT_NAME_RE = re.compile(
    r"оос|пмоос|пноолр|\bндв\b|\bпдв\b|проект|инвентариз|экспертиз|обсужден|"
    r"слушани|рекультив|\bсзз\b|\bнму\b|пояснительн|\bтом\s*\d", re.I)
_OWN_DOC_TYPES = ("устав", "егрюл", "егрип", "карточк", "свидетельств",
                  "деклараци", "лист записи", "выписк")


def _doc_kind(docname: str) -> tuple[str, bool]:
    """(kind, project) файла по имени — через intake.classify.classify_name,
    если он есть; иначе по регулярке проектных документов."""
    base = str(docname or "").split(" (лист")[0].strip()
    try:
        from ecodoc.intake import classify
        if hasattr(classify, "classify_name"):
            dc = classify.classify_name(base)
            return (getattr(dc, "kind", "other") or "other",
                    bool(getattr(dc, "project", False)))
    except Exception:
        pass
    return "other", bool(_PROJECT_NAME_RE.search(base.replace("ё", "е")))


def org_block_problem(ctx: ReportContext, org: dict, docname: str,
                      doc_type: str = "") -> str:
    """Почему блок organization из этого документа НЕЛЬЗЯ брать как реквизиты
    нашей организации ('' — можно).

    Эколог увидел в базе реквизиты проектировщика из раздела ООС: модель
    честно извлекает «организацию» из любого документа, а в проектной
    документации это проектная организация, заказчик, эксперты. Поэтому:
      * ИНН в документе ≠ ИНН нашей организации → чужие реквизиты;
      * проектный документ (ООС/ПНООЛР/НДВ/экспертиза/рекультивация) без
        совпадения ИНН → блок не берём вовсе (даже если ИНН у нас ещё пуст —
        реквизиты заводятся из ЕГРЮЛ/карточки, не из проекта)."""
    inn_doc = re.sub(r"\D", "", str(org.get("inn") or ""))
    inn_own = re.sub(r"\D", "", str(ctx.organization.inn or ""))
    if inn_doc and inn_own and inn_doc != inn_own:
        return (f"реквизиты другой организации (ИНН {inn_doc} ≠ ИНН организации "
                f"{inn_own}) — проектировщик/контрагент")
    if inn_doc and inn_own and inn_doc == inn_own:
        return ""                      # это точно наша организация
    kind, project = _doc_kind(docname)
    dt = str(doc_type or "").lower()
    own = kind in OWN_KINDS or any(s in dt for s in _OWN_DOC_TYPES)
    if project and not own:
        return ("проектный документ (ООС/ПНООЛР/НДВ/экспертиза): реквизиты "
                "проектировщика и заказчика не берём — нужна карточка/ЕГРЮЛ")
    if not own:
        # правило эколога (07.09): реквизиты — только по ИНН из ЕГРЮЛ или из
        # раздела «реквизиты сторон» договора (сторона ЗАКАЗЧИК) — см. parties
        return ("реквизиты берутся только из ЕГРЮЛ (по ИНН) и из раздела "
                "«реквизиты сторон» договора (сторона с нашим ИНН / ЗАКАЗЧИК)")
    return ""


# документы самой организации — из них блок organization берётся напрямую
OWN_KINDS = frozenset({"egrul", "nvos_cert", "declaration", "pek_report",
                       "pek_program"})
_ORG_ATTRS = ("name", "short_name", "inn", "kpp", "ogrn", "address",
              "director_name", "phone", "email")


_OPF_WORDS = re.compile(r"общество с ограниченной ответственностью|акционерное общество|"
                        r"индивидуальный предприниматель|публичное|непубличное|закрытое|открытое|"
                        r"\b(ооо|оао|зао|пао|ао|ип|нао|гуп|муп|фгуп)\b", re.I)


def _name_core(name) -> str:
    """Ядро наименования без ОПФ, кавычек и регистра: «ООО "ЗАКАЗЧИК"» → «заказчик»."""
    s = _OPF_WORDS.sub(" ", str(name or "").lower().replace("ё", "е"))
    s = re.sub(r"[^a-zа-я0-9]+", " ", s).strip()
    return s if len(s) >= 4 else ""


def pick_party(ctx: ReportContext, parties: list) -> tuple[dict | None, str]:
    """Сторона договора, которая и есть наша организация.

    Приоритет: совпадение ИНН; если свой ИНН ещё не известен — сторона с ролью
    ЗАКАЗЧИК (правило эколога: «ЗАКАЗЧИК — там брать всё, что есть»).
    Возвращает (сторона | None, причина отказа)."""
    inn_own = re.sub(r"\D", "", str(ctx.organization.inn or ""))
    parties = [p for p in parties if isinstance(p, dict)]
    if not parties:
        return None, ""
    if inn_own:
        for p in parties:
            if re.sub(r"\D", "", str(p.get("inn") or "")) == inn_own:
                return p, ""
        # модель не всегда привязывает ИНН к стороне («подрядчик: —»): узнаём
        # свою организацию по наименованию (ООО «ЗАКАЗЧИК» ↔ Заказчик)
        own = _name_core(ctx.organization.short_name or ctx.organization.name)
        if own:
            for p in parties:
                inn_p = re.sub(r"\D", "", str(p.get("inn") or ""))
                if not inn_p and own == _name_core(p.get("name")):
                    return p, ""
        return None, (f"ни одна сторона договора не совпала по ИНН с организацией "
                      f"({inn_own}) — реквизиты контрагентов не берём")
    for p in parties:
        if "заказчик" in str(p.get("role") or "").lower():
            return p, ""
    return None, "ИНН организации не задан, стороны с ролью ЗАКАЗЧИК в договоре нет"


CONTRACT_CONTACT_DOUBT = ("контакт из договора стоит в блоке другой стороны "
                          "(ближе к ИНН контрагента) — проверьте")


def org_text_gate(attr: str, val, our_inn: str, text: str, contract: bool = False) -> tuple[str, str]:
    """Гейты значения реквизита организации по ТЕКСТУ листа (чанка) — одни и те
    же на обоих путях ИИ-приёма: прямое слияние (_merge_org_fields) и кандидаты
    (_collect → Sink → crosscheck.auto_apply). → (вердикт, причина): «reject» —
    отклонено, «doubt» — сомнение (в базу без подтверждения не идёт), ('', '')
    — гейты не возражают (или судить не по чему: нет текста / своего ИНН).

    * ЗА-6 (закрытие волны A, К2): КПП/ОГРН/e-mail/телефон стоит в тексте
      рядом с ЧУЖИМ ИНН (блок другой стороны договора) — не принимается, как в
      детерминированном приёме (sanitize_records.pick_requisite, зона C2):
      ЭКОДОК-7 — КПП, ОГРН, e-mail и телефон контрагента (условно ООО
      «Подрядчик») из первой редакции договора № N. Документ одной
      организации (чужих ИНН в тексте нет) и значение не рядом ни с одним ИНН
      — как прежде (остальные гейты).
    * договор: в разделе «реквизиты сторон» два блока с телефонами; телефон,
      стоящий ближе к ИНН контрагента, — его контакт (объект Б: телефон
      регионального оператора из договора ТКО попадал в карточку организации
      заказчика) — сомнение.

    ЗБ-77 (закрытие волны B): гейты стояли только в _merge_org_fields; кандидат
    того же значения оставался «новым», и auto_apply (одно значение, поле
    пусто, не критичное) записывал e-mail и телефон контрагента в карточку
    заказчика в обход отказа слияния."""
    val = str(val or "").strip()
    if not (val and text and our_inn):
        return "", ""
    if attr in ("kpp", "ogrn", "phone", "email"):
        from ecodoc.core.sanitize_records import foreign_inns, requisite_problem
        why = requisite_problem(text, val, our_inn, attr) if foreign_inns(text, our_inn) else ""
        if "рядом с чужим ИНН" in why:
            return "reject", why
    if contract and attr in ("phone", "email") \
            and not contact_near_our_party(text, val, our_inn, attr):
        return "doubt", CONTRACT_CONTACT_DOUBT
    return "", ""


def _note_org_refusal(ctx: ReportContext, attr: str, value, src: str, why: str) -> None:
    """Запомнить на время приёма, что прямое слияние НЕ приняло это значение
    реквизита из этого файла (отказ или сомнение): ключ (поле, нормализованное
    значение, файл) → причина, в атрибуте экземпляра ctx._org_refused (не поле
    датакласса — в context.json не попадает, как extractor._org_notes). По нему
    crosscheck.auto_apply не записывает кандидата того же значения из того же
    файла (ЗБ-77: одно значение не может быть и отклонено слиянием, и принято
    через кандидатов в одном приёме) — вторая линия за гейтами _collect: она
    работает и там, где кандидат собран без текста листа или отказ слияния
    другого рода (краткое наименование не этой организации, заглушка)."""
    try:
        from ecodoc.intake.candidates import _norm_value
        file = str(src or "").split(" (лист")[0].strip()
        key = (attr, _norm_value(f"organization.{attr}", value), file)
        ctx.__dict__.setdefault("_org_refused", {})[key] = str(why or "")
    except Exception:
        pass


def _merge_org_fields(ctx: ReportContext, org: dict, quotes: dict, src: str,
                      rep: ExtractionReport, qprefix: str = "organization",
                      doc_type: str = "", text: str = "") -> None:
    """Реквизиты организации из блока organization или из своей стороны
    договора (parties). Гейт контактов по виду документа стоит ЗДЕСЬ, на
    единственном пути записи: телефон/e-mail/адрес/руководитель из протокола
    лаборатории, биотеста, экспертизы — в сомнения любым путём (пачка 6, F:
    телефон лаборатории пришёл через parties пакета лаборатории Л в обход гейта
    _merge_org пачки 4). Значение с цитатой, не найденной в тексте, — тоже
    сомнение, а не принятое."""
    lab = _is_lab_source(src, doc_type)
    contract = _two_party_doc(src)          # «Акт … к договору» — тоже две стороны
    our_inn = ctx.organization.inn or str(org.get("inn") or "")
    for attr in _ORG_ATTRS:
        val = raw = str(org.get(attr) or "").strip()
        if not val:
            continue
        if lab and attr in _CONTACT_ATTRS:
            # одно сомнение на файл, а не на каждый чанк и путь (пакет лаборатории из
            # 10 листов давал ~40 одинаковых строк и прятал остальные сомнения)
            why = _lab_contact_reason(attr)
            add_doubt(rep, f"organization.{attr}", val, why, src)
            _note_org_refusal(ctx, attr, raw, src, why)
            continue
        # гейты по тексту листа (чужой ИНН рядом; контакт в блоке другой стороны
        # договора) — общие с путём кандидатов (_collect), ЗБ-77
        verdict, why = org_text_gate(attr, val, our_inn, text, contract)
        if verdict == "reject":
            rep.rejected.append(Rejected(f"organization.{attr}", val, why, src))
            _note_org_refusal(ctx, attr, raw, src, why)
            continue
        if verdict == "doubt":
            add_doubt(rep, f"organization.{attr}", val, why, src)
            _note_org_refusal(ctx, attr, raw, src, why)
            continue
        if attr in ("name", "short_name"):
            from ecodoc.core.sanitize_records import normalize_org_name
            val = normalize_org_name(val)
        if attr == "kpp" and ctx.organization.is_individual:
            continue
        if attr == "short_name":
            from ecodoc.core.sanitize_records import short_name_problem, short_name_with_opf
            full = ctx.organization.name or str(org.get("name") or "")
            inn_any = ctx.organization.inn or str(org.get("inn") or "")
            # краткое всегда с ОПФ: «Заказчик» → «ООО «ЗАКАЗЧИК»» (СР-ЗАЯВ З8)
            val = short_name_with_opf(full, val, inn_any) or val
            prob = short_name_problem(full, val, inn_any)
            if prob:
                rep.rejected.append(Rejected("organization.short_name", val, prob, src))
                _note_org_refusal(ctx, attr, raw, src, prob)
                continue
        if attr == "address":
            # хвост «е-тай: x@y.ru» (OCR «e-mail»), «тел.», «ИНН» — не адрес;
            # латиница в литерах/помещениях → кириллица (СР-ПАСП № 2, СР-СОСТ D17)
            from ecodoc.core.sanitize_records import clean_org_address
            val = clean_org_address(val) or val
        from ecodoc.core.sanitize_records import placeholder_problem
        ids = [getattr(ctx.organization, a, "") for a in ("inn", "ogrn", "kpp", "okpo")]
        ids += [org.get(a) for a in ("inn", "ogrn", "kpp", "okpo")]
        prob = placeholder_problem(attr, val, ids)
        if prob:
            rep.rejected.append(Rejected(f"organization.{attr}", val, prob, src))
            _note_org_refusal(ctx, attr, raw, src, prob)
            continue
        cur = getattr(ctx.organization, attr, "")
        if cur and placeholder_problem(attr, cur, ids):
            cur = ""                        # в базе сидела заглушка — заменяем
        unverified = quote_unverified(quotes, f"{qprefix}.{attr}", f"organization.{attr}")
        if attr == "name" and cur and cur != val:
            from ecodoc.core.sanitize_records import (is_full_org_name, same_org_name,
                                                      short_name_with_opf)
            if same_org_name(cur, val):
                # та же организация в другом написании — не конфликт. Полная
                # форма («Общество с ограниченной ответственностью «X»») из
                # карточки реквизитов/выписки главнее сокращённой «ООО «X»»
                # из договора/акта (СР-ПАСП № 5, СР-ЗАЯВ З8); сокращённая при
                # полной в базе — просто совпадение
                if is_full_org_name(val) and not is_full_org_name(cur) and not unverified:
                    # Х-103 (волна ЗП-2, зона EX, точечная правка): наименование,
                    # введённое или выбранное пользователем, ИИ-чтение молча не
                    # заменяет — расхождение на выбор, как у других полей
                    # (правило одно с детерминированным приёмом —
                    # parsers/extractor.user_entered)
                    from ecodoc.parsers.extractor import user_entered
                    if user_entered(ctx, attr):
                        rep.conflicts.append(Conflict(f"organization.{attr}", cur, val, src))
                        continue
                    ctx.organization.name = val
                    quote = quotes.get(f"{qprefix}.{attr}", "") or quotes.get(f"organization.{attr}", "")
                    ctx.provenance[attr] = {"src": src, "quote": quote, "by": "ai"}
                    rep.accepted.append(Accepted(
                        "organization.name", val, src,
                        quote or f"полное наименование вместо сокращённого «{cur}»"))
                    short = ctx.organization.short_name
                    fixed = short_name_with_opf(val, short or cur, ctx.organization.inn)
                    if fixed and fixed != short:
                        ctx.organization.short_name = fixed
                        rep.accepted.append(Accepted("organization.short_name", fixed, src,
                                                     "краткое наименование с ОПФ по полному"))
                continue
        if attr == "short_name" and cur and cur != val:
            from ecodoc.core.sanitize_records import same_org_name
            if same_org_name(cur, val):
                continue                    # «ООО «ЗАКАЗЧИК»» ≡ «ООО "ЗАКАЗЧИК"»
        if cur and cur != val:
            rep.conflicts.append(Conflict(f"organization.{attr}", cur, val, src))
        elif not cur and unverified:
            add_doubt(rep, f"organization.{attr}", val, unverified, src)
            _note_org_refusal(ctx, attr, raw, src, unverified)
        elif not cur:
            setattr(ctx.organization, attr, val)
            quote = quotes.get(f"{qprefix}.{attr}", "") or quotes.get(f"organization.{attr}", "")
            ctx.provenance[attr] = {"src": src, "quote": quote, "by": "ai"}
            rep.accepted.append(Accepted(f"organization.{attr}", val, src, quote))
            if attr == "name" and ctx.organization.short_name:
                # краткое, принятое раньше без ОПФ («Ромашка» из карточки,
                # когда полного ещё не было), дополняется ОПФ по пришедшему
                # наименованию — независимо от порядка документов (ревью C1 № 14)
                from ecodoc.core.sanitize_records import short_name_with_opf
                short = ctx.organization.short_name
                fixed = short_name_with_opf(val, short, ctx.organization.inn)
                if fixed and fixed != short:
                    ctx.organization.short_name = fixed
                    rep.accepted.append(Accepted("organization.short_name", fixed, src,
                                                 "краткое наименование с ОПФ по полному"))


_INN_IN_TEXT_RE = re.compile(r"ИНН\D{0,12}?(\d{10}|\d{12})\b", re.I)


def _value_pos(text: str, val: str, attr: str) -> int:
    """Позиция значения в тексте: телефон ищется по цифрам с любыми
    разделителями (8 (800) 000-00-01 ≡ 88000000001, без кода страны);
    e-mail — как есть без учёта регистра. -1 — не найдено."""
    if attr == "phone":
        digits = re.sub(r"\D", "", val)
        if len(digits) < 6:
            return -1
        digits = digits[-10:]
        pat = r"\D{0,3}".join(re.escape(d) for d in digits)
        m = re.search(pat, text)
        return m.start() if m else -1
    return text.lower().find(val.lower())


def contact_near_our_party(text: str, val: str, our_inn: str, attr: str = "phone") -> bool:
    """Контакт из договора принадлежит нашей стороне, если ближайший к нему
    в тексте чанка ИНН — наш. Оценить нельзя (в тексте меньше двух разных
    ИНН, значение не найдено, наш ИНН неизвестен) — не мешаем (True):
    проверка цитаты и остальные гейты работают как раньше."""
    text = str(text or "")
    our = re.sub(r"\D", "", str(our_inn or ""))
    if not our:
        return True
    inns = [(m.start(1), m.group(1)) for m in _INN_IN_TEXT_RE.finditer(text)]
    if len({i for _, i in inns}) < 2:
        return True
    pos = _value_pos(text, val, attr)
    if pos < 0:
        return True
    return _owner_inn(text, pos, inns) == our


_BLOCK_SEP_RE = re.compile(
    r"\n[ \t]*\n|^[ \t]*(?:заказчик|исполнитель|подрядчик|субподрядчик|поставщик|"
    r"покупатель|потребитель|региональный оператор|оператор|арендатор|арендодатель|"
    r"сторона[ \t]*\d)\b", re.I | re.M)


def _owner_inn(text: str, pos: int, inns: list) -> str:
    """ИНН стороны, которой принадлежит контакт в позиции pos. Блок стороны
    ограничен пустой строкой или меткой роли («Заказчик:», «Потребитель:»);
    единственный ИНН в этом блоке — хозяин. Иначе — последний ИНН перед
    контактом (реквизиты обычно идут «название → ИНН → адрес → тел.»),
    а в самом начале текста — первый следующий."""
    starts = [0] + [m.end() for m in _BLOCK_SEP_RE.finditer(text)]
    seg_start = max(s for s in starts if s <= pos)
    seg_end = min([s for s in starts if s > pos] + [len(text)])
    inside = {i for p, i in inns if seg_start <= p < seg_end}
    if len(inside) == 1:
        return inside.pop()
    before = [i for p, i in inns if p <= pos]
    return before[-1] if before else inns[0][1]


def _merge_parties(ctx: ReportContext, data: dict, quotes: dict, src: str,
                   rep: ExtractionReport, text: str = "") -> None:
    """Реквизиты из раздела «реквизиты сторон» договора — только нашей стороны."""
    parties = data.get("parties") or []
    if not parties:
        return
    party, why = pick_party(ctx, parties)
    if party is None:
        if why:
            names = "; ".join(f"{p.get('role') or '?'}: {p.get('name') or p.get('inn') or '—'}"
                              for p in parties if isinstance(p, dict))[:160]
            rep.rejected.append(Rejected("стороны договора", names, why, src))
        return
    idx = parties.index(party)
    _merge_org_fields(ctx, party, quotes, src, rep, qprefix=f"parties[{idx}]",
                      doc_type=str(data.get("doc_type") or ""), text=text)


# протоколы лаборатории, биотесты, экспертные заключения: блок organization
# в них — «сведения о заказчике» с ИНН нашей организации, но телефон/e-mail
# рядом — контакт лица, сдавшего пробы, или самой лаборатории. Проверка на
# объекте Б (пачка 4): в базу ушёл телефон из «Биотест полиэт_.pdf» (контакт
# заказчика в протоколе), а телефона организации в исходниках нет вовсе.
_LAB_KINDS = frozenset({"protocol_kha", "biotest", "expertise", "lab", "act_sampling"})
# тип документа от ИИ, по которому файл с нейтральным именем — лабораторный:
# «морфологический анализ отхода», «результаты КХА», «химический анализ»,
# «отчёт об испытаниях/измерениях/исследованиях» (ревью пачки 6: «Морф, бум и
# картон.docx» с таким типом шёл как учётный, и «образовано 0,02» из него
# попало в базу объекта Б)
_LAB_DOC_TYPE_RE = re.compile(r"протокол|биотест|экспертн|лаборатор|заключени|"
                              r"(?<![а-яa-z])кха(?![а-яa-z])|морфолог|испытан|измерен|"
                              r"исследован|химическ\w*\s+анализ|"
                              r"акт\w*\s+(отбора|приемки|приёмки)\s+проб", re.I)
# то же по ИМЕНИ файла, когда intake.classify вида не распознал (other):
# «Морф, бум и картон.docx», «Морф. полиэти.docx» — морфологический состав
# из лаборатории (детерминированное правило главнее типа от ИИ)
_LAB_NAME_RE = re.compile(r"(?<![а-яa-z])морф|(?<![а-яa-z])кха(?![а-яa-z])|"
                          r"хим\w*[\s_.-]*анализ|испытани|измерени|исследовани", re.I)
# акт отбора/приёмки проб — лабораторный документ (сведения о пробе и
# заказчике), а не акт передачи отхода: intake.classify по имени «акт…»
# относит его к актам, и контакты/массы из него шли в базу как учётные
# (объект Б: «Акт отбора проб_ООО_ЗАКАЗЧИК.pdf»)
_SAMPLING_ACT_RE = re.compile(r"акт\w*[\s_-]*(отб\w*|при[её]м\w*)[\s_-]*проб|"
                              r"акт\w*[\s_-]*отб(?![а-я])", re.I)
# контакты и подписант: в протоколе это лицо, сдавшее пробы, или лаборатория
_CONTACT_ATTRS = ("phone", "email", "address", "director_name")
# учётные документы: только из них берутся акты (передачи) и массы движения
# отходов за период. «other» — вид по имени файла не распознан (журнал или
# отчёт под произвольным именем): такой документ учётным считается, пока ИИ
# не назвал его протоколом/проектом (doc_type). Пачка 6 (F): из протоколов
# лаборатории Л в базу объекта Б ушли «образовано 20,0 т» и телефон
# заказчика, из таблиц ООС объекта А — 11 «актов» без периода.
_MOVEMENT_KINDS = frozenset({"act", "journal", "pek_report", "declaration", "other"})
# сильные виды по имени: тип от ИИ («протокол», «проект») их не перебивает.
# Волна ЗП-7 (INTAKE6-1): «accounting» — вид по началу имени («Счёт-фактура …»,
# «Счёт № …», «Акт сверки …» без «отход» — intake.crosscheck.primary_name_kind)
_ACT_KINDS = frozenset({"act", "journal", "contract", "pek_report", "declaration",
                        "license", "payment", "accounting", "other"})
_QUOTE_MISSING = "⚠ЦИТАТА НЕ НАЙДЕНА В ТЕКСТЕ"
UNVERIFIED_REASON = ("не подтверждено текстом документа: цитата, на которую "
                     "сослалась модель, в тексте листа не найдена — сверьте с листом "
                     "и впишите вручную")


def _is_lab_source(src: str, doc_type: str = "") -> bool:
    """Лабораторный ли документ (протокол КХА/биотест/экспертиза/акт отбора
    проб) — одно правило с source_kind: контакты и массы из него не
    принимаются ни одним путём."""
    return source_kind(src, doc_type)[2]


def _lab_contact_reason(attr: str) -> str:
    label = {"phone": "телефон", "email": "e-mail", "address": "адрес",
             "director_name": "руководитель"}.get(attr, attr)
    return (f"{label} из протокола лаборатории/экспертизы — это контакт заказчика "
            f"(сдавшего пробы) или лаборатории, а не реквизит организации; проверьте "
            f"и впишите вручную (вкладка ОРГАНИЗАЦИЯ)")


def _primary_doc_kind(src: str) -> tuple[str, bool]:
    """(kind, project) файла по имени для ворот акта и правила движения отходов
    (волна ЗП-7, INTAKE6-1 / N-3): вид — intake.crosscheck.primary_name_kind
    (общий помощник правил движения, ворот акта и карточки insight.is_act_doc):
    «Акт приема-передачи отходов к договору 15.pdf», «Справка о передаче отходов
    по договору 9.pdf», «УПД к договору 4.pdf» — 'act' (classify_name даёт
    «договор»), «Счёт-фактура …», «Акт сверки …» без «отход» — 'accounting';
    признак проектного документа — по classify_name (_doc_kind). Помощник
    недоступен — _doc_kind, как прежде."""
    kind, project = _doc_kind(src)
    try:
        from ecodoc.intake.crosscheck import primary_name_kind
        kind = primary_name_kind(src)[0] or kind
    except Exception:                       # noqa: BLE001 — классификатор недоступен
        pass
    return kind, project


def _two_party_doc(src: str) -> bool:
    """Документ с блоками двух сторон по имени (classify_name — договор, в том
    числе «Акт … к договору №…», который для ворот акта — акт): контакт, стоящий
    ближе к ИНН контрагента, — его контакт (org_text_gate, CONTRACT_CONTACT_DOUBT)."""
    return _doc_kind(src)[0] == "contract"


def source_kind(src: str, doc_type: str = "") -> tuple[str, bool, bool]:
    """(kind, project, lab) документа: вид по имени файла (intake.classify),
    уточнённый типом от ИИ. Сильный учётный вид по имени (акт, журнал,
    договор, отчёт ПЭК) типу от ИИ не уступает — иначе «акт отходов.pdf»,
    который модель назвала «протоколом», терял акты.

    Волна ЗП-7 (INTAKE6-1 / N-3): вид по имени — intake.crosscheck.
    primary_name_kind (_primary_doc_kind), одно правило с crosscheck._name_kind:
    «Акт приема-передачи отходов к договору 15.pdf» — акт для ворот акта
    (_merge_wastes, _collect, insight.is_act_doc, server._fix_is_act) и для
    правила движения одинаково (было: «договор» у ворот и «акт» у правила
    движения — масса ИИ-строки такого акта шла прямо в движение)."""
    kind, project = _primary_doc_kind(src)
    dt = str(doc_type or "").replace("ё", "е")
    base = str(src or "").split(" (лист")[0]
    if _SAMPLING_ACT_RE.search(base.replace("ё", "е")) or (
            kind in ("act", "other") and _SAMPLING_ACT_RE.search(dt)):
        # «Акт отбора проб…» — лабораторный документ, не акт передачи
        return "act_sampling", False, True
    if kind == "other" and _LAB_NAME_RE.search(base.replace("ё", "е")):
        return "lab", False, True
    if kind not in _ACT_KINDS - {"other"} and _PROJECT_DOC_TYPE_RE.search(dt):
        project, kind = True, (kind if kind != "other" else "project")
    lab = kind in _LAB_KINDS or (kind not in _ACT_KINDS - {"other"}
                                 and bool(_LAB_DOC_TYPE_RE.search(dt)))
    return kind, project, lab


def add_doubt(rep: ExtractionReport | None, field: str, value, reason: str,
              src: str = "") -> bool:
    """Сомнение в отчёт приёма без дублей: одно и то же (поле, значение,
    причина) из одного файла записывается один раз, с какого бы чанка и
    пути (organization / parties) оно ни пришло. Ревью пачки 6: пакет лаборатории из
    10 чанков давал ~40 одинаковых «адрес/телефон из протокола лаборатории»,
    отчёт показывает первые 12 — настоящие сомнения (класс по коду, близнец
    кода, «цитата не найдена») уходили в «… ещё N». Разные файлы — отдельные
    строки: эколог видит, в каких документах это встретилось.
    Возвращает True, если сомнение добавлено."""
    if rep is None:
        return False
    value = str(value)
    base = _doc_base(src)
    for d in rep.doubts:
        if (d.field == field and str(d.value) == value and d.reason == reason
                and _doc_base(getattr(d, "src", "")) == base):
            return False
    rep.doubts.append(Rejected(field, value, reason, src))
    return True


# ЭКОДОК-10 (перепрогон объекта Б 06.11.2026): ИИ-строка договора ТКО с
# региональным оператором (листы 6–12 — приложение № 1 с объёмом ТКО по нормативу 12,73688
# куб. м за период) принята как АКТ «11111111111 (размещение) = 12,73688 т»:
# третий акт, «движение отходов» 12,7369 т, лишний отход I класса в перечне и
# паспорт по нему; на -9 (другая модель) акта не было — приём зависел от
# модели. Договор, карточка реквизитов, ЕГРЮЛ/устав, лицензия, выписка или
# свидетельство НВОС, РНС — не первичный акт передачи: акты только из
# актов/справок/УПД/журналов. Вид — по имени файла (intake.classify_name), а
# когда имя вида не даёт (other) — по слову вида в имени и по типу от ИИ.
# Слово первичного документа (акт, справка, УПД, накладная, талон, журнал)
# РАНЬШЕ слова договора — первичный документ: «Акт приёма-передачи отходов к
# договору № 5.pdf» classify_name относит к договорам (правило «договор» в
# _NAME_RULES стоит раньше «акт»), а это акт.
_PRIMARY_DOC_RE = re.compile(
    r"(?<![а-яa-z])акт(?:а|е|ы|у|ом|ов|ах)?(?![а-яa-z])|справк|(?<![а-яa-z])упд(?![а-яa-z])|"
    # счёт-фактура полным словом в любом падеже — одно правило с
    # intake.crosscheck._INVOICE_WORD (волна ЗП-10, М9-14 / INT9-8, зона CC);
    # сокращение «СФ» тут не ищется (так называются и организации: «Договор с
    # ООО «СФ-Сервис»») — только в начале имени, not_primary_kind
    r"передаточн|сч[её]т(?:а|у|ом|е|ов|ам|ами|ах)?[\s_-]*фактур|"
    r"накладн|(?<![а-яa-z])ттн(?![а-яa-z])|талон|журнал|"
    r"(?<!\d)1028(?!\d)", re.I)
# не первичный документ о передаче отхода: вид → что это (для причины отказа)
_NOT_PRIMARY = {"contract": "договор", "requisites": "карточка реквизитов",
                "egrul": "учредительный документ / выписка ЕГРЮЛ", "license": "лицензия",
                "nvos_cert": "выписка/свидетельство о постановке объекта НВОС на учёт",
                "permit": "разрешение на строительство",
                "passport": "паспорт отхода", "pek_program": "программа ПЭК",
                # Х-17: взаиморасчёты — суммы, а не коды и массы отходов
                "settlement": "акт сверки взаиморасчётов / акт оказанных услуг без кодов и масс отходов",
                # ПЛ-39 (P7-28, часть В): виды классификатора (зона B9К, classify) —
                # счёт на оплату / акт услуг / УПД без данных об отходах и доверенность
                "accounting": "счёт / бухгалтерский документ без данных об отходах",
                "attorney": "доверенность"}
# виды, у которых название документа стоит ПЕРВЫМ словом имени («Доверенность
# на подписание актов приёма-передачи отходов.pdf», «Счет на оплату … вывоз
# отходов.pdf»): фраза передачи отхода ПОСЛЕ этого слова документ актом не делает
_TITLE_FIRST_KINDS = frozenset({"accounting", "attorney"})
# Х-17 (гейт актов → приём): «Акт сверки по договору …» — взаиморасчёты, а
# считался первичным документом передачи отходов (слово «акт» в имени); в
# исходниках проверки «Акт_сверки_взаиморасчетов_№_N_от_ДД_ММ_2026_г.pdf» — суммы
# оплат по договорам, ни одного кода ФККО и ни одной массы. Акт сверки и акт
# оказанных услуг (выполненных работ), в тексте которых нет ни кода ФККО, ни
# количества с единицей массы/объёма, актов не дают (вид «settlement»); акт
# сверки ОБЪЁМОВ ОТХОДОВ и акт услуг по вывозу с количествами — дают, как прежде
_SETTLEMENT_RE = re.compile(r"(?<![а-яa-z])акт(?:а|е|ы|у|ом|ов|ах)?(?![а-яa-z])[\s_.,№\d-]*сверк", re.I)
_SERVICES_ACT_RE = re.compile(
    r"(?<![а-яa-z])акт(?:а|е|ы|у|ом|ов|ах)?(?![а-яa-z])[\s_.,№\d-]*(?:\w+[\s_.,№-]+){0,6}?"
    r"(?:оказан\w*[\s_]+услуг|выполнен\w*[\s_]+работ|об[\s_]+оказани\w+[\s_]+услуг)", re.I)
# паспорт отхода и программа ПЭК — не акты, но перечень отходов дают законно
_NOT_PRIMARY_ACTS_ONLY = frozenset({"passport", "pek_program"})
# слово, по которому classify_name выбрал вид из _NOT_PRIMARY, — его позицию
# сравниваем с позицией слова первичного документа в имени файла
_NOT_PRIMARY_NAME_RE = re.compile(
    r"договор|контракт|соглашени|оферт|лиценз|реквизит|карточк|егрюл|егрип|устав|"
    r"выписк|свидетельств|нво+с|разрешени|(?<![а-яa-z])рнс(?![а-яa-z])|паспорт|"
    r"(?<![а-яa-z])поо(?![а-яa-z])|пэк|доверенност|сч[её]т[\s_]+на[\s_]+оплат", re.I)
# вид по слову в нейтральном имени (other) и в типе документа от ИИ
_NOT_PRIMARY_WORDS = (
    (re.compile(r"договор|контракт|соглашени|оферт"), "contract"),
    (re.compile(r"лиценз"), "license"),
    (re.compile(r"реквизит|карточк\w*\s+(?:предприят|организац|компан|контрагент)"), "requisites"),
    (re.compile(r"(?<![а-яa-z])устав|егрюл|егрип"), "egrul"),
    (re.compile(r"свидетельств\w*.{0,60}(?:нвос|постановк)|выписк\w*.{0,40}реестр\w*\s+объектов"),
     "nvos_cert"),
    (re.compile(r"разрешени\w*\s+на\s+строительств"), "permit"),
    (re.compile(r"паспорт\w*\s+(?:опасного\s+)?отход"), "passport"),
    (re.compile(r"программ\w*.{0,40}(?:пэк|производственн\w*\s+экологическ)"), "pek_program"),
    # ПЛ-39: счёт на оплату и доверенность (имя «scan_003.pdf», тип от ИИ)
    (re.compile(r"сч[её]т\w*[\s_]+на[\s_]+оплат"), "accounting"),
    (re.compile(r"доверенност"), "attorney"),
)
# фраза первичного документа о передаче отхода в имени файла — где угодно,
# не только раньше слова «договор» (ревью гейта актов, замечание 3): «Приложение 3
# к договору 00-00 Акт приема-передачи отходов.pdf», «Приложение к договору ТКО -
# акт оказанных услуг сентябрь.pdf» — это акты; «Договор 00-00 с актом за 3
# кв.pdf», «Спецификация к договору.pdf» — нет
_TRANSFER_NAME_RE = re.compile(
    r"(?<![а-яa-z])акт(?:а|е|ы|у|ом|ов|ах)?(?![а-яa-z])[\s_.,№\d-]*(?:\w+[\s_.,-]+){0,2}?"
    r"(?:при[её]м\w*[\s_-]*передач|передач|сдач|оказан|выполнен|утилизац|обезвреж|размещ|захорон|"
    r"вывоз|отход)|"
    r"справк\w*[\s_.,-]+(?:\w+[\s_.,-]+){0,2}?(?:утилизац|обезвреж|размещ|передач|захорон|отход)|"
    r"(?<![а-яa-z])упд(?![а-яa-z])|передаточн|"
    r"сч[её]т(?:а|у|ом|е|ов|ам|ами|ах)?[\s_-]*фактур|накладн|"
    r"(?<![а-яa-z])ттн(?![а-яa-z])|талон", re.I)
# вид документа по заголовкам в голове его текста (doc_text_kind; текст
# приводится к нижнему регистру, «ё» → «е»). Договор: строка, которая
# НАЧИНАЕТСЯ словом «Договор»/«Контракт»/«Соглашение» (перед ним — не больше
# 20 знаков без букв: OCR-мусор, кавычки, «№»), и преамбула «именуемое в
# дальнейшем»/«далее» не дальше 2500 знаков — как первое правило
# intake.classify (волна B, C23), но шапка акта-приложения «Приложение № 3 к
# договору …» заголовком договора не считается
_TEXT_HEAD_SPAN = 3000
_CONTRACT_TITLE_RE = re.compile(
    r"(?:^|\n)[^\nа-яa-z]{0,20}(?:дополнительн\w*\s+)?(?:договор|контракт|соглашени\w*)\b[^\n]{0,160}\n"
    r"[\s\S]{0,2500}?именуем\w*\s+(?:в\s+дальнейшем|далее)")
# заголовок первичного документа — тоже с начала строки: акт/справка о
# передаче (утилизации, размещении…) отхода, акт оказанных услуг, УПД,
# счёт-фактура, накладная, талон, журнал учёта. Слова «акт приёма-передачи»
# в теле договора («…стороны подписывают акт приема-передачи») — не заголовок
_PRIMARY_TITLE_RE = re.compile(
    r"(?:^|\n)[^\nа-яa-z]{0,20}(?:универсальн\w*\s+передаточн\w*\s+документ|"
    r"сч[её]т[\s-]*фактур\w*\s*(?:№|n\b|от\s)|"
    r"(?:товарн\w*|транспортн\w*|товарно-транспортн\w*)\s+накладн|"
    r"(?:акт|akt)(?:а|е|ы|у|ом|ов|ах)?\b[^\n]{0,60}?(?:при[её]м\w*[\s-]*передач|передач|сдач|оказан|"
    r"выполнен|утилизац|обезвреж|размещен)|"
    r"справк\w*[^\n]{0,60}?(?:утилизац|обезвреж|размещен|передач|захоронен)|"
    # волна ЗП-10 (INT9-1): заголовок справки, перенесённый на следующую строку
    # («СПРАВКА [№ 5 от 30.06.2026]⏎о передаче отходов…»), — как «АКТ⏎приема-передачи»
    r"справк\w*[^\nа-яa-z]{0,30}(?:от\b[^\nа-яa-z]{0,30}(?:г\.?|года)?)?[^\nа-яa-z]{0,10}\n"
    r"[^\nа-яa-z]{0,10}(?:о|об)\s+[^\n]{0,30}?(?:утилизац|обезвреж|размещен|передач|захоронен)|"
    r"талон\w*\b|журнал\w*[^\n]{0,60}?уч[её]т|"
    # ревью ЗП-10 (AI, замечание 2): заголовок журнала, перенесённый на
    # следующую строку («ЖУРНАЛ⏎учета движения отходов»), — как у справки
    r"журнал\w*[^\nа-яa-z]{0,30}\n[^\nа-яa-z]{0,10}уч[её]т)")
# волна ЗП-10 (INT9-1, E:intake:4): «Справка о стоимости выполненных работ» (в
# строке или строкой ниже) — бухгалтерский документ: масса движения из неё —
# только через акт; актом по заголовку она не становится
_COST_NOTE_TITLE_RE = re.compile(
    r"(?:^|\n)[^\nа-яa-z]{0,20}справк\w*(?:[^\n]{0,30}?|[^\nа-яa-z]{0,30}\n[^\nа-яa-z]{0,10})"
    r"о\s+стоимост")
# Х-17: заголовки акта сверки («Акт сверки взаимных расчетов…») и акта оказанных
# услуг / выполненных работ — тоже с начала строки (текст в нижнем регистре)
_SETTLEMENT_TITLE_RE = re.compile(r"(?:^|\n)[^\nа-яa-z]{0,20}(?:акт|akt)(?:а|ы)?\b[^\nа-яa-z]{0,20}сверк")
_SERVICES_TITLE_RE = re.compile(
    r"(?:^|\n)[^\nа-яa-z]{0,20}(?:акт|akt)(?:а|ы)?\b"
    # в той же строке либо строкой ниже после «Акт № 15 от 30.09.2026 г.»
    r"(?:[^\n]{0,60}?|[^\nа-яa-z]{0,30}(?:от\b[^\nа-яa-z]{0,30}(?:г\.?|года)?)?[^\nа-яa-z]{0,10}\n[^\nа-яa-z]{0,10})"
    r"(?:оказан\w*\s+услуг|выполнен\w*\s+работ|об\s+оказани\w+\s+услуг|"
    r"сдачи[\s-]*приемки\s+(?:оказан|выполнен))")
# ПЛ-39: заголовки счёта на оплату и доверенности — с начала строки (текст в
# нижнем регистре); вид решает, если заголовок стоит раньше заголовка
# первичного документа («Доверенность … подписать акт приема-передачи отходов»)
_ACCOUNTING_TITLE_RE = re.compile(r"(?:^|\n)[^\nа-яa-z]{0,20}сч[её]т\w*\s+на\s+оплат")
_ATTORNEY_TITLE_RE = re.compile(r"(?:^|\n)[^\nа-яa-z]{0,20}доверенност\w*(?![а-яa-z])")


# количество с единицей массы/объёма в тексте акта (Х-17). Ревью волны ЗБ
# (13.11.2026): настоящий акт оказанных услуг по вывозу отходов со строкой
# «Вывоз и утилизация отходов грунта 350 тн 500,00 175 000,00» получал вид
# «settlement» — единицы узнавались только как «т/тонн/м3/куб/кг» сразу за
# числом. Единицы: т, т., тн, тн., тонн…, кг, t; м3, м³, м.3, м.куб, м. куб.,
# куб. м; между числом и единицей допускается граница графы «|». «12 т.р.»
# (тысяч рублей) и «5 тыс.» — не масса.
_QTY_UNIT = (r"(?:т(?:н|онн\w*)?(?!\.?[а-яёa-z/])|t\b|кг(?!\.?[а-яёa-z])|"
             r"м\s*\.?\s*(?:[3³](?!\d)|куб)|куб)")
_QTY_AFTER_RE = re.compile(r"(?<![\d.,:а-яёa-z])\d+(?:[.,]\d+)?\s*\|?\s*" + _QTY_UNIT, re.I)
# единица отдельной графой ПЕРЕД количеством: «… грунта т 350 500,00» (графы
# «Ед. | Кол-во»). Только строчными буквами и отдельным словом: «Т.» —
# инициал, «т. д.», «т.е.» — не единица; число за единицей — не дата
_QTY_BEFORE_RE = re.compile(
    r"(?<![а-яёА-ЯЁa-zA-Z\d.,/«\"-])(?:тонн[аы]?|тн|т|кг|м\s?\.?\s?[3³]|м\s?\.?\s?куб\.?|куб\.?\s?м)\.?"
    r"(?:\s*\|\s*|\s+)\d+(?:[.,]\d+)?(?![.,]?\d)(?!\s*(?:г\.|год|кв))")


def _waste_data_in_text(text: str) -> bool:
    """Есть ли в тексте документа данные об отходах: код ФККО (11 цифр с
    разбивкой пробелами; слитно — только код из каталога, иначе это телефон
    или счёт) либо количество с единицей массы/объёма («350,0 т», «350 тн»,
    «12 тонн», «4,45 м3», «8 м.куб», «120 кг»; единица отдельной графой до или
    после числа — «т 350», «350 | т |»). Суммы в рублях без единиц — не данные
    об отходах."""
    from ecodoc.parsers import act_text
    text = str(text or "")
    for m in act_text._FKKO_RX.finditer(text):
        code = re.sub(r"\D", "", m.group(1))
        if len(code) == 11 and code[0] != "0" \
                and (re.search(r"[  ]", m.group(1)) or act_text._in_catalog(code)):
            return True
    return bool(_QTY_AFTER_RE.search(text) or _QTY_BEFORE_RE.search(text))


def doc_text_kind(doc) -> str | None:
    """Вид документа по заголовкам в голове его текста (первые ~3000 знаков) —
    детерминированно, без ИИ (ревью гейта актов, замечание 4: при нейтральном
    имени вид решал тип от ИИ, и договор «д-Исполнитель-ХХХ-00_00….docx» с типом
    «» или «иное» давал акт). doc — ExtractedDoc или текст.
      'contract'   — строка «ДОГОВОР …» с преамбулой «именуемое в дальнейшем», и
                     до конца преамбулы нет заголовка первичного документа;
      'settlement' — акт сверки или акт оказанных услуг/выполненных работ (по
                     заголовку в тексте или по имени файла), во всём тексте
                     которого нет ни кода ФККО, ни количества с единицей
                     массы/объёма: взаиморасчёты, не передача отходов (Х-17);
      'accounting' / 'attorney' — первым идёт заголовок «Счет на оплату № …» /
                     «Доверенность» (ПЛ-39): счёт и доверенность — не первичные
                     документы, сколько бы отходов и масс в них ни было;
      ''           — первым идёт заголовок акта/справки о передаче отхода, УПД,
                     счёта-фактуры, накладной, талона, журнала учёта (в том
                     числе акт сверки/услуг с кодами или количествами отходов);
      None         — текста нет или заголовков нет (вид не по тексту).
    На документах объекта Б: все 9 файлов договоров (в т.ч. «д-Исполнитель…» и
    «_ДОГ00-0000…» с нейтральным именем) — contract; УПД и акты отходов — '';
    протоколы, ООС, ПОС, реквизиты — None. intake.classify тут не годится: по
    слову «договор» в любом месте УПД у него — договор."""
    text = doc if isinstance(doc, str) else str(getattr(doc, "text", "") or "")
    head = text[:_TEXT_HEAD_SPAN].lower().replace("ё", "е")
    if not head.strip():
        return None
    c = _CONTRACT_TITLE_RE.search(head)
    p = _PRIMARY_TITLE_RE.search(head)
    if c and (p is None or p.start() >= c.end()):
        return "contract"
    # ПЛ-39: «Счет на оплату № …» / «Доверенность» заголовком раньше заголовка
    # первичного документа и акта услуг — счёт / доверенность, а не акт
    first = None
    for rx, k in ((_ACCOUNTING_TITLE_RE, "accounting"), (_ATTORNEY_TITLE_RE, "attorney")):
        m = rx.search(head)
        if m and (first is None or m.start() < first[0]):
            first = (m.start(), k)
    if first is not None:
        others = [x.start() for x in (p, _SETTLEMENT_TITLE_RE.search(head), _SERVICES_TITLE_RE.search(head))
                  if x is not None]
        if not others or first[0] < min(others):
            return first[1]
    name = "" if isinstance(doc, str) else str(getattr(getattr(doc, "path", None), "name", "") or "")
    name = name.lower().replace("ё", "е")
    money_act = (_SETTLEMENT_TITLE_RE.search(head) or _SERVICES_TITLE_RE.search(head)
                 or _SETTLEMENT_RE.search(name) or _SERVICES_ACT_RE.search(name))
    if money_act:
        return "" if _waste_data_in_text(text) else "settlement"
    if p:
        return ""
    return None


def _not_primary_in(text: str, skip: frozenset = frozenset()) -> str | None:
    """Вид не первичного документа по словам текста (имя файла / тип от ИИ):
    вид — слово вида стоит раньше слова первичного документа (или его нет);
    '' — первым стоит слово первичного документа; None — ни того, ни другого."""
    p = _PRIMARY_DOC_RE.search(text)
    best = None
    for rx, k in _NOT_PRIMARY_WORDS:
        if k in skip:
            continue
        m = rx.search(text)
        if m and (best is None or m.start() < best[0]):
            best = (m.start(), k)
    if best and (p is None or best[0] < p.start()):
        return best[1]
    return "" if p else None


def not_primary_kind(src: str, doc_type: str = "", *, acts: bool = True,
                     text_kind: str | None = None) -> tuple[str, str]:
    """(вид, что это) документа, который НЕ первичный учётный документ о
    передаче отходов (договор, карточка реквизитов, ЕГРЮЛ/устав, лицензия,
    выписка/свидетельство НВОС, РНС; для актов — ещё паспорт отхода и
    программа ПЭК); ('', '') — акт/справка/УПД/журнал/отчёт или вид не
    распознан. Детерминированно, тип от ИИ — последним:
      1) сильный вид по имени (classify_name) типу от ИИ не уступает; имя
         первичного документа — слово акта/справки/УПД раньше слова договора
         («Акт … к договору № 5») или фраза передачи где угодно («Приложение 3
         к договору 00-00 Акт приема-передачи отходов») — акт; во втором
         случае текст с заголовком договора (text_kind == 'contract') главнее;
      2) нейтральное имя («scan_001.pdf», «д-Исполнитель-ХХХ-00_00….docx») —
         вид по заголовкам в тексте документа (text_kind = doc_text_kind);
      3) молчат и имя, и текст — тип документа от ИИ.
    acts=False — для перечня отходов (паспорт и программа ПЭК его дают).

    Х-17: акт сверки взаиморасчётов и акт оказанных услуг без кодов и масс
    отходов — не первичный документ (вид «settlement»): по тексту документа
    (text_kind == 'settlement' — doc_text_kind проверил весь текст); текста нет
    — «акт сверки» в имени файла без слова «отход» (взаиморасчёты), а при
    нейтральном имени — в типе документа от ИИ. Акт услуг по одному имени, без
    текста, остаётся первичным, как прежде.

    Волна ЗП-9 (REV7-INT-1): вид по имени — тот же помощник, что у правила
    движения и ворот Х-281 (crosscheck.primary_name_kind через
    _primary_doc_kind), а не classify_name: «Счет 15.pdf», «Счета 2025.pdf» —
    бухгалтерский документ и здесь (было: «не распознано» — акты из файла
    принимались, а массы того же файла правило движения отвергало). Акт по
    имени договора («Приложение 3 к договору … Акт приема-передачи отходов»)
    решается, как прежде, по виду classify_name: текст с заголовком договора
    главнее фразы акта в имени."""
    skip = frozenset() if acts else _NOT_PRIMARY_ACTS_ONLY
    kind, _project = _doc_kind(src)
    p_kind = _primary_doc_kind(src)[0]
    # ЗП-10 (INT9-8, ревью, зона CC): «СФ 15.pdf», «Копия С/Ф 15.pdf» —
    # счёт-фактура сокращением в начале нейтрального имени (crosscheck.
    # invoice_abbr_name), как «Счет-фактура 15.pdf»; сокращение где угодно в
    # имени («Договор 15 с ООО «СФ-Сервис».pdf») — не признак, а текст с
    # заголовком договора главнее сокращения
    try:
        from ecodoc.intake.crosscheck import invoice_abbr_name
        inv_abbr = p_kind == "accounting" and invoice_abbr_name(src)
    except Exception:                       # noqa: BLE001 — классификатор недоступен
        inv_abbr = False
    if inv_abbr and text_kind == "contract":
        p_kind, inv_abbr = kind, False
    if p_kind in _NOT_PRIMARY and p_kind != kind:
        kind = p_kind                       # «Счет 15.pdf», «Счет-фактура 15.pdf» — accounting
    name = _doc_base(src).replace("ё", "е")
    if text_kind == "settlement":
        return "settlement", _NOT_PRIMARY["settlement"]
    if text_kind is None:
        dt_low = str(doc_type or "").lower().replace("ё", "е")
        for label in (name, dt_low if kind == "other" else ""):
            if _SETTLEMENT_RE.search(label) and "отход" not in label:
                return "settlement", _NOT_PRIMARY["settlement"]
    if kind in _NOT_PRIMARY:
        if kind in skip or inv_abbr:
            return "", ""                  # «СФ 15.pdf» — как «Счет-фактура 15.pdf»
        p, n = _PRIMARY_DOC_RE.search(name), _NOT_PRIMARY_NAME_RE.search(name)
        if p and (n is None or p.start() < n.start()):
            return "", ""                  # «Акт … к договору № 5» — акт
        t = _TRANSFER_NAME_RE.search(name)
        if t and kind in _TITLE_FIRST_KINDS and n is not None and n.start() < t.start():
            t = None                       # «Доверенность на подписание актов приёма-передачи отходов»
        if t and not (kind == "contract" and text_kind == "contract"):
            return "", ""                  # «Приложение 3 к договору … Акт приема-передачи отходов»
        return kind, _NOT_PRIMARY[kind]
    if kind != "other":
        return "", ""
    by_name = _not_primary_in(name, skip)
    if by_name is None:                    # имя молчит — решает текст документа
        by_name = text_kind
    if by_name is None:                    # молчат имя и текст — тип от ИИ
        by_name = _not_primary_in(str(doc_type or "").lower().replace("ё", "е"), skip) or ""
    if by_name in skip or by_name not in _NOT_PRIMARY:
        by_name = ""
    return (by_name, _NOT_PRIMARY[by_name]) if by_name else ("", "")


def act_source_problem(src: str, doc_type: str = "", *, text_rows: bool = False,
                       text_kind: str | None = None) -> str:
    """Почему из этого документа НЕЛЬЗЯ брать акты/справки о передаче отходов
    ('' — можно). Единое правило для _merge_acts, _store_extras и кандидатов:
    акт — первичный учётный документ (акт, справка, УПД, журнал, отчёт ПЭК),
    а не проект (таблицы обращения с отходами ООС/ПНООЛР — нормативы и
    решения), не протокол лаборатории (сведения о пробе) и не договор,
    реквизиты, ЕГРЮЛ, лицензия, выписка НВОС, РНС (not_primary_kind;
    ЭКОДОК-10: акт «11111111111 = 12,73688 т» из договора ТКО).
    text_kind — вид по заголовкам текста документа (doc_text_kind): при
    нейтральном имени он, а не тип от ИИ, решает «договор или акт».
    text_rows — записи детерминированного разбора текста (parsers.act_text):
    у него свой гейт вида документа (is_act_doc), здесь — только проект и
    протокол. Флаг задаёт вызывающий (act_text.merge_into), а не поле строки:
    поле «_method» могла прислать и модель (ревью гейта актов, замечание 1)."""
    kind, project, lab = source_kind(src, doc_type)
    if project or kind in ("oos", "pnoolr", "inventory_waste"):
        return ("акты берутся только из актов/справок/УПД/журналов, не из "
                f"проекта (документ вида «{_kind_ru(kind)}»: таблицы обращения с отходами — "
                "нормативы, а не передачи)")
    if lab:
        return ("акты берутся только из актов/справок/УПД/журналов, не из "
                f"протокола лаборатории/биотеста/экспертизы (документ вида «{_kind_ru(kind)}»: "
                "сведения о пробе и заказчике — не передача отхода)")
    if not text_rows:
        nk, what = not_primary_kind(src, doc_type, text_kind=text_kind)
        if nk == "accounting":
            # волна ЗП-10 (T9-27): документ назван заголовком («счёт на
            # оплату»), без утверждения о содержимом («без данных об отходах»
            # — только название вида классификатора: вид взят по имени)
            return (f"{_accounting_head(src)}, не первичный акт передачи: акты только из "
                    f"актов/справок/УПД/журналов")
        if nk:
            # подсказка без обещания разбора по тексту: акт внутри файла договора
            # act_text не разбирает (акт-приложение с шапкой «Приложение № 3 к
            # договору …» — разбирает, Х-16), а ИИ-строки файла с именем «Акт …»
            # проходят этот гейт (ревью, замечание 3)
            hint = ("; если в файле есть акт приёма-передачи — выделите его в отдельный файл "
                    "с именем «Акт …», договор и акт — разными файлами: строки такого файла "
                    "принимаются как акт" if nk == "contract" else "")
            return (f"{what} — не первичный акт передачи: акты только из актов/справок/"
                    f"УПД/журналов (документ вида «{_kind_ru(nk, what)}»{hint})")
    return ""


def _accounting_head(src: str) -> str:
    """Бухгалтерский документ src его заголовком по имени для причин отказа:
    «счёт на оплату — бухгалтерский документ» (crosscheck.accounting_title,
    и не в начале имени — вид 'accounting' могло дать не начало имени);
    заголовка нет — «бухгалтерский документ». Волна ЗП-10 (T9-27)."""
    title = ""
    try:
        from ecodoc.intake import crosscheck as _cc
        title = (_cc._accounting_title(src, anywhere=True) if hasattr(_cc, "_accounting_title")
                 else _cc.accounting_title(src))
    except Exception:                       # noqa: BLE001 — помощник недоступен
        title = ""
    return f"{title} — бухгалтерский документ" if title else "бухгалтерский документ"


def _waste_row_has_mass(w: dict) -> bool:
    """В ИИ-строке перечня есть ненулевая масса движения."""
    return any((_dec(w.get(a)) or 0) != 0 for a in ("generated", "transferred", "used", "neutralized"))


def _kind_ru(kind: str, fallback: str = "") -> str:
    """Вид документа по-русски для текстов причин (H-R3, волна ЗП-6):
    intake.crosscheck.kind_label (классификатор intake.classify) — без
    машинного кода «contract», «stat_report», «passport». Вида нет в
    классификаторе (акт сверки — вид разбора текста) — fallback, если задан."""
    try:
        from ecodoc.intake.crosscheck import KIND_UNKNOWN, kind_label
        label = kind_label(kind)
        return fallback if (label == KIND_UNKNOWN and fallback) else label
    except Exception:                       # noqa: BLE001 — классификатор недоступен
        return fallback or "документ неизвестного вида"


def wastes_source_problem(src: str, doc_type: str = "", *, text_kind: str | None = None) -> str:
    """Почему из этого документа НЕЛЬЗЯ пополнять и править перечень отходов
    ('' — можно): договор, реквизиты, ЕГРЮЛ, лицензия, выписка НВОС, РНС
    (not_primary_kind с acts=False — паспорт и программа ПЭК перечень дают).
    ЭКОДОК-10: из договора ТКО в перечень ушёл «11111111111 твёрдые
    коммунальные отходы» I класса и паспорт по нему. Одно правило для
    _merge_wastes и кандидатов (_collect)."""
    np_kind, np_what = not_primary_kind(src, doc_type, acts=False, text_kind=text_kind)
    if not np_kind:
        return ""
    if np_kind == "accounting":
        # волна ЗП-10 (INT9-9, T9-27): заголовком документа, без «без данных
        # об отходах»; строки с кодом и массой _merge_wastes и _collect ведут
        # воротами акта (_accounting_waste_reason), сюда — строки без массы
        return (f"{_accounting_head(src)}, не учётный документ по отходам: перечень отходов из "
                f"него не пополняется и не правится (масса движения — только через акт; перечень — "
                f"из ООС/ПНООЛР, паспортов, журналов, актов)")
    np_hint = ("; договор учтён в «Договорах на обращение с отходами»"
               if np_kind == "contract" else "")
    return (f"{np_what} — не учётный документ по отходам: перечень отходов из него не "
            f"пополняется и не правится (документ вида «{_kind_ru(np_kind, np_what)}»{np_hint}; перечень — "
            f"из ООС/ПНООЛР, паспортов, журналов, актов)")


def _act_mass_problem(raw) -> str:
    """Почему масса строки акта не факт передачи ('' — годная): пусто, не
    число, 0 — «нет массы»; меньше нуля — отдельная причина. Одно правило для
    _merge_acts, _store_extras и кандидатов (ревью гейта актов, замечание 2:
    кандидат с массой «-1,5» оставался «новым», и auto_apply заводил акт)."""
    m = _dec(raw)
    if m is None or not m.is_finite() or m == 0:
        return "нет массы"
    if m < 0:
        return "масса меньше нуля — это не факт передачи"
    return ""


# Х-18 (гейт актов → приём): цитата массы акта. Масса ИИ-строки акта должна
# стоять в тексте документа — числом в любом написании: «350,00» / «350.00» /
# «350», с разделителями тысяч («1 234,5», «1.234,5», «1,234.5»), с переводом
# килограммов в тонны. Не найдена — модель её вывела (сложила строки,
# пересчитала объём, «исправила» OCR или сочинила): акт в базу без подтверждения
# не идёт — сомнение MASS_NOT_IN_TEXT, как у остальных полей с цитатой.
MASS_NOT_IN_TEXT = ("масса не найдена в тексте с подтверждённой единицей для этой позиции — "
                    "сверьте строку и единицу измерения: акт в базу не записан; если масса верна, "
                    "внесите акт вручную (вкладка ОТХОДЫ → акты)")


def mass_in_text(mass, text: str) -> bool:
    """Есть ли в тексте указанная масса (тонны) с явным подтверждением единицы."""
    return _act_mass_confirmed({"mass_t": mass}, text, require_row=False)


# У массы есть единица и строка отхода. Совпадение с номером акта, суммой
# оплаты или величиной в другой единице не подтверждает значение модели.
_ACT_NUM = (r"(?:\d{1,3}(?:\.\d{3})+,\d+|\d{1,3}(?:,\d{3})+\.\d+|"
            r"(?:\d{1,3}(?:[ \u00a0\u2009\u202f]\d{3})+|\d+)(?:[.,]\d+)?)")
_ACT_UNIT = r"(?:кг|килограмм(?:а|ов)?|kg|тонн(?:ы|а|ах)?|тн?|t)"
# В т./год, кг за квартал и «т. рублей» единица не подтверждает
# массу переданной партии. Проверка общая для текста и заголовка.
_ACT_RATE_OR_MONEY = (
    r"(?!\w|\s*[.·—–-]?\s*(?:[/²³]|(?:в|на|за)\s+(?:год\w*|мес\w*|квартал\w*|сут\w*|час\w*)\b"
    r"|(?:руб\w*|р|е|д)\b|₽))")
_ACT_VOLUME = re.compile(
    rf"(?<![\d.,]){_ACT_NUM}\s*(?:м\s*[³3]|м\.?\s*куб\.?|куб\.?\s*м|литр\w*|шт)(?!\w)", re.I)
_ACT_PERIOD_HEADER = re.compile(
    r"\b(?:(?:в|на|за)\s+(?:год\w*|мес\w*|квартал\w*|сут\w*|час\w*)|норматив\w*|план\w*)\b", re.I)
_ACT_NOT_MASS = re.compile(
    r"(?<!\w)(?:м\s*[³3]|м\.?\s*куб\.?|куб\.?\s*м|литр\w*|шт|руб\w*|тыс\w*)(?!\w)|[₽%]", re.I)
_ACT_DENIAL = re.compile(
    r"\b(?:не\s+(?:переда\w*|вывоз\w*|вывез\w*|принят\w*|состоял\w*)|"
    r"передачи\s+не\s+было|аннулирован\w*)\b", re.I)
_ACT_NON_TRANSFER = re.compile(
    r"\b(?:образовано|образование|остаток|накоплено|цена|сумма|объ[её]м|стоимость|"
    r"норматив\w*|норма|план\w*|лимит\w*|плотность|тариф|грузоподъ[её]мность|"
    r"не\s+(?:принят\w*|передан\w*|состоял\w*))\b", re.I)
_ACT_MASS = re.compile(
    rf"(?<![\d.,])(?P<num>{_ACT_NUM})\s*(?:\|\s*)?(?P<unit>{_ACT_UNIT})"
    + _ACT_RATE_OR_MONEY, re.I)
_ACT_UNIT_FIRST = re.compile(
    rf"(?<![\w/])(?P<unit>{_ACT_UNIT})\.?(?:\s+|\s*[|;]\s*)(?P<num>{_ACT_NUM})"
    r"(?!\d|[.,]\d|\s*(?:руб\w*|₽|м[³3]))", re.I)
_ACT_MASS_HEAD = re.compile(
    rf"(?:масс\w*|количеств\w*|кол[-. ](?:во|но))[^|\t;]{{0,35}}?"
    rf"(?<!\w)(?P<unit>{_ACT_UNIT}|тони)" + _ACT_RATE_OR_MONEY, re.I)
_ACT_WASTE_CODE = re.compile(r"(?<!\d)\d\s*\d{2}\s*\d{3}\s*\d{2}\s*\d{2}\s*[1-5](?!\d)")
_ACT_CELL_SEP = re.compile(r"[\t|;]")


def _act_mixed_units(line: str, match: re.Match) -> bool:
    """«Грунт 7 м³, лом 8 т» неоднозначно, «грунт 7 м³, масса 8 т» однозначно."""
    for volume in _ACT_VOLUME.finditer(line):
        if volume.end() <= match.start():
            between = line[volume.end():match.start()]
        elif match.end() <= volume.start():
            between = line[match.end():volume.start()]
        else:
            return True
        words = re.findall(r"[а-яёa-z]+", between.lower())
        if any(word not in {"масса", "массой", "вес", "весом", "нетто", "объём", "объем",
                            "объёмом", "объемом", "или", "и", "количество", "передано",
                            "принято"} for word in words):
            return True
    return False


def _act_mass_confirmed(act: dict, text: str, *, require_row: bool = True, quote: str = "") -> bool:
    """Проверить тонны в ответе ИИ по размерной величине в его фрагменте.

    Сначала проверяем величины с явной единицей, затем колонки таблиц.
    В OCR без разделителей берём только единственную дробную величину
    под заголовком массы рядом с наименованием или кодом отхода.
    """
    mass = _dec(act.get("mass_t"))
    if not text or mass is None or not mass.is_finite() or mass <= 0:
        return False
    code = norm_fkko(act.get("fkko") or "")
    name = _norm(act.get("waste_name") or "")
    quote = _norm(quote)
    stems = {word[:5] for word in re.findall(r"[а-я]{5,}", name)
             if not word.startswith(("отход", "образ", "неопас", "прочие", "работ",
                                     "провед", "получ", "перед", "принят", "утилиз"))}
    text = re.sub(r"\.{2,}|…", " ", text)
    lines = re.sub(rf"(?m)^({_ACT_NUM})[ \t]*\r?\n[ \t]*({_ACT_UNIT})[ \t]*$", r"\1 \2",
                   text, flags=re.I).splitlines()
    values: set[Decimal] = set()
    own: set[Decimal] = set()
    witnessed = False

    def remember(number: str, unit: str, row: str) -> None:
        nonlocal witnessed
        original = _norm(number)
        if "." in number and "," in number:
            sep = max(number.rfind(","), number.rfind("."))
            number = re.sub(r"[.,]", "", number[:sep]) + "." + number[sep + 1:]
        value = _dec(re.sub(r"\s+", "", number))
        if value is None:
            return
        if unit.lower().startswith(("к", "k")):
            value /= 1000
        values.add(value)
        codes = {norm_fkko(m.group()) for m in _ACT_WASTE_CODE.finditer(row)}
        normalized = _norm(row)
        if code and codes:
            if codes != {code}:
                return
        elif not ((len(name) >= 3 and name in normalized) or any(s in normalized for s in stems)):
            return
        own.add(value)
        # Цитата не обязательна, но если предоставлена, она должна быть
        # именно из проверенной строки и включать исходное число целиком.
        if value == mass and (not quote or (quote in normalized and
                re.search(r"(?<![\d.,])" + re.escape(original) + r"(?!\d|[.,]\d)", quote))):
            witnessed = True

    column = None
    ocr_header = None
    for i, line in enumerate(lines):
        # Последний разряд кода перед «350 т» не является разрядом тысяч.
        clean = _ACT_WASTE_CODE.sub(" ", line)
        row = line
        if i and not _ACT_WASTE_CODE.search(line) and (
                re.match(r"\s*(?:передано\s*[:=]?\s*)?\d+(?:[.,]\d+)?\s*" + _ACT_UNIT + r"\b",
                         line, re.I)
                or re.match(r"\s*передано\s+(?:ооо|ао|зао|пао|ип)\b", line, re.I)
                and re.search(r"\bпередано\s*[:=]?\s*" + _ACT_NUM + r"\s*$", lines[i - 1], re.I)):
            row = lines[i - 1] + " " + line
        explicit = False
        for pattern in (_ACT_MASS, _ACT_UNIT_FIRST):
            if explicit:
                break       # «350 т 500,00 руб.» — единица относится к 350
            for m in pattern.finditer(clean):
                explicit = True
                head = clean[:m.start()].rstrip()
                if head.endswith(("№", "-", "−")) or re.search(r"\d\s*[/.,]$", head):
                    continue
                if require_row:
                    # Одна строка может содержать несколько операций. Новая
                    # передача отделяет её массу от предыдущего остатка.
                    local = re.split(r"\b(?:передано|принято|вывезено)\b", head, flags=re.I)[-1]
                    if _ACT_VOLUME.search(local):
                        local = re.sub(r"\bобъ[её]м\b", "", local, flags=re.I)
                    if (_ACT_DENIAL.search(clean) or _ACT_NON_TRANSFER.search(local)
                            or re.search(r"\bне\s+(?:передано|принято|вывезено)\s*[:=]?$", head, re.I)
                            or re.search(r"^\s*\(?\s*(?:план\w*|норматив\w*)\b", clean[m.end():], re.I)):
                        continue
                    # Если между массой и объёмом есть ещё одно название,
                    # это могут быть разные отходы. Цена в соседней графе
                    # не мешает разобрать подтверждённое количество.
                    if _act_mixed_units(clean, m):
                        continue
                num = m["num"]
                if pattern is _ACT_UNIT_FIRST and " " in num and re.search(
                        r"\bцен[аы]\b", "\n".join(lines[max(0, i - 3):i]), re.I):
                    num = num.split()[0]   # «т 350 500,00 175 000,00» — количество, цена, сумма
                evidence = row
                if require_row and not _ACT_WASTE_CODE.search(row):
                    # Нельзя приписывать массу соседней позиции только
                    # потому, что название есть перед разделителем.
                    clause = re.split(r"[\t;|]+|[.,]\s+", head)[-1]
                    if clause != head and re.search(r"[а-яё]{3,}", clause, re.I):
                        words = re.findall(r"[а-яё]+", clause.lower())
                        if any(word not in {"масса", "массой", "вес", "нетто", "количество",
                                            "принято", "передано", "вывезено", "итого", "всего",
                                            "тонн", "кг"} for word in words):
                            evidence = clause + " " + m.group()
                remember(num, m["unit"], evidence)
        cells = _ACT_CELL_SEP.split(line)
        heads = [(j, m["unit"]) for j, cell in enumerate(cells)
                 if (m := _ACT_MASS_HEAD.search(cell))]
        if heads:
            column = ocr_header = None
            if len(heads) == 1 and not _ACT_PERIOD_HEADER.search(cells[heads[0][0]]):
                j, unit = heads[0]
                if len(cells) > 1:
                    column = j, unit, len(cells)
                else:
                    ocr_header = i, unit
            continue
        if explicit:
            continue
        new_header = re.search(r"\b(?:код|фкко|наименование|масса|количество|объ[её]м|цена)\b",
                               line, re.I)
        if (column and not line.strip()) or (new_header and not _ACT_WASTE_CODE.search(line)):
            # Заголовок другой таблицы не наследует единицы предыдущей.
            column = ocr_header = None
        if column and len(cells) == column[2]:
            cell = cells[column[0]].strip()
            if re.fullmatch(_ACT_NUM, cell):
                remember(cell, column[1], line)
        elif ocr_header and i - ocr_header[0] <= 6 and len(cells) == 1:
            # В скане код ФККО бывает на следующей строке после массы.
            row = line + " " + (lines[i + 1] if i + 1 < len(lines) else "")
            amounts = re.findall(r"(?<![\w.,−-])\d+[,.]\d+(?![\w.,%])", line)
            if (len(amounts) == 1 and _ACT_WASTE_CODE.search(row)
                    and not _ACT_NOT_MASS.search(line) and not _ACT_NON_TRANSFER.search(line)):
                remember(amounts[0], ocr_header[1], row)
    if not require_row:
        return mass in values
    return witnessed and own == {mass}


def _drop_private_keys(rows) -> None:
    """Служебные поля строк («_method», «_text_name», «_src»…) ставит только
    код — у ИИ-строк они срезаются: строка договора с «_method»: «text»
    проходила как запись разбора текста мимо гейтов вида документа и кода
    (ревью гейта актов, замечание 1). Схема ответа модели (SYSTEM) полей с
    «_» не содержит."""
    for r in rows or []:
        if isinstance(r, dict):
            for k in [k for k in r if isinstance(k, str) and k.startswith("_")]:
                del r[k]


def movement_source_problem(src: str, doc_type: str = "", base_year=None, text: str = "") -> str:
    """Почему из этого документа НЕЛЬЗЯ брать массы движения отходов
    (образовано/передано/утилизировано/обезврежено) — '' если можно.
    Факт за период — только из учётных документов (_MOVEMENT_KINDS).

    Волна ЗП-6 (F:INT-6-AI, Q-2-AI, H-R3-AI): то же правило, что
    intake.crosscheck.movement_source_problem (их сверяет
    test_p4_4_movement_rule_same_as_ai_path), плюс тип документа от ИИ: акт с
    «договор» в имени — акт (crosscheck._name_kind); форма 2-ТП (отходы) —
    учётная, если её отчётный год равен base_year — году базы (text — текст
    формы, его год главнее года в имени); вид документа в причине — по-русски
    (crosscheck.kind_label), без машинного кода.

    Волна ЗП-7: вид по имени — тот же помощник, что у ворот акта
    (source_kind → crosscheck.primary_name_kind; INTAKE6-1 / N-3: частная
    подмена «договор → акт» здесь больше не нужна). В-073 (REV6-AI-8): имя не
    распознано («scan_0010.pdf», «2-ТП.pdf») или форма без разновидности —
    форма узнаётся по заголовку первых листов (crosscheck._stat_text_variant —
    то же правило, что у crosscheck.movement_source_problem), вторым признаком
    — по типу документа от ИИ (_stat_variant_by_doc_type): 2-ТП (отходы) —
    сверка года формы с годом базы, 2-ТП (воздух) / (водхоз) / 4-ОС — не учётный."""
    from ecodoc.intake import crosscheck as cc
    kind, project, lab = source_kind(src, doc_type)
    _n_kind, _n_project, dc = cc._name_kind(src)
    if project:
        return cc.MOVEMENT_PROJECT_REASON
    if lab:
        return cc.MOVEMENT_LAB_REASON
    variant = cc._stat_text_variant(kind, dc, text)
    if not variant and (kind == "other" or (
            kind == "stat_report" and not (getattr(dc, "forms", None) or []))):
        variant = _stat_variant_by_doc_type(doc_type)
    if variant == "waste":
        return cc._stat_year_problem(src, base_year, text)
    if variant:
        from ecodoc.intake import classify
        return (f"{cc.MOVEMENT_ACCOUNTING_REASON} (документ вида "
                f"«{classify._STAT_VARIANTS[variant].doc_type}»)")
    if kind == "stat_report" and cc._stat_waste_form(dc):
        return cc._stat_year_problem(src, base_year, text)
    if kind == "accounting":
        # волна ЗП-9 (REV7-INT-1, точечная правка зоны CC): причина — по
        # фактическому заголовку бухгалтерского документа, как у сверки
        # кандидатов (crosscheck.accounting_movement_reason), а не «… без
        # данных об отходах» классификатора
        return cc.accounting_movement_reason(src)
    if kind not in _MOVEMENT_KINDS:
        label = dc.doc_type if getattr(dc, "kind", "") == kind else cc.kind_label(kind)
        return f"{cc.MOVEMENT_ACCOUNTING_REASON} (документ вида «{label}»)"
    return ""


# разновидность формы в типе документа от ИИ — только по названию формы
# («форма № 2-ТП (отходы)», «2-ТП (отходы)», «форма 4-ОС»); слова «сведения об
# образовании отходов» тип журнала или квартальной сводки тоже содержит — по
# типу от ИИ они форму не делают (по заголовку текста — делают, crosscheck)
_STAT_DT_RE = re.compile(r"(?<![\dа-яa-z])2[\s-]*тп\s*\(?\s*(отход|воздух|водхоз)|"
                         r"форма\s*(?:№|n)?\s*4[\s-]*(ос)(?![а-яa-z])")
_STAT_DT_VARIANT = {"отход": "waste", "воздух": "air", "водхоз": "water", "ос": "4os"}


def _stat_variant_by_doc_type(doc_type: str) -> str:
    """Разновидность формы статистической отчётности по типу документа от ИИ
    ('waste' / 'air' / 'water' / '4os'; '' — тип формы не называет) — второй
    признак формы 2-ТП для документа с нераспознанным именем (В-073)."""
    low = str(doc_type or "").lower().replace("ё", "е")
    m = _STAT_DT_RE.search(low)
    return _STAT_DT_VARIANT[m.group(1) or m.group(2)] if m else ""


def quote_unverified(quotes: dict, *keys: str) -> str:
    """Причина сомнения, если цитата поля помечена «не найдена в тексте»
    (_verify_quotes); '' — цитаты нет или она найдена. Общее правило для всех
    полей: такое значение не принимается, а уходит в doubts."""
    for key in keys:
        if _QUOTE_MISSING in str((quotes or {}).get(key) or ""):
            return UNVERIFIED_REASON
    return ""


def hazard_by_code(fkko, given, label: str, rep: ExtractionReport | None,
                   src: str = "") -> int:
    """Класс опасности отхода: при валидном коде ФККО — 11-й знак кода (1–5),
    значение документа/ИИ, отличное от кода, — сомнение «проверьте код», а не
    класс в базе. Без валидного кода — значение документа (1–5), иначе 5.

    Пачка 6 (F): в базах объектов А и В отходы «…5» (15211002215,
    46120001515, 81111112495) получили класс 4 от ИИ — и по ним вышли
    паспорта I–IV класса."""
    from ecodoc.core.sanitize import hazard_from_code
    code = re.sub(r"\D", "", str(fkko or ""))
    by_code = hazard_from_code(code)       # одно правило с чисткой базы
    try:
        doc = int(str(given).strip()) if given not in (None, "", 0) else 0
    except (TypeError, ValueError):
        doc = 0
    if not 1 <= doc <= 5:
        doc = 0
    if by_code:
        if doc and doc != by_code and rep is not None:
            from ecodoc.core import fkko as _cat
            add_doubt(rep, f"{label}.hazard_class", f"класс {_cat.roman(doc)} по документу",
                      f"класс по документу {_cat.roman(doc)}, по коду ФККО {_cat.fmt(code)} — "
                      f"{_cat.roman(by_code)} (11-й знак кода задаёт класс): в базу записан "
                      f"класс по коду — проверьте код", src)
        return by_code
    return doc or 5


def _merge_org(ctx: ReportContext, data: dict, quotes: dict, src: str,
               rep: ExtractionReport, text: str = ""):
    org = data.get("organization") or {}
    if not org:
        return
    prob = org_block_problem(ctx, org, src, str(data.get("doc_type") or ""))
    if prob:
        vals = ", ".join(f"{k}={str(v)[:30]}" for k, v in org.items() if v)[:160]
        rep.rejected.append(Rejected("organization", vals, prob, src))
        return
    # ИНН совпал — организация наша; контакты из протокола лаборатории
    # _merge_org_fields сам отправит в сомнения (гейт по виду документа)
    _merge_org_fields(ctx, org, quotes, src, rep,
                      doc_type=str(data.get("doc_type") or ""), text=text)


def _stage(value) -> str:
    v = str(value or "").lower()
    return "строительство" if ("строит" in v or "демонт" in v or "снос" in v) else "эксплуатация"


def _chosen_code(row: dict) -> str:
    """Код, выбранный пользователем в строке ООС: метка fkko_chosen (её пишет
    GUI по кнопке «Взять код …» карточки «в ООС разные коды», ЗА-64 — выбор
    кода таблицы стал отличим от «не выбрано») — 11 цифр и только пока код
    строки тот же: код, поправленный потом руками, метку обесценивает (так же
    читает метку intake.insight._oos_code_choice). Иначе ''."""
    if not isinstance(row, dict):
        return ""
    mark = re.sub(r"\D", "", str(row.get("fkko_chosen") or ""))
    code = re.sub(r"\D", "", str(row.get("fkko") or ""))
    return mark if (len(mark) == 11 and mark == code) else ""


def _same_oos_waste(a, b) -> bool:
    """Один отход по наименованию ООС (строго): oos_tables.same_waste_name
    или равные наименования без регистра и знаков."""
    from ecodoc.parsers import oos_tables
    a, b = str(a or ""), str(b or "")
    return bool(a and b) and (oos_tables.same_waste_name(a, b) or _name_key(a) == _name_key(b))


def _oos_chosen_row(store: list, fkko: str, name: str, stage: str) -> dict | None:
    """Строка ООС того же отхода, в которой пользователь выбрал ДРУГОЙ код
    (Х-14): метка fkko_chosen действует (_chosen_code), стадия та же,
    наименование — тот же отход (_same_oos_waste), код той же подгруппы ФККО
    (первые 5 знаков — как у конфликта кодов oos_tables.code_conflicts: другой
    подгруппы «тем же отходом под другим кодом» программа не называет). Две
    строки с разными выбранными кодами — выбора нет (None)."""
    hits = []
    for x in store:
        code = _chosen_code(x)
        if not code or code == fkko or code[:5] != fkko[:5]:
            continue
        if stage and x.get("stage") and str(x.get("stage")) != stage:
            continue
        if not _same_oos_waste(x.get("name"), name):
            continue
        hits.append(x)
    return hits[0] if len({_chosen_code(x) for x in hits}) == 1 else None


# Х-95: поля строки таблицы ООС, которые с ЗП-1 отдаёт parsers/oos_tables
# (ПЛ-11, ПЛ-12, ПЛ-47) — номер ГРОРО получателя, откуда взяты операция и
# получатель, сомнения проекта по операции и количеству. Ключ → поле, вместе с
# которым он переносится (источник операции — только к своей операции, ГРОРО и
# источник получателя — только к своему получателю; None — сам по себе).
# Сомнения — строкой как есть (их текст печатают «Проверка данных» и чекер).
# ЗП3-Б5 (волна ЗП-5; пометку ставит parsers/oos_tables, зона OT): handling_none —
# «в проекте не указано (табл. N, лист P)» у строки с пустой графой операции
# N-4 (волна ЗП-7): carrier — перевозчик из графы таблицы решений ООС
# (parsers/oos_tables отделяет его от приёмщика); без него организация, стоящая
# только в графе перевозчика, при слиянии терялась. Потребители (карточка, письмо
# ТУ) показывают его только как перевозчика, не как адресата — подключаются отдельно
_OOS_ROW_EXTRA = (("groro", "receiver"), ("receiver_src", "receiver"),
                  ("handling_src", "handling"), ("handling_doubt", None), ("qty_doubt", None),
                  ("handling_none", None), ("carrier", None))
_OOS_ROW_AS_IS = {"handling_doubt", "qty_doubt"}


def _carry_oos_row_extra(rec: dict, it: dict, src: str) -> None:
    """Дописать в запись extra.oos_wastes поля _OOS_ROW_EXTRA из строки таблицы
    (Х-95): пустое поле дополняется, непустое не перезаписывается; поле с
    парой — только если в записи пара пустая или та же, что в строке
    (источник чужой операции записи не приписывается). Только из строк
    детерминированного разбора таблиц (src «<файл> (таблицы)»): в схеме ответа
    модели этих полей нет — пометки программы модель не ставит."""
    if not str(src or "").endswith("(таблицы)"):
        return
    for key, pair in _OOS_ROW_EXTRA:
        v = it.get(key)
        if v in (None, "") or rec.get(key):
            continue
        v = str(v) if key in _OOS_ROW_AS_IS else str(v).strip()
        if not v.strip():
            continue
        if pair and str(rec.get(pair) or "").strip() and \
                str(rec.get(pair) or "").strip() != str(it.get(pair) or "").strip():
            continue
        rec[key] = v


def _merge_oos_wastes(ctx: ReportContext, data: dict, src: str,
                      rep: ExtractionReport) -> None:
    """Отходы из таблиц ООС/ПНООЛР → extra.oos_wastes (нормативы: т, м³, т/м³).

    Правило эколога (07.09): ООС — основополагающий документ по отходам;
    протоколы/паспорта делаются по разделу СТРОИТЕЛЬНЫХ отходов, а
    эксплуатационные — только после уточнения (decision пустое → вопрос в
    «Проверке данных»). Масса и объём из ООС — нормативы для сверки актов."""
    items = data.get("oos_wastes") or []
    if not items:
        return
    kind, project = _doc_kind(src)
    if not (project or kind in ("oos", "pnoolr", "inventory_waste")):
        rep.rejected.append(Rejected("отходы по ООС", f"{len(items)} строк",
                                     "нормативы отходов берутся только из проектной "
                                     "документации (ООС/ПНООЛР/инвентаризация)", src))
        return
    from ecodoc.core import sanitize
    from ecodoc.core.models import WasteFlow
    if not isinstance(ctx.extra, dict):
        ctx.extra = {}
    store = ctx.extra.setdefault("oos_wastes", [])
    # таблицы этого документа уже разобраны детерминированно (parsers/oos_tables,
    # src «<файл> (таблицы)») → ИИ-строка с кодом, которого в таблицах нет, —
    # не отход перечня, а сомнение: перепрогон объекта А 22.10.2026 — ИИ
    # взял из текста раздела эксплуатации (ткани, стружка, обрезь, опилки,
    # листы 115–120) четыре отхода как «строительство», 22 → 26 в wastes[]
    table_codes = _oos_table_codes(store, src)
    # Х-282: строки детерминированного разбора таблиц (src «… (таблицы)»)
    # пишут обращение как есть; ИИ-строки — по правилу _ai_oos_handling_into
    from_tables = str(src or "").endswith("(таблицы)")
    added = 0
    for it in items:
        if not isinstance(it, dict):
            continue
        fkko = re.sub(r"\D", "", str(it.get("fkko") or ""))
        name = str(it.get("name") or "").strip()
        if len(fkko) != 11:
            rep.rejected.append(Rejected("отход по ООС", f"{fkko or '—'} {name[:40]}",
                                         "код ФККО не из 11 цифр", src))
            continue
        if table_codes is not None and fkko not in table_codes:
            add_doubt(rep, "отход по ООС (вне таблиц)", f"{fkko} {name[:40]}",
                      "таблицы отходов этого документа разобраны по тексту, такого "
                      "кода в них нет — в перечень не добавлен; если отход нужен, "
                      "добавьте его вручную (ОБЪЕКТ → Отходы)", src)
            continue
        if (table_codes is None and not from_tables and kind == "oos"
                and not any(norm_fkko(w.fkko_code) == fkko for w in ctx.wastes)):
            # волна ЗП-6 (F:AI-F8 а): у этого файла тома своих таблиц нет («…ООС1.pdf»
            # — вторая часть тома), но таблицы отходов тома разобраны — ИИ-строка с
            # кодом, которого в них нет, — из текста: в перечень не заводится, как у
            # wastes[] (Х-302); было — строка «строительство» заводила позицию
            t_all = _oos_all_table_codes(ctx)
            if t_all is not None and fkko not in t_all:
                add_doubt(rep, OOS_TEXT_FIELD, f"{fkko} {name[:40]}".strip(), OOS_TEXT_DOUBT, src)
                continue
        if table_codes is not None:
            # Х-282 (1): код в таблицах документа есть, но в другой стадии —
            # ИИ-строка не заводится и пустые поля строк таблицы не дополняет
            # (объект А, прогон 8: «эксплуатация» 72310202394 и 91910001205 с
            # листов 96–101 при строках таблицы стройки — 13 позиций вместо 11)
            t_stages = table_codes[fkko]
            ai_stage = _stage(it.get("stage"))
            if "" not in t_stages and ai_stage not in t_stages:
                said = (f"модель назвала «{ai_stage}»" if str(it.get("stage") or "").strip()
                        else f"модель стадию не назвала (по умолчанию «{ai_stage}»)")
                add_doubt(rep, OOS_STAGE_FIELD, f"{fkko} {name[:40]}",
                          f"код в таблицах отходов этого документа — стадия "
                          f"«{', '.join(sorted(t_stages))}», {said} — строка не заведена", src)
                continue
        chk = sanitize.check_waste(fkko, name, it.get("hazard_class"))
        if not chk.ok:
            rep.rejected.append(Rejected("отход по ООС", f"{fkko} {name[:40]}", chk.reason, src))
            continue
        from ecodoc.core.waste_exclude import is_excluded
        if is_excluded(ctx, fkko):
            rep.rejected.append(Rejected("отход по ООС", f"{fkko} {name[:40]}",
                                         "исключён пользователем", src))
            continue
        if fkko[-1] in "12345":
            it["hazard_class"] = int(fkko[-1])     # класс = 11-й знак кода, текст рядом врёт
        stage = _stage(it.get("stage"))
        mass, vol, dens = _dec(it.get("mass_t")), _dec(it.get("volume_m3")), _dec(it.get("density"))
        if dens is None and mass and vol:
            dens = (mass / vol).quantize(Decimal("0.001"))
        # Х-14 (волна C, зона U1 → приём): пользователь уже выбрал для этого отхода
        # другой код (метка fkko_chosen в строке ООС — кнопка «Взять код …» карточки
        # «в ООС разные коды»). Запись искалась только по коду, поэтому каждый
        # следующий приём заводил рядом строку с отвергнутым кодом (чаще всего —
        # кодом таблицы) и снова клал этот код в перечень отходов: отход уходил в
        # документы дважды, позиция «Проверки данных» возвращалась. Теперь строка
        # с отвергнутым кодом не заводится и в перечень не идёт; свежие количества
        # и получатель дополняют пустые поля строки выбора; в отчёте — одна строка
        picked = _oos_chosen_row(store, fkko, name, stage)
        if picked is not None:
            for k, v in (("mass_t", mass), ("volume_m3", vol), ("density", dens),
                         ("source_process", it.get("source_process")),
                         ("handling", it.get("handling") if from_tables else None),
                         ("receiver", it.get("receiver")), ("license", it.get("license"))):
                if v not in (None, "") and not picked.get(k):
                    picked[k] = str(v).strip()
            if not from_tables:
                _ai_oos_handling_into(picked, it, fkko, src, rep)      # Х-282 (2)
            _carry_oos_row_extra(picked, it, src)      # Х-95: ГРОРО, источники, сомнения
            from ecodoc.core import fkko as fkko_ref
            rep.rejected.append(Rejected(
                "отход по ООС", f"{fkko} {name[:40]}",
                f"код {'таблицы ' if str(src or '').endswith('(таблицы)') else ''}{fkko_ref.fmt(fkko)} "
                f"не принят: выбран {fkko_ref.fmt(_chosen_code(picked))} (выбор пользователя в строке ООС "
                "этого отхода — карточка «в ООС разные коды»; строка с отвергнутым кодом и позиция "
                "перечня не заводятся)", src))
            continue
        hz = sanitize.hazard_int(it.get("hazard_class"))
        hazard = hz if hz else (int(fkko[-1]) if fkko[-1] in "12345" else 5)
        rec = next((x for x in store if isinstance(x, dict) and x.get("fkko") == fkko
                    and x.get("stage") == stage), None)
        if rec is None:
            rec = {"fkko": fkko, "name": name, "hazard_class": hazard, "stage": stage,
                   "page": it.get("page") or 0,
                   "mass_t": str(mass) if mass is not None else "",
                   "volume_m3": str(vol) if vol is not None else "",
                   "density": str(dens) if dens is not None else "",
                   "source_process": str(it.get("source_process") or "").strip(),
                   "handling": str(it.get("handling") or "").strip() if from_tables else "",
                   # получатель и лицензия — из сносок графы «Цели накопления»
                   # (parsers/oos_tables, этап 1 П4); ИИ их тоже может дать
                   "receiver": str(it.get("receiver") or "").strip(),
                   "license": str(it.get("license") or "").strip(),
                   "src": src, "decision": "add" if stage == "строительство" else ""}
            if not from_tables:
                _ai_oos_handling_into(rec, it, fkko, src, rep)         # Х-282 (2б)
            _carry_oos_row_extra(rec, it, src)         # Х-95: ГРОРО, источники, сомнения
            store.append(rec)
            added += 1
            rep.accepted.append(Accepted(
                f"отход по ООС ({stage}) {fkko}",
                f"{name[:50]}: {rec['mass_t'] or '—'} т, {rec['volume_m3'] or '—'} м³"
                + (f", {rec['density']} т/м³" if rec["density"] else "")
                + (f"; {rec['handling']}" if rec["handling"] else "")
                + (f" → {rec['receiver']}" if rec["receiver"] else ""), src))
        else:
            for k, v in (("name", name), ("mass_t", mass), ("volume_m3", vol), ("density", dens),
                         ("source_process", it.get("source_process")),
                         ("handling", it.get("handling") if from_tables else None),
                         ("receiver", it.get("receiver")), ("license", it.get("license"))):
                if v not in (None, "") and not rec.get(k):
                    rec[k] = str(v).strip()
            if not from_tables:
                _ai_oos_handling_into(rec, it, fkko, src, rep)         # Х-282 (2)
            _carry_oos_row_extra(rec, it, src)         # Х-95: ГРОРО, источники, сомнения
        # строительные отходы — основа перечня: код заводится в базу сразу
        if stage == "строительство" and not any(norm_fkko(w.fkko_code) == fkko for w in ctx.wastes):
            ctx.wastes.append(WasteFlow(fkko_code=fkko, name=name, hazard_class=hazard))
    if any(x.get("stage") == "эксплуатация" and not x.get("decision")
           for x in store if isinstance(x, dict)):
        rep.doubts.append(Rejected("отходы по ООС (эксплуатация)",
                                   f"{sum(1 for x in store if x.get('stage') == 'эксплуатация' and not x.get('decision'))} позиц.",
                                   "уточните, добавлять ли эксплуатационные отходы в перечень "
                                   "(ОБЪЕКТ → Отходы → «Отходы из ООС»)", src))


# Х-302 (волна ЗП-5): отход из ТЕКСТА проектного документа, которого нет в таблицах
# отходов тома ООС площадки
OOS_TEXT_FIELD = "отход по ООС (текст)"
OOS_TEXT_DOUBT = ("код упомянут в тексте документа, в таблицах отходов тома его нет — в перечень "
                  "площадки не заведён; если отход образуется — добавьте вручную (вкладка ОТХОДЫ)")


def oos_text_gate_stage(ctx: ReportContext) -> str:
    """Стадия, по таблицам отходов которой действуют ворота ИИ-отходов из
    текста тома ООС (Х-302, _oos_all_table_codes). Волна ЗП-7 (М6-41;
    умолчание вопроса «стадия для проверки отходов из текста тома ООС, когда
    стадия площадки не задана» — при ответе пользователя меняется только эта
    функция):
      * стадия площадки задана пользователем (extra.site_stage) — она («все» —
        любая, sanitize_sources.STAGE_ALL);
      * не задана: есть объект с разрешением на строительство или «подлежит
        постановке на учёт» (стройплощадка) — «строительство»;
      * есть объект с кодом НВОС (действующее предприятие: завод, котельная) —
        «эксплуатация»;
      * иначе — таблицы любой стадии (как до волны ЗП-6: код вне таблиц —
        сомнение OOS_TEXT_FIELD).
    Было (F:AI-F8 б): не задана — всегда «строительство», и у завода с кодом
    НВОС ворота выключались — ИИ-отход из текста тома заводился в перечень."""
    from ecodoc.core import sanitize_sources as ss
    st = ss.user_stage(ctx)
    if st:
        return st
    objects = list(getattr(ctx, "objects", None) or [])
    if any(ss._permit_or_pending(o) for o in objects):
        return "строительство"
    if ss.has_registered_object(ctx):
        return "эксплуатация"
    return ss.STAGE_ALL


def _oos_all_table_codes(ctx: ReportContext) -> set[str] | None:
    """Коды ФККО строк детерминированного разбора таблиц ВСЕХ проектных
    документов площадки (extra.oos_wastes с src «<документ> (таблицы)», любой
    стадии; у строки с выбором пользователя — и выбранный код); None — таблиц
    нет ни у одного документа (Х-302).

    Волна ЗП-6 (F:AI-F8 б): ворота — только когда разобраны таблицы стадии
    площадки (oos_text_gate_stage — волна ЗП-7, М6-41) или строки таблиц без
    стадии; разобрана лишь таблица другой стадии (только эксплуатация у
    стройки) — None: отход стройки из текста тома заводится, как до Х-302."""
    from ecodoc.core import sanitize_sources as ss
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    want = oos_text_gate_stage(ctx)
    codes: set[str] = set()
    seen = False
    for x in extra.get("oos_wastes") or []:
        if not isinstance(x, dict) or not str(x.get("src") or "").endswith("(таблицы)"):
            continue
        st = str(x.get("stage") or "").strip()
        if want == ss.STAGE_ALL or not st or _stage(st) == want:
            seen = True
        codes.add(re.sub(r"\D", "", str(x.get("fkko") or "")))
        chosen = re.sub(r"\D", "", str(x.get("fkko_chosen") or ""))
        if chosen:
            codes.add(chosen)
    return codes if seen else None


def _oos_table_codes(store: list, src: str) -> dict[str, set[str]] | None:
    """Коды ФККО из детерминированно разобранных таблиц того же документа
    (записи oos_wastes с src «<файл> (таблицы)») → множество стадий их строк
    (Х-282: пустая стадия строки таблицы — «» в множестве, совпадает с любой);
    None — таблиц этого файла в базе нет (ИИ-строки принимаются как прежде)."""
    base = _doc_base(src)
    codes: dict[str, set[str]] = {}
    for x in store:
        xsrc = str(x.get("src") or "") if isinstance(x, dict) else ""
        if xsrc.endswith("(таблицы)") and xsrc[: -len("(таблицы)")].strip().lower() == base:
            codes.setdefault(str(x.get("fkko") or ""), set()).add(str(x.get("stage") or "").strip())
    return codes or None


# Х-282 (волна ЗП-4, зона B10): обращение с отходом из ответа ИИ в строке ООС.
# Объект А, прогон 8: «вывоз на полигон ТБО» и «образование в процессе
# демонтажных работ» ложились в пустую графу операции строк, разобранных
# по таблице, и печатались в инвентаризации отходов («цель накопления …
# вывоз на полигон ТБО»); объект В, прогоны 8/9: «Региональный оператор», выдуманное
# «размещение», фраза «передаче лицензированному предприятию…» у строк с
# сомнением проекта (Х-95). Правило: строка таблицы обращение от ИИ не берёт
# никогда (сомнение, если ИИ предлагает иное); у ИИ-строки без табличного
# двойника — только слово операции (основы oos_tables._OP_WORDS без
# «передач»/«накоплен»), «образован…» — в происхождение, название организации
# / «оператор» — в получателя, прочее — сомнение
OOS_HANDLING_FIELD = "обращение по ООС"
OOS_HANDLING_TABLE_DOUBT = ("ИИ предлагает обращение; в таблице проекта ячейка пустая или иная — "
                            "не принято")
OOS_HANDLING_NOT_OP_DOUBT = "не название операции (вывоз/передача/происхождение), не записано"
OOS_STAGE_FIELD = "отход по ООС (стадия)"
_ORG_IN_TEXT = re.compile(r"оператор|[«\"“”]|(?-i:\b(?:ООО|ЗАО|ОАО|ПАО|НАО|АО|ИП|МУП|ГУП|ФГУП)\b)", re.I)


def _ai_oos_handling(text: str) -> tuple[str, str]:
    """Куда идёт текст графы «обращение» из ответа ИИ у строки ООС без
    табличного двойника: ("handling", слово операции первой найденной основы —
    «передача на утилизацию» → «утилизация»), ("source_process", текст) —
    «образование …», ("receiver", текст) — название организации или
    «Региональный оператор»; ("", "") — не операция (вывоз, передача, …)."""
    from ecodoc.parsers.oos_tables import _OP_WORDS, _ORG_RX, _org_name
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    low = t.lower().replace("ё", "е")
    if not t:
        return "", ""
    if low.startswith("образован"):
        return "source_process", t
    hits = [(low.find(stem), full) for stem, full in _OP_WORDS
            if stem not in ("передач", "накоплен") and stem in low]
    if hits:
        return "handling", min(hits)[1]
    if _ORG_IN_TEXT.search(t):
        # «вывоз на полигон ЗАО «Полигон-1»» — получатель «ЗАО «Полигон-1»»
        # (как сноски таблиц, oos_tables._org_name)
        m = _ORG_RX.search(t)
        if m:
            return "receiver", _org_name(m)
        # AI-4 / П4-11 (волна ЗП-5): без формы собственности в получателя уходила
        # фраза целиком, с глаголом («Передача региональному оператору», «вывоз на
        # полигон «Новый Свет»») — и печаталась в документах. Теперь — только
        # название: регоператор — «Региональный оператор»; текст в кавычках —
        # тип объекта перед ним и название («полигон «Новый Свет»»), глагол
        # отброшен; иначе — не получатель (сомнение OOS_HANDLING_NOT_OP_DOUBT)
        recv = _ai_oos_receiver_name(t)
        return ("receiver", recv) if recv else ("", "")
    return "", ""


# AI-4: слово «оператор» — получатель «Региональный оператор», только если речь о
# регоператоре (региональный / ТКО / твёрдые коммунальные): «передача оператору по
# обращению с отходами» — оператором может быть любая лицензированная организация
_REGOP_RX = re.compile(r"регионал\w*\s+оператор|оператор\w*\s+(?:по\s+обращению\s+с\s+)?(?:тко|твердыми\s+"
                       r"коммунальными)|(?<![а-я])тко(?![а-я]).*оператор|оператор.*(?<![а-я])тко(?![а-я])",
                       re.I)
# текст в кавычках и до двух слов перед ним («полигон «Новый Свет»», «объект
# размещения «…»»)
_QUOTED_RX = re.compile(r"(?:(?P<k1>[А-Яа-яЁё-]{3,})\s+)?(?:(?P<kind>[А-Яа-яЁё-]{3,})\s+)?"
                        r"[«\"“](?P<name>[^»\"”\n]{2,80}?)[»\"”]")
# М5-22 / F:AI-F9 (волна ЗП-6): текст в кавычках — получатель, только если перед
# ним слово-тип получателя (было: любые кавычки — «ТКО-15» договора, «Об оказании
# услуг», «биг-бэг», «Лодочка» контейнера — печатались получателем)
_RECEIVER_KIND_RX = re.compile(r"(?:полигон|организаци|предприяти|оператор|завод|комбинат|компани|станци|"
                               r"объект|пункт)", re.I)
# написание получателя «региональный оператор» — то же, что у строк таблиц ООС
# (parsers/oos_tables: «региональный оператор»): одно значение у ИИ-строк и строк
# таблиц (F:AI-F9; было «Региональный оператор» у ИИ-строк)
REGOP_RECEIVER = "региональный оператор"


def _ai_oos_receiver_name(text: str) -> str:
    """Название получателя из фразы графы «обращение» ИИ-строки ООС без формы
    собственности (AI-4 / П4-11): «Передача региональному оператору» / «Вывоз ТКО
    региональным оператором» — «региональный оператор» (как у строк таблиц);
    «вывоз на полигон «Новый Свет»» — «полигон «Новый Свет»» (тип объекта —
    только «полигон»: в любом падеже он пишется одинаково в именительном);
    «вывоз на завод «Петромакс»» — «Петромакс» в кавычках (прочие слова перед
    кавычками — глагол, предлог, падежная форма — отбрасываются); иначе "".

    Волна ЗП-6 (М5-22, F:AI-F9): регоператор — раньше кавычек («контейнер
    «Лодочка» с вывозом региональным оператором» — региональный оператор, не
    «Лодочка»); кавычки — получатель только после слова-типа получателя
    (полигон, организация, предприятие, оператор, завод, комбинат, компания,
    станция, объект, пункт) и если в кавычках есть слово из букв; «договору
    «ТКО-15»», «Правилам …», «маркировкой «ТКО»», «таре «биг-бэг»» — ""."""
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    low = t.lower().replace("ё", "е")
    if _REGOP_RX.search(low):
        return REGOP_RECEIVER
    for m in _QUOTED_RX.finditer(t):
        name = re.sub(r"\s+", " ", m.group("name")).strip()
        kinds = [k.lower().replace("ё", "е") for k in (m.group("kind"), m.group("k1")) if k]
        if not kinds or not re.search(r"[A-Za-zА-Яа-яЁё]{2,}", name):
            continue
        if kinds[0].startswith("полигон"):
            return f"полигон «{name}»"
        if any(_RECEIVER_KIND_RX.match(k) for k in kinds):
            return f"«{name}»"
    return ""


def _ai_oos_handling_into(rec: dict, it: dict, fkko: str, src: str, rep: ExtractionReport) -> None:
    """Обращение ИИ-строки (src не «(таблицы)») в запись rec extra.oos_wastes
    по правилу Х-282: rec — строка таблицы (src «… (таблицы)») — handling не
    пишется, иное предложение ИИ — сомнение; rec — ИИ-строка — только в
    пустые поля (handling / source_process / receiver) по _ai_oos_handling."""
    txt = re.sub(r"\s+", " ", str(it.get("handling") or "")).strip()
    if not txt:
        return
    cur = str(rec.get("handling") or "").strip()
    if str(rec.get("src") or "").endswith("(таблицы)"):
        if _name_key(txt) != _name_key(cur):
            add_doubt(rep, OOS_HANDLING_FIELD, f"{fkko} «{txt[:80]}»", OOS_HANDLING_TABLE_DOUBT, src)
        return
    if cur:
        return                              # заполненное не перезаписывается (как прежде)
    fld, val = _ai_oos_handling(txt)
    if not fld:
        add_doubt(rep, OOS_HANDLING_FIELD, f"{fkko} «{txt[:80]}»", OOS_HANDLING_NOT_OP_DOUBT, src)
    elif not str(rec.get(fld) or "").strip():
        rec[fld] = val


_SITE_WASTE_STOP = {"отход", "отхо", "накоп", "нако", "види", "вид", "след", "врем", "ство"}


def _site_waste_rows(wastes_text: str, stage: str, oos_rows: list[dict]) -> list[dict]:
    """Отходы места накопления по его описанию из ООС → строки ООС той же
    стадии [{name, fkko, hazard_class}] — для Формы 2 кадастра СПб
    (reports/cadastre_spb читает wastes как список с кодами). Сопоставление
    детерминированное: каждая позиция описания («строительных отходов»,
    «лома чер. мет», «мусор от офисных и бытовых помещений…») — набор основ
    слов (первые 4 буквы, слова от 3 букв, без «отход»/«накопление»), все
    основы должны найтись в наименовании строки ООС; «ТКО» — строки группы
    7 3х (коммунальные). Не сопоставилось — пусто, не выдумываем."""
    if not wastes_text:
        return []
    rows = [r for r in oos_rows if isinstance(r, dict) and r.get("fkko")
            and (not stage or not r.get("stage") or r.get("stage") == stage)]
    out: list[dict] = []
    seen: set = set()
    for item in re.split(r"\s*;\s*", wastes_text):
        low = item.lower().replace("ё", "е")
        if not low:
            continue
        if re.fullmatch(r"\W*(тко|твердых\s+коммунальных\s+отходов)\W*", low):
            hits = [r for r in rows if str(r["fkko"]).startswith("73")]
        else:
            stems = []
            for w in re.findall(r"[а-я]{3,}", low):
                if w[:4] in _SITE_WASTE_STOP or w[:5] in _SITE_WASTE_STOP:
                    continue
                stems.append(w[:4])
            if not stems:
                continue
            hits = []
            for r in rows:
                words = re.findall(r"[а-я]{3,}", str(r.get("name") or "").lower().replace("ё", "е"))
                if all(any(rw.startswith(st[:len(rw)]) if len(rw) < len(st) else rw.startswith(st)
                           for rw in words) for st in stems):
                    hits.append(r)
        for r in hits:
            code = str(r["fkko"])
            if code in seen:
                continue
            seen.add(code)
            out.append({"name": str(r.get("name") or ""), "fkko": code,
                        "hazard_class": r.get("hazard_class") or (int(code[-1]) if code[-1] in "12345" else "")})
    return out


# код ФККО в написании fkko.fmt («7 23 102 02 39 4») внутри текста конфликта
# кодов (oos_tables._bind_site_wastes / code_conflicts) — кандидаты для ЗА-8
_FKKO_FMT_RX = re.compile(r"(?<!\d)\d \d{2} \d{3} \d{2} \d{2} \d(?!\d)")


def _merge_accumulation_sites(ctx: ReportContext, data: dict, src: str,
                              rep: ExtractionReport) -> int:
    """Места накопления отходов (МВНО) из ООС → extra.accumulation_sites
    [{number, name, description, kind, volume_m3, capacity_m3, capacity_t,
    count, wastes_text, wastes: [{name, fkko, hazard_class}], stage, page,
    src}] — только из проектной документации; дубль по (номер, описание) —
    пропуск, пустые поля существующей записи дописываются (этап 1, П4).

    Контракт записи — тот, что читает Форма 2 кадастра СПб
    (reports/cadastre_spb: description, capacity_t/capacity_m3, wastes со
    строками name/fkko/hazard_class); отходы места сопоставляются со
    строками ООС той же стадии (_site_waste_rows). Место без сопоставленных
    отходов получает waste_name «-»: иначе Форма 2 печатает описание места
    в графе «наименование отхода»; такие места — в сомнениях. МВНО стадии
    эксплуатации при стройплощадке (план П4) — не в базу, а в сомнения.

    Отход места, привязанный парсером к строке ООС с НЕРЕШЁННЫМ конфликтом
    кодов (К8: осадок мойки колёс — 7 23 101 01 39 4 в тексте против
    7 23 102 02 39 4 в табл. 7.5), идёт в базу с наименованием, но БЕЗ кода:
    {name, fkko: "", hazard_class (если у кандидатов один класс),
    fkko_candidates: [коды], conflict} — ничего не выдумываем, выбор за
    пользователем (В-006 п. 3, умолчание «показывать конфликт и просить
    выбор»; ЗА-8, закрытие волны A). Переключатель: extra.mvno_conflict_code
    = «table» — брать код строки таблицы без выбора (как до ЗА-8).

    Выбор доходит до места (ревью ЗА-8): строка без кода пересчитывается при
    КАЖДОМ приёме, и код проставляется, когда пользователь выбрал его в
    строке ООС этого отхода (карточка «в ООС разные коды» пишет выбор в
    extra.oos_wastes[idx].fkko; строка таблиц этого документа или ручная,
    код из кандидатов, не код таблицы — его парсер заводит сам), включена
    настройка «table» или конфликт в документе снят; иначе строка остаётся
    без кода, сомнение «код не выбран» повторяется в каждом отчёте приёма.
    Код протокола/паспорта в перечне площадки выбором не считается — это и
    есть конфликт В-006 п. 3.

    Х-15 (волна C, зона U1 → приём): метка выбора fkko_chosen в строке ООС
    (кнопка «Взять код …» карточки, _chosen_code) — явный выбор, В ТОМ ЧИСЛЕ
    кода таблицы: место, заведённое заново или ждущее выбора, получает
    выбранный код без повторного нажатия; метка главнее выбора «по коду
    строки» и настройки «table».

    ЗБ-78 (закрытие волны B): в базе, заведённой до ЗА-8, строка места уже
    несёт код таблицы (ЭКОДОК-9: МВНО № 3 — 7 23 102 02 39 4), а конфликт не
    решён — такой код молча не остаётся: выбран другой код — он доходит до
    места. Волна ЗП-7 (В-023 п. 9, умолчание подтверждено пользователем
    26.11.2026): выбора нет — код таблицы ОСТАЁТСЯ, сомнение «код … не
    подтверждён» повторяется при каждом приёме (настройка пустая или «keep»);
    снять код до выбора (строка без кода с кандидатами, прежнее умолчание
    ЗБ-78) — настройка extra.mvno_conflict_code = «clear». Явный выбор (метка)
    и настройка «table» — как прежде; свежий приём (место без кода) — без
    изменений: кандидаты и «код не выбран» (В-006 п. 3)."""
    items = [x for x in (data.get("accumulation_sites") or []) if isinstance(x, dict)]
    if not items:
        return 0
    kind, project = _doc_kind(src)
    if not (project or kind in ("oos", "pnoolr", "inventory_waste")):
        rep.rejected.append(Rejected("МВНО", f"{len(items)} мест",
                                     "места накопления берутся только из проектной "
                                     "документации (ООС/ПНООЛР/инвентаризация)", src))
        return 0
    if not isinstance(ctx.extra, dict):
        ctx.extra = {}
    store = ctx.extra.setdefault("accumulation_sites", [])
    oos_rows = [x for x in (ctx.extra.get("oos_wastes") or []) if isinstance(x, dict)]
    construction = any(str(x.get("stage") or "") == "строительство"
                       for x in (*items, *oos_rows, *[s for s in store if isinstance(s, dict)]))
    conflict_mode = str(ctx.extra.get("mvno_conflict_code") or "").strip().lower()
    take_table = conflict_mode == "table"
    # В-023 п. 9 (умолчание подтверждено пользователем 26.11.2026): код таблицы,
    # записанный в место прежним приёмом без выбора, ОСТАЁТСЯ, сомнение о
    # конфликте кодов повторяется при каждом приёме (настройка пустая или
    # «keep»); снять код до выбора (прежнее умолчание ЗБ-78) — настройка «clear»
    keep_old = conflict_mode in ("", "keep")
    cleared: dict[int, str] = {}               # id(строки места) → снятый код таблицы (ЗБ-78)
    from ecodoc.core import fkko as fkko_ref
    from ecodoc.parsers import oos_tables
    # таблицы ЭТОГО документа в oos_wastes: src «<файл> (таблицы)» при src
    # места «<файл> (МВНО)» (intake._oos_tables_pass)
    doc_base = re.sub(r"\s*\((?:МВНО|таблицы)\)\s*$", "", str(src or "")).strip().lower()

    def _candidates(conflict: str, code: str) -> list[str]:
        cands = list(dict.fromkeys(re.sub(r"\D", "", c) for c in _FKKO_FMT_RX.findall(conflict)))
        if code not in cands:
            cands.append(code)
        return cands

    def _in_tables(conflict: str, code: str) -> bool:
        """Код помечен в тексте конфликта как табличный («7 31 110 02 21 5
        (табл. 7.6, л. 64)», «в таблице 7 23 102 02 39 4»): две таблицы с
        разными кодами — строку с таким кодом заводит парсер, не пользователь."""
        f = re.escape(fkko_ref.fmt(code))
        return bool(re.search(f + r"\s*\(табл", conflict) or re.search(r"в таблице\s+" + f, conflict))

    def _user_choice(b: dict, cands: list[str], stage: str) -> tuple[str, str]:
        """Код, выбранный пользователем из кандидатов: строка ООС того же
        отхода (same_waste_name, та же стадия) с кодом из кандидатов, отличным
        от кода таблицы, из таблиц этого документа (карточка «в ООС разные
        коды» пишет выбор в extra.oos_wastes[idx].fkko; строку с кодом
        таблицы парсер заводит сам при каждом приёме — она выбором не
        считается) либо ручная строка без источника. ИИ-строка, таблицы
        другого тома, код из другой таблицы этого же документа, два разных
        подходящих кода — не выбор. Возвращает (код, откуда) либо ('', '').

        Х-15: метка выбора fkko_chosen в строке ООС этого отхода (кнопка
        «Взять код …» карточки, код из кандидатов, та же стадия) — явный
        выбор, в том числе кода таблицы и независимо от источника строки;
        раньше метка не читалась: выбор кода таблицы был неотличим от «не
        выбрано», и место, заведённое заново, снова ждало выбора. Метка
        главнее выбора «по коду строки»; две метки с разными кодами — не
        выбор."""
        table_code = str(b["fkko"])
        name = str(b.get("name") or "")
        conflict = str(b.get("conflict") or "")
        marked: list[tuple[str, str]] = []
        for r in oos_rows:
            rc = _chosen_code(r)
            if not rc or rc not in cands:
                continue
            if stage and r.get("stage") and str(r.get("stage")) != stage:
                continue
            if not _same_oos_waste(r.get("name"), name):
                continue
            marked.append((rc, str(r.get("name") or "")))
        codes = list(dict.fromkeys(c for c, _ in marked))
        if len(codes) > 1:
            return "", ""
        if codes:
            return codes[0], (f"выбор пользователя: код {fkko_ref.fmt(codes[0])} в строке ООС "
                              f"«{marked[0][1][:50]}» (метка выбора карточки «в ООС разные коды»)")
        found: list[tuple[str, str]] = []
        for r in oos_rows:
            rc = re.sub(r"\D", "", str(r.get("fkko") or ""))
            if rc == table_code or rc not in cands or _in_tables(conflict, rc):
                continue
            if stage and r.get("stage") and str(r.get("stage")) != stage:
                continue
            rsrc = str(r.get("src") or "").strip()
            if rsrc and not (rsrc.endswith("(таблицы)")
                             and rsrc[: -len("(таблицы)")].strip().lower() == doc_base):
                continue
            rname = str(r.get("name") or "")
            if not (oos_tables.same_waste_name(rname, name) or _name_key(rname) == _name_key(name)):
                continue
            found.append((rc, rname))
        codes = list(dict.fromkeys(c for c, _ in found))
        if len(codes) != 1:
            return "", ""
        return codes[0], (f"выбор пользователя: код {fkko_ref.fmt(codes[0])} в строке ООС "
                          f"«{found[0][1][:50]}» (карточка «в ООС разные коды» / перечень ООС)")

    def _resolve(b: dict, stage: str) -> tuple[str, str, list[str]]:
        """Код строки места по привязке парсера: (код, как решено, кандидаты);
        код пуст — конфликт кодов не решён, выбор за пользователем."""
        code = str(b["fkko"])
        conflict = str(b.get("conflict") or "")
        if not conflict:
            return code, "", []
        cands = _candidates(conflict, code)
        chosen, how = _user_choice(b, cands, stage)   # явный выбор главнее настройки
        if chosen:
            return chosen, how, cands
        if take_table:
            return code, "код таблицы — настройка extra.mvno_conflict_code = «table»", []
        return "", "", cands

    def _row(b: dict, code: str, cands: list[str]) -> dict:
        """Строка wastes места: с кодом — {name, fkko, hazard_class}; без кода —
        ещё fkko_candidates и conflict (класс — если у кандидатов он один)."""
        if code == str(b["fkko"]):
            hazard = b.get("hazard_class") or (int(code[-1]) if code[-1] in "12345" else "")
        else:
            hazard = int(code[-1]) if code and code[-1] in "12345" else (b.get("hazard_class") or "")
        row = {"name": str(b.get("name") or ""), "fkko": code, "hazard_class": hazard}
        if not code:
            classes = {c[-1] for c in cands if c[-1] in "12345"}
            row.update(fkko_candidates=cands, conflict=str(b.get("conflict") or ""),
                       hazard_class=int(classes.pop()) if len(classes) == 1 else "")
        return row

    def _bound_rows(it: dict, stage: str) -> tuple[list[dict], list[tuple], list[tuple]]:
        """Строки wastes по привязкам парсера (wastes_bound) → (строки, не
        решённые [(строка, привязка)], решённые выбором/настройкой [(строка,
        привязка, как)])."""
        rows: list[dict] = []
        pend: list[tuple] = []
        done: list[tuple] = []
        for b in it.get("wastes_bound") or []:
            if not (isinstance(b, dict) and b.get("fkko")):
                continue
            code, how, cands = _resolve(b, stage)
            row = _row(b, code, cands)
            rows.append(row)
            if not code:
                pend.append((row, b))
            elif how:
                done.append((row, b, how))
        return rows, pend, done

    def _resolve_pending(rec: dict, it: dict, stage: str) -> tuple[list[tuple], list[tuple]]:
        """Строки существующей записи места без кода до выбора (fkko '' +
        fkko_candidates) — пересчёт при каждом приёме (ревью ЗА-8): выбор
        пользователя, настройка «table» или снятый конфликт проставляют код;
        иначе строка остаётся без кода с кандидатами этого разбора. Привязки
        в этом разборе нет — строка как была, сомнение повторяется.

        ЗБ-78: строка места с кодом ТАБЛИЦЫ у отхода с нерешённым конфликтом
        кодов (база до ЗА-8: приём писал код таблицы без выбора) — код молча
        не остаётся: выбран другой код — он заменяет код места («было: …»);
        выбора нет — код остаётся с сомнением в каждом отчёте (В-023 п. 9,
        умолчание и «keep») либо, при настройке «clear», снимается и строка
        ждёт выбора (сомнение называет снятый код). Код таблицы, выбранный пользователем (метка) или взятый по
        настройке «table», не трогается; код не из таблицы (вписан руками) —
        тоже."""
        pend: list[tuple] = []
        done: list[tuple] = []
        bound = [b for b in (it.get("wastes_bound") or []) if isinstance(b, dict) and b.get("fkko")]
        for w in rec.get("wastes") or []:
            if not isinstance(w, dict):
                continue
            wc = re.sub(r"\D", "", str(w.get("fkko") or ""))
            if wc:
                b = next((x for x in bound if str(x["fkko"]) == wc and x.get("conflict")), None)
                if b is None:
                    continue
                code, how, cands = _resolve(b, stage)
                if code == wc:
                    continue                    # выбор пользователя / настройка «table»
                if not code and keep_old:
                    setting = (" (настройка extra.mvno_conflict_code = «keep»)"
                               if conflict_mode == "keep" else "")
                    rep.doubts.append(Rejected(
                        f"МВНО № {str(rec.get('number') or '') or '—'}",
                        f"{str(w.get('name') or '')[:60]} — код {fkko_ref.fmt(wc)} не подтверждён",
                        f"у отхода в ООС разные коды: {b['conflict']} — в месте остался код таблицы, "
                        f"записанный прежним приёмом без выбора{setting}; выберите код в "
                        "карточке «в ООС разные коды»", src))
                    continue
                new = _row(b, code, cands)
                w.clear()
                w.update(new)
                if code:
                    done.append((w, b, f"{how}; было: код таблицы {fkko_ref.fmt(wc)}"))
                else:
                    cleared[id(w)] = wc
                    pend.append((w, b))
                continue
            if not w.get("fkko_candidates"):
                continue
            old = [str(c) for c in w["fkko_candidates"]]
            b = next((x for x in bound if str(x["fkko"]) in old), None)
            if b is None:
                pend.append((w, None))
                continue
            code, how, cands = _resolve(b, stage)
            new = _row(b, code, cands)
            w.clear()
            w.update(new)
            if not code:
                pend.append((w, b))
            else:
                done.append((w, b, how or "конфликт кодов в ООС снят"))
        return pend, done

    def _pending_doubt(number: str, w: dict, b: dict | None) -> None:
        how = str((b or {}).get("how") or "")
        conflict = str(w.get("conflict") or "") or " / ".join(
            fkko_ref.fmt(c) for c in w.get("fkko_candidates") or [])
        was = cleared.get(id(w), "")
        rep.doubts.append(Rejected(
            f"МВНО № {number or '—'}", f"{str(w.get('name') or '')[:60]} — код не выбран",
            (f"код таблицы {fkko_ref.fmt(was)}, записанный прежним приёмом без выбора, с места снят "
             "(если он верен — выберите его в карточке «в ООС разные коды»); " if was else "")
            + ((("отход в описании места не назван — взят " if how.startswith("по тексту расчёта")
                 else "отход взят ") + how + "; ") if how else "")
            + f"у отхода в ООС разные коды: {conflict} — код в базу не взят, пока "
              "конфликт не решён (ничего не выдумываем; в Форме 2 кадастра графа кода "
              "пуста): выберите код — код в строке ООС этого отхода "
              "(extra.oos_wastes, карточка «в ООС разные коды») попадёт в место при "
              "следующем приёме; брать код таблицы без выбора — "
              "настройка extra.mvno_conflict_code = «table»", src))

    added = 0
    no_list: list[str] = []
    for it in items:
        number = str(it.get("number") or "").strip()
        name = str(it.get("name") or "").strip()
        if not number and not name:
            continue
        stage = str(it.get("stage") or "")
        if stage == "эксплуатация" and construction:
            rep.doubts.append(Rejected(
                f"МВНО № {number or '—'} (эксплуатация)", name[:80],
                "место накопления стадии эксплуатации при стройплощадке — подтвердите, "
                "нужно ли оно в базе (в Форму 2 кадастра и ПНООЛР не добавлено)", src))
            continue
        rec = next((x for x in store if isinstance(x, dict) and str(x.get("number") or "") == number
                    and str(x.get("name") or "")[:60] == name[:60]), None)
        wastes_text = str(it.get("wastes") or "")[:300]
        # К8 (волна A, B2): отходы, привязанные к месту парсером по тексту ООС
        # (oos_tables._bind_site_wastes: код/наименование строки в описании,
        # расчёт отхода от того же источника) главнее подбора по основам слов;
        # описание места остаётся текстом документа, как найдено — wastes_how;
        # привязка по расчёту и к строке с конфликтом кодов — в сомнения
        # (показать, не решать, В-006 п. 3)
        bound, pend, done = _bound_rows(it, stage)
        used_bound = False
        if rec is None:
            volume = str(it.get("volume_m3") or "")
            rec = {"number": number, "name": name[:300], "description": name[:300],
                   "kind": str(it.get("kind") or ""),
                   "volume_m3": volume, "capacity_m3": volume, "capacity_t": "",
                   "count": str(it.get("count") or ""),
                   "wastes_text": wastes_text,
                   "wastes": bound or _site_waste_rows(wastes_text, stage, oos_rows),
                   "stage": stage, "page": it.get("page") or 0, "src": src}
            used_bound = bool(bound)
            if not rec["wastes"]:
                rec["waste_name"] = "-"      # Форма 2: графа «наименование отхода» — прочерк
            store.append(rec)
            added += 1
            n_coded = sum(1 for w in rec["wastes"] if isinstance(w, dict) and w.get("fkko"))
            n_pending = len(rec["wastes"]) - n_coded
            rep.accepted.append(Accepted(
                f"МВНО № {number}", f"{rec['kind'] or 'место накопления'}"
                + (f" {rec['volume_m3']} м³" if rec["volume_m3"] else "")
                + (f" ×{rec['count']}" if rec["count"] else "")
                + (f": {wastes_text[:60]}" if wastes_text else "")
                + (f" → {n_coded} код." if n_coded else "")
                + (f" → {n_pending} отход. без кода (конфликт кодов ООС, выбор за пользователем)"
                   if n_pending else "")
                + (f" [{str(it.get('wastes_how') or '')[:90]}]" if bound else ""), src))
        else:
            for k in ("kind", "volume_m3", "count", "stage"):
                if it.get(k) and not rec.get(k):
                    rec[k] = str(it[k])
            if rec.get("volume_m3") and not rec.get("capacity_m3"):
                rec["capacity_m3"] = rec["volume_m3"]
            if wastes_text and not rec.get("wastes_text"):
                rec["wastes_text"] = wastes_text
            if not rec.get("wastes") and (bound or rec.get("wastes_text")):
                rec["wastes"] = bound or _site_waste_rows(rec["wastes_text"], stage, oos_rows)
                used_bound = bool(bound)
                if rec["wastes"]:
                    rec.pop("waste_name", None)
            else:
                # ЗА-8 (ревью): строки без кода до выбора — пересчёт при каждом
                # приёме, выбор/настройка/снятый конфликт доходят до места
                pend, done = _resolve_pending(rec, it, stage)
        if used_bound:
            rec["wastes_how"] = str(it.get("wastes_how") or "")
            all_bound = [b for b in (it.get("wastes_bound") or []) if isinstance(b, dict) and b.get("fkko")]
            quiet = {id(b) for _, b in pend if b is not None} | {id(b) for _, b, _ in done}
            for value, reason in oos_tables.site_binding_notes(
                    {"wastes_bound": [b for b in all_bound if id(b) not in quiet]}):
                rep.doubts.append(Rejected(f"МВНО № {number or '—'}", value, reason, src))
        for w, b, how in done:
            # код таблицы по настройке — сомнение парсера «в базу взят код таблицы»
            # (так и есть); выбор пользователя / снятый конфликт — сомнение только о
            # привязке по тексту расчёта (если она такая), с кодом, что ушёл в базу
            note = b if (how.startswith("код таблицы") or not b.get("conflict")) \
                else dict(b, fkko=w["fkko"], conflict="")
            for value, reason in oos_tables.site_binding_notes({"wastes_bound": [note]}):
                rep.doubts.append(Rejected(f"МВНО № {number or '—'}", value, reason, src))
            rep.accepted.append(Accepted(
                f"МВНО № {number or '—'}",
                f"{str(w.get('name') or '')[:60]} → {fkko_ref.fmt(w['fkko'])} — {how}", src))
        for w, b in pend:
            _pending_doubt(number, w, b)
        if not rec.get("wastes"):
            no_list.append(number or "—")
    if no_list:
        rep.doubts.append(Rejected(
            "МВНО без перечня отходов", "№ " + ", ".join(dict.fromkeys(no_list)),
            "отходы места не сопоставились со строками ООС той же стадии — Форма 2 "
            "кадастра напечатает место без наименований/кодов, дополните перечень вручную", src))
    return added


def _verified_water(data: dict, quotes: dict, doc, span, chunk: str, src: str,
                    rep: ExtractionReport) -> dict:
    """Вне схемы ответа модель иногда добавляет water и собственные «доказательства».

    Значения сверяем с текстовым разбором этих листов, цитаты и номера
    листов берём только от него. Отсутствие сведений не означает «сброса нет».
    """
    from ecodoc.parsers import oos_water
    proposed = data.get("water")
    if not isinstance(proposed, dict):
        return {}
    pages = list(getattr(doc, "pages", None) or [chunk])
    start, end = span
    relevant = pages[start - 1:end]
    if len(relevant) == 1:          # страница длиннее окна модели
        relevant = [chunk]
    found = oos_water.extract(ExtractedDoc(doc.path, chunk, relevant, "text"))
    verified = {}
    for key in oos_water.FIELDS:
        value = proposed.get(key)
        if value in ("", None):
            continue
        problem = quote_unverified(quotes, "water." + key)
        if not problem and type(value) is type(found.get(key)) and found[key] == value:
            verified[key] = value
        else:
            add_doubt(rep, "water." + key, str(value)[:120],
                      problem or "водное решение не подтверждено разбором текста листа — сверьте с проектом",
                      src)
    if verified:
        verified["evidence"] = [dict(e, page=start + e["page"] - 1)
                                for e in found["evidence"] if e["field"] in verified]
    return verified


def _merge_water(ctx: ReportContext, data: dict, src: str, rep: ExtractionReport) -> int:
    """Водный раздел ООС → extra.water {supply, recycled, wheel_wash,
    wheel_wash_note, sanitary, storm, discharge_to_water_bodies,
    intake_from_water_bodies, evidence[], src}: заполняются пустые поля
    (текстовый разбор идёт раньше ИИ и главнее); чего в документе нет —
    остаётся пустым (этап 1, П12). Второй документ с другим значением
    (два тома ООС завода): расхождение — в rep.conflicts, не молча;
    утверждение перекрывает отрицание (False → True) с сомнением, строка-
    уточнение («биотуалеты» → «биотуалеты с вывозом стоков») дописывается
    без конфликта; свободный текст (storm, wheel_wash_note) не сравнивается.
    Возвращает число заполненных полей."""
    w = data.get("water")
    if not isinstance(w, dict):
        return 0
    from ecodoc.parsers import oos_water
    kind, project = _doc_kind(src)
    if not (project or kind in ("oos", "pnoolr")):
        if oos_water.has_data(w):
            rep.rejected.append(Rejected("водный раздел", src, "водные решения площадки берутся "
                                         "только из проектной документации (ООС)", src))
        return 0
    if not isinstance(ctx.extra, dict):
        ctx.extra = {}
    store = ctx.extra.get("water")
    if not isinstance(store, dict):
        store = oos_water.empty()
        ctx.extra["water"] = store
    filled = 0
    old_src = store.get("src") or "другой документ"

    def _label(x) -> str:
        return "да" if x is True else ("нет" if x is False else str(x))

    for k in oos_water.FIELDS:
        v = w.get(k)
        cur = store.get(k)
        if v in (None, ""):
            continue
        if cur in (None, ""):
            store[k] = v
            filled += 1
            continue
        if v == cur or k in ("storm", "wheel_wash_note"):
            continue
        if isinstance(v, str) and isinstance(cur, str):
            if v.lower().startswith(cur.lower()):
                store[k] = v                      # уточнение, не противоречие
                continue
            if cur.lower().startswith(v.lower()):
                continue
        rep.conflicts.append(Conflict(f"water.{k}", _label(cur), _label(v), src))
        if cur is False and v is True:
            store[k] = True
            if k == "wheel_wash" and not store.get("wheel_wash_note") and w.get("wheel_wash_note"):
                store["wheel_wash_note"] = w["wheel_wash_note"]
            rep.doubts.append(Rejected(
                f"водный раздел: {k}", "да",
                f"утверждение из {src} перекрыло отрицание из {old_src} — проверьте, "
                "об одном ли объекте речь (конфликт показан в «Проверке данных»)", src))
    ev = store.setdefault("evidence", [])
    for e in w.get("evidence") or []:
        if isinstance(e, dict):
            e = dict(e)
            e.setdefault("src", src)
            if e not in ev:
                ev.append(e)
    if filled:
        store["src"] = store.get("src") or src
        rep.accepted.append(Accepted("водный раздел → extra.water",
                                     "; ".join(oos_water.render_lines(w, src))[:200].replace("  ✓ ", ""),
                                     src))
    return filled


def _contract_label(number: str, date: str) -> str:
    """«№ ХХХ-00/00 от 15.09.2026» — реквизиты договора для ПНООЛР (раздел 7)."""
    parts = []
    if number:
        parts.append(f"№ {number}")
    if date:
        parts.append(f"от {date}")
    return " ".join(parts)


def _merge_waste_contracts(ctx: ReportContext, data: dict, src: str,
                           rep: ExtractionReport) -> int:
    """Договоры с перевозчиком/приёмщиком отходов → extra.waste_contracts
    [{number, date, counterparty, inn, customer, customer_inn, subject,
    license, groro, role, term, receiver, contract, src}] (этап 1, П16).
    receiver/contract/term — контракт, который читает ПНООЛР
    (development/pnoolr._contract: получатель, «№ … от …», срок) — иначе
    договор в разделе 7 не находится. Дубль по (номер, контрагент)
    дописывает пустые поля. Контрагент — наша же организация (ИНН или
    наименование) — отказ: мы подрядчик по чужому договору, а не перевозчик.
    Заказчик по договору не наша организация (ИНН или наименование другие)
    — запись принимается с сомнением: это договор перевозчика с полигоном
    («Полигон-1» ↔ «Перевозчик-1»), а не наш. Нет срока действия — сомнение
    (в ПНООЛР графа срока будет «н/д»)."""
    items = [x for x in (data.get("waste_contracts") or []) if isinstance(x, dict)]
    if not items:
        return 0
    if not isinstance(ctx.extra, dict):
        ctx.extra = {}
    store = ctx.extra.setdefault("waste_contracts", [])
    our_inn = re.sub(r"\D", "", str(getattr(ctx.organization, "inn", "") or ""))
    our_names = {_org_key(getattr(ctx.organization, n, "")) for n in ("name", "short_name")} - {""}
    added = 0
    for it in items:
        number = str(it.get("number") or "").strip()
        cp = str(it.get("counterparty") or "").strip()
        if not number and not cp:
            rep.rejected.append(Rejected("договор на отходы", src, "ни номера, ни контрагента", src))
            continue
        cp_inn = re.sub(r"\D", "", str(it.get("inn") or ""))
        if (cp_inn and our_inn and cp_inn == our_inn) or (cp and _org_key(cp) in our_names):
            rep.rejected.append(Rejected(
                f"договор на отходы № {number or '—'}", cp,
                f"контрагент — наша организация ({cp}" + (f", ИНН {cp_inn}" if cp_inn else "")
                + "): это не договор с перевозчиком/приёмщиком отходов", src))
            continue
        key = (number.lower(), _org_key(cp))
        rec = next((x for x in store if isinstance(x, dict)
                    and (str(x.get("number") or "").lower(), _org_key(x.get("counterparty"))) == key), None)
        if rec is None:
            rec = {k: str(it.get(k) or "").strip() for k in
                   ("number", "date", "counterparty", "inn", "customer", "customer_inn",
                    "subject", "license", "groro", "role", "term")}
            rec["src"] = src
            rec["receiver"] = rec["counterparty"]
            rec["contract"] = _contract_label(rec["number"], rec["date"])
            store.append(rec)
            added += 1
            rep.accepted.append(Accepted(
                f"договор на отходы № {number or '—'}",
                f"{cp or '—'}" + (f", {rec['role']}" if rec["role"] else "")
                + (f", лицензия {rec['license']}" if rec["license"] else "")
                + (f", срок {rec['term']}" if rec["term"] else ""), src))
            if not rec["term"]:
                rep.doubts.append(Rejected(
                    f"договор на отходы № {number or '—'}", cp or "—",
                    "срок действия договора в тексте не найден — в ПНООЛР (раздел 7) "
                    "графа срока будет «н/д», укажите срок вручную", src))
        else:
            for k in ("date", "inn", "customer", "customer_inn", "subject", "license", "groro",
                      "role", "term"):
                if it.get(k) and not rec.get(k):
                    rec[k] = str(it[k]).strip()
            rec["receiver"] = rec.get("receiver") or rec.get("counterparty", "")
            rec["contract"] = _contract_label(rec.get("number", ""), rec.get("date", ""))
        cust_inn = re.sub(r"\D", "", str(it.get("customer_inn") or ""))
        cust = _org_key(it.get("customer"))
        foreign = ""
        if cust_inn and our_inn and cust_inn != our_inn:
            foreign = f"заказчик по договору — {it.get('customer')} (ИНН {cust_inn}), не наша организация"
        elif cust and our_names and cust not in our_names and not cust_inn:
            foreign = f"заказчик по договору — {it.get('customer')}, не наша организация (по наименованию)"
        if foreign:
            rec["foreign_customer"] = foreign
            add_doubt(rep, f"договор на отходы № {number or '—'}", cp,
                      foreign + " — договор перевозчика/полигона между собой; наши отходы по нему "
                      "идут через перевозчика, проверьте", src)
    return added


def _org_key(name) -> str:
    """Ключ сравнения организаций: без ОПФ, кавычек, регистра и пробелов."""
    s = str(name or "").lower().replace("ё", "е")
    s = re.sub(r"общество\s+с\s+ограниченной\s+ответственностью|закрытое\s+акционерное\s+общество|"
               r"акционерное\s+общество|индивидуальный\s+предприниматель|\b(ооо|зао|оао|пао|ао|ип)\b",
               " ", s)
    return re.sub(r"[^а-яa-z0-9]+", "", s)


def oos_other_stage(ctx: ReportContext, fkko: str) -> str:
    """Стадия, в которой код есть в перечне ООС (extra.oos_wastes), если это
    НЕ отчётная стадия площадки; пусто — код отчётной стадии, код в обеих
    стадиях (ТКО 7 33 100 01 72 4), решение «add» уже принято, в ООС кода нет
    или стадия площадки не выводится.

    Отчётная стадия — sanitize_sources.site_stage(ctx); если она не задана и
    не выводится, а в ООС есть строительные строки, отчётной считается
    стройка (так же _merge_oos_wastes заводит в перечень только строительные
    строки, эксплуатационные ждут решения). Площадка с ООС одной стадии
    эксплуатации (завод, котельная) ограничений не получает.

    Пустая site_stage у объекта НА УЧЁТЕ (код НВОС), при учётных источниках
    или у «реконструкции?» (ambiguous_construction) означает «фильтр стадий
    не применяется» (К1 РЕВЬЮ_OPUS, stage_reason), а не «стадия неизвестна»:
    запасная стройка тогда не выводится — завод с ООС реконструкции цеха
    (обе стадии) + ПНООЛР заводит эксплуатационные отходы как прежде
    (ревью пачки 5, второй заход)."""
    from ecodoc.core import sanitize_sources as ss
    code = re.sub(r"\D", "", str(fkko or ""))
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    rows = [x for x in (extra.get("oos_wastes") or []) if isinstance(x, dict)]
    mine = [x for x in rows if x.get("fkko") == code]
    if not mine or any(str(x.get("decision") or "") == "add" for x in mine):
        return ""
    site = ss.site_stage(ctx)
    if site == ss.STAGE_ALL:
        return ""
    if not site:
        # stage_reason непуст ровно тогда, когда пустая стадия — осознанное
        # «без фильтра» (объект на учёте, учётные источники, реконструкция?)
        if ss.stage_reason(ctx):
            return ""
        if not any(x.get("stage") == "строительство" for x in rows):
            return ""
        site = "строительство"
    stages = {str(x.get("stage") or "") for x in mine}
    if site in stages:
        return ""
    return next(iter(sorted(stages)))


def oos_norm_for(ctx: ReportContext, fkko: str) -> dict | None:
    """Норматив из ООС по коду: строительство главнее эксплуатации."""
    code = re.sub(r"\D", "", str(fkko or ""))
    rows = [x for x in (ctx.extra.get("oos_wastes") or []) if isinstance(x, dict)
            and x.get("fkko") == code] if isinstance(ctx.extra, dict) else []
    rows.sort(key=lambda x: 0 if x.get("stage") == "строительство" else 1)
    return rows[0] if rows else None


_OBJ_EXTRA = ("cadastral", "permit_number", "permit_date", "permit_valid_until", "developer")
# ЗП3-2: факты РНС — проектный документ (ООС, ПОС, проект) их объекту с кодом не
# пишет никогда (срок действия РНС — тот же факт РНС, что номер и дата)
_PROJECT_NEVER_OBJ = ("developer", "permit_number", "permit_date", "permit_valid_until")
_OBJ_FIELD_HUMAN = {"developer": "застройщик", "permit_number": "№ разрешения на строительство",
                    "permit_date": "дата разрешения на строительство",
                    "permit_valid_until": "срок действия разрешения на строительство",
                    "cadastral": "кадастровый номер", "address": "адрес"}
# настоящий адрес площадки в записи РНС/свидетельства: улица, населённый пункт,
# дом («В водоохранной зоне реки» — не адрес). Ревью ЗП3-2: и сельский адрес
# другого региона — область/край, район, село, деревня, посёлок, массив, СНТ,
# километр дороги («Пермский район, с. Лобаново», «дер. Кондратово», «массив
# Кондратово»): без них РНС другой площадки вливалась в завод (снова Х-72).
# «с.», «п.» — только перед названием с заглавной («с. Лобаново», не «с. 12»);
# «район» — только с названием района («Пермский район»; «в районе станции» — не адрес)
_REAL_ADDR_RX = re.compile(
    r"(?<![а-яa-z])(?:ул\.|улиц|пр\.|просп|наб\.|набережн|шоссе|пер\.|переул|бульв|г\.|пос\.|д\.|"
    r"обл\.|област|кра[йяю](?![а-яa-z])|р-н|[а-я]+(?:ск|цк)(?:ий|ого|ом|ой)\s+(?:муниципальн\w+\s+)?"
    r"(?:район|округ)|(?:с|п)\.\s*(?-i:[А-ЯЁ])|село(?![а-яa-z])|дер\.|деревн|посел|пгт|массив|уч\.|"
    r"мкр|тер\.|снт(?![а-яa-z])|км\s*\d)|\d\s*-?\s*(?:й\s+)?км(?![а-яa-z])", re.I)


def _real_site_address(addr) -> bool:
    """Адрес записи — настоящий адрес площадки (номер дома/участка, улица или
    населённый пункт), а не описание места (ЗП3-2).

    Одно правило с признаком объекта-фантома (точечная правка зоны B11, ЗП-3,
    ревью р1): core/sanitize_records.real_site_address — та же регулярка
    _REAL_ADDR_RX плюс адреса ФНС/ФИАС без точек и других регионов
    («г Екатеринбург, ул Ленина», «Москва, Тверская 5»); здешняя копия
    _REAL_ADDR_RX больше не используется."""
    from ecodoc.core.sanitize_records import real_site_address
    return real_site_address(addr)


_CADASTRAL_RE = re.compile(r"^\d{2}:\d{2}:\d{6,7}:\d+$")
# номер разрешения на строительство: «78-000-0000-2026», «RU78-000-0000-2025»
# (регион-орган-порядковый-год). Шифры проектов («00/ХХ-00-ООС.ТЧ»), номера
# ГПЗУ и прочее — не РНС (объект А: шифр тома попал в permit_number)
#
# Форматы регионов разные: «77-171000-018983-2020» и «77-08-012839-2025»
# (Москва), «RU50-11-10349-2018» (МО), «47-RU47504307-176-2020» (ЛО) —
# группы цифр (с «RU» перед регионом/органом) и год в конце; жёсткая длина
# групп отвергала настоящие номера (ревью пачки 4). Хвост «от дд.мм.гггг» —
# дата выдачи, не часть номера.
_PERMIT_RE = re.compile(r"^(?:RU)?\d{2}(?:-(?:RU)?\d{2,8}){1,3}-(?:19|20)\d{2}$", re.I)
_PERMIT_DATE_TAIL_RE = re.compile(r"\s*(?:от|выдан\w*)\s*(\d{1,2}\.\d{2}\.\d{4})\s*(?:г\.?|года)?\s*$", re.I)


def permit_number_split(value) -> tuple[str, str, str]:
    """(номер РНС, дата из хвоста «от дд.мм.гггг», причина отказа):
    «№78-000-0000-2025 от 10.12.2025» → («78-000-0000-2025», «10.12.2025», '');
    «00/ХХ-00-ООС.ТЧ» → ('', '', 'не похоже на …')."""
    s = str(value or "").strip()
    if not s:
        return "", "", ""
    date = ""
    m = _PERMIT_DATE_TAIL_RE.search(s)
    if m:
        date, s = m.group(1), s[:m.start()].strip()
    norm = re.sub(r"^(?:№|no\.?|n)\s*", "", s, flags=re.I)
    norm = re.sub(r"\s+", "", norm)
    if _PERMIT_RE.match(norm):
        return re.sub(r"ru", "RU", norm, flags=re.I), date, ""
    return "", date, ("не похоже на номер разрешения на строительство (ожидается "
                      "NN-NNN-NNNN-ГГГГ, например 47-000-0000-2026 или "
                      "77-171000-018983-2020) — вероятно, шифр проекта, ГПЗУ или "
                      "другой документ; впишите номер РНС вручную")


def permit_number_problem(value) -> tuple[str, str]:
    """(нормализованный номер РНС, причина отказа) — см. permit_number_split."""
    number, _date, prob = permit_number_split(value)
    return number, prob


_TEXT_FIELDS_KEY = "object_text_fields"
_NO_CODE_KEY = ""          # ключ замков объекта без кода НВОС (один на площадку)


def _lock_key(obj) -> str:
    """Ключ замков объекта: код НВОС; объект без кода — пустой ключ."""
    if obj is None:
        return _NO_CODE_KEY
    if isinstance(obj, str):
        return obj.strip()
    return str(getattr(obj, "code", "") or "").strip()


def _text_locks(ctx, create: bool = False) -> dict | None:
    extra = getattr(ctx, "extra", None)
    if not isinstance(extra, dict):
        if not create:
            return None
        ctx.extra = extra = {}
    locks = extra.get(_TEXT_FIELDS_KEY)
    if not isinstance(locks, dict):
        if not create:
            return None
        locks = {}
        extra[_TEXT_FIELDS_KEY] = locks
    return locks


def text_field_lock(ctx, attr: str, obj=None) -> dict | None:
    """Пометка «поле объекта заполнено детерминированным парсером текста»
    ({src, kind}) — этап 1: поля РНС (parsers/permit_extract) и выписки
    НВОС (parsers/nvos_extract) главнее ИИ-пересказа того же документа:
    ИИ такое поле не переписывает, только дополняет пустые.

    Замки хранятся ПО ОБЪЕКТУ: extra.object_text_fields = {код объекта (""
    — объект без кода): {поле: {src, kind}}} — у завода с выпиской на каждый
    объект вторая выписка свободно пишет имя своего объекта (ревью второго
    захода, A1-3). Старый плоский вид {поле: {src, kind}} читается как замок
    любого объекта."""
    locks = _text_locks(ctx)
    if not locks:
        return None
    key = _lock_key(obj)
    per = locks.get(key)
    if not isinstance(per, dict) and key and isinstance(locks.get(_NO_CODE_KEY), dict) \
            and not any(not str(getattr(o, "code", "") or "").strip()
                        for o in (getattr(ctx, "objects", None) or [])):
        # объект без кода влился в этот (вне _merge_objects) — его замки наши
        per = locks.get(_NO_CODE_KEY)
    if isinstance(per, dict):
        rec = per.get(attr)
        if isinstance(rec, dict) and "kind" in rec:
            return rec
    rec = locks.get(attr)                  # старый плоский вид
    if isinstance(rec, dict) and isinstance(rec.get("kind"), str):
        return rec
    return None


def lock_text_field(ctx, attr: str, src: str, kind: str, obj=None) -> None:
    locks = _text_locks(ctx, create=True)
    key = _lock_key(obj)
    per = locks.get(key)
    if not isinstance(per, dict):
        per = {}
        locks[key] = per
    per[attr] = {"src": str(src or ""), "kind": str(kind or "")}


def rekey_text_locks(ctx, old_key: str, new_key: str) -> None:
    """Объект без кода получил код (выписка после РНС) или влился в объект с
    кодом — его замки переезжают на новый ключ (пустые поля не перетираются)."""
    locks = _text_locks(ctx)
    if not locks or old_key == new_key or not isinstance(locks.get(old_key), dict):
        return
    moved = locks.pop(old_key)
    dst = locks.get(new_key)
    if not isinstance(dst, dict):
        locks[new_key] = moved
        return
    for attr, rec in moved.items():
        dst.setdefault(attr, rec)


def _move_orphan_locks(ctx, into) -> None:
    """Замки объекта без кода, которого больше нет (влился в объект с кодом),
    переезжают на этот объект."""
    locks = _text_locks(ctx)
    if not locks or _NO_CODE_KEY not in locks:
        return
    if any(not str(getattr(o, "code", "") or "").strip() for o in ctx.objects):
        return
    rekey_text_locks(ctx, _NO_CODE_KEY, _lock_key(into))


# номер дома/участка в адресе: «д. 5», «дом 40 литера А», «земельный участок
# 100», «уч. 100», «з/у 12», «владение 7» — первое число после метки; без
# метки — число сразу после улицы через запятую («Речная наб., 5»,
# «ул. Баумана, 7»); иначе («Речная набережная (строительная площадка
# объекта)») номера нет — решают слова адреса (ЗА-3)
_HOUSE_NO_RX = re.compile(r"(?<![а-яa-z])(?:д|дом|уч|участок|з/у|вл|владение)\.?\s*№?\s*(\d+)", re.I)
_HOUSE_NO_AFTER_STREET_RX = re.compile(
    r"(?<![а-яa-z])(?:ул|улица|наб|набережная|пр|пр-кт|просп|проспект|пер|переулок|ш|шоссе|пл|площадь|"
    r"б-р|бульвар|проезд|линия|аллея|тупик|дорога|тракт)\.?(?:\s+[^,\d]*?)?\s*,\s*(\d{1,4})(?!\d)", re.I)


def _merge_unregistered_object(ctx: ReportContext, o: dict, src: str,
                               rep: ExtractionReport, kind: str | None = None) -> None:
    """Объект БЕЗ кода НВОС (стройплощадка до постановки на учёт): сведения
    из разрешения на строительство / свидетельства / проекта. Раньше такой
    объект не создавался вовсе, и документы печатали «[требуется: адрес]»
    (сквозная проверка, 19.09.2026). Не больше одного такого объекта на
    площадку; если есть объект с кодом — дополняем его пустые поля.

    kind — вид документа, если он известен вызывающему (детерминированный
    парсер РНС/выписки определил его по тексту); иначе — по имени файла
    (ИИ). Отказ по замку текстового поля называет источник: второй РНС/
    выписка из парсера или ИИ-пересказ."""
    by_parser = bool(kind)
    if kind:
        try:
            from ecodoc.intake.classify import PROJECT_KINDS
            project = kind in PROJECT_KINDS
        except Exception:
            project = False
    else:
        kind, project = _doc_kind(src)
    name = str(o.get("name") or "").strip()
    cad = str(o.get("cadastral") or "").strip()
    code_raw = str(o.get("code") or "").strip()
    what = name or cad or code_raw or str(o.get("address") or "").strip()
    if kind not in ("permit", "nvos_cert") and not project:
        # протоколы/акты/договоры объект не задают — отказ виден в отчёте
        # приёма, а не молчаливый (ревью Opus В10); запись с мусорным кодом
        # _merge_objects уже отклонил — второй раз не пишем
        if not code_raw or _CADASTRAL_RE.match(code_raw):
            rep.rejected.append(Rejected("objects[] (без кода НВОС)", what[:120] or "—",
                                         "объект без кода НВОС берётся только из разрешения на "
                                         "строительство, свидетельства или проекта — "
                                         f"не из документа вида «{_kind_ru(kind)}»", src))
        return
    if not cad and _CADASTRAL_RE.match(code_raw):
        cad = code_raw                          # модель положила кадастр в code
    if cad and not _CADASTRAL_RE.match(cad):
        cad = ""
    if not (name or cad):
        rep.rejected.append(Rejected("objects[] (без кода НВОС)", what[:120] or "—",
                                     "нет ни наименования, ни кадастрового номера", src))
        return
    # цель — по площадке, а не «первый объект с кодом» (волна ЗБ, зона B11,
    # ЗБ-96, второй заход): свой объект записи (тот же кадастр/№ РНС, сначала
    # без кода), затем объект без кода, затем объект с кодом — кроме признака
    # другой площадки (тогда объект без кода заводится рядом, сомнение видно).
    # Раньше пересказ РНС и повторный приём РНС клали кадастр/№ РНС стройки в
    # объект завода мимо объекта без кода, слияние затем удаляло стройку
    from ecodoc.core.sanitize_records import code_site_problem, unregistered_record_target
    from ecodoc.core.sanitize_sources import source_label
    _org = getattr(ctx, "organization", None)
    _org_name = " ".join(str(getattr(_org, a, "") or "") for a in ("name", "short_name"))
    _addr = str(o.get("address") or "").strip()
    _permit_no = permit_number_split(o.get("permit_number"))[0]
    # проектный документ (ООС, ПОС, проект НДВ, проект — метка source_label не
    # пуста; тот же признак, что candidate_is_project): РНС/свидетельство — нет
    proj_doc = kind not in ("permit", "nvos_cert") and bool(source_label(kind, project, src))
    site_unknown = False                    # «не узнан» без признака — цель с кодом
    target, other_site = unregistered_record_target(
        ctx.objects, name, _addr, cad, _permit_no, _org_name)
    if target is not None and str(getattr(target, "code", "") or "").strip() \
            and not (cad and str(getattr(target, "cadastral", "") or "").strip() == cad) \
            and not (_permit_no and str(getattr(target, "permit_number", "") or "").strip() == _permit_no):
        # ПЛ-206 (Х-72, передача ЗБ-1 от зоны B11): прямой порядок (сначала завод
        # с кодом и адресом, затем РНС стройки на другой улице) — то же правило,
        # что в обратном (_merge_objects: code_site_problem): сравнимые сведения
        # есть у обеих сторон (адреса либо кадастровые номера), а признака одной
        # площадки нет — сведения РНС идут в отдельный объект без кода, пустые
        # поля завода (кадастр, № и даты РНС, застройщик) не дописываются.
        # Сравнить нечем (у объекта с кодом нет ни адреса, ни кадастра; у записи
        # нет адреса) — как раньше: объект с кодом дополняется (объект Б: код из
        # письма, затем РНС). Адрес-подстановка площадки (extra.site_address, на
        # проверке — юридический адрес из акта) — не сведения об объекте, не сравнивается
        from types import SimpleNamespace
        from ecodoc.core.sanitize_records import other_site_evidence
        from ecodoc.core.workspace import is_preliminary_address
        t_addr = "" if is_preliminary_address(ctx, target) else str(getattr(target, "address", "") or "")
        probe = SimpleNamespace(code="", name=name, address=_addr, cadastral=cad)
        why = code_site_problem(probe, str(target.code), str(getattr(target, "name", "") or ""),
                                t_addr, str(getattr(target, "cadastral", "") or ""), _org_name)
        if why:
            # ЗП3-2 (регрессия ПЛ-206 приёмки ЗП-1): «не узнан» сам по себе — не
            # признак другой площадки. Отдельный объект без кода рядом с объектом
            # с кодом — только при положительном признаке: другой кадастр / та же
            # улица с другим домом (other_site_evidence) либо РНС/свидетельство с
            # настоящим адресом (Х-72: завод «ул. Заводская, д. 15» и РНС стройки на
            # Речной наб., уч. 100). Иначе — объект с кодом: ИИ-пересказ
            # тома ООС («Проектируемое здание», «В водоохранной зоне реки»)
            # заводил фантом, за ним шли застройщик и дата проектной стадии —
            # второй блок программы ПЭК, ЧЕРНОВИК заявки НВОС, «2 площадки»
            t_cad = str(getattr(target, "cadastral", "") or "").strip()
            evidence = other_site_evidence(
                SimpleNamespace(code=str(target.code), name=str(getattr(target, "name", "") or ""),
                                address=t_addr, cadastral=t_cad),
                probe)
            # РНС/свидетельство: признак своей площадки — и годный кадастровый
            # номер записи при пустом/другом кадастре объекта с кодом (ревью
            # ЗП3-2: РНС склада «с. Лобаново», кадастр 59:32:… — кадастр, № РНС и
            # застройщик стройки уходили в завод «ул. Ленина, д. 5»)
            if evidence or (kind in ("permit", "nvos_cert")
                            and (_real_site_address(_addr) or (cad and t_cad != cad))):
                target, other_site = None, evidence or why
            else:
                site_unknown = True
                src_what = ("проектного документа" if proj_doc else
                            "РНС/свидетельства (адрес записи — не адрес площадки)"
                            if kind in ("permit", "nvos_cert") else "документа")
                # add_doubt: та же запись из нескольких фрагментов документа — одна строка
                add_doubt(rep, f"объект (без кода НВОС) «{(name or cad or _addr)[:70]}»",
                          f"отнесено к объекту {target.code}",
                          f"сведения об объекте из {src_what} отнесены к объекту {target.code}: признака "
                          "другой площадки нет (площадка документа не узнана: не совпали ни кадастр, ни адрес, "
                          "ни наименование); если это другая площадка — заведите её вручную (вкладка ОБЪЕКТ)",
                          src)
    if target is None:
        target = NVOSObject(code="", status="подлежит постановке на учёт")
        ctx.objects.append(target)
        rep.accepted.append(Accepted("объект (без кода НВОС)", name or cad, src))
        if other_site:
            near = next((x.code for x in ctx.objects if x.code), "")
            rep.doubts.append(Rejected(f"объект (без кода НВОС) «{(name or cad)[:70]}»",
                                       f"рядом с объектом {near}", other_site, src))
    vals = {"name": name, "address": str(o.get("address") or "").strip(), "cadastral": cad}
    # разрешение на строительство главнее проекта: его поля перезаписывают проектные
    for attr in _OBJ_EXTRA[1:]:
        vals[attr] = str(o.get(attr) or "").strip()
    permit, pdate, prob = permit_number_split(vals.get("permit_number"))
    if prob:
        rep.doubts.append(Rejected("объект.permit_number", vals["permit_number"][:80], prob, src))
    vals["permit_number"] = permit
    if pdate and not vals.get("permit_date"):
        vals["permit_date"] = pdate            # «№ … от 10.12.2025» — дата из хвоста номера
    from ecodoc.core.workspace import (PRELIMINARY_ADDRESS_SOURCE, note_object_field,
                                       object_field_origin, same_object_value)
    who = f"объект {target.code}" if target.code else "объект"
    rns_unknown = bool(target.code) and site_unknown and kind in ("permit", "nvos_cert")
    if target.code and (proj_doc or rns_unknown):
        # ЗП3-2, п. 2: поля объекта с кодом, которые проектный документ не пишет.
        # Застройщик, № и даты РНС — факты РНС, не проекта (объект Б: в томе ООС
        # застройщик проектной стадии «ООО "Застройщик-1"» 29.06.2023, у
        # объекта — «Застройщик-2» и 10.12.2025) — НИКОГДА, при любом исходе
        # сравнения площадок; кадастр и адрес — только при «узнан» / «сравнить
        # нечем» (как раньше), при «не узнан» без признака — нет. Пустое поле —
        # сомнение, занятое с другим значением — расхождение.
        # Ревью ЗП3-2: РНС/свидетельство, площадка которого не узнана (адрес
        # записи — описание места, кадастра нет), тоже не пишет объекту с кодом
        # ни кадастр и адрес, ни № и даты РНС, ни застройщика — чья это площадка,
        # не известно (Х-72: факты РНС стройки в объекте завода)
        if rns_unknown:
            closed = ("cadastral", "address") + _PROJECT_NEVER_OBJ
        else:
            closed = _PROJECT_NEVER_OBJ + (("cadastral", "address") if site_unknown else ())
        doc_word = ("проектного документа" if proj_doc else
                    "разрешения на строительство" if kind == "permit" else "свидетельства/выписки")
        for attr in closed:
            val = vals.get(attr) or ""
            if not val:
                continue
            vals[attr] = ""
            cur = str(getattr(target, attr, "") or "")
            if not cur:
                why = (f"из {doc_word} поле объекта «{_OBJ_FIELD_HUMAN.get(attr, attr)}» "
                       f"({attr}) не заполняется: ")
                if rns_unknown:
                    why += ("площадка документа не узнана как площадка объекта (адрес записи — не адрес "
                            "площадки, кадастра нет) — подтвердите по выписке или внесите вручную")
                else:
                    why += ("площадка документа не узнана как площадка объекта — "
                            if attr in ("cadastral", "address") else "") + "подтвердите по РНС или выписке"
                add_doubt(rep, f"{who}.{attr}", val[:120], why, src)
            elif not same_object_value(attr, cur, val):
                rep.conflicts.append(Conflict(f"{who}.{attr}", cur, val, src))
    # РНС заменяет занятый адрес только у СВОЕГО объекта: без кода, с тем же
    # кадастром/№ РНС, либо с кодом без кадастра и РНС при единственном
    # объекте с кодом (объект Б: код из jpg + заглушка адреса площадки) —
    # и тогда лишь при положительном признаке одной площадки, как в
    # sanitize_records.same_site_problem: общие значимые слова адреса РНС с
    # адресом объекта или с адресом площадки («Речная», «100»). Завод с
    # одним объектом и ИИ-адресом на другой улице (отчёт ПЭК) при РНС на
    # новое строительство адрес стройплощадки не получает, ОКТМО не
    # переподбирается (ревью A2 28.10.2026, замечание 2) — расхождение в отчёт.
    # У завода с несколькими объектами НВОС не угадать, чей это участок
    # (как в absorb_unregistered_objects) — только расхождение в отчёт.
    # ЗА-3 (закрытие волны A, К3): общее слово улицы — признак лишь при
    # согласном номере дома/участка: «Речная набережная, д. 5» (завод,
    # ИИ-адрес) и РНС на «земельный участок 100» той же набережной — другой
    # дом, не та же площадка; заглушка без номера («…(строительная площадка
    # объекта)») и «уч. 100» в ином написании — та же. Общие только числа
    # («д. 100» на другой улице) — не признак.
    def _house_no(addr: str) -> str:
        # номер дома ЦЕЛИКОМ («12/3», «12а», «15-17») — одно правило с
        # sanitize_records.site_house_no и ОКТМО (ЗП-10, CR9-1)
        from ecodoc.core.sanitize_records import site_house_no
        return site_house_no(addr)

    def _same_site_sign() -> bool:
        # Х-235 (зона B11 ЗП-4): слова области/края/района/города — не признак
        from ecodoc.core.sanitize_records import site_address_tokens as _sig_tokens
        from ecodoc.core.sanitize_records import site_words_differ
        new_addr = str(vals.get("address") or "")
        new = _sig_tokens(new_addr)
        if not new:
            return False
        extra = ctx.extra if isinstance(getattr(ctx, "extra", None), dict) else {}
        new_no = _house_no(new_addr)
        for known in (str(getattr(target, "address", "") or ""), str(extra.get("site_address") or "")):
            known_tok = _sig_tokens(known)
            common = known_tok & new
            if not any(not t.isdigit() for t in common):
                continue
            # ревью ЗП-10 (INT9-2 в двойнике same_site_problem, зона OB): общее
            # слово при разных улицах («1-я / 2-я Садовая», «Маршала Жукова /
            # Конева», «ул. / пер. Садовая»), разных СНТ в одном массиве, разных
            # корпусах — не признак, адрес РНС не заменяет адрес объекта
            if site_words_differ(known, new_addr, known_tok, new):
                continue
            known_no = _house_no(known)
            if new_no and known_no and new_no != known_no:
                continue                        # та же улица, другой дом/участок
            return True
        return False

    same_plot = (not target.code
                 or (cad and str(getattr(target, "cadastral", "") or "") == cad)
                 or (permit and str(getattr(target, "permit_number", "") or "") == permit)
                 or (not str(getattr(target, "cadastral", "") or "")
                     and not str(getattr(target, "permit_number", "") or "")
                     and sum(1 for x in ctx.objects if (x.code or "").strip()) <= 1
                     and _same_site_sign()))
    for attr, val in vals.items():
        if not val:
            continue
        cur = getattr(target, attr, "")
        lock = text_field_lock(ctx, attr, obj=target) if kind in ("permit", "nvos_cert") else None
        if cur and cur != val and lock:
            # поле уже заполнено парсером текста РНС/выписки — ИИ-пересказ
            # того же документа его не переписывает (этап 1, П2); отказ виден
            # и называет источник (ревью второго захода, A1-5)
            # формулировка — по виду ЗАМКА, не документа: РНС против замка
            # выписки — не «другой документ того же вида», а «выписка
            # главнее» (ревью четвёртого захода, R7)
            lock_src = lock.get("src") or "—"
            if by_parser and lock.get("kind") == "nvos_cert" and kind != "nvos_cert":
                reason = (f"поле задано выпиской из реестра НВОС «{lock_src}» — "
                          "РНС его не переписывает (выписка главнее), только дополняет пустые")
            elif by_parser:
                reason = (f"поле заполнено по тексту «{lock_src}» (парсер РНС/выписки) — "
                          "другой документ того же вида его не переписывает, только дополняет пустые")
            else:
                reason = (f"поле заполнено по тексту «{lock_src}» (парсер РНС/выписки) — "
                          "ИИ только дополняет пустые поля")
            rep.rejected.append(Rejected(f"объект.{attr}", val[:120], reason, src))
            continue
        if not cur:
            setattr(target, attr, val)
            note_object_field(ctx, target, attr, "text" if by_parser else "ai", src=src)
            rep.accepted.append(Accepted(f"объект.{attr}", val[:120], src))
            continue
        origin = object_field_origin(ctx, target, attr)
        if kind == "permit" and attr in ("name", "address") and not target.code:
            # объект без кода (стройплощадка до учёта): имя и адрес из РНС
            # заменяют заглушку площадки, ИИ-пересказ и проект — кроме
            # введённого вручную (ЗА-1, закрытие волны A: ручные name/address
            # молча перезаписывались, проверка «user» стояла только у объекта
            # с кодом) — и с прежним значением в строке отчёта (ЗА-2)
            if origin.get("by") == "user":
                if not same_object_value(attr, cur, val):
                    rep.conflicts.append(Conflict(f"{who}.{attr}", cur, val, src))
                continue
            if cur != val:
                setattr(target, attr, val)
                note_object_field(ctx, target, attr, "text" if by_parser else "ai", src=src)
                was = (f"«{cur[:80]}» — {PRELIMINARY_ADDRESS_SOURCE}" if origin.get("by") == "site"
                       else f"«{cur[:80]}»")
                rep.accepted.append(Accepted(
                    f"{who}.{attr}",
                    f"{val[:120]} (обновлено по {'РНС' if by_parser else 'ИИ-пересказу РНС'}, было: {was})", src))
            continue
        if same_object_value(attr, cur, val):
            continue                            # то же значение в другом написании
        # занятое поле с другим значением — не молчим (инвариант приёма
        # «принято + отклонено + сомнения = пришло»; ревизия плана 28.10.2026,
        # К3: адрес из РНС молча упирался в заглушку адреса площадки)
        if origin.get("by") == "user":
            # введено вручную во вкладке ОБЪЕКТ — документ не перезаписывает,
            # расхождение видно, решает пользователь
            rep.conflicts.append(Conflict(f"{who}.{attr}", cur, val, src))
            continue
        if by_parser and kind == "permit" and attr == "address" and same_plot \
                and origin.get("by") in ("site", "ai") \
                and str(origin.get("value", cur) or "").strip() == str(cur or "").strip():
            # адрес из граф 3.3.1–3.3.7 РНС детерминированный: заглушку
            # площадки (предварительно) и ИИ-пересказ он заменяет; старое
            # значение — в строке отчёта. Адрес без записи о происхождении
            # (завод из старой базы, ручная правка без пометки GUI) или с
            # записью для другого значения (правка поверх заглушки/ИИ-адреса;
            # object_field_origin) — только расхождение: у завода с РНС на
            # реконструкцию адрес реестра не переписывается (общий случай,
            # test_stage1_a)
            setattr(target, attr, val)
            note_object_field(ctx, target, attr, "text", src=src)
            was = (f"«{cur[:80]}» — {PRELIMINARY_ADDRESS_SOURCE}" if origin.get("by") == "site"
                   else f"«{cur[:80]}»")
            rep.accepted.append(Accepted(f"{who}.{attr}", f"{val[:120]} (обновлено по РНС, было: {was})", src))
            continue
        if by_parser and kind == "permit" and attr == "name":
            # объект с кодом НВОС (завод, площадка на учёте) РНС не переименовывает
            # — имя ОКС по п. 3.1 хранится отдельно (objects[].oks_name)
            rep.rejected.append(Rejected(f"{who}.{attr}", val[:120],
                                         f"объект с кодом НВОС уже назван «{cur[:80]}» — РНС его не "
                                         "переименовывает (наименование ОКС по п. 3.1 — в oks_name)", src))
            continue
        rep.conflicts.append(Conflict(f"{who}.{attr}", cur, val, src))


def _verified_objects(data: dict, text: str, quotes: dict, src: str,
                      rep: ExtractionReport) -> tuple[list[dict], dict[str, str]]:
    """Сверка ответа модели до развилки между прямой записью и кандидатами.

    Если не подтверждён сам код, не переносим оставшиеся поля в объект
    без кода. Удалять только код опасно: адрес мог бы попасть другому объекту.
    """
    from ecodoc.core import nvos
    verified, issues = [], {}
    full = _norm(text)
    all_codes = nvos.find_all(text)
    for i, obj in enumerate(data.get("objects") or []):
        if not isinstance(obj, dict):
            continue
        code = nvos.normalize(obj.get("code"))
        row = {}
        blocked = ""
        for field in ("code", "name", "address", "category") + _OBJ_EXTRA:
            val = str(obj.get(field) or "").strip()
            if not val:
                continue
            key = f"objects[{i}].{field}"
            generic = f"objects[].{field}"
            q = quotes.get(key) or quotes.get(generic)
            source = _norm(q) if q else full
            reason = blocked or quote_unverified(quotes, key, generic)
            if field == "code" and nvos.is_valid(code):
                # Сама цитата могла оборвать более длинный номер с левого края.
                matches = code in all_codes and (not q or code in nvos.find_all(source))
            elif field == "category":
                # Отдельная цифра может быть номером главы, листа или пункта.
                token = re.escape(_norm(val))
                matches = bool(re.fullmatch(r"[1-4]|i{1,3}|iv", _norm(val)) and re.search(
                    rf"(?:\bкатегори\w*\s*(?:объекта(?:\s+нвос)?)?\s*[:–—-]?\s*{token}\b"
                    rf"|\b{token}\s+категори\w*)", source if len(all_codes) > 1 else full))
                matches = matches and (not q or bool(re.search(rf"\b{token}\b", source)))
            else:
                word = re.compile(r"(?<!\w)" + re.escape(_norm(val)) + r"(?!\w)")
                matches = bool(word.search(full) and (not q or word.search(source)))
            if not matches:
                reason = reason or "значение объекта не подтверждено текстом документа — сверьте с листом"
            if not reason and field != "code" and len(all_codes) > 1 and (
                    not q or nvos.find_all(source) != [code]):
                reason = "в документе несколько объектов — нужна цитата с кодом именно этого объекта"
            if reason:
                issues[key] = reason
                if field == "code":
                    blocked = "код объекта не подтверждён — реквизиты объекта не перенесены"
                add_doubt(rep, key, val[:120], reason, src)
            else:
                row[field] = val
        if row:
            verified.append(row)
    return verified, issues


def _merge_objects(ctx: ReportContext, data: dict, src: str, rep: ExtractionReport,
                   kind: str | None = None):
    """kind — вид документа, известный вызывающему (детерминированные парсеры
    РНС/выписки, этап 1); None — по имени файла (ИИ).

    Занятое поле объекта с другим значением не пропускается молча (ревизия
    плана 28.10.2026, К3): по замку парсера — отказ с источником, иначе —
    расхождение (Conflict) на решение пользователя; принятые значения
    получают запись о происхождении (workspace.object_field_origin)."""
    from ecodoc.core.workspace import note_object_field, rekey_object_fields, same_object_value
    from ecodoc.render.xmlutil import _is_nvos_code
    for o in data.get("objects") or []:
        from ecodoc.core.nvos import normalize as _nvos_norm
        code = _nvos_norm(str(o.get("code") or "").strip())
        # принимаем ТОЛЬКО коды объектов НВОС (NN-NNNN-NNNNNN-Б/П/Т/Л);
        # кадастровые номера, шифры проектов, «XX-XXXX-…» и прочее —
        # не объекты (по замечанию пользователя вкладка ОБЪЕКТ забивалась мусором)
        if not code or not _is_nvos_code(code):
            if code and not _CADASTRAL_RE.match(code):
                rep.rejected.append(Rejected("objects[].code", code,
                                             "не код объекта НВОС (формат NN-NNNN-NNNNNN-Б)", src))
            _merge_unregistered_object(ctx, o, src, rep, kind=kind)
            continue
        existing = next((x for x in ctx.objects if x.code == code), None)
        other_site = ""
        if existing is None:
            # объект «без кода», заведённый по РНС, получает код — не плодим второй
            existing = next((x for x in ctx.objects if not x.code), None)
            if existing is not None:
                # … но не код ДРУГОЙ площадки (волна ЗБ, зона B11, ЗБ-96; сверка
                # ZAKR2\ЗА-3\probe2.py R1): запись завода «…Речная
                # набережная, д. 5» после РНС на участок 100 — объект РНС
                # получал код завода без проверки. Адреса/кадастр записи и
                # объекта РНС сравнимы и признака одной площадки нет
                # (sanitize_records.code_site_problem — то же правило, что у
                # выписки и у слияния) — код заводится отдельным объектом,
                # объект РНС остаётся, сомнение ниже; сравнить нечем — как раньше
                from ecodoc.core.sanitize_records import code_site_problem
                _org = getattr(ctx, "organization", None)
                other_site = code_site_problem(
                    existing, code, o.get("name"), o.get("address"), o.get("cadastral"),
                    " ".join(str(getattr(_org, a, "") or "") for a in ("name", "short_name")))
                if other_site:
                    existing = None
            if existing is not None:
                existing.code, existing.region_code, existing.status = code, code.split("-")[0], ""
                rekey_text_locks(ctx, _NO_CODE_KEY, code)
                rekey_object_fields(ctx, _NO_CODE_KEY, code)
            else:
                existing = NVOSObject(code=code, region_code=code.split("-")[0])
                ctx.objects.append(existing)
            rep.accepted.append(Accepted("objects[].code", code, src))
            if other_site:
                # сведения записи — сразу в новый объект: слияние ниже сверяет
                # площадки по ним и называет ту же причину
                for attr in ("name", "address", "cadastral"):
                    val = str(o.get(attr) or "").strip()
                    if val:
                        setattr(existing, attr, val)
                        note_object_field(ctx, existing, attr,
                                          "text" if kind in ("permit", "nvos_cert") else "ai", src=src)
                        rep.accepted.append(Accepted(f"объект {code}.{attr}", val, src))
        # объект с кодом уже был заведён рядом с объектом по РНС (extractor
        # по коду в тексте выписки/отчёта ПЭК) — сведения РНС (кадастр, № и
        # даты разрешения) переносятся в него, объект без кода убирается
        # (объект Б, пачка 4: в базе оставался объект без кадастра и РНС)
        _doubts_before = len(rep.doubts)
        _absorb_unregistered(ctx, src, rep)
        if other_site and len(rep.doubts) == _doubts_before:
            # у завода с несколькими объектами слияние площадки не сверяет —
            # сомнение о заведённом рядом объекте всё равно видно (ЗБ-96)
            rep.doubts.append(Rejected("объект (без кода НВОС)", f"рядом с объектом {code}",
                                       other_site, src))
        _move_orphan_locks(ctx, existing)
        o = dict(o)
        for attr in ("name", "address", "category") + _OBJ_EXTRA:
            val = str(o.get(attr) or "").strip()
            if attr == "permit_number" and val:
                val, pdate, prob = permit_number_split(val)
                if prob:
                    rep.doubts.append(Rejected(f"объект {code}.permit_number",
                                               str(o.get(attr))[:80], prob, src))
                if pdate and not str(o.get("permit_date") or "").strip():
                    o["permit_date"] = pdate
            if not val:
                continue
            cur = str(getattr(existing, attr, "") or "")
            if not cur:
                setattr(existing, attr, val)
                note_object_field(ctx, existing, attr, "text" if kind in ("permit", "nvos_cert") else "ai",
                                  src=src)
                rep.accepted.append(Accepted(f"объект {code}.{attr}", val, src))
                continue
            if same_object_value(attr, cur, val) or kind == "nvos_cert":
                # выписка поверх РНС/ИИ (замена видна) и конфликт двух выписок —
                # в nvos_extract.merge_into сразу после этого вызова
                continue
            # занятое поле с другим значением — не молчим (инвариант приёма;
            # ревизия плана 28.10.2026, К3): по замку парсера — отказ с
            # источником, иначе расхождение на решение пользователя
            lock = text_field_lock(ctx, attr, obj=existing)
            if lock:
                rep.rejected.append(Rejected(f"объект {code}.{attr}", val[:120],
                                             f"поле заполнено по тексту «{lock.get('src') or '—'}» "
                                             "(парсер РНС/выписки) — ИИ только дополняет пустые поля", src))
            else:
                rep.conflicts.append(Conflict(f"объект {code}.{attr}", cur, val, src))


def _absorb_unregistered(ctx: ReportContext, src: str, rep: ExtractionReport) -> None:
    from ecodoc.core.sanitize_records import absorb_unregistered_objects
    for m in absorb_unregistered_objects(ctx):
        if m.get("kept"):
            # другой участок — объект без кода остаётся сам по себе, не молча
            rep.doubts.append(Rejected(f"объект (без кода НВОС) «{m['label']}»",
                                       f"рядом с объектом {m['into']}", m["reason"], src))
            continue
        rep.accepted.append(Accepted(
            f"объект {m['into']}",
            f"сведения объекта без кода «{m['label']}» перенесены"
            + (f" ({', '.join(m['fields'])})" if m["fields"] else " (дубль)"), src))
        if m.get("doubt"):
            # пункт внутри города федерального значения назван лишь у одного
            # адреса — слияние осталось, сомнение видно (sanitize_records)
            rep.doubts.append(Rejected(f"объект {m['into']}",
                                       f"сведения объекта без кода «{m['label']}»", m["doubt"], src))


_FULL_DATE_RE = re.compile(r"^\d{1,2}\.\d{1,2}\.(\d{2}|\d{4})$")


def _act_key(fkko, date, receiver, mass) -> tuple:
    """Нормализованный ключ дедупа акта: «16»/«16.0», «15.03.2025»/«15.3.25»
    и код с пробелами не должны давать разные ключи (иначе повторная загрузка
    того же документа задваивает массы).

    Ключ: (код, текст даты только для полной даты, (год, квартал) по
    parse_period, ядро имени получателя без ОПФ/кавычек, масса). Сравнивать
    ключи — через _same_act: «2 квартал 2026», «II квартал 2026», «2026, 2
    квартал» и «30.06.2026» — один период; получатель «Полигон «Условный»
    (ЗАО «Полигон-1»)» содержит ядро «полигон 1» (ревью пачки 4:
    парсер текста и ИИ по одному акту давали два акта — масса удваивалась)."""
    from decimal import Decimal
    from ecodoc.core.waste_agg import parse_period
    try:
        m = str(Decimal(str(mass)).normalize())
    except Exception:
        m = str(mass)
    d = str(date or "").strip()
    y, q, _mo = parse_period(d)
    if q and not y:
        # «2026, 2 квартал» — год перед кварталом parse_period не берёт
        ym = re.search(r"\b((?:19|20)\d{2})\b", d)
        y = int(ym.group(1)) if ym else 0
    digits = re.sub(r"\D", "", d)
    full = bool(_FULL_DATE_RE.match(d))
    return (re.sub(r"\D", "", str(fkko or "")),
            digits if (full or not (y or q)) else "",
            (y, q),
            _name_core(receiver) or _name_key(receiver),
            m)


def _same_act(k1: tuple, k2: tuple) -> bool:
    """Два ключа _act_key — один акт: код и масса равны; период — полные даты
    дословно, иначе (год, квартал); получатель — ядро одного входит в другое."""
    if k1[0] != k2[0] or k1[4] != k2[4]:
        return False
    if k1[1] and k2[1]:
        if k1[1] != k2[1]:
            return False
    elif k1[2] != k2[2]:
        return False
    r1, r2 = k1[3], k2[3]
    if r1 and r2:
        return r1 == r2 or r1 in r2 or r2 in r1
    return r1 == r2


def _act_seen(key: tuple, seen: list) -> bool:
    return any(_same_act(key, k) for k in seen)


def _wa_key(a) -> tuple:
    """Ключ _act_key акта базы. Период — по тексту даты; если в тексте даты года
    нет, а поля периода акта заданы (год/квартал выставлены во вкладке ОТХОДЫ
    при пустой дате) — по полям: иначе акт «2 квартал 2026» из документа не
    узнавал такой акт базы и ложился вторым."""
    k = _act_key(a.fkko_code, a.date, a.receiver, a.mass)
    if not k[2][0]:
        y, q = int(getattr(a, "year", 0) or 0), int(getattr(a, "quarter", 0) or 0)
        mo = int(getattr(a, "month", 0) or 0)
        if mo and not q:
            q = (mo - 1) // 3 + 1
        if y:
            k = (k[0], "", (y, q), k[3], k[4])
    return k


# Х-56 (перепрогон объекта Б ЭКОДОК-12, 13.11.2026): один акт лежал в папке
# тремя файлами («акт отходов 2 кв 26.docx» дважды и он же сканом .pdf). Разбор
# текста дал акт 81111112495, 350.00 т, «2 квартал 2026», ЗАО «Полигон-1»; по
# скану модель вернула тот же акт БЕЗ даты и периода — _same_act требует
# равенства периода, (0, 0) ≠ (2026, 2), и запись легла ВТОРЫМ актом: грунта
# 700 т вместо 350 т (в прогоне -11 та же пара была дублем только потому, что
# модель назвала дату). Правило: запись без даты и периода (год не определён)
# при совпадении кода, массы и получателя с актом, у которого период есть, —
# ТОТ ЖЕ акт, в каком бы порядке они ни пришли.
def _party_core(name) -> str:
    return _name_core(name) or _name_key(name)


def _undated_keys_match(k1: tuple, k2: tuple, carrier1="", carrier2="") -> str:
    """Два ключа _act_key — один акт, хотя у ОДНОГО из них период не распознан
    (год не определён), а у другого есть. (Оба с периодом или оба без — это
    решает _same_act.) Условия: код и масса равны; кварталы, если названы у
    обоих, равны; получатель записи без периода — получатель записи с периодом
    («receiver»: ядро наименования одного входит в другое; оба не названы —
    тоже) либо её перевозчик («carrier»: на этом самом акте модель называла
    контрагентом перевозчика «Перевозчик-1» вместо полигона — К7). carrier1/2 —
    перевозчики записей k1/k2. → 'receiver' | 'carrier' | '' (не один акт)."""
    if not k1[0] or k1[0] != k2[0] or k1[4] != k2[4] or bool(k1[2][0]) == bool(k2[2][0]):
        return ""
    if k1[2][1] and k2[2][1] and k1[2][1] != k2[2][1]:
        return ""
    undated, dated, dated_carrier = (k1, k2, carrier2) if not k1[2][0] else (k2, k1, carrier1)
    r1, r2 = undated[3], dated[3]
    if r1 and r2 and (r1 == r2 or r1 in r2 or r2 in r1):
        return "receiver"
    if not r1 and not r2:
        return "receiver"
    c = _party_core(dated_carrier)
    if r1 and c and (r1 == c or r1 in c or c in r1):
        return "carrier"
    return ""


def _undated_act_twins(ctx: ReportContext, key: tuple, carrier: str = "") -> list[tuple]:
    """Х-56. Акты базы, которые с записью (ключ _act_key + её перевозчик) — ОДИН
    акт, хотя у одной из сторон сравнения период не распознан: у записи год не
    определён → акты базы с периодом; у записи период есть → акты базы без
    периода (_undated_keys_match). Период акта базы — по тексту даты, а если в
    нём года нет — по полям года/квартала (_wa_key).
    → [(акт, 'receiver' | 'carrier')] в порядке базы."""
    out: list[tuple] = []
    for a in ctx.waste_acts:
        how = _undated_keys_match(key, _wa_key(a), carrier, a.carrier)
        if how:
            out.append((a, how))
    return out


def _mass_txt(mass) -> str:
    """Масса акта для строки отчёта приёма — обычной записью (Х-243: f"{Decimal}"
    малой массы печатал «9E-7 т», читается как 9 т); нет массы — «—»."""
    return _num_plain(mass) or "—"


def _mass_raw_txt(raw) -> str:
    """Масса строки акта из ответа ИИ как есть — для строк отклонения и сомнения
    (AI-5, хвост Х-243): число (в т. ч. числом JSON 0.0000009 — str() давал
    «9e-07 т») — обычной записью (_mass_txt); строка — как прочитана ИИ
    («349,99» — сверка с документом), кроме записи с экспонентой («9E-7» →
    «0.0000009»); не число — исходная строка («около 2 т»); пусто — «—»."""
    if raw in (None, ""):
        return "—"
    if isinstance(raw, str) and not re.search(r"\d\s*[eE]\s*[-+]?\d", raw):
        return raw.strip() or "—"
    d = _dec(raw)
    if d is not None and d.is_finite():
        return _mass_txt(d)
    return str(raw)


def _src_file(src) -> str:
    """Имя файла из метки источника «имя (лист N)» — как написано (для отчёта)."""
    return str(src or "").split(" (лист")[0].strip()


def _period_label(a) -> str:
    from ecodoc.core.waste_agg import period_label
    return period_label(a)


UNDATED_ACT_DOUBT = ("период акта не распознан — в отчётность по кварталам не разнесён, "
                     "внесите дату (вкладка ОТХОДЫ → акты)")


def _doc_base(src: str) -> str:
    """Имя файла из метки источника «имя (лист N)» / «имя (листы 3–5)»."""
    return str(src or "").split(" (лист")[0].strip().lower()


ACT_REVISION = ("В этом же файле уже принят акт с тем же периодом, получателем и кодом ФККО, "
                "но другой массой. Новая строка не прибавлена к прежней. Сверьте версии документа "
                "и исправьте запись на вкладке ОТХОДЫ → акты.")
ACT_QUOTE_MISMATCH = ("Цитата массы относится к другой строке или не содержит исходного числа. "
                      "Акт не записан, сверьте массу и единицы измерения.")


def _act_evidence_issue(ctx, src, act, i, quotes, text):
    """Одинаковое решение для кандидата, прямого приёма акта и копии в extra.

    Значение без единицы в самом тексте проверяют действующие гейты слияния.
    При расхождении версий не подменяем прежнюю запись и не складываем массы.
    """
    exact, common = f"disposal_acts[{i}].mass_t", "disposal_acts[].mass_t"
    problem = quote_unverified(quotes, exact, common)
    if problem:
        return problem
    q = (quotes or {}).get(exact) or (quotes or {}).get(common)
    if (q and text and _act_mass_confirmed(act, text)
            and not _act_mass_confirmed(act, text, quote=q)):
        return ACT_QUOTE_MISMATCH
    if ctx is None or not src or not text:
        return ""
    code = norm_fkko(act.get("fkko") or "")
    mass = _dec(act.get("mass_t"))
    if not code or mass is None or not mass.is_finite() or mass <= 0:
        return ""
    key = _act_key(code, act.get("date") or act.get("period"), act.get("counterparty"), mass)
    for old in (ctx.extra or {}).get("disposal_acts") or []:
        if not isinstance(old, dict) or old.get("_method") == "text" or old.get("_dup_of"):
            continue
        if _doc_base(old.get("_src")) != _doc_base(src):
            continue
        previous = _dec(old.get("mass_t"))
        if previous is None or not previous.is_finite() or previous <= 0 or previous == mass:
            continue
        other = _act_key(old.get("fkko"), old.get("date") or old.get("period"),
                         old.get("counterparty"), mass)
        if _same_act(key, other):
            return ACT_REVISION + f" Прежнее значение {previous:f} т, новое {mass:f} т."
    return ""


def _text_act_sources(ctx: ReportContext) -> set[str]:
    """Файлы, акты которых уже взяты детерминированным разбором текста
    (parsers.act_text пишет в extra.disposal_acts записи с _method="text")."""
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    return {_doc_base(x.get("_src")) for x in (extra.get("disposal_acts") or [])
            if isinstance(x, dict) and x.get("_method") == "text" and x.get("_src")}


def _name_key(s) -> str:
    return re.sub(r"[^а-яa-z0-9]+", " ", str(s or "").lower().replace("ё", "е")).strip()


def _fkko_by_name(ctx: ReportContext, name: str) -> str:
    """Код ФККО по наименованию отхода — из базы или таблиц ООС: только при
    ПОЛНОМ совпадении нормализованных названий и единственном кандидате.

    Ревью Opus К4: сравнение первых 40 знаков давало чужой код — наименования
    ФККО различаются в конце, где стоит класс («…малоопасные» ≠ «…практически
    неопасные», «…15 % и более» ≠ «…менее 15 %»); акт 350 т грунта IV класса
    получал код V класса, из которого шли класс, 2-ТП и плата."""
    key = _name_key(name)
    if len(key) < 8:
        return ""
    cands = [(norm_fkko(w.fkko_code), _name_key(w.name)) for w in ctx.wastes]
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    cands += [(re.sub(r"\D", "", str(x.get("fkko") or "")), _name_key(x.get("name")))
              for x in (extra.get("oos_wastes") or []) if isinstance(x, dict)]
    found = {code for code, nk in cands if len(code) == 11 and nk == key}
    return found.pop() if len(found) == 1 else ""


# тип документа по версии ИИ, когда имя файла молчит («Экспертное
# заключение от 23.07.2034 №….pdf» классификатор по имени считает «other»)
_PROJECT_DOC_TYPE_RE = re.compile(
    r"экспертн|экспертиз|\bоос\b|пмоос|пноолр|проектн|раздел\s*8|инвентаризац|"
    r"охран\w+ окружающей среды|нормативов образования", re.I)


# Второй заход ЗП-9 (ревью GEN7-8): метки сторон акта в строке текста (текст
# строки — _name_key: нижний регистр, «ё» → «е», без знаков): сдатчик (сдал,
# передал, отправитель, образователь отходов, заказчик, собственник),
# перевозчик (перевоз…, транспортир…, водитель), получатель (принял, принят,
# принимающая сторона, получатель, приёмщик). Попадание имени или ИНН
# получателя ИИ-строки относится к полю последней метки перед ним
_ACT_SIDE_RX = re.compile(
    r"(?<![а-яa-z])(?:грузо|отходо)?(?:"
    r"(?P<sender>сдал|сдающ|сдатчик|передал|передающ|отправител|образовател|заказчик|собственник)"
    r"|(?P<carrier>перевоз|транспортир|водител)"
    r"|(?P<receiver>принял|принят|принимающ|получател|приемщик))")
OWN_ORG_RECEIVER_DOUBT = "ИИ назвал получателем нашу организацию"


def _merge_acts(ctx: ReportContext, data: dict, src: str, rep: ExtractionReport, *,
                text_rows: bool = False, text_kind: str | None = None, text: str = ""):
    """Справки-акты об обращении с отходами — первичный ввод (WasteAct).
    Дедуп по нормализованному (ФККО, дата, получатель, масса).

    Гейты (детерминированно, от модели не зависят): вид документа
    (act_source_problem — не проект, не протокол, не договор/реквизиты/
    лицензия…; при нейтральном имени — по заголовкам текста, text_kind),
    код ФККО ИИ-строки (sanitize.fkko_code_problem — шаблон «11111111111»,
    неполный код, кода нет в каталоге), масса (_act_mass_problem — пусто/0/
    меньше нуля). Отклонённая по коду или массе строка в extra.disposal_acts
    не кладётся. Каждый отказ — строкой с причиной в rep.rejected.

    text_rows=True — записи детерминированного разбора текста (передаёт
    parsers.act_text.merge_into); иначе это ИИ-строки, и их служебные поля
    «_…» срезаются: признак «текстовая запись» берётся из аргумента, а не из
    поля строки, которое могла прислать модель (ревью гейта актов, замечание 1).

    Х-56: запись без даты и периода (год не определён) при совпадении кода,
    массы и получателя с актом базы, у которого период есть, — тот же акт:
    второй раз в базу не идёт («дубль акта … в этом документе дата не
    распознана»); наоборот (в базе акт без периода, пришла запись с периодом)
    — период дописывается в имеющийся акт, масса не удваивается. Запись без
    периода, которой пары нет, принимается с сомнением UNDATED_ACT_DOUBT. Две
    передачи одной массы в разных кварталах (период назван у обеих) — два акта.
    Текстовая запись документа-дубля (копия или скан уже принятого акта)
    остаётся в extra.disposal_acts с пометкой «_dup_of» — ИИ-строки такого
    файла сверяются с ней, как у любого документа, разобранного по тексту.

    Х-18: text — текст фрагмента документа, из которого пришёл ответ модели
    (передаёт analyze_docs): масса ИИ-строки должна в нём стоять (mass_in_text —
    число в любом написании, кг ↔ т); не найдена — сомнение MASS_NOT_IN_TEXT,
    акт в базу и в extra не идёт. Без текста (прямой вызов) проверки нет."""
    from ecodoc.core import sanitize
    from ecodoc.core.models import WasteAct
    acts = [a for a in (data.get("disposal_acts") or []) if isinstance(a, dict)]
    if not acts:
        return
    if not text_rows:
        _drop_private_keys(acts)
    # объект А (пачка 4): ИИ выдал таблицы обращения с отходами
    # из раздела ООС (листы 115–125) как 15 актов — в базу попали
    # эксплуатационные отходы здания и массы «за год». В проекте — решения
    # и нормативы, а не передачи; в протоколе лаборатории — сведения о
    # пробе; в договоре (ЭКОДОК-10) — нормативы и образцы. Правило одно на
    # все пути (act_source_problem, пачка 6): отказ по каждой записи виден в
    # отчёте. Записи разбора текста (act_text) прошли свой гейт вида документа
    prob = act_source_problem(src, str(data.get("doc_type") or ""),
                              text_rows=text_rows, text_kind=text_kind)
    if prob and not text_rows and _doc_base(src) in _text_act_sources(ctx):
        # Х-16: акт этого документа уже взят разбором текста (акт-приложение к
        # договору в файле с именем договора) — его признал первичным
        # act_text.is_act_doc по заголовку листа и таблице масс. ИИ-строки
        # такого документа актов не заводят (ниже: дубль текстовой записи либо
        # сомнение «впишите вручную»), поэтому отказ «договор» по имени файла
        # им не пишется — иначе отчёт противоречил бы сам себе
        prob = ""
    if prob:
        for act in acts:
            fkko = re.sub(r"\D", "", str(act.get("fkko") or ""))
            rep.rejected.append(Rejected(
                f"акт {fkko or str(act.get('waste_name') or '')[:40] or '—'}",
                f"{_mass_raw_txt(act.get('mass_t'))} т → {act.get('counterparty') or '—'}",
                prob, src))
        return
    seen = [_wa_key(a) for a in ctx.waste_acts]
    # акт этого документа уже разобран по тексту (intake, шаг 2.6) — текстовая
    # запись главнее ИИ-строк того же документа (как у protocol_tables):
    # совпавшие — «дубль», прочие ИИ-строки — в сомнения, а не второй массой
    text_parsed = _text_act_sources(ctx)
    base = _doc_base(src)
    by_text = base in text_parsed
    from ecodoc.core.waste_agg import parse_period
    from ecodoc.core.waste_exclude import is_excluded
    # К7 (ревизия плана 28.10.2026): в extra.disposal_acts — одна запись на
    # акт. ИИ-строка документа, уже разобранного по тексту, узнаётся как
    # текстовая запись по строгому ключу _act_key или как «та же позиция»
    # одного документа (масса равна; код и период, если есть у обеих, равны;
    # контрагент одной — получатель ИЛИ перевозчик другой: на объекте Б ИИ
    # вернул акт грунта 350 т без кода и периода и с перевозчиком
    # «Перевозчик-1» вместо полигона — в extra лежали две записи одного акта).
    # Такая ИИ-строка объединяется с текстовой (пустые поля дописываются) и
    # в extra второй раз не кладётся (_store_extras читает data["disposal_acts"]
    # после нас); наоборот — текстовая запись заменяет ИИ-запись того же
    # документа, поля WasteAct, заданные ИИ (не правленные вручную), — по тексту.
    extra = ctx.extra if isinstance(ctx.extra, dict) else None
    store = extra.get("disposal_acts") if extra is not None and isinstance(extra.get("disposal_acts"), list) else []

    def _rec_key(r: dict) -> tuple:
        return _act_key(re.sub(r"\D", "", str(r.get("fkko") or "")),
                        str(r.get("date") or r.get("period") or "").strip(),
                        str(r.get("counterparty") or "").strip(), _dec(r.get("mass_t")))

    def _party(r: dict, fld: str) -> str:
        return _name_core(r.get(fld)) or _name_key(r.get(fld))

    def _name_stems(s: str) -> set[str]:
        # ядра слов наименования (первые 5 букв слов от 5 букв): «грунта» ~
        # «грунт»; «отходы», «работ», «прочие» есть почти в каждом имени ФККО
        return {w[:5] for w in re.findall(r"[а-яa-z]{5,}", s)} - {"отход", "работ", "прочи", "проче"}

    def _names_agree(a: dict, b: dict) -> bool:
        """Наименования отхода двух записей не противоречат: пустое — не
        противоречие; равны, одно входит в другое (имя без класса ⊂ каталожное)
        или общее ядро хотя бы двух слов. Сравниваются каталожное имя и текст
        акта (_text_name). Ревью A2 28.10.2026, замечание 3: ИИ-строка с ДРУГИМ
        отходом той же массы без кода глоталась как «дубль» позиции грунта —
        такая строка идёт в сомнения «впишите вручную», как прежде."""
        na = [_name_key(a.get(k)) for k in ("waste_name", "_text_name") if str(a.get(k) or "").strip()]
        nb = [_name_key(b.get(k)) for k in ("waste_name", "_text_name") if str(b.get(k) or "").strip()]
        if not na or not nb:
            return True
        for x in na:
            for y in nb:
                if x == y or x in y or y in x or len(_name_stems(x) & _name_stems(y)) >= 2:
                    return True
        return False

    def _same_position(a: dict, b: dict) -> bool:
        ma, mb = _dec(a.get("mass_t")), _dec(b.get("mass_t"))
        if ma is None or mb is None or ma != mb:
            return False
        fa, fb = (re.sub(r"\D", "", str(x.get("fkko") or "")) for x in (a, b))
        if fa and fb and fa != fb:
            return False
        if not _names_agree(a, b):
            return False
        ka, kb = _rec_key(a), _rec_key(b)
        if (ka[1] or any(ka[2])) and (kb[1] or any(kb[2])):
            if ka[1] and kb[1]:
                if ka[1] != kb[1]:
                    return False
            elif ka[2] != kb[2]:
                return False
        # стороны одной записи (получатель, перевозчик) входят в стороны другой:
        # ИИ назвал только перевозчика, текст — полигон и перевозчика
        pa = {_party(a, "counterparty"), _party(a, "carrier")} - {""}
        pb = {_party(b, "counterparty"), _party(b, "carrier")} - {""}

        def _sub(x: set, y: set) -> bool:
            return all(any(p == o or p in o or o in p for o in y) for p in x)

        if pa and pb and not (_sub(pa, pb) or _sub(pb, pa)):
            return False
        return True

    def _twins(act: dict, want_text: bool) -> list[dict]:
        """Записи extra этого документа (текстовые или ИИ), узнанные как тот же акт."""
        cands = [r for r in store if isinstance(r, dict) and _doc_base(r.get("_src")) == base
                 and (r.get("_method") == "text") == want_text]
        k = _rec_key(act)
        strict = [r for r in cands if _same_act(k, _rec_key(r))]
        if strict:
            return strict
        weak = [r for r in cands if _same_position(act, r)]
        return weak if len(weak) == 1 else []       # две позиции одной массы — не угадываем

    def _primary_src(rec: dict) -> str:
        """Файл основной записи extra того же акта (не этого документа и не
        помеченной «_dup_of») — для пометки записи документа-дубля."""
        k, car = _rec_key(rec), str(rec.get("carrier") or "")
        for r in store:
            if not isinstance(r, dict) or r.get("_dup_of") or _doc_base(r.get("_src")) == base:
                continue
            rk = _rec_key(r)
            if _same_act(k, rk) or _undated_keys_match(k, rk, car, str(r.get("carrier") or "")):
                return _src_file(r.get("_src"))
        return ""

    def _drop_dup_act(wa) -> None:
        """Убрать из базы акт-дубль, оставшийся от прежнего приёма (в базе тот
        же акт лежит ещё раз, с периодом); seen идёт вровень с ctx.waste_acts."""
        idx = next((i for i, a in enumerate(ctx.waste_acts) if a is wa), -1)
        if idx >= 0:
            del ctx.waste_acts[idx]
            if idx < len(seen):
                del seen[idx]

    def _fill_act_receiver(old_key: tuple, rec: dict) -> None:
        """Волна ЗП-9 (GEN7-8): акт базы записи rec (ключ до правки old_key) —
        один, получатель пуст — получатель, его ИНН и лицензия из rec (поля,
        что в акте пусты); ключ акта в seen — заново."""
        acts_ = [a for a in ctx.waste_acts if not str(a.receiver or "").strip()
                 and _same_act(old_key, _wa_key(a))]
        if len(acts_) != 1:
            return
        wa = acts_[0]
        wa.receiver = str(rec.get("counterparty") or "").strip()
        if not str(wa.receiver_inn or "").strip():
            wa.receiver_inn = str(rec.get("inn") or rec.get("receiver_inn") or "").strip()
        if not str(wa.license or "").strip():
            wa.license = str(rec.get("license") or "").strip()
        idx = next((i for i, a in enumerate(ctx.waste_acts) if a is wa), -1)
        if 0 <= idx < len(seen):
            seen[idx] = _wa_key(wa)

    # ключевые поля записи (код, период/дата, масса, получатель, наименование,
    # класс) из другой записи не дописываются: они задают ключ дедупа
    # (_rec_key) и класс по коду; непроверенная ИИ-дата при периоде из текста
    # расходила extra и WasteAct (ревью A2 28.10.2026, мелочь 6)
    _KEY_FIELDS = frozenset({"fkko", "date", "period", "mass_t", "counterparty",
                             "waste_name", "hazard_class"})
    # реквизиты стороны акта: получателя (ИНН/КПП/ОГРН, лицензия, ГРОРО,
    # адрес) и перевозчика (его ИНН/лицензия) — переносятся из другой
    # записи только если эта сторона в обеих записях одна (ЗА-4, закрытие
    # волны A: ИИ-строка назвала контрагентом перевозчика и дала ЕГО ИНН и
    # лицензию — в запись получателя «ЗАО «Полигон»» они дописывались)
    _RECEIVER_FIELDS = frozenset({"inn", "kpp", "ogrn", "license", "groro", "address", "receiver_inn"})
    _CARRIER_FIELDS = frozenset({"carrier_inn", "carrier_kpp", "carrier_license"})

    def _same_party_name(a: str, b: str) -> bool:
        return bool(a and b and (a == b or a in b or b in a))

    def _own_org_receiver(rec: dict) -> str:
        """Второй заход ЗП-9 (ревью GEN7-8): получатель ИИ-строки rec — наша
        организация (ИНН получателя — наш; наименование — наше полное или
        краткое, без ОПФ и кавычек): модель перепутала стороны акта и назвала
        получателем сдатчика. → чем совпал («ИНН …», «наименование …») или ''."""
        org = getattr(ctx, "organization", None)
        own_inn = re.sub(r"\D", "", str(getattr(org, "inn", "") or ""))
        inns = {re.sub(r"\D", "", str(rec.get(k) or "")) for k in ("inn", "receiver_inn")} - {""}
        if own_inn and own_inn in inns:
            return f"ИНН {own_inn}"
        cp = str(rec.get("counterparty") or "").strip()
        own_names = [str(getattr(org, n, "") or "") for n in ("name", "short_name")]
        own_keys = {_org_key(n) for n in own_names} - {""}
        own_cores = {_name_core(n) for n in own_names} - {""}
        if cp and (_org_key(cp) in own_keys or (_name_core(cp) and _name_core(cp) in own_cores)):
            return f"наименование «{cp}»"
        return ""

    def _receiver_quoted(rec: dict, doc_text: str) -> bool:
        """Волна ЗП-9 (GEN7-8): получатель ИИ-строки rec назван в тексте этого
        документа (цитата, как у массы — Х-18): ядро наименования (без ОПФ и
        кавычек) или ИНН получателя стоят в тексте в поле получателя («Принял:
        …») или в строке без меток сторон.

        Второй заход (ревью): сторона попадания — по метке её поля (последняя
        метка _ACT_SIDE_RX перед попаданием в той же строке), а не по слову
        «принял» где угодно в строке: попадание в поле сдатчика («Сдал: …»,
        «Заказчик: …») или перевозчика («Перевозчик: …; Принял: —») цитатой
        получателя не считается; имя, стоящее только в полях без метки, —
        цитата, если в полях сдатчика/перевозчика его нет. Ядро из одного
        слова («полигон», «экология») — не цитата: нужно имя с ОПФ, как
        написано («ООО «Полигон»»), или ИНН."""
        if not str(doc_text or "").strip():
            return False
        full = _name_key(rec.get("counterparty"))
        core = _name_core(rec.get("counterparty"))
        if core and " " not in core:
            # одно слово: только вместе с ОПФ (полное имя отличается от ядра)
            core = full if full != core else ""
        inns = {re.sub(r"\D", "", str(rec.get(k) or "")) for k in ("inn", "receiver_inn")}
        inns = {i for i in inns if len(i) in (10, 12)}
        sides: set[str] = set()
        for line in str(doc_text).splitlines():
            pad = f" {_name_key(line)} "
            hits = [m.start() for m in re.finditer(rf"(?<= ){re.escape(core)}(?= )", pad)] if core else []
            for i in inns:
                hits += [m.start() for m in re.finditer(rf"(?<!\d){i}(?!\d)", pad)]
            if not hits:
                continue
            labels = [(m.start(), m.lastgroup) for m in _ACT_SIDE_RX.finditer(pad)]
            for h in hits:
                sides.add(next((s for p, s in reversed(labels) if p < h), "neutral"))
        return "receiver" in sides or sides == {"neutral"}

    def _fill_from(dst: dict, src_rec: dict, doc_text: str | None = None) -> tuple[list[str], str]:
        """Пустые второстепенные поля dst — из src_rec: (дописано, почему
        остальное не дописано — реквизиты другой стороны; '' — всё дописано).

        Волна ЗП-9 (GEN7-8): doc_text — текст документа (путь «ИИ-строка ↔
        запись из текста»): у записи из текста получатель и перевозчик не
        прочитаны (пусто — не «другая сторона»), а получатель ИИ-строки назван
        в этом тексте (_receiver_quoted) — получатель и его реквизиты
        дописываются; не назван — не дописываются, в причине «у записи из
        текста получатель не прочитан» (было: «≠ получатель записи «—»»)."""
        added: list[str] = []
        skipped_r: list[str] = []
        skipped_c: list[str] = []
        same_receiver = _same_party_name(_party(dst, "counterparty"), _party(src_rec, "counterparty"))
        dc, sc = _party(dst, "carrier"), _party(src_rec, "carrier")
        no_party = not _party(dst, "counterparty") and not dc
        recv_quoted = False
        own = ""
        if doc_text is not None and no_party and _party(src_rec, "counterparty"):
            # второй заход (ревью): получатель ИИ-строки — наша организация
            # (сдатчик) — не дописывается, даже если назван в тексте
            own = _own_org_receiver(src_rec)
            recv_quoted = not own and _receiver_quoted(src_rec, doc_text)
            if recv_quoted:
                same_receiver = True
                dst["counterparty"] = str(src_rec.get("counterparty") or "").strip()
                added.append(f"counterparty={dst['counterparty']}")
        same_carrier = _same_party_name(dc, sc) or (not dc and bool(sc))
        for k, v in src_rec.items():
            if k.startswith("_") or k in _KEY_FIELDS or v in (None, "", [], {}) \
                    or dst.get(k) not in (None, "", [], {}):
                continue
            if k in _RECEIVER_FIELDS and not same_receiver:
                skipped_r.append(f"{k}={v}")
                continue
            if k in _CARRIER_FIELDS and not same_carrier:
                skipped_c.append(f"{k}={v}")
                continue
            dst[k] = v
            added.append(f"{k}={v}")
        why = []
        if skipped_r and own:
            why.append(f"у записи из текста получатель не прочитан, а получатель ИИ-строки "
                       f"«{src_rec.get('counterparty') or '—'}» — наша организация ({own}): "
                       f"{', '.join(skipped_r)}")
        elif skipped_r and not _party(dst, "counterparty"):
            why.append(f"у записи из текста получатель не прочитан"
                       + (f", а получатель ИИ-строки «{src_rec.get('counterparty') or '—'}» в тексте "
                          f"документа не найден" if doc_text is not None and not recv_quoted
                          else f" (получатель ИИ-строки «{src_rec.get('counterparty') or '—'}»)")
                       + f": {', '.join(skipped_r)}")
        elif skipped_r:
            why.append(f"получатель по ИИ-строке «{src_rec.get('counterparty') or '—'}» ≠ получатель "
                       f"записи «{dst.get('counterparty') or '—'}»: {', '.join(skipped_r)}")
        if skipped_c:
            why.append(f"перевозчик по ИИ-строке «{src_rec.get('carrier') or '—'}» ≠ перевозчик "
                       f"записи «{dst.get('carrier') or '—'}»: {', '.join(skipped_c)}")
        return added, "; ".join(why)

    # ИИ-строки документа, разобранного по тексту, в extra не кладутся: ни
    # дубли текстовых записей, ни строки, в базу не принятые (сомнение
    # «впишите вручную») — отклонено/сомнение значит «не в базе», а сверка
    # отходов читает extra.disposal_acts как акты (ревью A2 28.10.2026, замечание 4)
    dropped: list = []
    for act in acts:
        if by_text and not text_rows:
            fkko = re.sub(r"\D", "", str(act.get("fkko") or ""))
            mass = _dec(act.get("mass_t"))
            receiver = str(act.get("counterparty") or "").strip()
            date_txt = str(act.get("date") or act.get("period") or "").strip()
            key = _act_key(fkko, date_txt, receiver, mass)
            twins = _twins(act, want_text=True)
            if twins:
                t = twins[0]
                t_key = _rec_key(t)
                had_recv = bool(_party(t, "counterparty"))
                added, not_added = _fill_from(t, act, text or None)
                tf = re.sub(r"\D", "", str(t.get("fkko") or "")) or fkko or "—"
                if not had_recv and _party(t, "counterparty"):
                    # волна ЗП-9 (GEN7-8): получатель записи из текста дописан по
                    # ИИ-строке (назван в тексте) — и в акт базы этой записи, если
                    # его получатель тоже пуст (не правлен вручную)
                    _fill_act_receiver(t_key, t)
                elif not had_recv and receiver and not _party(t, "counterparty"):
                    own_hit = _own_org_receiver(act)
                    add_doubt(rep, f"акт {tf}.получатель",
                              f"{receiver}" + (f", ИНН {act.get('inn')}" if act.get("inn") else ""),
                              "у записи из текста получатель не прочитан; "
                              + (f"{OWN_ORG_RECEIVER_DOUBT} ({own_hit}) — вероятно, модель перепутала "
                                 f"стороны акта (сдатчик), получатель не дописан" if own_hit else
                                 "получатель ИИ-строки "
                                 + ("в тексте документа не найден" if text
                                    else "текстом документа не подтверждён"))
                              + " — требует выбора: сверьте с актом и впишите получателя вручную "
                                "(вкладка ОТХОДЫ → акты)", src)
                rep.rejected.append(Rejected(
                    f"акт {tf}", f"{_mass_txt(mass)} т → {receiver or '—'}",
                    "дубль акта — объединён с записью из текста документа (та же позиция: "
                    "масса, код и период не противоречат, контрагент — получатель или перевозчик)"
                    + (f"; дописано: {', '.join(added)}" if added else "")
                    + (f"; не дописано — реквизиты другой стороны ({not_added})" if not_added else ""), src))
                dropped.append(act)
            elif _act_seen(key, seen):
                rep.rejected.append(Rejected(f"акт {fkko}", f"{_mass_txt(mass)} т → {receiver or '—'}",
                                             "дубль акта — уже взят из текста документа", src))
                dropped.append(act)
            else:
                add_doubt(rep,
                          f"акт {fkko or str(act.get('waste_name') or '')[:40] or '—'}",
                          f"{_mass_raw_txt(act.get('mass_t'))} т → {receiver or '—'}, {date_txt or 'без периода'}",
                          "акт уже взят из текста документа (детерминированный разбор "
                          "главнее ИИ-строк); эта ИИ-строка не принята (в базу и в "
                          "extra.disposal_acts не положена) — если в акте есть такая "
                          "позиция, впишите её вручную (вкладка ОТХОДЫ → акты)", src)
                dropped.append(act)
            continue
        raw_code = str(act.get("fkko") or "").strip()
        fkko = re.sub(r"\D", "", raw_code)
        mass = _dec(act.get("mass_t"))
        wname = str(act.get("waste_name") or "").strip()
        guessed = False
        if fkko and not text_rows:
            # ЭКОДОК-10: код ИИ-строки сверяется ДО записи акта — шаблон
            # «11111111111» (модель заполнила схему «11 цифр»), обрезанный код,
            # кода нет в каталоге ФККО: отказ, как у перечня отходов; строка в
            # extra.disposal_acts не кладётся (сверка отходов читает её как акт)
            code_prob = sanitize.fkko_code_problem(raw_code)
            if code_prob:
                rep.rejected.append(Rejected(
                    f"акт {fkko}",
                    f"{_mass_raw_txt(act.get('mass_t'))} т → {str(act.get('counterparty') or '').strip() or '—'}",
                    f"{code_prob} — акт не записан (ни в базу, ни в extra.disposal_acts)", src))
                dropped.append(act)
                continue
        if len(fkko) != 11:
            # объект Б: акт за 2 кв. 2026 (грунт 350 т → полигон)
            # ИИ вернул без кода — акт молча пропадал. Код — по наименованию
            # из базы/ООС (только полное совпадение, ревью Opus К4), с
            # пометкой fkko_guess и сомнением; иначе отказ виден в отчёте приёма.
            # Код из базы проходит тот же гейт: мусор прежнего приёма
            # («11111111111 твёрдые коммунальные отходы» в перечне -10) кодом
            # акта не становится
            fkko = _fkko_by_name(ctx, wname) or ""
            junk = sanitize.fkko_code_problem(fkko) if fkko else ""
            if not fkko or junk:
                why = "нет кода ФККО — впишите код вручную (вкладка ОТХОДЫ)"
                if junk:
                    why += f"; код по наименованию из базы/ООС «{fkko}» не взят: {junk}"
                m_prob = _act_mass_problem(act.get("mass_t"))
                if m_prob:
                    # ни кода, ни годной массы — не акт: в extra.disposal_acts не
                    # кладётся (строка без кода, но с массой — как прежде, в extra:
                    # её заменит запись разбора текста, К7)
                    why += f"; {m_prob}"
                    dropped.append(act)
                rep.rejected.append(Rejected(f"акт {wname[:40] or '—'}", f"{_mass_txt(mass)} т", why, src))
                continue
            guessed = True
        m_prob = _act_mass_problem(act.get("mass_t"))
        if m_prob:
            # отклонено по массе — не в базе и не в extra.disposal_acts: сверка
            # отходов читает extra как акты (ревью гейта актов, замечание 2)
            rep.rejected.append(Rejected(f"акт {fkko}", _mass_raw_txt(act.get("mass_t")), m_prob, src))
            dropped.append(act)
            continue
        if text and not text_rows and not _act_mass_confirmed(act, text):
            # Х-18: массы ИИ-строки в тексте документа нет — в базу и в extra
            # без подтверждения не идёт (сомнение, а не акт)
            add_doubt(rep, f"акт {fkko}",
                      f"{_mass_raw_txt(act.get('mass_t'))} т → {str(act.get('counterparty') or '').strip() or '—'}, "
                      f"{str(act.get('date') or act.get('period') or '').strip() or 'без периода'}",
                      MASS_NOT_IN_TEXT, src)
            dropped.append(act)
            continue
        if is_excluded(ctx, fkko):
            rep.rejected.append(Rejected(f"акт {fkko}", f"{_mass_txt(mass)} т",
                                         "отход исключён пользователем", src))
            continue
        # класс — по 11-му знаку кода; класс документа, отличный от кода, — сомнение
        hazard = hazard_by_code(fkko, act.get("hazard_class"), f"акт {fkko}", rep, src)
        receiver = str(act.get("counterparty") or "").strip()
        # ключ — по тому же тексту даты/периода, что ляжет в WasteAct.date:
        # иначе акт «за 2 квартал 2026» (период без даты) из парсера текста
        # и тот же акт от ИИ не узнавали друг друга (пачка 4)
        date_txt = str(act.get("date") or act.get("period") or "").strip()
        key = _act_key(fkko, date_txt, receiver, mass)
        replaced_note = ""
        ai_rec = None
        if text_rows and store:
            # наоборот: ИИ-запись этого документа уже в базе (старый приём без
            # текстового разбора) — текстовая запись главнее
            ai_twins = _twins(act, want_text=False)
            if ai_twins:
                r = ai_twins[0]
                rk = _rec_key(r)
                wa = next((a for a in ctx.waste_acts if _same_act(rk, _wa_key(a))), None)
                if wa is None:
                    # получателя акта пользователь уже поправил вручную — акт
                    # ИИ-записи узнаём по коду, массе и периоду, если такой один
                    loose = [a for a in ctx.waste_acts
                             if _same_act(rk[:3] + ("", rk[4]), _wa_key(a)[:3] + ("", _wa_key(a)[4]))]
                    wa = loose[0] if len(loose) == 1 else None
                other = None
                if wa is not None:
                    other = next((a for a in ctx.waste_acts
                                  if a is not wa and _same_act(key, _wa_key(a))), None)
                if other is not None:
                    # Ревью волны ЗБ (13.11.2026), база прежнего приёма вида
                    # ЭКОДОК-12: акт этого документа лежит в базе ДВАЖДЫ — с
                    # периодом (из другого файла того же акта) и ещё раз, от ИИ-
                    # строки этого документа (без даты). Раньше период дописывался
                    # во второй — выходило два одинаковых акта, 700 т вместо 350,
                    # сомнение «период не распознан» пропадало. Теперь второй
                    # акт удаляется как дубль (он — ровно то, что дала ИИ-строка:
                    # ключ совпал строго, дата не правлена); правленный вручную
                    # (получатель, дата) не трогается — сомнение.
                    ai_date = str(r.get("date") or r.get("period") or "").strip()
                    rec = dict(act)
                    rec["_src"], rec["_method"] = src, "text"
                    _fill_from(rec, r)
                    rec["_dup_of"] = _primary_src(rec) or "акт в базе"
                    store[store.index(r)] = rec
                    why = ("дубль акта (тот же код, период, получатель, масса) — уже в базе; "
                           "ИИ-запись этого документа в extra.disposal_acts заменена текстовой")
                    if _same_act(rk, _wa_key(wa)) and (not wa.date or wa.date == ai_date):
                        what = "без даты" if not wa.date else f"«{wa.date}»"
                        _drop_dup_act(wa)
                        why += (f"; дубль акта {what} удалён: тот же акт уже в базе с периодом "
                                f"«{_period_label(other)}» — второй раз его завела ИИ-строка этого "
                                "документа при прежнем приёме, масса учитывалась дважды")
                    else:
                        add_doubt(rep, f"акт {fkko}", f"{_mass_txt(mass)} т → {wa.receiver or '—'}, "
                                  f"{wa.date or 'без даты'}",
                                  f"в базе два акта с этим кодом и массой — «{_period_label(other)}» "
                                  f"(→ {other.receiver or '—'}) и этот: похоже на дубль (этот акт правлен "
                                  "вручную, программа его не трогает) — проверьте и удалите лишний "
                                  "(вкладка ОТХОДЫ → акты)", src)
                    rep.rejected.append(Rejected(f"акт {fkko}", f"{_mass_txt(mass)} т → {receiver or '—'}", why, src))
                    continue
                if wa is not None:
                    changed = []
                    for fld, k in (("name", "waste_name"), ("receiver", "counterparty"),
                                   ("carrier", "carrier"), ("operation", "operation"),
                                   ("license", "license"), ("carrier_license", "carrier_license")):
                        new = str(act.get(k) or "").strip()
                        old = str(getattr(wa, fld, "") or "").strip()
                        if new and new != old and (not old or old == str(r.get(k) or "").strip()):
                            setattr(wa, fld, new)
                            changed.append(f"{fld}: «{old or '—'}» → «{new[:60]}»")
                    ai_date = str(r.get("date") or r.get("period") or "").strip()
                    if date_txt and date_txt != wa.date and (not wa.date or wa.date == ai_date):
                        wa.date, wa.year, wa.quarter, wa.month = (date_txt,) + tuple(parse_period(date_txt))
                        changed.append(f"период: «{ai_date or '—'}» → «{date_txt}»")
                    rec = dict(act)
                    rec["_src"], rec["_method"] = src, "text"
                    _fill_from(rec, r)                  # поля, которые дал только ИИ, остаются
                    store[store.index(r)] = rec
                    rep.accepted.append(Accepted(
                        f"акт {fkko} ({act.get('operation', '')})",
                        f"{_mass_txt(mass)} т → {receiver} (ИИ-запись этого документа заменена текстовой"
                        + (f"; обновлено: {'; '.join(changed)}" if changed else "") + ")", src))
                    continue                            # акт уже в базе — второй не заводим
                ai_rec = r                              # ИИ-запись в базу не прошла — уступает текстовой
                replaced_note = " (ИИ-запись этого документа в extra.disposal_acts заменена текстовой)"
        reason = ""
        if _act_seen(key, seen):
            # дубль (повторная загрузка того же документа) — виден в отчёте
            # приёма, а не пропадает молча (ревью Opus В10)
            reason = "дубль акта (тот же код, период, получатель, масса) — уже в базе"
            if not key[2][0]:
                # Ревью волны ЗБ (13.11.2026), база прежнего приёма вида ЭКОДОК-12:
                # в базе и акт без даты (его завела запись ЭТОГО документа — её
                # основная запись лежит в extra), и тот же акт с периодом из
                # другого файла. По правилу Х-56 это один акт: акт без даты
                # удаляется, запись документа в extra получает пометку «_dup_of».
                # Акт без даты, у которого записи этого документа нет (внесён
                # вручную), не трогается
                dated = _undated_act_twins(ctx, key, str(act.get("carrier") or "").strip())
                und = next((a for a in ctx.waste_acts
                            if not _wa_key(a)[2][0] and _same_act(key, _wa_key(a))), None)
                own = next((x for x in store if isinstance(x, dict) and not x.get("_dup_of")
                            and _doc_base(x.get("_src")) == base and not _rec_key(x)[2][0]
                            and _same_act(_rec_key(x), key)), None)
                if dated and und is not None and own is not None:
                    _drop_dup_act(und)
                    own["_dup_of"] = _primary_src(own) or "акт в базе"
                    reason = (f"дубль акта — тот же код, масса и получатель, что у акта "
                              f"«{_period_label(dated[0][0])}», уже принятого в базу (в этом документе дата "
                              "не распознана); дубль акта без даты удалён: его завела запись этого "
                              "документа при прежнем приёме, масса учитывалась дважды — если это "
                              "другая передача, внесите акт с датой вручную (вкладка ОТХОДЫ → акты)")
        else:
            # Х-56: тот же акт, у одной из записей период не распознан
            pairs = _undated_act_twins(ctx, key, str(act.get("carrier") or "").strip())
            if pairs and not key[2][0]:
                # у ЭТОЙ записи нет даты и периода, акт с периодом уже в базе
                wa, how = pairs[0]
                reason = (f"дубль акта — тот же код, масса и получатель, что у акта «{_period_label(wa)}», "
                          "уже принятого в базу (в этом документе дата не распознана); масса второй раз "
                          "не учтена — если это другая передача, внесите акт с датой вручную "
                          "(вкладка ОТХОДЫ → акты)")
                if how == "carrier":
                    reason += (f"; контрагент записи «{receiver}» — перевозчик того акта "
                               f"(получатель — «{wa.receiver}»)")
                if len(pairs) > 1:
                    reason += (f"; таких актов в базе {len(pairs)}: "
                               + ", ".join(f"«{_period_label(a)}»" for a, _h in pairs[:4]))
            elif pairs:
                # в базе этот акт без периода (его дал документ, где дата не
                # распознана) — период дописывается в имеющуюся запись
                wa, how = pairs[0]
                old_key = _wa_key(wa)
                old_date = str(wa.date or "").strip()
                wa.date = date_txt
                wa.year, wa.quarter, wa.month = parse_period(date_txt)
                idx = next((i for i, a in enumerate(ctx.waste_acts) if a is wa), -1)
                if 0 <= idx < len(seen):
                    seen[idx] = _wa_key(wa)
                from_files: list[str] = []
                for r in store:
                    # записи extra этого акта без периода — период из этого документа
                    if not isinstance(r, dict) or _rec_key(r)[2][0] or not _same_act(_rec_key(r), old_key):
                        continue
                    if not str(r.get("period") or "").strip():
                        r["period"] = date_txt
                        r["_period_src"] = src
                    f = _src_file(r.get("_src"))
                    if f and f not in from_files:
                        from_files.append(f)
                reason = ("дубль акта — этот акт уже в базе без периода"
                          + (f" (из «{'», «'.join(from_files[:3])}», где дата не распознана)" if from_files else "")
                          + f": период «{date_txt}» дописан в имеющуюся запись"
                          + (f" (было «{old_date}»)" if old_date else "")
                          + ", масса не удвоена")
                if how == "carrier":
                    reason += (f"; получатель записи в базе «{wa.receiver}» по этому документу — "
                               f"перевозчик (получатель — «{receiver}») — проверьте получателя акта")
        if reason:
            if ai_rec is None and text_rows and extra is not None and not _twins(act, want_text=True):
                # текстовая запись документа-дубля (копия или скан акта, уже
                # принятого из другого файла) остаётся в extra: одна запись на
                # файл (удаление по файлу, голоса сверки — ЗА-5), а ИИ-строки
                # этого файла сверяются с ней (by_text) — без неё ИИ-строка
                # скана без даты шла общим путём и ложилась вторым актом (Х-56)
                rec = dict(act)
                rec["_src"], rec["_method"] = src, "text"
                rec["_dup_of"] = _primary_src(rec) or "акт в базе"
                if not isinstance(extra.get("disposal_acts"), list):
                    extra["disposal_acts"] = store
                store.append(rec)
            if ai_rec is not None:
                # акт уже в базе из другого файла (скан того же акта) или акт
                # ИИ-записи не узнан (получатель правлен, два акта с тем же
                # кодом/массой/периодом): ИИ-запись документа в extra заменяется
                # текстовой, а не удаляется — документ не остаётся без записи
                # (удаление по файлу, пометки сверки; ревью A2 28.10.2026, мелочь 5)
                rec = dict(act)
                rec["_src"], rec["_method"] = src, "text"
                _fill_from(rec, ai_rec)
                store[store.index(ai_rec)] = rec
                reason += "; ИИ-запись этого документа в extra.disposal_acts заменена текстовой"
            rep.rejected.append(Rejected(f"акт {fkko}", f"{_mass_txt(mass)} т → {receiver or '—'}", reason, src))
            continue
        if ai_rec is not None:
            store.remove(ai_rec)                        # текстовая принята — её положит act_text.merge_into
        seen.append(key)
        from ecodoc.core.sanitize_records import license_problem
        # период — из даты или текста «3 кв 2025»/«март 2025»: по нему
        # строятся год → квартал → месяц во вкладке и в журнале
        y, q, mo = parse_period(date_txt)
        lic = str(act.get("license") or "").strip()
        clic = str(act.get("carrier_license") or "").strip()
        carrier = str(act.get("carrier") or "").strip()
        # «181.0» и имя перевозчика в графе лицензии — не реквизиты
        for fld, val in (("license", lic), ("carrier_license", clic)):
            prob = license_problem(val)
            if prob and (re.fullmatch(r"\d+(\.\d+)?", val) or val.lower() == carrier.lower()):
                add_doubt(rep, f"акт {fkko}.{fld}", val, prob, src)
                if fld == "license":
                    lic = ""
                else:
                    clic = ""
        ctx.waste_acts.append(WasteAct(
            name=str(act.get("waste_name") or "").strip(), fkko_code=fkko,
            hazard_class=hazard, mass=mass,
            volume_m3=_dec(act.get("volume_m3")) or 0,
            density=_dec(act.get("density")) or 0,
            operation=str(act.get("operation") or "").strip(),
            carrier=carrier, carrier_license=clic,
            receiver=receiver,
            receiver_inn=str(act.get("inn") or "").strip(),
            license=lic, date=date_txt, year=y, quarter=q, month=mo,
            fkko_guess=guessed))
        rep.accepted.append(Accepted(
            f"акт {fkko} ({act.get('operation','')})", f"{_mass_txt(mass)} т → {receiver}{replaced_note}", src))
        if not y:
            # Х-56: акт без даты и периода, пары которому в базе нет, — принят,
            # но не молча: по кварталам его разнести нельзя
            add_doubt(rep, f"акт {fkko}", f"{_mass_txt(mass)} т → {receiver or '—'}", UNDATED_ACT_DOUBT, src)
        if guessed:
            add_doubt(rep, f"акт {fkko}", f"{wname[:60]} — {_mass_txt(mass)} т",
                      "код ФККО подобран по наименованию из базы/ООС (в акте кода нет) — проверьте", src)
    if dropped:
        # ИИ-дубли текстовых записей: _store_extras их не увидит; если такая
        # запись уже легла в extra (другой порядок вызовов) — убираем
        data["disposal_acts"] = [a for a in (data.get("disposal_acts") or [])
                                 if not any(a is d for d in dropped)]
        for d in dropped:
            dk = _rec_key(d)
            for r in [r for r in store if r is d
                      or (isinstance(r, dict) and r.get("_method") != "text"
                          and _doc_base(r.get("_src")) == base and _rec_key(r) == dk)]:
                store.remove(r)


# Х-281 (волна ЗП-4, зона B10): массы перечня wastes[] из ответа ИИ по
# документу вида «акт» (source_kind = act) в движение не пишутся — масса
# передачи учитывается через акты (ctx.waste_acts → apply_acts). Объект Б, прогон 16:
# ИИ по «акт отходов 2 кв 26.docx» вернул 81111112495 transferred 350 и used 350,
# used принималось в движение — позиция переставала быть «только из актов»
# (waste_agg._act_only), акт не сворачивался в проектный код 81110001495, в 2-ТП
# «использовано 350 + передано 350» по коду акта и нулевая строка проекта
ACT_WASTE_VIA_ACTS = ("масса из акта учитывается через акты (вкладка ОТХОДЫ → акты), "
                      "в движение ИИ-строкой не пишется")
ACT_WASTE_NOT_PARSED = ("акт не разобран как акт (записи акта от этого файла нет) — заведите акт "
                        "во вкладке ОТХОДЫ → акты; в движение ИИ-строкой не пишется")
# AI-6 / П4-12 (волна ЗП-5): акт этого файла в базе есть, но ИИ-строка перечня
# назвала отход, которого в его записях нет (ни тот же код, ни код той же группы) —
# причина ACT_WASTE_NOT_PARSED («записи акта от этого файла нет») была ложной.
# Шаблон: {fkko} — код ИИ-строки, {codes} — коды записей акта файла (через «, »)
ACT_WASTE_NOT_IN_ACT = ("в записях акта этого файла нет отхода {fkko} (коды акта: {codes}) — "
                        "проверьте строки акта (вкладка ОТХОДЫ → акты); в движение ИИ-строкой "
                        "не пишется")
# начало причины ACT_WASTE_NOT_IN_ACT (до подстановки) — для поиска в отчёте
ACT_WASTE_NOT_IN_ACT_HEAD = ACT_WASTE_NOT_IN_ACT.split("{", 1)[0]


def _act_waste_reason(act_codes: list[tuple[str, str]], fkko: str, name: str) -> str:
    """Причина, по которой масса ИИ-строки wastes[] документа-акта в движение
    не пишется (Х-281; AI-6 — одна функция для _merge_wastes и _collect):
    отход есть в записях акта этого файла — ACT_WASTE_VIA_ACTS; записи акта
    файла есть, отхода в них нет — ACT_WASTE_NOT_IN_ACT с кодами акта; записей
    акта файла нет — ACT_WASTE_NOT_PARSED."""
    if _act_covers(act_codes, fkko, name):
        return ACT_WASTE_VIA_ACTS
    if act_codes:
        from ecodoc.core import fkko as _cat
        codes = ", ".join(dict.fromkeys(_cat.fmt(c) for c, _n in act_codes))
        return ACT_WASTE_NOT_IN_ACT.format(fkko=fkko, codes=codes)
    return ACT_WASTE_NOT_PARSED


def _accounting_waste_reason(src: str, act_codes: list[tuple[str, str]], fkko: str, name: str,
                             fallback: str = "") -> str:
    """Причина, по которой масса ИИ-строки wastes[] бухгалтерского документа по
    имени (вид 'accounting': «Счет-фактура 15.pdf», «Счёт № 15.pdf») в
    движение не пишется — волна ЗП-9 (REV7-INT-1), одна функция для
    _merge_wastes и _collect, ворота Х-281 как у акта: записи акта этого файла
    есть — причина акта (_act_waste_reason: «масса из акта учитывается через
    акты» или «в записях акта нет отхода …»); записей нет — честная причина по
    заголовку документа (crosscheck.accounting_mass_reason: «счёт-фактура:
    масса движения — только через акт; заведите акт …»), без «без данных об
    отходах»; заголовка в имени нет — fallback (причина правила движения)."""
    if act_codes:
        return _act_waste_reason(act_codes, fkko, name)
    try:
        from ecodoc.intake.crosscheck import accounting_mass_reason
        why = accounting_mass_reason(src)
    except Exception:                       # noqa: BLE001 — помощник недоступен
        why = ""
    return why or fallback or ACT_WASTE_NOT_PARSED


def _pending_act_rows(ctx: ReportContext, data: dict, src: str, *, text: str = "",
                      text_kind: str | None = None) -> list[dict]:
    """ИИ-строки disposal_acts этого ответа, которые _merge_acts примет, — для
    пути кандидатов (_collect идёт ДО _merge_acts, акта ответа в ctx.waste_acts
    ещё нет; AI-6: причина у кандидата та же, что у слияния). Гейты те же, что
    у _merge_acts: вид документа (act_source_problem; акт уже разобран по тексту
    — ИИ-строки не принимаются, считаются текстовые записи extra), код ФККО
    (шаблон/некаталожный — нет; без кода — по наименованию, _fkko_by_name),
    масса (_act_mass_problem), масса в тексте фрагмента (mass_in_text), отход,
    исключённый пользователем. Код строки — в поле «fkko» копии."""
    from ecodoc.core import sanitize
    from ecodoc.core.waste_exclude import is_excluded
    acts = [a for a in (data.get("disposal_acts") or []) if isinstance(a, dict)]
    if not acts or _doc_base(src) in _text_act_sources(ctx):
        return []
    if act_source_problem(src, str(data.get("doc_type") or ""), text_kind=text_kind):
        return []
    out: list[dict] = []
    for a in acts:
        raw = str(a.get("fkko") or "").strip()
        code = re.sub(r"\D", "", raw)
        if code and sanitize.fkko_code_problem(raw):
            continue
        if len(code) != 11:
            code = _fkko_by_name(ctx, str(a.get("waste_name") or "").strip()) or ""
            if not code or sanitize.fkko_code_problem(code):
                continue
        if _act_mass_problem(a.get("mass_t")):
            continue
        if text and not _act_mass_confirmed(a, text):
            continue
        if is_excluded(ctx, code):
            continue
        out.append({**a, "fkko": code})
    return out


def _file_act_codes(ctx: ReportContext, data: dict, src: str, *, pending: bool = False,
                    text: str = "", text_kind: str | None = None) -> list[tuple[str, str]]:
    """(код, наименование) записей актов ЭТОГО файла, акт которых есть в базе
    (ctx.waste_acts): записи extra.disposal_acts с тем же файлом-источником
    (разбор текста, прежние ИИ-строки) и ИИ-строки этого ответа, которые
    _merge_acts принял (data["disposal_acts"] после него; в extra их положит
    _store_extras позже). Строка без кода — код подобран по наименованию тем же
    правилом, что у _merge_acts (_fkko_by_name).

    pending=True — вызов ДО _merge_acts (путь кандидатов _collect, AI-6): ИИ-строки
    ответа берутся те, что _merge_acts примет (_pending_act_rows; text и text_kind
    — для его гейтов), их коды считаются кодами базы."""
    in_base = {norm_fkko(a.fkko_code) for a in (ctx.waste_acts or [])}
    base = _doc_base(src)
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    rows = [r for r in (extra.get("disposal_acts") or [])
            if isinstance(r, dict) and _doc_base(r.get("_src")) == base]
    if pending:
        new = _pending_act_rows(ctx, data, src, text=text, text_kind=text_kind)
        in_base |= {r["fkko"] for r in new}
        rows += new
    else:
        rows += [r for r in (data.get("disposal_acts") or []) if isinstance(r, dict)]
    if not in_base:
        return []
    out: list[tuple[str, str]] = []
    for r in rows:
        name = str(r.get("waste_name") or "").strip()
        code = re.sub(r"\D", "", str(r.get("fkko") or ""))
        if len(code) != 11:
            code = _fkko_by_name(ctx, name)
        if len(code) == 11 and code in in_base and (code, name) not in out:
            out.append((code, name))
    return out


# Ревью волны ЗП-5 (AI-1): документ вида «other» (имя вида не дало) — акт ли он
# по содержанию. Записи акта файла сами по себе этого не доказывают: журнал
# учёта / сводка под нейтральным именем («Учёт отходов 2 кв 2026.pdf») тоже
# дают ИИ-строки передачи (disposal_acts), _merge_acts их законно принимает как
# акты журнала — и все массы перечня журнала (образовано 10, передано 4) уходили
# в сомнения «через акты» / «в записях акта нет отхода», позиция 40612001313 не
# заводилась, кандидаты — «отклонён». Тип от ИИ: акт/справка/УПД/накладная/
# талон — акт; журнал/учёт/сводка/отчёт — учётный документ (не акт)
_ACT_DOC_TYPE_RE = re.compile(
    r"(?<![а-яa-z])акт(?:а|е|ы|у|ом|ов|ах)?(?![а-яa-z])|справк|(?<![а-яa-z])упд(?![а-яa-z])|"
    r"передаточн|сч[её]т[\s-]*фактур|накладн|(?<![а-яa-z])ттн(?![а-яa-z])|талон|"
    r"(?<![a-z])acts?(?![a-z])|certificate|waybill|invoice", re.I)
_LEDGER_DOC_TYPE_RE = re.compile(
    r"журнал|(?<![а-яa-z])уч[её]т|сводк|сводн|отч[её]т|инвентаризац|(?<![а-яa-z])пэк(?![а-яa-z])|"
    r"journal|ledger|(?<![a-z])log(?![a-z])|report|summary|inventor", re.I)


def _head_title_kind(text: str) -> str | None:
    """Заголовок первичного документа в голове текста (_PRIMARY_TITLE_RE, первые
    ~3000 знаков): 'journal' — журнал учёта, 'act' — акт/справка о передаче,
    УПД, счёт-фактура, накладная, талон; None — заголовка нет."""
    head = str(text or "")[:_TEXT_HEAD_SPAN].lower().replace("ё", "е")
    m = _PRIMARY_TITLE_RE.search(head) if head.strip() else None
    if m is None:
        return None
    return "journal" if "журнал" in m.group(0) else "act"


# REV6-AI-4: документ по заголовку или типу от ИИ — акт / справка, а учётным
# (журнал, сводка) признан только по строкам перечня — сомнение, не молча
LEDGER_BY_ROWS_FIELD = "вид документа"
LEDGER_BY_ROWS_DOUBT = ("по заголовку или типу документа это акт / справка о передаче, но в перечне "
                        "отходов есть строки учётного документа (образовано без передачи или "
                        "образовано ≠ передано) — массы перечня приняты как из журнала учёта; если "
                        "это акт, масса учитывается через акты (вкладка ОТХОДЫ → акты): проверьте")


def _file_act_masses(ctx: ReportContext, src: str, acts=None) -> dict[str, list[Decimal]]:
    """{код: [масса, …]} записей акта ЭТОГО файла: extra.disposal_acts с тем же
    файлом-источником и строки disposal_acts ответа (acts); код без 11 цифр —
    по наименованию (_fkko_by_name), как у _file_act_codes."""
    base = _doc_base(src)
    extra = ctx.extra if isinstance(getattr(ctx, "extra", None), dict) else {}
    rows = [r for r in (extra.get("disposal_acts") or [])
            if isinstance(r, dict) and _doc_base(r.get("_src")) == base]
    rows += [r for r in (acts or []) if isinstance(r, dict)]
    out: dict[str, list[Decimal]] = {}
    for r in rows:
        code = re.sub(r"\D", "", str(r.get("fkko") or ""))
        if len(code) != 11:
            code = _fkko_by_name(ctx, str(r.get("waste_name") or "").strip())
        mass = _dec(r.get("mass_t") if r.get("mass_t") not in (None, "") else r.get("mass"))
        if len(code or "") == 11 and mass is not None and mass > 0:
            out.setdefault(code, []).append(mass)
    return out


def _act_mass_in_wrong_field(w: dict, gen: Decimal, act_codes: list[tuple[str, str]],
                             act_masses: dict[str, list[Decimal]]) -> bool:
    """REV6-AI-4 (волна ЗП-7): строка перечня «образовано» > 0 без передачи — масса
    акта этого файла, которую модель положила не в то поле: код строки покрыт
    записью акта файла (_act_covers) и «образовано» равно массе одной из этих
    записей или их сумме."""
    code = re.sub(r"\D", "", str(w.get("fkko") or ""))
    name = str(w.get("name") or "").strip()
    if not (code and act_codes and _act_covers(act_codes, code, name)):
        return False
    from ecodoc.core.waste_agg import fkko_group_match
    masses = [m for c, n in act_codes if c == code or fkko_group_match(code, name, c, n)
              for m in act_masses.get(c, [])]
    return bool(masses) and (gen in masses or gen == sum(masses))


def _ledger_rows(wastes, act_codes: list[tuple[str, str]] | None = None,
                 act_masses: dict[str, list[Decimal]] | None = None) -> bool:
    """F:AI-F2 (волна ЗП-6): в перечне wastes[] ответа есть строка учётного
    документа — «образовано» > 0 без передачи и использования либо «образовано»
    ≠ «передано». У акта (справки) о передаче таких строк нет: он называет
    только переданное (и использованное).

    Волна ЗП-7 (REV6-AI-4): строка «образовано» > 0 без передачи, код и масса
    которой совпадают с записью акта этого файла (act_codes, act_masses —
    _file_act_masses), — масса акта в чужом поле (частая ошибка модели у
    настоящего акта), а не признак учётного документа. Строка с кодом вне
    записей акта и «образовано» ≠ «передано» — признак, как прежде."""
    for w in wastes or []:
        if not isinstance(w, dict):
            continue
        gen = _dec(w.get("generated"))
        if gen is None or gen <= 0:
            continue
        moved = [_dec(w.get(k)) for k in ("transferred", "used", "neutralized")]
        moved = [m for m in moved if m is not None and m > 0]
        if not moved:
            if act_codes and _act_mass_in_wrong_field(w, gen, act_codes, act_masses or {}):
                continue
            return True
        tr = _dec(w.get("transferred"))
        if tr is not None and tr != gen:
            return True
    return False


def _other_doc_is_act(ctx: ReportContext, src: str, doc_type: str,
                      act_codes: list[tuple[str, str]], *, head: str = "",
                      wastes: list | None = None, acts: list | None = None) -> bool:
    """Документ вида «other» с записями акта этого файла (act_codes) — акт по
    содержанию (AI-1), а не учётный документ, который сам перечисляет передачи
    (ревью ЗП-5). Одно правило для _merge_wastes и _collect; по порядку:
      1) записи акта файла от детерминированного разбора текста (parsers.act_text,
         _method «text»: заголовок акта в начале текста, журнал/проект/договор
         по имени и тексту им исключены) — акт;
      2) заголовок в голове текста документа (head): журнал учёта — не акт,
         акт/справка/УПД/накладная/талон — акт (справка — кроме перечня с
         образованием, см. ниже);
      3) имя файла со словом учётного документа («Учёт…», «Журнал…», «Сводка…»,
         «Отчёт…») — не акт;
      4) тип от ИИ: журнал/учёт/сводка/отчёт — не акт; акт/справка/УПД — акт,
         кроме перечня с образованием;
      5) иначе (тип «иное»/пустой, заголовка нет) — не акт: массы перечня
         принимаются, как было до волны ЗП-5.
    Волна ЗП-6 (F:AI-F2): wastes — перечень ответа модели; строка с «образовано»
    > 0 без передачи/использования или с «образовано» ≠ «передано» (_ledger_rows)
    бывает только у учётного документа — на шагах 2 (заголовок «справка…») и 4
    (решает тип от ИИ) такой документ — не акт (было: сводка учёта под нейтральным
    именем, которую модель назвала «справкой» или «актом», теряла образование).
    Признак «код вне записей акта» в правило не входит (вернул бы двойной счёт).
    Волна ЗП-7 (REV6-AI-4): строка «образовано» без передачи с кодом и массой
    записи акта этого файла (записи extra и строки disposal_acts ответа — acts)
    признаком учётного документа не служит (_ledger_rows): акт со скана без
    полного заголовка, у которого модель положила массу в «образовано», — акт."""
    if not act_codes:
        return False
    if _doc_base(src) in _text_act_sources(ctx):
        return True
    ledger = _ledger_rows(wastes, act_codes, _file_act_masses(ctx, src, acts)) if wastes else False
    title = _head_title_kind(head)
    if title is not None:
        if title == "act" and ledger:
            m = _PRIMARY_TITLE_RE.search(str(head or "")[:_TEXT_HEAD_SPAN].lower().replace("ё", "е"))
            if m is not None and "справк" in m.group(0):
                return False
        return title == "act"
    name = _doc_base(src).replace("ё", "е")
    if _LEDGER_DOC_TYPE_RE.search(name):
        return False
    dt = str(doc_type or "").lower().replace("ё", "е")
    if _LEDGER_DOC_TYPE_RE.search(dt):
        return False
    return bool(_ACT_DOC_TYPE_RE.search(dt)) and not ledger


# ревью ЗП-10 (AI, замечание 2): заголовок документа — первые непустые строки
# текста (шапка с реквизитами + сам заголовок), а не любая строка его головы
_TITLE_LINES = 6
_TITLE_CHARS = 600
# заголовки иных документов (текст в нижнем регистре, «ё» → «е»): стоит такой
# раньше заголовка акта/справки — документ не акт, ворот акта нет
_OTHER_HEAD_TITLE_RE = re.compile(
    r"(?:^|\n)[^\nа-яa-z]{0,20}(?:отчет|журнал|протокол|договор|контракт|соглашени|паспорт|"
    r"программ|план|декларац|расчет|ведомост|реестр|сведени|приказ|положени|инструкц|"
    r"письм|заявк|выписк|свидетельств|лицензи|сч[её]т\w*\s+на\s+оплат|доверенност)\w*(?![а-яa-z])")


def _doc_title_window(low: str) -> str:
    """Начало текста до конца _TITLE_LINES-й непустой строки, не длиннее
    _TITLE_CHARS знаков — место, где стоит заголовок документа."""
    n = 0
    end = len(low)
    for mm in re.finditer(r"[^\n]*\n|[^\n]+$", low):
        if mm.group(0).strip():
            n += 1
            if n >= _TITLE_LINES:
                end = mm.end()
                break
    return low[:min(end, _TITLE_CHARS)]


def _other_head_gate(head: str, wastes=None) -> str:
    """Волна ЗП-10 (INT9-1, INT9-8): документ вида «other» БЕЗ записей акта
    файла (_other_doc_is_act тогда молчит) — причина, по которой массы его
    ИИ-строк перечня идут воротами акта (Х-281: сомнение, позиция не
    заводится, кандидат отклонён), '' — массы принимаются, как прежде.
    Лечится причина, а не имя: заголовок в голове текста (_head_title_kind) —
    акт или справка о передаче, УПД, накладная, талон — ACT_WASTE_NOT_PARSED;
    счёт-фактура — «счёт-фактура: масса движения — только через акт…»;
    «Справка о стоимости выполненных работ» — то же для неё (бухгалтерский
    документ). В перечне есть строки учётного документа (_ledger_rows:
    образовано без передачи, образовано ≠ передано) — не гейт; журнал учёта и
    документ без заголовка — как прежде."""
    low = _doc_title_window(str(head or "")[:_TEXT_HEAD_SPAN].lower().replace("ё", "е"))
    if not low.strip() or (wastes and _ledger_rows(wastes)):
        return ""
    # ревью ЗП-10 (AI, замечание 2): ворота — только по заголовку документа
    # (первые строки), а не по любой строке головы: журнал учёта или отчёт со
    # строкой «Акт приема-передачи № 5…» / «Справка о передаче… приложена»
    # ниже своего заголовка массы принимает, как прежде. Раньше стоит другой
    # заголовок (отчёт, журнал, протокол, договор…) — ворот нет
    other = _OTHER_HEAD_TITLE_RE.search(low)
    try:
        from ecodoc.intake.crosscheck import ACCOUNTING_MASS_ADVICE as advice
    except Exception:                       # noqa: BLE001 — помощник недоступен
        advice = "масса движения — только через акт; заведите акт (вкладка ОТХОДЫ → акты)"
    m = _PRIMARY_TITLE_RE.search(low)
    cost = _COST_NOTE_TITLE_RE.search(low)
    first = min((x.start() for x in (m, cost) if x is not None), default=None)
    if first is None or (other is not None and other.start() < first):
        return ""
    if cost is not None and (m is None or cost.start() <= m.start()):
        return f"справка о стоимости работ: {advice}"
    if m is None or "журнал" in m.group(0):
        return ""
    if re.search(r"сч[её]т[\s-]*фактур", m.group(0)):
        return f"счёт-фактура: {advice}"
    return ACT_WASTE_NOT_PARSED


def _act_covers(codes: list[tuple[str, str]], fkko: str, name: str) -> bool:
    """Отход fkko «name» — тот же, что в записи акта этого файла: код равен или
    код той же группы ФККО с вложенным наименованием (waste_agg.fkko_group_match —
    то же правило, по которому apply_acts сворачивает акт в проектный код)."""
    from ecodoc.core.waste_agg import fkko_group_match
    return any(c == fkko or fkko_group_match(fkko, name, c, n) for c, n in codes)


def _merge_wastes(ctx: ReportContext, data: dict, quotes: dict, src: str,
                  rep: ExtractionReport, *, text_kind: str | None = None, doc=None):
    # агрегированное движение из документа (напр. готовый журнал); акты идут
    # в ctx.waste_acts отдельно (_merge_acts) и потом сворачиваются apply_acts.
    # text_kind — вид документа по заголовкам текста (doc_text_kind): договор с
    # нейтральным именем перечень не пополняет, что бы ни сказала модель
    items = [(w, f"wastes[{j}]")
             for j, w in enumerate(data.get("wastes") or []) if isinstance(w, dict)]
    from ecodoc.core import sanitize
    from ecodoc.core.waste_exclude import is_excluded
    doc_type = str(data.get("doc_type") or "")
    _kind_w, _project_w, _lab_w = source_kind(src, doc_type)
    # Х-281: документ-акт — массы wastes[] только в сомнения (причина по тому,
    # разобран ли акт этого файла); записи актов файла — один раз на вызов.
    # AI-1 (волна ЗП-5): актом документ считается и по содержанию — вид по имени
    # «other» (справка «СПР_ТЭК_3 кв 26.pdf», скан «scan_0001.pdf»), но у файла
    # есть записи акта в базе. Раньше ворота смотрели только на имя файла: тот же
    # акт под нейтральным именем писал used = 350 в движение, заводил позицию кода
    # акта, и акт не сворачивался в проектный код. Признак «заголовок текста
    # молчит» (text_kind == '') не берётся: он и у журнала учёта, массы которого
    # законны (журнал без записей акта файла принимает массы, как раньше).
    # Ревью ЗП-5: записей акта файла мало — журнал учёта с нейтральным именем
    # сам даёт строки передачи; акт ли «other» — _other_doc_is_act (разбор текста,
    # заголовок текста doc, имя, тип от ИИ), то же правило у _collect
    # Волна ЗП-9 (REV7-INT-1): бухгалтерский документ по имени (accounting:
    # «Счет-фактура 15.pdf», «Счёт № 15.pdf») — те же ворота Х-281, что у акта:
    # с записями акта файла масса «через акты» (без сомнения «только из учётных
    # документов»), без них — сомнение с честной причиной по заголовку
    # (_accounting_waste_reason), позиция перечня не заводится (как у «УПД 15.pdf»
    # с тем же текстом). Было: позиция кода с массой 0 и причина «… без данных
    # об отходах», хотя данные в документе есть
    # Волна ЗП-10 (INT9-9, М9-35): и счёт на оплату («Счет 15.pdf», «Копия счета
    # на оплату 15.pdf»), которому вид бухгалтерского документа дают ворота
    # перечня (not_primary_kind), — строки с кодом и массой идут теми же
    # воротами (сомнение «счёт на оплату: масса движения — только через акт»),
    # а не отказом «без данных об отходах», хотя данные в документе есть
    np_kind_w = not_primary_kind(src, doc_type, acts=False, text_kind=text_kind)[0]
    acc_w = _kind_w == "accounting" or np_kind_w == "accounting"
    act_codes = _file_act_codes(ctx, data, src) if (_kind_w in ("act", "other", "accounting")
                                                    or acc_w) else []
    head_w = str(getattr(doc, "text", "") or "")
    is_act = _kind_w == "act" or acc_w or (_kind_w == "other" and _other_doc_is_act(
        ctx, src, doc_type, act_codes, head=head_w,
        wastes=data.get("wastes"), acts=data.get("disposal_acts")))
    # волна ЗП-10 (INT9-1, INT9-8): «other» без записей акта файла — по
    # заголовку текста (акт/справка о передаче, УПД, накладная, счёт-фактура,
    # справка о стоимости работ) ворота акта, а не масса прямо в движение
    head_gate_w = (_other_head_gate(head_w, data.get("wastes"))
                   if _kind_w == "other" and not is_act and not act_codes else "")
    if head_gate_w:
        is_act = True
    if (_kind_w == "other" and not is_act and act_codes and data.get("wastes")
            and _other_doc_is_act(ctx, src, doc_type, act_codes, head=head_w)):
        # REV6-AI-4 (волна ЗП-7): учётным документ признан только по строкам
        # перечня (образовано без передачи / образовано ≠ передано), а по
        # заголовку или типу от ИИ это акт / справка — не молча
        add_doubt(rep, LEDGER_BY_ROWS_FIELD, _doc_base(src), LEDGER_BY_ROWS_DOUBT, src)
    # коды, заведённые из протоколов лаборатории и ещё не подтверждённые
    # учётным/проектным документом: если позже придёт ООС с другим кодом той
    # же группы — код протокола из перечня уходит (порядок документов не
    # должен менять результат — ревью пачки 6)
    _reconcile_lab_twins(ctx, rep, src)
    # массы движения — только из учётных документов (пачка 6, F): из
    # протоколов лаборатории Л в базу объекта Б ушло «образовано 20,0 т»
    # волна ЗП-6 (Q-2-AI): форма 2-ТП (отходы) — учётная, если её год равен году
    # базы (год формы — по тексту первых листов документа, иначе по имени)
    from ecodoc.intake.crosscheck import _base_year
    mass_prob = movement_source_problem(
        src, doc_type, base_year=_base_year(ctx),
        text="\n".join(str(p or "") for p in list(getattr(doc, "pages", None) or [])[:2]))
    acc_fallback = mass_prob if acc_w else ""
    if acc_w:
        mass_prob = ""                      # масса бухгалтерского документа — воротами Х-281
    # ЭКОДОК-10: перечень отходов из договора (реквизитов, лицензии, выписки
    # НВОС, РНС) не пополняется и не правится — из договора ТКО в перечень
    # ушёл «11111111111 твёрдые коммунальные отходы» I класса и паспорт по
    # нему. Договор на отходы живёт в extra.waste_contracts (parsers/
    # waste_contracts, _merge_waste_contracts); перечень — из ООС/ПНООЛР,
    # паспортов, журналов, актов (то же правило — у кандидатов, _collect)
    np_reason = wastes_source_problem(src, doc_type, text_kind=text_kind)
    for w, qkey in items:
        raw_code = str(w.get("fkko") or "").strip()
        fkko = re.sub(r"\D", "", raw_code)
        what = f"{fkko} {str(w.get('name') or '')[:40]}".strip()
        if not fkko:
            continue
        if np_reason and not (np_kind_w == "accounting" and _waste_row_has_mass(w)):
            rep.rejected.append(Rejected("отход", what, np_reason, src))
            continue
        if is_excluded(ctx, fkko):
            rep.rejected.append(Rejected("отход", what,
                                         "исключён пользователем (удалён из перечня)", src))
            continue
        # шаблон «11111111111», неполный код, кода нет в каталоге — отказ
        # строкой с причиной до класса и сверок (раньше код не из 11 цифр
        # пропадал молча, а шаблон давал ещё и сомнение «класс по коду I»)
        code_prob = sanitize.fkko_code_problem(raw_code)
        if code_prob:
            rep.rejected.append(Rejected("отход", what, code_prob, src))
            continue
        # новый код из протокола лаборатории при отходе той же группы ФККО
        # (5 первых знаков + то же наименование — правило сверки отходов,
        # пачка 3) в базе/ООС — не отдельный отход, а расхождение кода
        # протокола с проектом (объект Б: 72310101394 лаборатории Л ↔ 72310202394
        # ООС): в перечень не заводится, конфликт — в сомнения и в сверку
        # отходов (запись протокола в extra.waste_passports). Код, который в
        # базе или в ООС есть сам, — не близнец (_same_group_waste)
        if _lab_w:
            twin, twin_name = _same_group_waste(ctx, fkko, str(w.get("name") or ""))
            if twin:
                add_doubt(rep, "отход", f"{fkko} {str(w.get('name') or '')[:40]}".strip(),
                          f"код из протокола лаборатории; в базе/ООС есть отход той же группы "
                          f"ФККО {twin} «{twin_name[:40]}» — в перечень не заведён: сверьте код "
                          f"в протоколе и в проекте (вкладка ОТХОДЫ → сверка отходов)", src)
                continue
        # перечень wastes[] из проектного документа повторяет таблицы ООС:
        # отход, который в ООС есть только в ДРУГОЙ стадии (эксплуатация
        # построенного здания при отчётности по стройке), в перечень площадки
        # не заводится и норматив фактом не становится — он уже лежит в
        # extra.oos_wastes и ждёт решения эколога (объект Б, пачка 5: по
        # четырём эксплуатационным отходам из ООС вышли паспорта)
        other = oos_other_stage(ctx, fkko) if _project_w else ""
        if other:
            add_doubt(rep, "отход", f"{fkko} {str(w.get('name') or '')[:40]}".strip(),
                      f"отход стадии «{other}» — только в перечне ООС, решение в "
                      f"«Проверке данных» (ОБЪЕКТ → Отходы → «Отходы из ООС»); в перечень "
                      f"площадки и в движение отходов не записан", src)
            continue
        if _kind_w == "oos" and not any(norm_fkko(x.fkko_code) == fkko for x in ctx.wastes):
            # Х-302 (волна ЗП-5): ИИ-отход тома ООС, кода которого нет ни в одной
            # разобранной таблице отходов проектных документов площадки (том из
            # нескольких файлов: «Раздел ПД №8_ООС.pdf.pdf» + «…ООС1.pdf»), — из
            # текста, не из таблиц: в перечень не заводится (объект А, прогон 9:
            # 40635001313 «всплывшие нефтепродукты…» с листа 87 — перечень 23 вместо
            # 22, паспорт и строки 2-ТП/ПЭК/кадастра). Таблиц нет ни у одного
            # документа (ООС без таблиц) — как прежде; код уже в перечне (учётный
            # документ, акт) — как прежде; ПНООЛР, ПОС и прочие проектные документы
            # (свой перечень отходов эксплуатации завода и т. п.) — как прежде
            t_codes = _oos_all_table_codes(ctx)
            if t_codes is not None and fkko not in t_codes:
                add_doubt(rep, OOS_TEXT_FIELD, f"{fkko} {str(w.get('name') or '')[:40]}".strip(),
                          OOS_TEXT_DOUBT, src)
                continue
        # класс — по 11-му знаку кода (класс документа, отличный от кода, —
        # сомнение «проверьте код»); каталог ФККО сверяется ДО записи:
        # выдуманные коды и групповые заголовки в перечень объекта не идут
        hazard = hazard_by_code(fkko, w.get("hazard_class"), f"отход {fkko}", rep, src)
        chk = sanitize.check_waste(fkko, w.get("name"), hazard)
        if not chk.ok:
            rep.rejected.append(Rejected(
                "отход", f"{fkko} {str(w.get('name') or '')[:40]}".strip(),
                chk.reason, src))
            continue
        if chk.suspect and chk.reason:
            add_doubt(rep, "отход", f"{fkko} {str(w.get('name') or '')[:40]}".strip(),
                      chk.reason, src)
        flow = next((x for x in ctx.wastes if norm_fkko(x.fkko_code) == fkko), None)
        act_why = ""
        if is_act:
            wname = str(w.get("name") or "").strip()
            act_why = (_accounting_waste_reason(src, act_codes, fkko, wname, acc_fallback) if acc_w
                       else head_gate_w or _act_waste_reason(act_codes, fkko, wname))
            if flow is None and act_why != ACT_WASTE_VIA_ACTS:
                # Х-281 (б): акта этого файла в базе нет — новая позиция не
                # заводится (свернуть её в проектный код нечем, в 2-ТП осталась
                # бы отдельная строка кода акта); код и наименование — в сомнении.
                # AI-6: то же, когда акт файла есть, но этого отхода в нём нет
                tail = f"; отход {fkko} «{wname[:60] or '—'}» в перечень не заведён"
                masses = [(attr, _dec(w.get(attr))) for attr in
                          ("generated", "transferred", "used", "neutralized")]
                masses = [(a, v) for a, v in masses if v is not None and v != 0]
                for attr, val in masses:
                    add_doubt(rep, f"отход {fkko}.{attr}", _num_plain(val), act_why + tail, src)
                if not masses:
                    add_doubt(rep, "отход", what, act_why + tail, src)
                continue
        marks = _lab_marks(ctx)
        if flow is None:
            flow = WasteFlow(fkko_code=fkko, hazard_class=hazard)
            ctx.wastes.append(flow)
            rep.accepted.append(Accepted("wastes[].fkko", fkko, src))
            if _lab_w:
                marks[fkko] = src           # заведён из протокола — до подтверждения
        if not _lab_w:
            marks.pop(fkko, None)           # код подтверждён учётным/проектным документом
        if int(flow.hazard_class or 0) != hazard:
            # в базе класс не по коду (прежний приём) — правится по коду, видимо
            rep.accepted.append(Accepted(
                f"отход {fkko}.hazard_class", f"{hazard} (по коду ФККО; в базе было "
                f"{flow.hazard_class or '—'})", src))
            flow.hazard_class = hazard
        if w.get("name") and not flow.name:
            flow.name = str(w["name"]).strip()
            rep.accepted.append(Accepted(f"отход {fkko}.name", flow.name, src))
        for attr in ("generated", "transferred", "used", "neutralized"):
            val = _dec(w.get(attr))
            if val is None or val == 0:
                continue
            # числа строк отчёта приёма и «Найденных данных» — обычной записью
            # (Х-209: str(Decimal) малой массы — «9E-7», читается как 9 т)
            if mass_prob:
                # ООС/ПНООЛР/ПОС — проектные количества; протокол лаборатории —
                # масса пробы: не движение за период
                add_doubt(rep, f"отход {fkko}.{attr}", _num_plain(val), mass_prob, src)
                continue
            if act_why:
                # Х-281: масса акта — через акты (apply_acts), не ИИ-строкой
                # перечня; в provenance.ai_values не попадает
                add_doubt(rep, f"отход {fkko}.{attr}", _num_plain(val), act_why, src)
                continue
            quote = quotes.get(f"{qkey}.{attr}", "") or \
                quotes.get(f"{qkey}.mass_t", "")
            unverified = quote_unverified(quotes, f"{qkey}.{attr}", f"{qkey}.mass_t")
            cur = getattr(flow, attr)
            if cur and cur != val:
                rep.conflicts.append(Conflict(f"отход {fkko}.{attr}",
                                              _num_plain(cur), _num_plain(val), src))
            elif not cur and unverified:
                add_doubt(rep, f"отход {fkko}.{attr}", _num_plain(val), unverified, src)
            elif not cur:
                setattr(flow, attr, val)
                ctx.provenance.setdefault("ai_values", []).append(
                    {"field": f"отход {fkko}.{attr}", "value": _num_plain(val),
                     "src": src, "quote": quote})
                rep.accepted.append(Accepted(f"отход {fkko}.{attr} (т)",
                                             _num_plain(val), src, quote))
    # проектный документ мог прийти перечнем wastes[] (без oos_wastes) — его
    # коды уже в базе, близнецы из протоколов сверяются и после прохода
    _reconcile_lab_twins(ctx, rep, src)


# коды, заведённые в перечень из протоколов лаборатории и ещё не
# подтверждённые учётным/проектным документом: {код ФККО: источник}
_LAB_MARKS_KEY = "wastes_from_lab"


def _lab_marks(ctx: ReportContext) -> dict:
    if not isinstance(ctx.extra, dict):
        ctx.extra = {}
    marks = ctx.extra.get(_LAB_MARKS_KEY)
    if not isinstance(marks, dict):
        marks = ctx.extra[_LAB_MARKS_KEY] = {}
    return marks


def _oos_codes(ctx: ReportContext) -> list[tuple[str, str]]:
    """(код, наименование) строк таблиц ООС/ПНООЛР (extra.oos_wastes)."""
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    out = []
    for x in extra.get("oos_wastes") or []:
        if isinstance(x, dict):
            out.append((re.sub(r"\D", "", str(x.get("fkko") or "")), str(x.get("name") or "")))
    return out


def _flow_has_facts(ctx: ReportContext, flow) -> bool:
    """По отходу уже есть массы (любое поле движения/размещения) или акты."""
    from dataclasses import fields as _fields
    for f in _fields(flow):
        v = getattr(flow, f.name, None)
        if isinstance(v, Decimal) and v:
            return True
    code = norm_fkko(flow.fkko_code)
    return any(norm_fkko(a.fkko_code) == code for a in ctx.waste_acts)


def _reconcile_lab_twins(ctx: ReportContext, rep: ExtractionReport, src: str) -> None:
    """Симметрия правила близнеца: код, заведённый из протокола лаборатории
    (маркер extra.wastes_from_lab), при появлении в базе/ООС отхода той же
    группы с другим кодом — из перечня уходит с сомнением, как если бы ООС
    пришёл первым. Ревью пачки 6: у объекта А пакет лаборатории Л «55504.26…»
    сортируется раньше «Раздел ПД №8_ООС», и в базе оставались оба кода
    (72310101394 и 72310202394) без единого сомнения. Если по коду протокола
    уже есть массы или акты — он остаётся, сомнение пишется."""
    marks = _lab_marks(ctx)
    if not marks:
        return
    for code, lab_src in list(marks.items()):
        flow = next((x for x in ctx.wastes if norm_fkko(x.fkko_code) == code), None)
        if flow is None or any(c == code for c, _ in _oos_codes(ctx)):
            marks.pop(code, None)       # убран пользователем или подтверждён проектом
            continue
        twin, twin_name = _same_group_waste(ctx, code, str(flow.name or ""),
                                            known_in_base=True, ignore=set(marks))
        if not twin:
            continue
        what = f"{code} {str(flow.name or '')[:40]}".strip()
        head = (f"код из протокола лаборатории ({_doc_base(lab_src) or '—'}); в базе/ООС "
                f"есть отход той же группы ФККО {twin} «{twin_name[:40]}» — ")
        marks.pop(code, None)
        if _flow_has_facts(ctx, flow):
            add_doubt(rep, "отход", what, head + "в перечне оставлен, по нему уже есть "
                      "массы/акты: сверьте код в протоколе и в проекте (вкладка ОТХОДЫ → "
                      "сверка отходов)", src)
            continue
        ctx.wastes.remove(flow)
        add_doubt(rep, "отход", what, head + "из перечня убран (код ООС ≠ коду протокола "
                  "той же группы): сверьте код в протоколе и в проекте (вкладка ОТХОДЫ → "
                  "сверка отходов)", src)


def _twin_names(a: str, b: str) -> bool:
    """Одно наименование отхода для правила близнеца: первые 40 знаков
    нормализованных строк (без скобок и пунктуации, ё→е) совпадают. Порог
    «70 % общих слов» из names_match здесь НЕ применяется — он склеивал
    разные отходы одной группы («Отходы пленки полиэтилена…» 43411002295 и
    «Лом и отходы изделий из полиэтилена…» 43411003515 — обе позиции ООС
    объекта А; ревью пачки 6)."""
    from ecodoc.parsers.protocol_tables import norm_name
    na, nb = norm_name(a), norm_name(b)
    if len(na) < 8 or len(nb) < 8:
        return False
    return na[:40] == nb[:40]


def _same_group_waste(ctx: ReportContext, fkko: str, name: str = "", *,
                      known_in_base: bool = False,
                      ignore: set | None = None) -> tuple[str, str]:
    """(код, наименование) «близнеца» — отхода в перечне площадки или в
    таблицах ООС (extra.oos_wastes) с другим кодом той же группы ФККО;
    ('', '') — нет. Правило: 5 первых знаков кода (7 23 101 01 39 4 ↔
    7 23 102 02 39 4) и совпадающее наименование (_twin_names — первые 40
    знаков, «Осадок (шлам) механической очистки…» ↔ «Осадок механической
    очистки…»); если наименования у записи протокола нет — первые 8 знаков.
    Сам код, уже лежащий в перечне или в ООС, близнеца не имеет — это тот же
    отход (ревью пачки 6: код протокола, который в ООС есть, отбрасывался
    как близнец соседа по группе). known_in_base — код проверяется, уже лежа
    в перечне (сверка заведённого); ignore — коды, не считающиеся близнецами
    (другие записи из протоколов)."""
    code = re.sub(r"\D", "", str(fkko or ""))
    if len(code) != 11:
        return "", ""
    base = [(norm_fkko(w.fkko_code), str(w.name or "")) for w in ctx.wastes]
    oos = _oos_codes(ctx)
    if any(c == code for c, _ in oos) or (not known_in_base and any(c == code for c, _ in base)):
        return "", ""
    nm = str(name or "").strip()
    skip = set(ignore or ())

    def twin(c: str, cname: str) -> bool:
        if len(c) != 11 or c == code or c in skip:
            return False
        if nm:
            return c[:5] == code[:5] and _twin_names(nm, cname)
        return c[:8] == code[:8]

    for c, cname in base + oos:
        if twin(c, cname):
            return c, cname
    return "", ""


def _sheet_stage(doc, src: str) -> tuple[str, str, bool]:
    """(стадия, почему, твёрдо) раздела документа, из которого пришёл чанк
    src — по составу тома / маркерам приложений / «ВИД:» (твёрдо) и
    нумерованным заголовкам текстовой части (нетвёрдо), детерминированно
    (parsers/oos_air_tables.sheet_stage_info; волна A, зона G2, К5).
    ("", "", True) — документа нет (старые вызовы, тесты), раздел не
    определён или не все листы чанка одной стадии."""
    if doc is None or not src:
        return "", "", True
    try:
        from ecodoc.parsers import oos_air_tables as oat
        return oat.sheet_stage_info(doc, src)
    except Exception:                       # карта листов не рушит приём
        return "", "", True


def _resolve_stage(table: list, num: str, ai_stage: str, sheet: str,
                   sheet_why: str, firm: bool = True) -> tuple[str, str, str]:
    """Стадия ИИ-строки/записи: таблица УПРЗА (двойник по № ИЗАВ) > твёрдая
    стадия листа-источника (состав тома, «ПРИЛОЖЕНИЕ N», «ВИД:») > стадия
    ИИ > нетвёрдая стадия листа (нумерованный заголовок текстовой части —
    совещательная: пустую стадию ИИ заполняет, названную не меняет; ревью
    G2: заголовок «3.10.2 … в период эксплуатации» объекта В тянулся на
    расчёт стройки). Возвращает (стадия, замечание, откуда: «таблица» /
    «лист» / «ИИ»); замечание непусто, когда стадия ИИ заменена
    (объект Б: «2704» из расчёта ИЗАВ 0001 в Приложении 3 «на период
    эксплуатации» ИИ назвал строительством) или оставлена вопреки листу."""
    from ecodoc.core import sanitize_sources as ss
    if num and table:
        if ai_stage and ss.text_twin(table, num, "", ai_stage) is not None:
            return ai_stage, "", "таблица"  # таблица подтверждает стадию ИИ
        if sheet and ss.text_twin(table, num, "", sheet) is not None:
            note = ""
            if ai_stage and ai_stage != sheet:
                note = (f"ИИ назвал стадию «{ai_stage}», а ИЗАВ №{num} в таблице УПРЗА и "
                        f"лист ({sheet_why}) — стадии «{sheet}»; взята «{sheet}»")
            return sheet, note, "таблица"
        if not ai_stage:
            twin = ss.text_twin(table, num, "", "")
            if twin is not None and ss.norm_stage(twin.get("stage")):
                return ss.norm_stage(twin.get("stage")), "", "таблица"
    if sheet and ai_stage and ai_stage != sheet:
        if firm:
            return sheet, (f"ИИ назвал стадию «{ai_stage}», а лист — в разделе стадии «{sheet}» "
                           f"({sheet_why}); взята стадия раздела"), "лист"
        return ai_stage, (f"ИИ назвал стадию «{ai_stage}», а лист — в разделе стадии «{sheet}» "
                          f"({sheet_why}): заголовок текстовой части — признак нетвёрдый, "
                          f"стадия ИИ оставлена; проверьте документ"), "ИИ"
    if sheet and not ai_stage:
        return sheet, "", "лист"
    return ai_stage, "", "ИИ"


def _mark_sheet_row(ctx: ReportContext, code: str, stage: str, src: str, why: str) -> None:
    """Сводной строке, заведённой этим чанком со стадией из нетвёрдого признака
    (заголовок текстовой части), — пометка «раздел» вместо «документ»: такая
    стадия не явная (stage_is_explicit), стройку площадки по ней не выводят."""
    from ecodoc.core import sanitize_sources as ss
    for r in ctx.extra.get("air_substances") or []:
        if isinstance(r, dict) and ss.norm_code(r.get("code")) == code \
                and ss.norm_stage(r.get("stage")) == stage and r.get("_src") == src \
                and r.get("_stage_from") == ss.STAGE_FROM_DOC and not r.get("_stage_sheet"):
            r["_stage_from"], r["_stage_sheet"] = ss.STAGE_FROM_SHEET, why
            return


# ЗП3-1 (волна ЗП-3, зона B10): ОДНО правило приёма веществ из ответа ИИ —
# _ai_pollutant_gate. Приёмка ЗП-1 (объект Б прогон 15, объект А прогон 7,
# объект В прогон 7): три пути _merge_pollutants писали в ctx.pollutants мимо
# пересчёта по источникам — (а) вещество воздуха без кода получало т/год ответа
# ИИ из любого документа (фон табл. 15 ООС объекта А в мкг/м³ — 320/2/152/1,9 «т/год»,
# справка УГМС объекта В 476/1/108/1,7: вкладка ВЫБРОСЫ 493,86 и 596,48 т при сводке
# 17,96 и 9,78), (б) массы и лимит воды и веществ без кода — без вида документа
# и единиц, (в) лимит (ВСВ) — любому коду, в том числе т/год строки источника
# (0301 = 0,871241 т ИЗАВ 6501 объекта Б; 0123 limit = norm — счёт вдвое) и
# доли ПДК таблицы рассеивания (0301 0,88 объекта А). Одна причина — одно правило,
# вызывается во всех местах; отказ — строка отчёта приёма с причиной, значение
# остаётся в кандидатах (путь кандидатов _collect — ПЛ-36, не дублируется).
_EMISSION_PERMIT_RE = re.compile(
    r"разрешени\w*\W+на\W+выброс|(?<![а-яa-z])всв(?![а-яa-z])|временно\W+согласованн", re.I)
# лимит сброса (ВСС) — из разрешения на сброс / решения о ВСС (тот же п. 2 для воды)
_DISCHARGE_PERMIT_RE = re.compile(
    r"разрешени\w*\W+на\W+сброс|(?<![а-яa-z])всс(?![а-яa-z])|временно\W+согласованн", re.I)
# проект нормативов сброса (НДС/ПДС) — проектный документ воды, даже когда
# классификатор имени его не узнаёт («Проект НДС.pdf» — вид other). Ревью ЗП3-1:
# голое «НДС» — и налог («цена с НДС» договора водоотведения), и утверждённые
# нормативы («Разрешение на сброс (НДС)») — признаком проекта не считается;
# разрешение на сброс / решение о ВСС проектным не бывает (проверяется раньше)
_WATER_PROJECT_RE = re.compile(
    r"проект\w*\s+(?:ндс|пдс|нормативов)|(?<![а-яa-z])проект(?![а-яa-z])|проектн\w*\s+документац", re.I)
# единицы концентрации (воздух и вода): мкг/м³, мг/м³, мг/дм³, мг/л, доли ПДК,
# «ПДК м.р.», «фоновая». OCR пишет «³» как «3», «з», «’», «'’», «1» (справка
# УГМС объекта В, лист 83: «мкг/м'’», «мкг/м’», «мг/м1»)
_CONC_MASSVOL = r"мк?г\s*/\s*(?:д?м(?:[3³зЗ'’‘\"”`´1]{1,2})?|л)(?![а-яa-z])"
# единицы концентрации в атмосферном воздухе (таблица фона — только они)
_CONC_AIR = r"мк?г\s*/\s*м(?:[3³зЗ'’‘\"”`´1]{1,2})?(?![а-яa-z])"
_CONC_UNIT = _CONC_MASSVOL + r"|доли\s+пдк|д\.\s*пдк|пдк\s*м\.?\s*р(?![а-яa-z])|фонов\w*"
_CONC_UNIT_RE = re.compile(_CONC_UNIT, re.I)
_CONC_AIR_RE = re.compile(_CONC_AIR, re.I)
# таблица фона на листе: заголовок «Таблица 15 - Фоновые концентрации …» /
# «Значения фоновых концентраций …» / графа «Фоновая концентрация (Сф)» С НАЧАЛА
# строки и разбивка по скоростям ветра (справка УГМС). Фраза «с учётом фоновых
# концентраций» в тексте инвентаризации и «фоновый створ» отчёта ПЭК по сбросам
# таблицей фона не считаются (ревью ЗП3-1: т/год и масса сброса уходили в отказ)
_BACKGROUND_HEAD_RE = re.compile(
    r"(?:^|\|\s?)(?:таблица\s*[\dа-я.]*\s*[-–—.:]?\s*)?(?:значени\w*\s+)?фонов\w*\s+концентрац")
_BACKGROUND_WIND_RE = re.compile(r"скорост\w*\s+ветра")
_CONC_NUM_BEFORE_RE = re.compile(r"(?<![\d.,])(\d+(?:[.,]\d+)?)[\s|:;,=()]*$")
_CONC_NUM_RE = re.compile(r"^\d+(?:[.,]\d+)?$")
_CONC_WORD_RE = re.compile(r"[а-яa-z]{4,}")
_CONC_NAME_STOP = frozenset({"вещества", "вещество", "веществ", "загрязняющие", "загрязняющее",
                             "прочие", "сумма", "всего"})

AIR_NOCODE_PROJECT_REASON = (
    "вещество без кода из проектного документа — масса не взята: в базу масса идёт пересчётом "
    "по источникам; укажите код")
# Х-242 (волна ЗП-4, зона B10)
AIR_NO_MASS_REASON = (
    "у вещества нет ни т/год, ни г/с, ни № источника — в перечень веществ не заведено (масса "
    "воздуха — пересчётом по источникам и сводным строкам)")
LIMIT_TAIL = "лимит задаётся разрешением или решением о ВСВ, либо вручную"
LIMIT_SOURCE_LINE_REASON = "т/год строки источника — не лимит ВСВ: " + LIMIT_TAIL
LIMIT_PROJECT_REASON = "т/год проектного документа — не лимит ВСВ: " + LIMIT_TAIL
LIMIT_NOT_PERMIT_REASON = ("документ — не разрешение на выброс и не решение о ВСВ: значение не "
                           "лимит ВСВ; " + LIMIT_TAIL)
LIMIT_NOT_WATER_PERMIT_REASON = ("документ — не разрешение на сброс и не решение о ВСС: значение не "
                                 "лимит ВСС; лимит задаётся разрешением или решением о ВСС, либо вручную")
# Ревью ЗП3-1: mass_limit по модели — ФАКТИЧЕСКАЯ масса «в пределах ВСВ/ВСС»
# (core/models.Pollutant); у завода с ВСВ её дают учётные документы — 2-ТП
# (воздух/водхоз) графа «в пределах ВСВ», отчёт ПЭК, инвентаризация, расчёт платы.
# Умолчание задания — лимит только из разрешения/решения о ВСВ; учётный документ
# без № источника и без метки проекта — СОМНЕНИЕМ «подтвердите» (не отказом), а
# переключатель extra.ai_limit_from_accounting = true принимает такой лимит
# (решение — за пользователем, вопрос в прогрессе зоны B10 волны ЗП-3)
LIMIT_FROM_ACCOUNTING_FLAG = "ai_limit_from_accounting"
_LIMIT_ACCOUNTING_KINDS = frozenset({"pek_report", "inventory_air", "stat_report", "declaration", "payment"})
_LIMIT_ACCOUNTING_RE = re.compile(
    r"(?<![а-яa-z])пэк(?![а-яa-z])|инвентаризац|(?<![\dа-яa-z])2\s*-?\s*тп(?![а-яa-z])|"
    r"расчет\w*\s+(?:размера\s+)?плат|декларац\w*\s+о\s+плат", re.I)
LIMIT_ACCOUNTING_DOUBT = (
    "масса в пределах / сверх ВСВ из учётного документа — в базу не записана: подтвердите по "
    "разрешению на выброс или решению о ВСВ, либо внесите вручную (принимать её из учётных "
    f"документов: extra.{LIMIT_FROM_ACCOUNTING_FLAG} = true)")
LIMIT_ACCOUNTING_WATER_DOUBT = (
    "масса в пределах / сверх ВСС из учётного документа — в базу не записана: подтвердите по "
    "разрешению на сброс или решению о ВСС, либо внесите вручную (принимать её из учётных "
    f"документов: extra.{LIMIT_FROM_ACCOUNTING_FLAG} = true)")
WATER_PROJECT_MASS_DOUBT = "масса сброса из проектного документа — не факт; внесите по учётным данным"
WATER_PROJECT_ITEM_DOUBT = ("вещество сброса из проектного документа — в перечень не заведено: "
                            "внесите по учётным данным")
WATER_AIR_CODE_REASON = ("код {code} — из перечня веществ АТМОСФЕРНОГО воздуха, а позиция отнесена к "
                         "сбросам: в перечень сбросов не заведено (проверьте среду)")
CONC_UNIT_REASON = "значение в единицах концентрации ({unit}) — не масса т/год"


def _is_emission_permit(src: str, kind: str, air: bool = True) -> bool:
    """Документ — разрешение на выброс / решение о ВСВ (для воды — на сброс /
    о ВСС): по имени файла. Вид «permit» классификатора — РАЗРЕШЕНИЕ НА
    СТРОИТЕЛЬСТВО (intake/classify), разрешительным для лимита не считается;
    вид «emission_permit» (когда появится в классификаторе) — считается."""
    if kind == "emission_permit":
        return True
    base = str(src or "").split(" (лист")[0].replace("ё", "е")
    return bool((_EMISSION_PERMIT_RE if air else _DISCHARGE_PERMIT_RE).search(base))


def _gate_page_text(doc, i: int) -> str:
    """Текст листа i (0-based) для проверки единиц: строки через « | », нижний
    регистр, ё → е; кэш на самом документе (чанков у ООС десятки)."""
    cache = getattr(doc, "_ai_gate_pages", None)
    if not isinstance(cache, dict):
        cache = {}
        try:
            doc._ai_gate_pages = cache
        except Exception:                   # объект без атрибутов — без кэша
            pass
    if i not in cache:
        pages = getattr(doc, "pages", None) or []
        raw = str(pages[i] or "") if 0 <= i < len(pages) else ""
        lines = [re.sub(r"\s+", " ", ln).strip() for ln in raw.splitlines()]
        cache[i] = " | ".join(ln for ln in lines if ln).lower().replace("ё", "е")
    return cache[i]


def _conc_unit_hit(it: dict, val, doc, src: str) -> str:
    """Единица концентрации у значения val элемента it («мкг/м3», «доли ПДК»…)
    либо «»: графа unit элемента, иначе текст листов src (doc.pages, листы из
    метки «(листы N–M)»; метки нет — все листы) — в строке таблицы с
    наименованием (или кодом) элемента число val стоит вплотную к единице
    концентрации: сразу после неё («Взвешенные вещества | мкг/м3 | 320» —
    pdf-текст кладёт ячейку на строку; «… | мкг/м³ | 476» — OCR) или сразу
    перед ней («320 мкг/м3»). Число, отделённое от единицы другим числом
    (масса т/год в строке «ПДК м.р. | 0,2 | 3 | 0,0258 | 0,871241», замер
    «мг/м3 | 45,2 | 0,388» отчёта ПЭК), не в счёт. Исключение — таблица фона
    (на листе заголовок «Фоновые концентрации …» с начала строки и разбивка «при
    скорости ветра» — _BACKGROUND_HEAD_RE/_BACKGROUND_WIND_RE): после мкг/м³ /
    мг/м³ идут концентрации по скоростям и направлениям ветра (объект А: «мкг/м3 |
    320 | 319 | 292 …»; объект В: «мкг/м’’ | ПО | 108 | 103» — OCR), любое число
    этого ряда до следующего наименования — концентрация. Водные мг/дм³ и мг/л
    — только число вплотную; «фонов…» единицей считается лишь перед числом
    («Фоновая | 0,2»), число перед этим словом — не концентрация (ревью ЗП3-1)."""
    unit = str(it.get("unit") or it.get("units") or "")
    m = _CONC_UNIT_RE.search(unit)
    if m:
        return m.group(0).strip()
    if val is None or doc is None:
        return ""
    pages = getattr(doc, "pages", None) or []
    if not pages:
        return ""
    try:
        from ecodoc.parsers.oos_air_tables import src_pages
        span = src_pages(src)
    except Exception:                       # карта листов не рушит приём
        span = None
    lo, hi = span if span else (1, len(pages))
    lo, hi = max(1, lo), min(len(pages), hi)
    from ecodoc.core import sanitize
    code = sanitize.norm_code(it.get("code"))
    keys = {w for w in re.findall(r"[а-яa-z]{4,}", _norm(it.get("name") or ""))
            if w not in _CONC_NAME_STOP}
    if code:
        keys.add(code)
    if not keys:
        return ""

    def num_eq(s: str) -> bool:
        try:
            return Decimal(s.replace(",", ".")) == val
        except (InvalidOperation, ValueError):
            return False

    def row_has_key(text: str) -> bool:
        cells = text.split("|")[-4:]       # строка таблицы: до трёх ячеек перед числом/единицей
        row = "|".join(cells)
        return any(k in row for k in keys)

    for i in range(lo - 1, hi):
        text = _gate_page_text(doc, i)
        if not text or not _CONC_UNIT_RE.search(text):
            continue
        background = bool(_BACKGROUND_HEAD_RE.search(text) and _BACKGROUND_WIND_RE.search(text))
        for u in _CONC_UNIT_RE.finditer(text):
            run = background and bool(_CONC_AIR_RE.fullmatch(u.group(0)))
            for n, tok in enumerate(t for t in re.split(r"[|\s]+", text[u.end():u.end() + 200]) if t):
                if n >= (8 if run else 1):
                    break
                if _CONC_NUM_RE.match(tok):
                    if num_eq(tok) and row_has_key(text[:u.start()]):
                        return u.group(0).strip()
                elif not run or _CONC_WORD_RE.search(tok):
                    break                       # следующее наименование — конец строки таблицы
            if u.group(0).lower().startswith("фонов"):
                continue                        # «0,52 | фоновый створ» — не единица числа
            before = _CONC_NUM_BEFORE_RE.search(text[:u.start()])
            if before and num_eq(before.group(1)) and row_has_key(text[:before.start()]):
                return u.group(0).strip()
    return ""


def _ai_pollutant_gate(ctx: ReportContext, it: dict, medium, src: str, doc=None,
                       attr: str = "") -> str:
    """ЗП3-1: можно ли взять позицию/значение ответа ИИ в перечень веществ
    (ctx.pollutants). Возвращает причину отказа; «» — можно. Одно правило для
    всех мест _merge_pollutants (без кода, массы воды и веществ без кода, лимит).

    attr — проверяемое значение («mass_norm», «mass_limit», «mass_over»,
    «t_year»); «» — позиция целиком (заводить ли запись).
      1) вещество воздуха БЕЗ КОДА из проектного документа (метка
         sanitize_sources.source_label не пуста: ООС, ПОС, ПНООЛР, проект НДВ;
         тот же признак, что candidate_is_project и ПЛ-36 в _collect) не
         заводится и массу не получает — масса воздуха в базу идёт пересчётом
         rebuild_air_masses по источникам и сводным строкам;
      2) mass_limit / mass_over — только из разрешения на выброс / решения о
         ВСВ (для воды — на сброс / о ВСС) по имени файла; никогда — из строки
         с № источника (т/год ИЗАВ), из проектного документа; из учётного
         документа (отчёт ПЭК, инвентаризация, 2-ТП, расчёт платы — без метки
         проекта) — сомнение LIMIT_ACCOUNTING_DOUBT, а при
         extra.ai_limit_from_accounting = true — можно (ревью ЗП3-1);
      3) вода: позиция из проектного документа (ООС, проект НДС, проект) —
         не факт сброса, запись не заводится (причина — сомнение
         WATER_PROJECT_MASS_DOUBT / WATER_PROJECT_ITEM_DOUBT); разрешение на
         сброс / решение о ВСС проектным не считается; код из перечня веществ
         атмосферного воздуха (refdata.official_air, четыре цифры в ответе:
         «0301 Углеводороды» объекта В) — отказ; код справочника ЗВ воды
         («6», «35» 2-ТП (водхоз) — после дополнения нулями «0006», «0035») —
         прежний путь (сомнение санитара, запись с массой);
      4) значение в единицах концентрации (графа unit элемента или единица
         вплотную к числу в строке таблицы листов src — _conc_unit_hit) —
         отказ из любого документа.
    attr «t_year» — валовый выброс строки воздуха до разбора по источникам:
    только п. 4 (остальное решает пересчёт по источникам).
    Тот же гейт — на пути кандидатов (_collect): отказ = кандидат «отклонён»
    с этой причиной (не автоприём)."""
    from ecodoc.core import sanitize
    from ecodoc.core import sanitize_sources as ss
    from ecodoc.core.models import Medium
    air = medium == Medium.AIR
    code = sanitize.norm_code(it.get("code"))
    if attr:
        val = _dec(it.get(attr))
        if val is not None and val != 0:
            unit = _conc_unit_hit(it, val, doc, src)
            if unit:
                return CONC_UNIT_REASON.format(unit=unit)
    if attr == "t_year":
        return ""
    kind, project = _doc_kind(src)
    base = str(src or "").split(" (лист")[0].replace("ё", "е")
    # разрешение на выброс/сброс, решение о ВСВ/ВСС — не проектный документ
    # («Разрешение на сброс ЗВ (НДС).pdf», «Разрешение на выброс (НДВ).pdf»)
    permit = _is_emission_permit(src, kind, air)
    project = not permit and (bool(ss.source_label(kind, project, src))
                              or (not air and bool(_WATER_PROJECT_RE.search(base))))
    if not air:
        if code and _water_air_code(it.get("code"), code):
            return WATER_AIR_CODE_REASON.format(code=code)
        if project:
            has_mass = any((_dec(it.get(a)) or 0) != 0 for a in ("mass_norm", "mass_limit", "mass_over"))
            return WATER_PROJECT_MASS_DOUBT if (attr or has_mass) else WATER_PROJECT_ITEM_DOUBT
    elif not code and project:
        return AIR_NOCODE_PROJECT_REASON
    if attr in ("mass_limit", "mass_over"):
        if it.get("source_number"):
            return LIMIT_SOURCE_LINE_REASON
        if project:
            return LIMIT_PROJECT_REASON
        if not permit:
            if kind in _LIMIT_ACCOUNTING_KINDS or _LIMIT_ACCOUNTING_RE.search(base):
                extra = getattr(ctx, "extra", None) if ctx is not None else None
                if isinstance(extra, dict) and extra.get(LIMIT_FROM_ACCOUNTING_FLAG) is True:
                    return ""
                return LIMIT_ACCOUNTING_DOUBT if air else LIMIT_ACCOUNTING_WATER_DOUBT
            return LIMIT_NOT_PERMIT_REASON if air else LIMIT_NOT_WATER_PERMIT_REASON
    return ""


def _water_air_code(raw, code: str) -> bool:
    """Код позиции сброса — код вещества АТМОСФЕРНОГО воздуха: есть в
    официальном перечне (refdata.official_air) и в ответе написан четырьмя
    цифрами («0301», «2908»). Короткий код справочника ЗВ воды («6», «35»)
    дополняется нулями до «0006»/«0035» — это не код воздуха (ревью ЗП3-1)."""
    if len(re.sub(r"\D", "", str(raw or ""))) < 4:
        return False
    try:
        from ecodoc.core.refdata import official_air
        return code in official_air()
    except Exception:                       # перечня нет — не угадываем
        return False


_GATE_DOUBTS = (WATER_PROJECT_MASS_DOUBT, WATER_PROJECT_ITEM_DOUBT,
                LIMIT_ACCOUNTING_DOUBT, LIMIT_ACCOUNTING_WATER_DOUBT)


def _gate_refusal(rep: ExtractionReport, field: str, value, why: str, src: str) -> None:
    """Отказ гейта — в отчёт приёма: «масса сброса из проектного документа» и
    «лимит из учётного документа — подтвердите» — сомнением (не факт либо не
    подтверждён, но и не ошибка распознавания), прочее — отказом."""
    if why in _GATE_DOUBTS:
        add_doubt(rep, field, value, why, src)
    else:
        rep.rejected.append(Rejected(field, str(value), why, src))


def _merge_pollutants(ctx: ReportContext, data: dict, medium, src: str,
                      rep: ExtractionReport, doc=None):
    """Вещества (выбросы/сбросы) из ООС/НДВ/НДС — только для своей среды.

    doc — ExtractedDoc документа (pages): стадия строки воздуха берётся по
    листу-источнику (раздел ООС, из которого пришёл чанк) — ИИ-строка без
    стадии наследует стадию листа, стадия ИИ, противоречащая листу,
    заменяется с сомнением; таблица УПРЗА главнее листа (_resolve_stage).
    Без doc — как раньше (волна A, зона G2, К5).

    Каждая позиция проходит проверку (core/sanitize): названия работ и виды
    сточных вод в перечень веществ не пускаются, код приводится к четырём
    знакам — иначе «301» и «0301» двоят одно вещество. Отклонённое не
    теряется: причина попадает в отчёт приёма, а сама позиция остаётся в
    кандидатах, где пользователь решает сам.
    Существующие непустые массы не перезаписываются (конфликт — на решение).

    ВЫБРОСЫ В ВОЗДУХ (сквозная проверка, 19.09.2026): г/с из сводной таблицы ООС
    легли в массу т/год, а вещества эксплуатации здания смешались со стройкой.
    Поэтому для воздуха: единицы различаются явно (g_s / t_year; mass_norm —
    только т/год), у строки есть стадия, а в ctx.pollutants массу пишет
    единственная функция — sanitize_sources.rebuild_air_masses(): Σ т/год по
    источникам отчётной стадии, сверка со сводным значением (> 5 % — сомнение
    с обоими числами), отказ значениям, похожим на г/с.

    ЗП3-1: всё, что идёт в ctx.pollutants мимо пересчёта (вещество воздуха без
    кода, массы и лимит воды, лимит ВСВ), и валовый выброс строки воздуха
    проходят ОДНО правило _ai_pollutant_gate (вид документа, № источника,
    единицы концентрации); отказ — строка отчёта приёма с причиной. doc воды
    передаётся так же, как воздуха (единицы по тексту листов).
    Числа строк отчёта — обычной записью (core.num.plain, Х-209: «9E-7»
    читалось как 9 т)."""
    from ecodoc.core import sanitize
    from ecodoc.core import sanitize_sources as ss
    from ecodoc.core.models import Medium, Pollutant
    from ecodoc.core.num import plain
    key = "pollutants_air" if medium == Medium.AIR else "pollutants_water"
    what = "воздух" if medium == Medium.AIR else "вода"
    air = medium == Medium.AIR
    items = [it for it in (data.get(key) or []) if isinstance(it, dict)]
    # перечень ИЗАВ документа прочитан из таблицы УПРЗА: ИИ-строка «№ ИЗАВ —
    # вещество» подтверждается табличным источником (номер и стадия) и его
    # составом; иначе — сомнение, заготовка не заводится (пачка 6, зона G)
    table = ss.text_records_of(ctx.extra.get("emission_sources") or [], src) \
        if air and isinstance(ctx.extra, dict) else []
    sheet, sheet_why, sheet_firm = _sheet_stage(doc, src) if air else ("", "", True)
    has_no2_no = air and (
        any(sanitize.norm_code(it.get("code")) in ("0301", "0304") for it in items)
        or any(x.medium == medium and sanitize.norm_code(x.code) in ("0301", "0304")
               for x in ctx.pollutants))

    def _shown(code: str, name: str, rec: dict) -> str:
        """Позиция для строки отказа: код, наименование и массы ответа ИИ."""
        ms = "; ".join(f"{a} = {plain(_dec(rec.get(a)))}" for a in ("mass_norm", "mass_limit", "mass_over")
                       if (_dec(rec.get(a)) or 0) != 0)
        return f"{code} {name}".strip() + (f" ({ms})" if ms else "")

    for it in items:
        code = str(it.get("code") or "").strip()
        name = str(it.get("name") or "").strip()
        if not code and not name:
            continue
        v = sanitize.check_substance(code, name, "air" if medium == Medium.AIR
                                     else "water")
        if not v.ok:
            rep.rejected.append(Rejected(f"вещество ({what})",
                                         f"{code} {name}".strip(), v.reason, src))
            continue
        code = v.code                      # нормализованный (или пустой)
        if not air:
            # ЗП3-1, п. 3: код атмосферного воздуха у сброса — отказ вместо «?»;
            # позиция проектного документа (ООС, проект НДС) — не факт сброса,
            # запись не заводится (сомнение). Единицы — по массам ниже. Код —
            # как в ответе (четыре цифры — код воздуха, короткий — справочник воды)
            why = _ai_pollutant_gate(ctx, it, medium, src, doc)
            if why:
                _gate_refusal(rep, f"вещество ({what})", _shown(code, name, it), why, src)
                continue
        if v.suspect and v.reason:
            rep.doubts.append(Rejected(f"вещество ({what})",
                                       f"{code or ''} {name}".strip(),
                                       v.reason, src))
        if air and has_no2_no and sanitize.is_nox_total(code, name):
            rep.rejected.append(Rejected(
                f"вещество ({what})", name,
                "«оксиды азота (NOx)» без кода — сумма 0301 и 0304, которые уже "
                "есть в перечне: двойной счёт", src))
            continue
        if air:
            stage = ss.norm_stage(it.get("stage"))
            s_num = ss.norm_source_number(it.get("source_number")) if it.get("source_number") else ""
            st_origin = "ИИ"
            if sheet or (table and s_num and not stage):
                stage, note, st_origin = _resolve_stage(table, s_num, stage, sheet, sheet_why,
                                                        sheet_firm)
                if note:
                    rep.doubts.append(Rejected(f"вещество ({what}) {code or name}.stage",
                                               ss.norm_stage(it.get("stage")), note, src))
            g_s = it.get("g_s")
            t_year = it.get("t_year") if it.get("t_year") not in (None, "") \
                else it.get("mass_norm")
            t_val = _dec(t_year)
            if t_val:
                doubt = sanitize.pdk_conflict(code, t_val) or \
                    ss.looks_like_g_s(t_val, g_s)
                if doubt:                   # в массу попало ПДК или г/с
                    rep.doubts.append(Rejected(
                        f"вещество ({what}) {code or name}.mass_norm", plain(t_val),
                        doubt + " — в массу (т/год) не записано", src))
                    t_year = None
                else:
                    # ЗП3-1, п. 4: число в единицах концентрации (фон, замер
                    # концентрации в отчёте ПЭК) — не строка выброса: ни к
                    # источнику, ни в сводку, ни в перечень
                    why = _ai_pollutant_gate(ctx, dict(it, t_year=t_year), medium, src, doc, "t_year")
                    if why:
                        t_key = "t_year" if it.get("t_year") not in (None, "") else "mass_norm"
                        _gate_refusal(rep, f"вещество ({what}) {code or name}.{t_key}", plain(t_val),
                                      why, src)
                        continue
            # «0401 Углеводороды» с теми же г/с и т, что у керосина 2732, —
            # та же строка расчёта, прочитанная дважды (объект Б); двойник
            # ищется и среди веществ источников/сводных строк базы — ИИ
            # вернул из распечатки АТП-Эколог (лист 156) только «0401», а
            # 2732 с теми же числами уже у ИЗАВ 6502 таблицы УПРЗА (К5)
            if code in ss.LEGACY_GROUP_CODES:
                me = dict(it, t_year=t_year)
                twin = next((o for o in items if o is not it
                             and sanitize.norm_code(o.get("code")) not in ss.LEGACY_GROUP_CODES
                             and ss.same_values(o if o.get("t_year") not in (None, "")
                                                else dict(o, t_year=o.get("mass_norm")), me)),
                            None)
                stored = "" if twin is not None else ss.legacy_twin(ctx, me, stage)
                if twin is not None or stored:
                    rep.rejected.append(Rejected(
                        f"вещество ({what})", f"{code} {name}".strip(),
                        (f"дубль {sanitize.norm_code(twin.get('code'))} "
                         f"{twin.get('name') or ''} с теми же г/с и т/год"
                         if twin is not None else f"дубль {stored} с теми же г/с и т/год")
                        + " — устаревший код группы не берём", src))
                    continue
            # строка печати одного ИЗАВ без № источника (распечатка АТП-Эколог
            # в приложении): тот же код и т/год, что у вещества источника
            # совместимой стадии, — не сводная таблица раздела. Уходит к
            # источнику и в air_substances с пометкой _line_of: в сводку
            # стадии не идёт и со сводной строкой не конфликтует (волна ЗА-1,
            # ЗА-28: «0301 … 0,871241» листов 143–150 = ИЗАВ 6501, «0337 …
            # 0,048992» листов 151–158 = 6502, «2704 … 0,003645» листа 88 =
            # 0001 — раньше три ложных РАСХОЖДЕНИЯ со сводкой листов 35–39).
            # Только для чанка из приложения с расчётами (твёрдая стадия
            # листа: «Приложение N» состава тома или шапка «ВИД:» УПРЗА):
            # сводная таблица текстовой части (раздел 5.5, листы 35–39) по
            # веществам единственного ИЗАВ 6503 (0123/0143/2908) совпадает с
            # его строкой, но сводной быть не перестаёт; без признаков
            # раздела (документ без состава тома, скан) — как прежде
            if code and not it.get("source_number") and sheet and sheet_firm:
                line = ss.source_line_twin(ctx, {"code": code, "g_s": g_s, "t_year": t_year},
                                           stage)
                if line is not None:
                    s_hit, _p_hit, note = line
                    num_hit = s_hit.get("number") or "—"
                    st_hit = stage or ss.norm_stage(s_hit.get("stage"))
                    label = ss.source_label(*_doc_kind(src), src)
                    ss.attach_to_source(ctx, s_hit.get("number"), st_hit,
                                        {"code": code, "name": name, "g_s": g_s, "t_year": t_year},
                                        origin=label, src=src)
                    ss.remember_source_line(ctx, code, name, st_hit, g_s, t_year, src,
                                            s_hit.get("number"), source=label)
                    rep.accepted.append(Accepted(
                        f"источник №{num_hit}: вещество",
                        f"{code} ({plain(g_s) or '—'} г/с, {plain(t_year) or '—'} т/год) — та же строка "
                        f"расчёта, что у ИЗАВ №{num_hit} в базе ({s_hit.get('_src') or '—'}); "
                        f"сводной строкой не считается", src))
                    if note:
                        rep.doubts.append(Rejected(f"источник №{num_hit}: вещество",
                                                   f"{code} {name}".strip(), note, src))
                    continue
            # строка таблицы «источник — вещество — г/с — т»: вернуть вещество
            # источнику (6503 «Сварочный пост» без веществ — объект Б)
            if it.get("source_number"):
                s_num = ss.norm_source_number(it.get("source_number"))
                twin_t = ss.text_twin(table, s_num, "", stage) if table else None
                hit = None
                # строка «№ ИЗАВ — вещество» не подтверждена таблицей — она не
                # сводная: ни к источнику, ни в air_substances, ни в массу
                # (ревью пачки 6: «не взята» в отчёте, а т/год лежал в базе)
                if table and twin_t is None:
                    rep.doubts.append(Rejected(
                        f"источник №{s_num or it.get('source_number')}: вещество",
                        f"{code or name}",
                        ss.unconfirmed_reason(ss.doc_of(src), table, it.get("source_number"),
                                              name, stage)
                        .replace("запись", "строка «источник — вещество»", 1), src))
                    continue
                if twin_t is not None and code and code not in {
                        ss.norm_code(p.get("code")) for p in twin_t.get("pollutants") or []
                        if isinstance(p, dict)}:
                    rep.doubts.append(Rejected(
                        f"источник №{s_num}: вещество", f"{code} {name}".strip(),
                        f"у ИЗАВ №{s_num} в таблице УПРЗА документа ({twin_t.get('_src') or '—'}) "
                        f"вещества {code} нет — к источнику не долито и в массу не взято "
                        f"(таблица главнее); проверьте документ", src))
                    continue
                else:
                    # заготовка ИЗАВ (перечень ещё не прочитан) получает метку
                    # происхождения и лист СВОЕГО документа: таблица из отчёта об
                    # инвентаризации/ПЭК — учёт (""), из ООС — «ООС»
                    lost: list = []
                    hit = ss.attach_to_source(ctx, it.get("source_number"), stage,
                                              {"code": code, "name": name,
                                               "g_s": g_s, "t_year": t_year},
                                              origin=ss.source_label(*_doc_kind(src), src),
                                              src=src, dropped=lost,
                                              doc_type=str(data.get("doc_type") or ""))
                    if lost and hit is not None:
                        # Х-304 (зона SS, ЗП-5): ИЗАВ — запись таблицы УПРЗА
                        # ДРУГОГО, не учётного документа, вещества в ней нет —
                        # не долито (таблица главнее); в сводку и массу не идёт
                        rep.doubts.append(Rejected(
                            f"источник №{hit.get('number') or s_num}: вещество",
                            f"{code} {name}".strip(),
                            f"у ИЗАВ №{hit.get('number') or s_num} в таблице УПРЗА "
                            f"({hit.get('_src') or '—'}) вещества {code or name} нет — строка "
                            f"ИИ к источнику не долита и в массу не взята (таблица главнее); "
                            f"проверьте документ", src))
                        continue
                if hit is not None:
                    stage = stage or ss.norm_stage(hit.get("stage"))
                    rep.accepted.append(Accepted(
                        f"источник №{hit.get('number')}: вещество",
                        f"{code or name} ({plain(g_s) or '—'} г/с, {plain(t_year) or '—'} т/год)", src))
            if code and not it.get("source_number") and not _dec(t_year) and not _dec(g_s):
                # Х-242: вещество с кодом без т/год, г/с и № источника сводной
                # строки не заводит — иначе пересчёт давал запись перечня с
                # нулём (объект А: «0301 0,88» — доли ПДК таблицы
                # рассеивания, лимит гейт отклонил верно, а 0301 с нулями
                # оставалась в перечне веществ инвентаризации/ПЭК). Принятый
                # гейтом лимит (разрешение на выброс, решение о ВСВ) — как
                # прежде: сводная строка нужна, чтобы лимиту было куда лечь
                lim = _dec(it.get("mass_limit"))
                lim_why = _ai_pollutant_gate(ctx, it, medium, src, doc, "mass_limit") if lim else ""
                lim_pdk = bool(lim) and bool(sanitize.pdk_conflict(code, lim))
                if not lim or lim_why or lim_pdk:
                    # отказ лимита напишет проход лимитов ниже — одна строка;
                    # лимит, равный ПДК, проход лимитов пропускает без строки
                    # (ревью ЗП-4: лимит 0301 = 0,2 из ООС — ни строки в отчёте)
                    if not t_val and not (lim_why and not lim_pdk):
                        rep.rejected.append(Rejected(f"вещество ({what})", _shown(code, name, it),
                                                     AIR_NO_MASS_REASON, src))
                    continue
            site = ss.site_stage(ctx)
            if stage and site not in ("", ss.STAGE_ALL) and stage != site:
                rep.doubts.append(Rejected(
                    f"вещество ({what}, {stage})", f"{code or ''} {name}".strip(),
                    f"строка стадии «{stage}» — отчётность площадки ведётся по "
                    f"стадии «{site}», в перечень веществ не смешивается "
                    f"(сменить: extra.site_stage)", src))
            if code:
                clash = ss.remember_substance(
                    ctx, code, name, stage, g_s, t_year, src,
                    source=ss.source_label(*_doc_kind(src), src))
                if clash:
                    rep.conflicts.append(Conflict(
                        f"вещество ({what}) {code}.t_year"
                        f"{' (' + stage + ')' if stage else ''}",
                        clash[0], clash[1], src))
                if stage and st_origin == "лист" and not sheet_firm:
                    _mark_sheet_row(ctx, code, stage, src, sheet_why)
                continue                    # массу запишет rebuild_air_masses
            if stage and site not in ("", ss.STAGE_ALL) and stage != site:
                continue                    # без кода и чужой стадии — не берём
            it = dict(it, mass_norm=t_year)  # без кода: прежний путь, но т/год
            # ЗП3-1 (а), п. 1: вещество без кода из проектного документа не
            # заводится и массу не получает (масса воздуха — пересчётом по
            # источникам); из учётного — дальше, через пп. 2 и 4
            why = _ai_pollutant_gate(ctx, it, medium, src, doc)
            if why:
                _gate_refusal(rep, f"вещество ({what})", _shown(code, name, it), why, src)
                continue
        # ЗП3-1 (б): каждая масса — через то же правило (лимит — только из
        # разрешения на выброс/сброс, единицы концентрации — отказ); ни одна
        # масса не взята — запись не заводится
        masses = []
        refused = False
        for attr in ("mass_norm", "mass_limit"):
            val = _dec(it.get(attr))
            if val is None or val == 0:
                continue
            why = _ai_pollutant_gate(ctx, it, medium, src, doc, attr)
            if why:
                _gate_refusal(rep, f"вещество ({what}) {code or name}.{attr}", plain(val), why, src)
                refused = True
                continue
            masses.append((attr, val))
        if refused and not masses:
            continue
        nm_key = sanitize.norm_name(name)
        p = next((x for x in ctx.pollutants if x.medium == medium and
                  ((code and sanitize.norm_code(x.code) == code)
                   or (not code and sanitize.norm_name(x.name) == nm_key))), None)
        if p is None:
            p = Pollutant(name=name, code=code, medium=medium)
            ctx.pollutants.append(p)
            rep.accepted.append(Accepted(
                f"вещество ({what})", f"{code} {name}".strip(), src))
        if name and not p.name:
            p.name = name
        if code and not p.code:
            p.code = code
        for attr, val in masses:
            doubt = sanitize.pdk_conflict(code, val)
            if doubt:                       # в графу массы попало ПДК
                rep.doubts.append(Rejected(
                    f"вещество ({what}) {code or name}.{attr}", plain(val), doubt, src))
                continue
            cur = getattr(p, attr)
            if cur and cur != val:
                rep.conflicts.append(Conflict(
                    f"вещество ({what}) {code or name}.{attr}", plain(cur), plain(val), src))
            elif not cur:
                setattr(p, attr, val)
                rep.accepted.append(Accepted(
                    f"вещество ({what}) {code or name}.{attr}", plain(val), src))
    if air:
        _apply_air_rebuild(ctx, rep, src)
        # лимит (ВСВ) — редкая графа; пишется только веществу отчётной стадии,
        # которое пересчёт уже завёл в перечень, и только из разрешения на
        # выброс / решения о ВСВ (ЗП3-1 (в): т/год строки ИЗАВ 6501 и доли ПДК
        # таблицы рассеивания ООС ложились лимитом)
        for it in items:
            code = sanitize.norm_code(it.get("code"))
            val = _dec(it.get("mass_limit"))
            if not code or not val or sanitize.pdk_conflict(code, val):
                continue
            why = _ai_pollutant_gate(ctx, it, medium, src, doc, "mass_limit")
            if why:
                _gate_refusal(rep, f"вещество ({what}) {code}.mass_limit", plain(val), why, src)
                continue
            p = next((x for x in ctx.pollutants if x.medium == medium
                      and sanitize.norm_code(x.code) == code), None)
            if p is None:
                continue
            if p.mass_limit and p.mass_limit != val:
                rep.conflicts.append(Conflict(
                    f"вещество ({what}) {code}.mass_limit", plain(p.mass_limit),
                    plain(val), src))
            elif not p.mass_limit:
                p.mass_limit = val
                rep.accepted.append(Accepted(
                    f"вещество ({what}) {code}.mass_limit", plain(val), src))


def _apply_air_rebuild(ctx: ReportContext, rep: ExtractionReport, src: str) -> None:
    """Пересчитать массы выбросов от источников и разложить итог по отчёту приёма
    (общая часть _merge_pollutants и _merge_sources)."""
    from ecodoc.core import sanitize_sources as ss
    res = ss.rebuild_air_masses(ctx)
    for label, value in res["accepted"]:
        rep.accepted.append(Accepted(label, value, src))
    for label, value, reason in res["doubts"]:
        rep.doubts.append(Rejected(label, value, reason, src))
    for label, old, new in res["conflicts"]:
        rep.conflicts.append(Conflict(label, old, new, src))
    for label, reason in res["removed"]:
        rep.rejected.append(Rejected("вещество (воздух)", label, reason, src))


def _store_extras(ctx: ReportContext, data: dict, src: str,
                  rep: ExtractionReport, pages: list | None = None,
                  span=None, *, text_kind: str | None = None, chunk: str = ""):
    """Акты и протоколы целиком складываем в extra — пригодятся формам.

    Протокол состава, таблицу которого уже разобрал детерминированный
    извлекатель (parsers/protocol_tables, запись с method == "table" из того
    же файла про тот же протокол/отход), ИИ-строками не дублируем: таблица
    главнее (замечание эколога 08.09.2026 — ИИ терял строки таблицы). Дата,
    лаборатория, аттестат ИИ-записи дописываются в табличную, если там пусто.

    Сквозная проверка (пачка 2): (1) более полная запись побеждает — если таблица
    прочитана не полностью, а ИИ-состав того же протокола даёт 99–101 %,
    ИИ-запись принимается (объект В, № 4); (2) состав принимается, только если
    номер протокола на листе с компонентами (pages/span чанка) совпадает с
    номером записи — иначе ИИ приписал состав чужого протокола из окна
    «листы 14–17» (объект Б, № 2); тот же отказ, если состав дословно повторяет
    таблицу другого протокола этого файла; (3) номер вида «55505-5»
    приводится к написанию лаборатории по записям разбора; (4) биотесты:
    табличная запись биотеста главнее ИИ-строк, ИИ-«биотест» без такого
    протокола в разборе файла (акт приёмки проб, шапка) отклоняется."""
    from ecodoc.parsers import protocol_tables as PT
    labels = {"disposal_acts": "акт/справка об утилизации",
              "lab_results": "протокол лаборатории"}
    # акты — только из учётных документов (то же правило, что в _merge_acts):
    # записи из таблиц ООС/протоколов в extra.disposal_acts не кладутся —
    # оттуда их читали сверка отходов и кандидаты (объект А, пачка 6:
    # 11 «актов» здания без периода стали WasteAct через кандидатов)
    from ecodoc.core import sanitize
    act_prob = act_source_problem(src, str(data.get("doc_type") or ""), text_kind=text_kind)
    _drop_private_keys(data.get("disposal_acts"))       # служебные поля ставит только код
    # текст листов фрагмента (pages/span чанка) — для сверки массы акта (Х-18)
    span_text = chunk
    if not span_text and pages and span:
        try:
            span_text = "\n".join(str(p or "") for p in pages[max(0, int(span[0]) - 1):int(span[1])])
        except (TypeError, ValueError, IndexError):
            span_text = ""
    for key, label in labels.items():
        for item in data.get(key) or []:
            if not isinstance(item, dict):
                continue
            if key == "disposal_acts":
                fkko = re.sub(r"\D", "", str(item.get("fkko") or ""))
                what = (f"{fkko or str(item.get('waste_name') or '')[:40] or '—'}: "
                        f"{_mass_raw_txt(item.get('mass_t'))} т → {item.get('counterparty') or '—'}")
                if act_prob:
                    rep.rejected.append(Rejected(label, what, act_prob, src))
                    continue
                # тот же гейт строки, что в _merge_acts: шаблонный/некаталожный
                # код, нет массы, масса меньше нуля — не акт, в extra не кладётся
                # (сверка отходов читает extra как акты). На пути «всё» такие
                # строки уже отклонил _merge_acts и сюда они не доходят; здесь —
                # scope «other» (только extras) (ревью гейта актов, замечание 2)
                row_prob = (sanitize.fkko_code_problem(str(item.get("fkko") or "").strip())
                            or _act_mass_problem(item.get("mass_t")))
                if row_prob:
                    rep.rejected.append(Rejected(label, what, row_prob, src))
                    continue
                if span_text and not _act_mass_confirmed(item, span_text):
                    # Х-18: массы строки нет в тексте листов этого фрагмента —
                    # в extra без подтверждения не кладётся (на пути «всё» такую
                    # строку уже отвёл _merge_acts; здесь — scope «other»)
                    add_doubt(rep, label, what, MASS_NOT_IN_TEXT, src)
                    continue
                if len(fkko) == 11 and item.get("hazard_class") not in (None, ""):
                    # класс в записи — по коду (сомнение о классе документа
                    # уже записал _merge_acts по той же записи)
                    item["hazard_class"] = hazard_by_code(
                        fkko, item.get("hazard_class"), f"акт {fkko}", None, src)
            item["_src"] = src
            existing = ctx.extra.setdefault(key, [])
            if item in existing:
                continue
            if key == "disposal_acts":
                # один акт из соседних чанков одного файла («A.pdf (листы 1–3)»
                # и «A.pdf (листы 3–5)») — одна запись в extra (ЗА-5, закрытие
                # волны A); записи из РАЗНЫХ файлов (скан и PDF того же акта)
                # нужны: удаление по файлу, голоса сверки
                base = _doc_base(src)

                def _k(r: dict) -> tuple:
                    return _act_key(re.sub(r"\D", "", str(r.get("fkko") or "")),
                                    str(r.get("date") or r.get("period") or "").strip(),
                                    str(r.get("counterparty") or "").strip(), _dec(r.get("mass_t")))

                k_item = _k(item)
                twin = next((r for r in existing if isinstance(r, dict) and r is not item
                             and _doc_base(r.get("_src")) == base and _same_act(k_item, _k(r))), None)
                if twin is not None:
                    rep.rejected.append(Rejected(
                        f"{label} → extra.{key}", what,
                        f"дубль акта из другого чанка того же файла («{twin.get('_src')}») — "
                        "в extra.disposal_acts одна запись на акт", src))
                    continue
                # тот же акт уже записан из ДРУГОГО файла (копия, скан — в том
                # числе запись без даты, Х-56): запись этого файла остаётся (одна
                # на файл), но с пометкой «_dup_of» — основная запись акта одна,
                # и кто читает extra как акты, второй раз его не посчитает
                # (Х-53 в: в снимке -11 лежали две записи одного акта грунта)
                car = str(item.get("carrier") or "")
                other = next((r for r in existing if isinstance(r, dict) and r is not item
                              and not r.get("_dup_of") and _doc_base(r.get("_src")) != base
                              and (_same_act(k_item, _k(r))
                                   or _undated_keys_match(k_item, _k(r), car, str(r.get("carrier") or "")))),
                             None)
                if other is not None:
                    item["_dup_of"] = _src_file(other.get("_src")) or "акт в базе"
            if key == "lab_results":
                verdict, doubt = _lab_item_verdict(ctx, item, src, pages, span)
                what = (f"№ {item.get('protocol_no') or '—'} "
                        f"{str(item.get('object') or '')[:60]}")
                if verdict == PT.WASTEWATER_KIND:
                    # волна ЗП-9 (T-4): протокол КХА сточной воды — не отказ
                    # «среда», а результаты для декларации о составе сточных
                    # вод (extra.ww_lab_results); в состав отходов не идёт.
                    # Второй заход (ревью): ворота «чей протокол» — те же, что у
                    # записи состава (ww_protocol_gate внутри store_ww_lab_results)
                    store_ww_lab_results(ctx, item, src, rep, span=span)
                    continue
                if verdict:
                    rep.rejected.append(Rejected(label, what, verdict, src))
                    continue
                if doubt:
                    # запись принята, но номер протокола на листе прочитан
                    # иначе — сомнение, а не молчаливый отказ (ревью Opus К3)
                    add_doubt(rep, label, what, doubt, src)
                    item["note"] = "; ".join(x for x in (str(item.get("note") or ""), doubt) if x)
                merged = item.pop("_merged_into", "")
                if merged:
                    how = item.pop("_merged_note", "") or (
                        "состав ИИ-разбора дописан в табличную запись "
                        "(таблица была прочитана не полностью)")
                    rep.accepted.append(Accepted(
                        f"{label} → extra.{key}", f"№ {merged}: {how}", src))
                    continue
            existing.append(item)
            brief = ", ".join(f"{k}={v}" for k, v in item.items()
                              if v and not k.startswith("_") and k != "substances")
            if key == "disposal_acts" and item.get("_dup_of"):
                brief += f" (ещё один экземпляр акта, уже записанного из «{item['_dup_of']}»)"
            rep.accepted.append(Accepted(f"{label} → extra.{key}", brief, src))


# ── протоколы КХА сточной воды → результаты декларации о сточных водах ─────
# Волна ЗП-9 (T-4): запись протокола, которую protocol_tables признал КХА
# сточной воды (wastewater_medium → признак WASTEWATER_KIND), раньше
# отклонялась «протокол измерений среды, не отхода», и декларацию о составе и
# свойствах сточных вод (development/ww_declaration) кормил только ручной ввод.
# Теперь её показатели — строками extra.ww_lab_results (читает генератор
# декларации); ручной ввод extra.ww_declaration не трогается. Каждая строка
# протокола — принята, отклонена или принята с сомнением (выпуск не назван):
# «принято + отклонено + сомнения = пришло».
WW_LAB_KEY = "ww_lab_results"
WW_LAB_LABEL = "протокол КХА сточной воды → декларация о составе сточных вод"
WW_LAB_ACCEPTED = "принято для декларации о составе сточных вод"
WW_NO_OUTLET_DOUBT = ("выпуск в протоколе не назван — укажите выпуск: строка принята для декларации о "
                      "составе сточных вод без номера выпуска")
WW_MANY_OUTLETS_DOUBT = ("в протоколе названы разные выпуски ({outlets}) — укажите выпуск: строка принята "
                         "для декларации о составе сточных вод без номера выпуска")
# тексты для пользователя — без ключей базы (волна ЗП-10)
WW_DUP_REASON = ("та же строка протокола уже принята для декларации о составе сточных вод "
                 "(другой фрагмент того же файла)")
WW_ROW_DUP_REASON = "та же строка протокола повторена в записи (дубль)"
WW_REREAD_DOUBT = "значение уточнено повторным разбором: было {old} → {new} — сверьте с протоколом"
# поля записи, где протокол называет выпуск («Сточная вода, выпуск № 1»)
_WW_OUTLET_FIELDS = ("outlet", "object", "sample_place", "place", "medium", "title")
# номер выпуска — 1–3 цифры (с буквой: «№ 3а»), после «№» — до 4 цифр; не год
# («выпуск 2026 г.», «выпуск 5 года» — не номер; волна ЗП-10, М9-39)
_WW_NOT_YEAR = r"(?![\d])(?!\s*(?:г\.|г(?![а-яё])|год))"
_WW_OUTLET_RE = re.compile(r"(?<![а-яёa-z])выпуск\w*\s*(?:(?:№|n|no\.?)\s*(\d{1,4}[а-яa-z]?)" + _WW_NOT_YEAR
                           + r"|(\d{1,3}[а-яa-z]?)" + _WW_NOT_YEAR + ")", re.I)
_WW_OUTLET_FIELD_RE = re.compile(r"№\s*\d{1,4}[а-яa-z]?|\d{1,3}[а-яa-z]?", re.I)
# единицы, которых у показателя сточной воды не бывает (состав отхода, воздух);
# «куб» — только «куб. м» («мг/куб. дм» — единица воды)
_WW_FOREIGN_UNIT_RE = re.compile(r"%|мг\s*/\s*кг|г\s*/\s*кг|мг\s*/\s*(?:м3|м³|куб\.?\s*м(?!г))|доли|процент",
                                 re.I)


def _ww_outlets(rec: dict) -> list[str]:
    """Номера выпусков, названные в полях записи протокола (_WW_OUTLET_FIELDS):
    поле outlet — число или «выпуск № N»; остальные — «выпуск № N»."""
    out: list[str] = []
    for k in _WW_OUTLET_FIELDS:
        v = str(rec.get(k) or "").strip()
        if not v:
            continue
        nums = [m.group(1) or m.group(2) for m in _WW_OUTLET_RE.finditer(v)]
        if k == "outlet" and not nums and _WW_OUTLET_FIELD_RE.fullmatch(v):
            nums = [v.lstrip("№").strip()]
        for n in nums:
            n = n.lower()
            if n not in out:
                out.append(n)
    return out


def ww_lab_entries(rec: dict, src: str, span=None) -> tuple[list[dict], list[tuple[str, str]], str]:
    """Строки протокола КХА сточной воды rec (ИИ-запись или табличная запись
    protocol_tables с признаком wastewater) для extra.ww_lab_results →
    (строки, отклонённые [(что, почему)], сомнение строк). Строка —
    {outlet, name, value, unit, date, file, page, protocol_no, lab, _src}:
    outlet — номер выпуска из протокола или '' (тогда сомнение «укажите
    выпуск»), value и unit — как в протоколе (без пересчёта), page — лист
    записи, иначе первый лист фрагмента span. Отклоняются строки без
    наименования, без числа в значении и в единицах состава отхода или воздуха
    (%, мг/кг, г/кг, мг/м³). Строки состава (substances) и отложенные строки
    среды табличной записи (rows_other) — обе."""
    from ecodoc.parsers import protocol_tables as PT
    outlets = _ww_outlets(rec)
    outlet = outlets[0] if len(outlets) == 1 else ""
    doubt = ("" if len(outlets) == 1 else
             WW_MANY_OUTLETS_DOUBT.format(outlets=", ".join(f"№ {o}" for o in outlets)) if outlets
             else WW_NO_OUTLET_DOUBT)
    page = rec.get("page")
    if page in (None, "") and span:
        try:
            page = int(span[0])
        except (TypeError, ValueError, IndexError):
            page = None
    if page in (None, ""):
        m = re.search(r"\(лист\w*\s+(\d+)", str(src or ""))
        page = int(m.group(1)) if m else None
    base = {"outlet": outlet, "date": str(rec.get("date") or "").strip(),
            "file": PT.src_file(src), "page": page,
            "protocol_no": str(rec.get("protocol_no") or "").strip(),
            "lab": str(rec.get("lab") or "").strip(), "_src": str(src or "")}
    rows = [s for s in list(rec.get("substances") or []) + list(rec.get("rows_other") or [])
            if isinstance(s, dict)]
    out: list[dict] = []
    rejected: list[tuple[str, str]] = []
    for s in rows:
        name = str(s.get("name") or "").strip()
        value = str(s.get("value") if s.get("value") is not None else "").strip()
        unit = str(s.get("unit") or "").strip()
        what = f"№ {base['protocol_no'] or '—'}: {name or '—'} = {value or '—'} {unit}".strip()
        if not name:
            rejected.append((what, "строка без наименования показателя"))
            continue
        if not re.search(r"\d", value):
            rejected.append((what, "нет числового значения показателя"))
            continue
        if unit and _WW_FOREIGN_UNIT_RE.search(unit):
            rejected.append((what, f"единица «{unit}» — не единица показателя сточной воды "
                                   f"(состав отхода или воздуха)"))
            continue
        row = dict(base, name=name, value=value, unit=unit)
        if row in out:
            # повтор строки внутри записи — не молча (принято + отклонено +
            # сомнения = пришло)
            rejected.append((what, WW_ROW_DUP_REASON))
            continue
        out.append(row)
    return out, rejected, doubt


WW_FOREIGN_CUSTOMER_DOUBT = ("заказчик {ref} «{cust}» — не наша организация, место отбора с адресом "
                             "площадки не сверено — чей это протокол, проверьте: строка принята для "
                             "декларации о составе сточных вод с сомнением")


def ww_protocol_gate(ctx: ReportContext, rec: dict) -> tuple[str, str]:
    """Второй заход ЗП-9 (ревью T-4): «чей это протокол» для записи протокола
    КХА сточной воды — те же ворота, что у ИИ-записи состава отхода
    (_lab_item_verdict): заказчик по карточке организации
    (PT.canonize_customer — на копии записи, сама запись не меняется; ранг 1 —
    сомнение waste_refdata.customer_doubt) и место отбора
    (_lab_foreign_site: адрес не площадки при чужом заказчике — отказ
    «протокол … другого объекта/лица», иначе сомнение). Чужой заказчик (ранг
    2), чьё место отбора с адресом площадки не сверено (адреса нет у записи
    или у площадки), — сомнение WW_FOREIGN_CUSTOMER_DOUBT: у строк
    extra.ww_lab_results заказчика нет, генератор декларации отличить чужой
    протокол не может (у записи состава это делает customer_rank
    потребителя). → (отказ, сомнение)."""
    from ecodoc.parsers import protocol_tables as PT
    from ecodoc.core.sanitize_records import site_address_tokens
    from ecodoc.core.waste_refdata import customer_rank
    if not isinstance(rec, dict):
        return "", ""
    chk = dict(rec)
    PT.canonize_customer(chk, ctx)
    cust_doubt = str(chk.pop("customer_doubt", "") or "")
    reject, site_doubt = _lab_foreign_site(ctx, chk)
    if reject:
        return reject, ""
    other = ""
    if not site_doubt and customer_rank(chk, ctx.organization) == 2:
        has_place = any(_lab_place_address(chk.get(k), k) or _lab_name_house_weak(chk.get(k), k)
                        for k in _LAB_PLACE_KEYS)
        site_known = any(_site_tokens(site_address_tokens, a, True) for a in _lab_site_addrs(ctx))
        if not (has_place and site_known):
            no = str(chk.get("protocol_no") or "").strip()
            cust = str(chk.get("customer") or "").strip() or f"ИНН {chk.get('customer_inn')}"
            other = WW_FOREIGN_CUSTOMER_DOUBT.format(ref=f"протокола № {no}" if no else "протокола",
                                                     cust=cust[:60])
    return "", "; ".join(x for x in (cust_doubt, site_doubt, other) if x)


def store_ww_lab_results(ctx: ReportContext, rec: dict, src: str,
                         rep: ExtractionReport | None = None, span=None, gate: bool = True) -> dict:
    """Положить строки протокола КХА сточной воды rec в extra.ww_lab_results
    (ww_lab_entries) и записать каждую в отчёт приёма: принята (WW_LAB_LABEL,
    «принято для декларации о составе сточных вод»), принята с сомнением
    (выпуск не назван), отклонена (причина). Та же строка того же файла уже в
    списке — отклонена как дубль. Ручной ввод extra.ww_declaration не
    трогается. → {"accepted": n, "doubts": n, "rejected": n}.

    Второй заход ЗП-9 (ревью T-4): gate=True — сначала ww_protocol_gate
    (заказчик и место отбора, как у записи состава отхода): отказ — все
    строки протокола в отклонённые с этой причиной (в список не идут), Σ
    сохраняется; сомнение — строки приняты с сомнением, в строке поле
    «doubt» с его текстом (генератору декларации — не печатать молча)."""
    if not isinstance(ctx.extra, dict):
        ctx.extra = {}
    store = ctx.extra.get(WW_LAB_KEY)
    if not isinstance(store, list):
        store = ctx.extra[WW_LAB_KEY] = []
    rows, bad, doubt = ww_lab_entries(rec, src, span=span)
    g_reject, g_doubt = ww_protocol_gate(ctx, rec) if gate else ("", "")
    got = {"accepted": 0, "doubts": 0, "rejected": 0}

    def _key(r: dict) -> tuple:
        return tuple(str(r.get(k) or "") for k in ("file", "protocol_no", "outlet", "date", "name",
                                                   "value", "unit"))

    def _place(r: dict) -> tuple:
        # та же строка протокола без значения: повторный разбор того же листа
        # с другим чтением значения заменяет прежнюю строку (как у lab_results).
        # Ревью ЗП-10 (AI, замечание 1): в месте — и лист (page, без него —
        # метка фрагмента _src): строки разных листов одного файла — разные
        # пробы, а не повторный разбор
        page = r.get("page")
        sheet = str(page) if page not in (None, "") else str(r.get("_src") or "")
        return tuple(str(r.get(k) or "") for k in ("file", "protocol_no", "outlet", "date", "name",
                                                   "unit")) + (sheet,)
    have = {_key(r) for r in store if isinstance(r, dict)}
    # строки, принятые ДО этого вызова (строки одной записи с одним показателем
    # и разными значениями — разные пробы, друг друга не заменяют). Ревью ЗП-10
    # (AI, замечание 1): заменяются только НЕПАРНЫЕ строки — сначала снимаются
    # точные совпадения (их значение подтверждено, это дубли), оставшиеся
    # прежние строки того же места и листа сопоставляются с оставшимися новыми
    # по порядку, одна к одной; лишние новые строки добавляются без замены
    before: dict = {}
    for i, r in enumerate(store):
        if isinstance(r, dict):
            before.setdefault(_place(r), []).append(i)
    if not g_reject:
        keys_new = {_key(r) for r in rows}
        for idxs in before.values():
            idxs[:] = [i for i in idxs if _key(store[i]) not in keys_new]
    for what, why in bad:
        got["rejected"] += 1
        if rep is not None:
            rep.rejected.append(Rejected("протокол КХА сточной воды", what, why, src))
    if g_doubt:
        doubt = "; ".join(x for x in (doubt, g_doubt) if x)
    for r in rows:
        what = (f"№ {r['protocol_no'] or '—'}: {r['name']} = {r['value']} {r['unit']}".strip()
                + (f" (выпуск № {r['outlet']})" if r["outlet"] else ""))
        if g_reject:
            got["rejected"] += 1
            if rep is not None:
                rep.rejected.append(Rejected("протокол КХА сточной воды", what, g_reject, src))
            continue
        if g_doubt:
            r["doubt"] = g_doubt
        if _key(r) in have:
            got["rejected"] += 1
            if rep is not None:
                rep.rejected.append(Rejected("протокол КХА сточной воды", what, WW_DUP_REASON, src))
            continue
        free = before.get(_place(r))
        if free:
            # повторный разбор: значение прочитано иначе — непарная прежняя
            # строка того же листа заменяется (по порядку, одна к одной), в
            # отчёт приёма — сомнение с прежним и новым значением
            idx = free.pop(0)
            old = store[idx]
            store[idx] = r
            have.discard(_key(old))
            have.add(_key(r))
            got["doubts"] += 1
            if rep is not None:
                rep.doubts.append(Rejected(WW_LAB_LABEL, what, "; ".join(x for x in (
                    WW_REREAD_DOUBT.format(old=old.get("value") or "—", new=r["value"]), doubt) if x), src))
            continue
        store.append(r)
        have.add(_key(r))
        if doubt:
            got["doubts"] += 1
            if rep is not None:
                rep.doubts.append(Rejected(WW_LAB_LABEL, what, doubt, src))
        else:
            got["accepted"] += 1
            if rep is not None:
                rep.accepted.append(Accepted(WW_LAB_LABEL, f"{what}: {WW_LAB_ACCEPTED}", src))
    if not rows and not bad:
        # протокол сточной воды без строк — не молча
        got["rejected"] += 1
        if rep is not None:
            rep.rejected.append(Rejected("протокол КХА сточной воды",
                                     f"№ {str(rec.get('protocol_no') or '—')}",
                                     g_reject or "в записи нет строк показателей — для декларации нечего "
                                                 "принять", src))
    return got


SURVEY_LAB_REASON = "изыскания: пробы грунта участка, не состав отхода"
SOIL_PROTOCOL_REASON = "протокол грунта изысканий — в данных изысканий"


def _soil_no_key(no) -> str:
    """Ключ номера протокола для сверки с протоколами изысканий: без пробелов и
    «№», нижний регистр, «т» (кириллица и латиница) ≡ «1» — путаница OCR
    («4т0000-00/00» ≡ «410000-00/00», «000т» ≡ «0001»)."""
    s = re.sub(r"[\s№]", "", str(no or "")).lower()
    return s.replace("т", "1").replace("t", "1")


def _lab_survey_reason(ctx: ReportContext, item: dict, src: str) -> str:
    """H-6 / F:INT-7 (волна ЗП-6): ИИ-запись lab_results из отчёта ИЭИ (вид
    документа «survey» по имени) — отказ SURVEY_LAB_REASON; номер протокола
    ИИ-записи совпал с протоколом в данных изысканий (extra.soil.protocols и
    протоколы биотеста грунта, путаница «т»/«1» учтена) — отказ
    SOIL_PROTOCOL_REASON: протоколы грунта ИЭИ — не протоколы отхода (было:
    биотесты грунта тома приложений ИЭИ принимались в lab_results). "" — нет.

    Волна ЗП-7 (CR6-2): отчёт ИЭИ с нейтральным именем («Том 2.pdf»,
    «Технический отчёт.pdf») программа узнаёт по тексту (survey_soil пишет его
    в extra.soil.source.file) — файл записи равен этому файлу (без регистра) —
    тоже SURVEY_LAB_REASON (было: записи состава грунта из него с номером, не
    попавшим в soil.protocols, принимались как протоколы отхода)."""
    if source_kind(src)[0] == "survey":
        return SURVEY_LAB_REASON
    extra = ctx.extra if isinstance(getattr(ctx, "extra", None), dict) else {}
    soil = extra.get("soil") if isinstance(extra.get("soil"), dict) else {}
    s_file = str((soil.get("source") or {}).get("file") or "").strip() \
        if isinstance(soil.get("source"), dict) else ""
    key = _soil_no_key(item.get("protocol_no"))
    nos = [str(p.get("no") or "") for p in soil.get("protocols") or [] if isinstance(p, dict)]
    bio = soil.get("biotest") if isinstance(soil.get("biotest"), dict) else {}
    nos += [str(x or "") for x in (bio.get("protocols") or [])]
    hit = next((n for n in nos if n and _soil_no_key(n) == key), "") if len(key) >= 3 else ""
    if hit:
        # точная причина — номер протокола изысканий — главнее общей «файл ИЭИ»
        where = str((soil.get("source") or {}).get("cipher") or s_file).strip()
        return f"{SOIL_PROTOCOL_REASON} (протокол № {hit}" + (f", изыскания {where}" if where else "") + ")"
    if s_file:
        from ecodoc.parsers import protocol_tables as PT
        if PT.src_file(src).strip().lower() == PT.src_file(s_file).strip().lower():
            return SURVEY_LAB_REASON
    return ""


def recheck_ai_biotest_acts(ctx: ReportContext) -> list[Rejected]:
    """H-3 (волна ЗП-6): ИИ-записи lab_results вида «биотест», которые теперь —
    после табличного разбора протоколов серии — признаются актом приёмки/отбора
    проб (PT.ai_biotest_act_reason непуст), снимаются из базы. Правило Х-300
    работало только при приёме самой ИИ-записи: акт, принятый раньше протоколов
    серии (раздельные партии), оставался в базе — итог зависел от порядка
    приёма. → [Rejected] снятых записей (для строки «✖» отчёта приёма: принято +
    отклонено = пришло); база без таких записей — []."""
    from ecodoc.parsers import protocol_tables as PT
    extra = ctx.extra if isinstance(getattr(ctx, "extra", None), dict) else {}
    labs = extra.get("lab_results")
    if not isinstance(labs, list):
        return []
    out: list[Rejected] = []
    keep = []
    for rec in labs:
        if (isinstance(rec, dict) and rec.get("method") != PT.METHOD
                and PT.is_biotest_kind(rec.get("kind"))):
            why = PT.ai_biotest_act_reason(ctx, rec, str(rec.get("_src") or ""))
            if why:
                out.append(Rejected(
                    "протокол лаборатории",
                    f"№ {rec.get('protocol_no') or '—'} {str(rec.get('object') or '')[:60]}".strip(),
                    f"{why}; запись снята из базы — протоколы серии приняты позже",
                    str(rec.get("_src") or "")))
                continue
        keep.append(rec)
    if out:
        extra["lab_results"] = keep
    return out


# единицы состава отхода (PT._norm_unit): «%», «% масс.», «мас.%», «мг/кг»,
# «г/кг», «доли»; «доли ПДК» — не состав (рассеивание в воздухе)
_LAB_COMP_UNITS = frozenset({"%", "мг/кг", "г/кг", "доли"})


def _lab_looks_like_composition(ctx: ReportContext, item: dict, src: str) -> bool:
    """Х-284, ветка (2): ИИ-запись вида не «состав» и не «биотест» проверяется
    как протокол состава, если в ней состав в единицах состава отхода (%,
    «% масс.», мг/кг, г/кг, доли — как PT._norm_unit), код ФККО (11 знаков)
    или наименование отхода (PT._object_signs: начинается как отход), либо
    номер протокола, по которому в ЭТОМ файле есть табличная запись состава
    (PT.find_in_file по номеру в написании лаборатории). Ревью ЗП-4: протокол
    отхода с кодом и составом в мг/кг или «% масс.» при виде «протокол»/пустом
    уходил в ветку (3) и отклонялся как «среда»."""
    from ecodoc.parsers import protocol_tables as PT
    from ecodoc.core.waste_agg import norm_fkko
    for s in PT._real_subs(item):
        raw = str(s.get("unit") or "").replace(" ", "").lower()
        if raw and "пдк" not in raw and PT._norm_unit(raw) in _LAB_COMP_UNITS:
            return True
        if not raw and str(s.get("percent") or "").strip():
            return True
    if len(norm_fkko(item.get("fkko") or "")) == 11:
        return True
    for k in PT._AI_WASTE_NAME_KEYS:
        n = str(item.get(k) or "").strip()
        if n and PT._object_signs(n)[0]:
            return True
    no = str(item.get("protocol_no") or "").strip()
    if not no:
        return False
    full = _infer_series_no(ctx, src, PT.full_protocol_no(ctx, src, no), kind=PT.KIND)
    t = PT.find_in_file(ctx, src, item.get("fkko"), str(item.get("object") or ""), full, kind=PT.KIND)
    return t is not None and PT.src_file(t.get("_src")) == PT.src_file(src)


def _lab_air_conc_reason(item: dict) -> str:
    """Отказ ИИ-записи протокола, все показатели которой С ЕДИНИЦЕЙ —
    концентрации в воздухе/газе (г/м3, мг/м3, мкг/м3, мг/нм3), а кода ФККО и
    наименования отхода в ней нет: протокол замеров выбросов/воздуха, не состав
    отхода (объект В, прогон 9: «хим» 0000-00, замеры выбросов ресторана 2005 г. из
    приложения ООС). AI-7 (волна ЗП-5): строки без единицы не считаются — одной
    такой строки хватало, чтобы протокол выбросов чужого объекта шёл в
    lab_results. Единицы концентрации в воздухе (г/м3, мг/м3, мкг/м3, мг/нм3,
    г/м³, г/куб.м) — одно правило с waste_refdata (_AIR_CONC_UNIT_RX, П4-14 зоны
    PT; свой шаблон analyzer больше не держит)."""
    from ecodoc.parsers import protocol_tables as PT
    from ecodoc.core.waste_agg import norm_fkko
    from ecodoc.core.waste_refdata import _AIR_CONC_UNIT_RX as air_rx
    units = [str(s.get("unit") or "").replace(" ", "").lower() for s in PT._real_subs(item)]
    units = [u for u in units if u]
    if not units or not all(air_rx.search(u) for u in units):
        return ""
    if len(norm_fkko(item.get("fkko") or "")) == 11:
        return ""
    for k in PT._AI_WASTE_NAME_KEYS:
        n = str(item.get(k) or "").strip()
        if n and (PT._object_signs(n)[0] or PT._WASTE_ANY_RX.search(PT._no_yo(n))):
            return ""
    return (f"{PT.AI_MEDIUM_REASON} — показатели в {', '.join(sorted(set(units)))} (концентрации в "
            f"воздухе/газе), кода ФККО и наименования отхода в записи нет")


# слова наименования отхода, по которым два отхода не различить: общий вид
# («отходы», «лом», «остатки», «смесь»…) и служебные слова
_WASTE_NAME_GENERIC = frozenset({"отход", "остат", "смесь", "проче", "прочи", "издел", "матер",
                                 "загря", "незаг", "куско", "форме", "форма", "виде", "образ",
                                 "содер", "котор", "также", "числе"})


def _waste_name_stems(name) -> list[str]:
    """Первые 5 букв значимых слов наименования отхода (от 4 букв, без общих
    слов _WASTE_NAME_GENERIC и скобок) — первые три."""
    s = re.sub(r"\([^)]*\)", " ", str(name or "").lower().replace("ё", "е"))
    out = []
    for w in re.findall(r"[а-яa-z]{4,}", s):
        if w[:5] not in _WASTE_NAME_GENERIC and w[:5] not in out:
            out.append(w[:5])
    return out[:3]


def _waste_names_similar(a, b) -> bool:
    """Наименования отходов — об одном отходе: общее начало (первые 5 букв)
    хоть одного из первых значимых слов; судить не по чему (у одной стороны
    значимых слов нет) — похожи."""
    sa, sb = _waste_name_stems(a), _waste_name_stems(b)
    return not (sa and sb) or bool(set(sa) & set(sb))


def _fkko_catalog_name(code) -> str:
    """Наименование кода ФККО по каталогу ('' — кода нет или каталога нет)."""
    from ecodoc.core.waste_agg import norm_fkko
    c = norm_fkko(code or "")
    if len(c) != 11:
        return ""
    try:
        from ecodoc.core import fkko as _cat
        return str((_cat.codes().get(c) or {}).get("name") or "")
    except Exception:                       # noqa: BLE001 — каталог недоступен
        return ""


def _lab_wastes_differ(item: dict, table: dict) -> bool:
    """CR6-1 (волна ЗП-7): ИИ-запись протокола и табличная запись — о разных
    отходах: оба кода ФККО (11 знаков) есть и разные; код только у одной
    стороны, и его наименование по каталогу (или наименование этой стороны) не
    похоже на наименование другой; кодов нет, а наименования различаются по
    первым значимым словам. Судить не по чему — не разные."""
    from ecodoc.core.waste_agg import norm_fkko
    ai_code, t_code = norm_fkko(item.get("fkko") or ""), norm_fkko(table.get("fkko") or "")
    ai_obj, t_obj = str(item.get("object") or "").strip(), str(table.get("object") or "").strip()
    if len(ai_code) == 11 and len(t_code) == 11:
        return ai_code != t_code
    if len(ai_code) == 11 or len(t_code) == 11:
        code, own, other = (ai_code, ai_obj, t_obj) if len(ai_code) == 11 else (t_code, t_obj, ai_obj)
        if not other:
            return False
        names = [n for n in (_fkko_catalog_name(code), own) if n]
        return bool(names) and not any(_waste_names_similar(n, other) for n in names)
    if ai_obj and t_obj:
        return not _waste_names_similar(ai_obj, t_obj)
    return False


def _lab_no_matched_by_rule(ai_no, table_no) -> bool:
    """CR6-1 (волна ЗП-7, второй заход): прочитанный ИИ номер протокола отвечает
    номеру табличной записи только по приведению номера пробы — OCR-правилу
    («55501.26-Ю-Отх» ≡ «-10») или прочитанному номеру записи (protocol_no_raw
    «-1» при номере «-11»): ключи (заявка, проба) разные или у одного из
    номеров ключа нет. Дополнение серией или суффиксом («55501.26-10» →
    «55501.26-10-Отх», «55501-10-Отх» → «55501.26-10-Отх») — тот же номер, не
    приведение (ревью ЗП-7: иначе тот же отход другими словами раздваивал
    протокол). Номера других лабораторий — без разницы в разделителях и
    регистре («1000/01» ≡ «1000-01»)."""
    from ecodoc.parsers import protocol_tables as PT
    a, t = PT.norm_protocol_no(ai_no), PT.norm_protocol_no(table_no)
    if not a or not t or a.lower() == t.lower():
        return False
    ka, kt = PT.protocol_key(a), PT.protocol_key(t)
    if ka[1] and kt[1]:
        return ka != kt
    if ka[1] or kt[1]:
        return True

    def _loose(s: str) -> str:
        return re.sub(r"[/.\-–]+", "-", s.lower()).strip("-")
    return _loose(a) != _loose(t)


def _mark_unsure_no(item: dict, ai_no: str = "") -> None:
    """Волна ЗП-9 (CR7-1): ИИ-запись протокола, принятая отдельно из-за
    неоднозначного номера (ветки CR6-3 и М5-7 _lab_item_verdict), несёт признак
    сомнения в номере так же, как запись табличного разбора (protocol_tables,
    Х-239): ocr_no_unsure = True и protocol_no_raw — номер, как его прочитал ИИ
    (номер не «восстанавливается» до табличного). Документы (паспорт,
    инвентаризация, справки, письмо ТУ) по этой записи идут по правилу PROT6-4:
    свой протокол — ЧЕРНОВИК_ с пометкой «номер протокола прочитан нечётко»,
    чужой — номер в чистовике не печатается (waste_passport.unsure_protocol_no).
    Было: сомнение только в отчёте приёма, номер-двойник «…-Ю-…» уходил в
    чистовик без пометки."""
    item["ocr_no_unsure"] = True
    raw = str(ai_no or item.get("protocol_no") or "").strip()
    if raw:
        item["protocol_no_raw"] = raw


def _lab_item_verdict(ctx: ReportContext, item: dict, src: str,
                      pages: list | None, span) -> tuple[str, str]:
    """(причина отказа, сомнение) для ИИ-записи lab_results: отказ пуст —
    принять; сомнение — принять с записью в rep.doubts. Побочно дописывает
    реквизиты ИИ в табличную запись и приводит номер протокола записи к
    написанию лаборатории."""
    from ecodoc.parsers import protocol_tables as PT
    from ecodoc.core.waste_agg import norm_fkko
    kind = item.get("kind")
    # H-6 / F:INT-7 (волна ЗП-6): отчёт ИЭИ и протоколы грунта изысканий — не
    # протоколы отхода
    survey_why = _lab_survey_reason(ctx, item, src)
    if survey_why:
        return survey_why, ""
    # Х-284 (волна ЗП-4, зона B10): запись, вид которой не состав и не биотест,
    # раньше принималась сразу (объект А, прогон 8: пустая запись без вида,
    # акустический протокол; объект Б, прогон 16: ИИ-дубль {kind «протокол»,
    # 55502.26-4-Отх, Линолеум 100 %} рядом с табличной записью того же
    # протокола). Теперь три ветки: (1) отказ по виду/среде/пустоте
    # (PT.ai_lab_other_kind_reason); (2) состав в % или номер табличного
    # протокола этого файла — проверка как у состава (вид записи не
    # переписывается, в отчёте — сомнение); (3) прочее — отказ «не отход»
    as_comp = False
    if not (PT.is_composition_kind(kind) or PT.is_biotest_kind(kind)):
        other = PT.ai_lab_other_kind_reason(item)
        if other:
            return other, ""
        if not _lab_looks_like_composition(ctx, item, src):
            return (PT.AI_MEDIUM_REASON + f" (вид «{str(kind or '').strip() or '—'}» — не состав "
                    f"отхода и не биотест)"), ""
        as_comp = True
    if PT.is_biotest_kind(kind):
        # Х-300 (а) (волна ЗП-5; правило — зона PT, вызов — здесь): ИИ-«биотест»,
        # который на деле — акт приёмки/отбора проб (объект Б, прогон 17: № 55503.26 из
        # «Акт отб_биотест_пол, карт метал.pdf» при протоколах 55503.26-N-ТОтх в
        # базе), — отказ до снятия веществ и поиска двойника; запись с результатом,
        # классом или тест-организмами правило не трогает
        act_why = PT.ai_biotest_act_reason(ctx, item, src)
        if act_why:
            return act_why, ""
    # вид для проверок состава; у самой записи вид не меняется
    checked = dict(item, kind=PT.KIND) if as_comp else item
    # этап 1 (П8): единицы среды, объект-среда, ИИ-«биотест» с составом,
    # биотест без -ТОтх и тест-организмов — отказ либо переквалификация;
    # пустая запись (ни состава, ни отхода) — ниже, после реквизитов с листов
    note_before = str(item.get("note") or "")
    junk, _requal = PT.ai_lab_junk_reason(checked, empty_check=False)
    medium_note = ""
    if checked is not item:
        # запись вида «протокол», проверенная как состав: результат проверки
        # (строки среды отдельно от состава, пометка о них) — в саму запись,
        # иначе строки в единицах среды пропадают из учёта молча (принято +
        # в стороне = пришло); вид записи не меняется
        for k in ("substances", "rows_other", "note", "units_medium", "units_conc_only"):
            if k in checked and checked.get(k) != item.get(k):
                item[k] = checked[k]
        note_after = str(item.get("note") or "")
        if note_after != note_before:
            medium_note = note_after[len(note_before):].lstrip("; ") \
                if note_after.startswith(note_before) else note_after
    if not junk and not PT.is_biotest_kind(item.get("kind")):
        # объект В, прогон 9: «хим» 0000-00 — протокол замеров выбросов чужого
        # объекта 2005 г. (ресторан) из приложения ООС, показатели в г/м3
        junk = _lab_air_conc_reason(item)
    if junk:
        # ИИ-запись биотеста без -ТОтх/тест-организмов, но с номером табличного
        # биотеста того же файла (ИИ потерял «Т»: «№ N.26-1-Отх») — отказ по
        # табличному пути ниже, с точной причиной «взят из листов протокола»
        twin = None
        if PT.is_biotest_kind(item.get("kind")) and item.get("protocol_no"):
            no = PT.full_protocol_no(ctx, src, str(item["protocol_no"]))
            twin = PT.find_in_file(ctx, src, item.get("fkko"), str(item.get("object") or ""),
                                   no, kind=PT.KIND_BIOTEST)
        if twin is None:
            return junk, ""
    kind = item.get("kind")
    bio = PT.is_biotest_kind(kind)
    # гигиена lab_results (К4, пакет 55502): заказчик по словарю («ООО «ЗАКАЗЧ
    # POV»» → «ООО «ЗАКАЗЧИК»»), номер в написании лаборатории (серия и
    # суффикс «-Отх»/«-ТОтх»), код ФККО и наименование отхода — с листов
    # чанка, если ИИ их не прочитал (объект «Отхолы» — поле «Объект
    # исследований», не наименование)
    PT.canonize_customer(item, ctx)
    # заказчик без ИНН лишь похож на нашу организацию («Заказ-строй») — не
    # переименован, сомнение в отчёт приёма (ревью C3 28.10)
    cust_doubt = str(item.pop("customer_doubt", "") or "")
    ai_no = str(item.get("protocol_no") or "")
    if item.get("protocol_no"):
        item["protocol_no"] = PT.full_protocol_no(ctx, src, str(item["protocol_no"]))
        item["protocol_no"] = _infer_series_no(ctx, src, item["protocol_no"], kind=str(kind or ""))
    pages_doubt = ""
    if not bio:
        pages_doubt = _lab_item_from_pages(item, pages, span) or ""
    table = PT.find_in_file(ctx, src, item.get("fkko"), str(item.get("object") or ""),
                            str(item.get("protocol_no") or ""),
                            kind=PT.KIND_BIOTEST if bio else PT.KIND)
    if table is not None and PT.src_file(table.get("_src")) != PT.src_file(src) \
            and PT.labs_differ(table.get("lab"), item.get("lab")):
        # таблица из ДРУГОГО файла с тем же ключом номера, но другой
        # лаборатории («12345-1» лаборатории К при «12345.26-1-Отх» лаборатории М) — не
        # этот протокол (ревью C3 28.10)
        table = None
    act_doubt = ""
    if table is not None:
        # AI-2 (волна ЗП-5): акт приёмки проб ИИ-записи — другой пробы, чем у
        # табличной записи того же номера, — не этот протокол (объект В: лист 32
        # «55501.26-Ю-Отх», акт -11, ЖБИ; OCR-правило «Ю» ≡ «10» отдавало номер
        # записи -10 — кирпич, акт -10, и ИИ-запись отклонялась «состав взят из
        # таблицы протокола», ЖБИ терялся)
        table, act_doubt = _lab_act_retarget(ctx, item, src, table, bio, ai_no)
    subs = PT.canonize_substances([s for s in (item.get("substances") or []) if isinstance(s, dict)])

    def _doubts(*parts: str) -> str:
        return "; ".join(x for x in parts if x)

    if table is None and not bio and item.get("protocol_no"):
        # М5-7 (волна ЗП-6): номер ИИ-записи подходит к разным протоколам файла
        # (по OCR-правилу к одному, прочитанным номером — к другому) — find_in_file
        # не отдаёт ни один (зона PT); запись принимается отдельно — с сомнением
        pno = PT.norm_protocol_no(item["protocol_no"])
        hits = sorted({PT.norm_protocol_no(r.get("protocol_no")) for r in PT.table_records(ctx, src, False)
                       if PT.norm_protocol_no(r.get("protocol_no"))
                       and (PT.rec_has_no(r, pno)
                            or PT.norm_protocol_no(r.get("protocol_no_raw")).lower() == pno.lower())})
        if len(hits) > 1:
            act_doubt = _doubts(act_doubt, (
                f"номер протокола {item['protocol_no']} неоднозначен: подходит к протоколам файла "
                f"{', '.join(hits)} — ни к одному не приписана, ИИ-запись принята отдельно; сверьте "
                f"номер по листу протокола"))
            _mark_unsure_no(item, ai_no)
    clash = None
    ai_code = norm_fkko(item.get("fkko") or "")
    t_code = norm_fkko(table.get("fkko") or "") if table is not None else ""
    # М5-7 (волна ЗП-6): ИИ-состав дописывался бы в неполную таблицу, а код
    # ФККО ИИ-записи (11 знаков) другой, чем у табличной записи. Волна ЗП-7
    # (CR6-1, CR6-3): то же — при ЛЮБОЙ табличной записи, найденной только по
    # приведению номера пробы (OCR-правило «Ю» ≡ «10», прочитанный номер записи):
    # прочитанный ИИ номер пробы не тот, что у табличной записи, а отходы разные
    # (_lab_wastes_differ: коды,
    # код против наименования по каталогу ФККО, наименования). Было: без кода у
    # одной стороны ИИ-состав ЖБИ (и код ЖБИ) молча дописывался в запись
    # кирпича; у полной табличной записи ИИ-запись другого отхода отклонялась
    # «состав взят из таблицы протокола» и терялась. Второй заход (ревью ЗП-7):
    # приведение — только номера пробы (_lab_no_matched_by_rule); номер, лишь
    # дополненный серией или суффиксом («55501.26-10» → «…-10-Отх»), — тот же
    # протокол: ИИ-состав дописывается в табличную запись, как на 6d8e203
    m57 = (table is not None and table.get("incomplete") and subs and PT.is_complete(PT.total_percent(subs))
           and len(ai_code) == 11 and len(t_code) == 11 and ai_code != t_code)
    by_no = (table is not None and bool(ai_no)
             and _lab_no_matched_by_rule(ai_no, table.get("protocol_no")))
    if table is not None and not bio and (m57 or (by_no and _lab_wastes_differ(item, table))):
        # номер протокола неоднозначен (акта приёмки проб у ИИ-записи нет): ни
        # состав, ни реквизиты в таблицу не пишутся, ИИ-запись принимается
        # отдельно с сомнением
        t_page = table.get("page")
        if ai_no and PT.norm_protocol_no(item.get("protocol_no")) == PT.norm_protocol_no(table.get("protocol_no")) \
                and PT.norm_protocol_no(ai_no) != PT.norm_protocol_no(table.get("protocol_no")):
            # номер записи — как прочитан («…-Ю-Отх»), а не номер чужого протокола
            # по OCR-правилу
            item["protocol_no"] = ai_no
        if len(ai_code) == 11 and len(t_code) == 11:
            what = f"код ФККО ИИ-записи {ai_code} ≠ коду табличной записи"
            t_what = f" {t_code}"
        else:
            ai_w = (f"{ai_code} " if len(ai_code) == 11 else "") + str(item.get("object") or "").strip()[:50]
            t_w = (f"{t_code} " if len(t_code) == 11 else "") + str(table.get("object") or "").strip()[:50]
            what = f"отход ИИ-записи «{ai_w.strip() or '—'}» — не отход табличной записи"
            t_what = f" «{t_w.strip() or '—'}»"
        act_doubt = _doubts(act_doubt, (
            f"номер протокола {ai_no or item.get('protocol_no') or '—'} неоднозначен: {what} "
            f"№ {table.get('protocol_no') or '—'}" + (f" (лист {t_page})" if t_page else "") + t_what
            + " — состав и реквизиты в неё не дописаны, ИИ-запись принята отдельно; сверьте номер и "
              "код по листу протокола"))
        _mark_unsure_no(item, ai_no)
        clash, table = table, None

    if table is not None:
        for k in ("date", "lab", "lab_attestation", "object", "fkko"):
            if table.get(k) or not item.get(k):
                continue
            if k == "date":
                # только нормализованная дата и не дата акта/работ; у биотестов
                # дата из ИИ не дописывается (СР-СОСТ D14)
                d = PT.ai_date_for_record(table, item.get("date"))
                if d:
                    table["date"] = d
                continue
            if k == "fkko" and len(norm_fkko(item.get("fkko"))) != 11:
                continue
            if k == "fkko" and str(table.get("object") or "").strip() and not _waste_names_similar(
                    _fkko_catalog_name(item.get("fkko")) or str(item.get("object") or ""),
                    str(table.get("object") or "")):
                # CR6-1: код ИИ-записи в табличную запись с другим наименованием
                # отхода не пишется никогда
                continue
            table[k] = item[k]
        if not table.get("method_doc") and item.get("method"):
            table["method_doc"] = str(item["method"])
        if bio:
            return ("результат биотестирования взят из листов протокола "
                    "(детерминированный разбор главнее ИИ-строк)"), ""
        if table.get("incomplete") and subs and PT.is_complete(PT.total_percent(subs)):
            # таблица прочитана не полностью, ИИ-состав того же протокола полный:
            # состав дописывается В ТАБЛИЧНУЮ запись (одна запись на протокол),
            # а не второй строкой lab_results (объект В, 22.10.2026: протоколы
            # 55501.26-10/-12 были в базе дважды — «состав/КХА» 1 строка + «хим»)
            foreign, doubt = _foreign_composition(ctx, item, src, pages, span, subs)
            if foreign:
                return foreign, ""
            # ПЛ-40 (P8-17/P8-60, шаг 3): сумма записи — по подставленному
            # составу (кровля № 55502.26-5-Отх: 7 строк на 100,0 %, а total_pct
            # оставался 91.5 — отчёт приёма и сравнение записей читали старое
            # число); прежняя сумма таблицы — в note и в table_pct, происхождение
            # состава — substances_from
            try:
                table_pct = float(table["total_pct"])
            except (KeyError, TypeError, ValueError):
                table_pct = PT.total_percent([s for s in (table.get("substances") or [])
                                              if isinstance(s, dict)])
            new_pct = PT.total_percent(subs)
            table["substances"] = subs
            table["incomplete"] = False
            table["total_pct"] = new_pct
            table["table_pct"] = table_pct
            table["substances_from"] = "ИИ-разбор"
            table["note"] = (f"таблица протокола распознана не полностью "
                             f"({table.get('note') or ''}); состав взят из ИИ-разбора "
                             f"(сумма {new_pct:.1f} %, таблица прочитана на {table_pct:.1f} %) "
                             f"— сверьте с листом")
            for k in ("method", "method_doc"):
                if item.get(k) and not table.get("method_doc"):
                    table["method_doc"] = str(item[k])
            item["_merged_into"] = str(table.get("protocol_no") or "")
            item["_merged_note"] = (f"{len(subs)} комп., {new_pct:.1f} % (состав дописан из ИИ-разбора, "
                                    f"таблица прочитана на {table_pct:.1f} %)")
            return "", _doubts(doubt, cust_doubt)
        return ("состав взят из таблицы протокола (детерминированный "
                "разбор главнее ИИ-строк)"), ""
    # один протокол — одна запись (К4): тот же протокол лабораторий М/Л уже принят
    # ИИ-строкой из этого или другого файла («55502.26-7-Отх» из пакета и из
    # «Морф лом черн мет.pdf») — реквизиты дописываются в неё, вторая не
    # заводится (в отчёте — принято «№ …: тот же протокол уже в базе…»).
    # Состав — только если он не с листа чужого протокола (ревью C3 28.10:
    # «Материалы штукатурные» с листа 17 протокола -6 дописывались в запись
    # -7 без проверки листа): отказ _foreign_composition — отказ целиком,
    # сомнение — в note принятой записи
    twin = _ai_lab_twin(ctx, item, src, exclude=clash)
    if twin is not None:
        foreign, doubt = _foreign_composition(ctx, item, src, pages, span, subs)
        if foreign:
            return foreign, ""
        _merge_lab_items(twin, item, subs)
        if doubt and doubt not in str(twin.get("note") or ""):
            twin["note"] = "; ".join(x for x in (str(twin.get("note") or ""), doubt) if x)
        item["_merged_into"] = str(twin.get("protocol_no") or "—")
        item["_merged_note"] = (f"тот же протокол уже в базе (файл «{PT.src_file(twin.get('_src'))}») "
                                f"— одна запись на протокол, реквизиты дописаны в неё")
        if cust_doubt and twin.get("customer") == item.get("customer"):
            twin["customer_doubt"] = cust_doubt
            return "", _doubts(doubt, cust_doubt)
        return "", doubt
    # П4-13 / AI-7 (б) (волна ЗП-5): протокол другого объекта — место отбора
    # (объект) с адресом не площадки; заказчик — другое лицо — отказ, иначе сомнение
    foreign_why, foreign_doubt = _lab_foreign_site(ctx, item)
    if foreign_why:
        return foreign_why, ""
    head_doubt = ""
    if not bio and item.get("protocol_no"):
        # Х-301 (волна ЗП-5): табличного двойника нет, но шапка этого протокола
        # в том же файле прочитана (PT.header_for, ключ extra.lab_headers) — дата,
        # код и лист по шапке (детерминированное главнее), состав — из ИИ
        head = PT.header_for(ctx, src, item["protocol_no"])
        if head:
            head_doubt = _apply_lab_header(item, head)
    if bio:
        if PT.table_records(ctx, src, True):
            return ("в разборе листов файла нет протокола биотестирования с таким "
                    "номером (акт приёмки проб или шапка — не протокол)"), ""
        return "", _doubts(cust_doubt, act_doubt, foreign_doubt)
    if not item.get("protocol_no") and len(norm_fkko(item.get("fkko") or "")) != 11:
        # ИИ-запись без номера и без кода с тех же листов, что и табличная
        # запись файла (тот же состав / те же компоненты / тот же отход) —
        # дубль таблицы, отдельной строкой не заводится
        near = _table_on_same_pages(ctx, src, pages, span, subs, item)
        if near is not None:
            for k in ("date", "lab", "lab_attestation"):
                if not near.get(k) and item.get(k):
                    if k == "date":
                        d = PT.ai_date_for_record(near, item.get("date"))
                        if d:
                            near["date"] = d
                        continue
                    near[k] = item[k]
            item["_merged_into"] = str(near.get("protocol_no") or "—")
            item["_merged_note"] = ("ИИ-запись без номера протокола и кода ФККО с тех же листов, "
                                    "что и таблица протокола — отдельной строкой не заводится")
            return "", ""
    # ЗП3-4 (ревью ЗП-3, B12): ни состава, ни ФККО, ни наименования отхода и
    # номер не серии лаборатории («011-8/09,22» из санэпидзаключения) — отказ;
    # проверяется после номера в написании лаборатории и реквизитов с листов
    # чанка (_lab_item_from_pages), чтобы шапка протокола другой лаборатории
    # успела получить отход с листа
    empty = PT.ai_lab_empty_reason(dict(item, kind=PT.KIND) if as_comp else item)
    if empty:
        return empty, ""
    verdict, doubt = _foreign_composition(ctx, item, src, pages, span, subs)
    if verdict:
        return verdict, ""
    kind_doubt = (f"вид записи «{str(kind or '').strip() or '—'}» — не состав и не биотест; в записи "
                  f"состав (%, мг/кг, г/кг, доли), код ФККО или наименование отхода либо номер протокола "
                  f"лаборатории — принята и проверена как протокол состава, вид не изменён — проверьте"
                  if as_comp else "")
    return "", _doubts(doubt, pages_doubt, cust_doubt, kind_doubt, medium_note, act_doubt,
                       foreign_doubt, head_doubt)


def _lab_act_mismatch(item: dict, rec: dict) -> bool:
    """Акты приёмки проб двух записей протокола названы и указывают на разные
    пробы («№ 55501.26-11 от …» и «№ 55501.26-10 от …»); акт не назван у
    одной из записей или на несколько проб — не расхождение."""
    from ecodoc.parsers import protocol_tables as PT
    a, b = PT._act_key(item.get("sample_act")), PT._act_key(rec.get("sample_act"))
    return bool(a[1] and b[1] and a != b)


def _lab_act_retarget(ctx: ReportContext, item: dict, src: str, table: dict, bio: bool,
                      ai_no: str = "") -> tuple[dict | None, str]:
    """AI-2 (волна ЗП-5): табличная запись, найденная по номеру ИИ-записи, — с
    актом приёмки проб другой пробы. Тогда (запись, сомнение):
      * в этом файле ровно одна табличная запись с актом ИИ-записи — это она
        (акт — второй свидетель номера пробы на том же листе, как у CR-1/
        _mark_act_clash зоны PT): номер ИИ-записи — по ней;
      * иначе (None, сомнение): к записи с чужим актом ИИ-запись не приписана;
        номер, переведённый OCR-правилом («Ю» → «10»), возвращается к
        прочитанному ИИ.
    Акты не расходятся — (table, "")."""
    from ecodoc.parsers import protocol_tables as PT
    if not _lab_act_mismatch(item, table):
        return table, ""
    want = PT._act_key(item.get("sample_act"))
    same = [l for l in PT.table_records(ctx, src, bio)
            if l is not table and PT._act_key(l.get("sample_act")) == want]
    if len(same) == 1:
        if same[0].get("protocol_no"):
            item["protocol_no"] = str(same[0]["protocol_no"])
        return same[0], ""
    shown = str(table.get("protocol_no") or "—")
    raw = PT.norm_protocol_no(ai_no)
    if raw and PT.ocr_series_digits(raw)[0] and raw.lower() != PT.norm_protocol_no(
            item.get("protocol_no")).lower():
        item["protocol_no"] = raw          # «Ю» → «10» — догадка, опровергнутая актом
    return None, (f"номер ИИ-записи совпал с протоколом № {shown}, но акт приёмки проб другой "
                  f"(у ИИ-записи — № {PT._act_no_text(item.get('sample_act'))}, у протокола — "
                  f"№ {PT._act_no_text(table.get('sample_act'))}) — к нему не приписана; "
                  f"проверьте номер протокола")


def _apply_lab_header(item: dict, head: dict) -> str:
    """Х-301 (волна ЗП-5): ИИ-запись состава без табличного двойника, у которой
    в том же файле прочитана шапка протокола (PT.header_for: номер, дата, код,
    лист; таблица листа не прочитана) — дата, код ФККО и лист берутся по шапке
    (детерминированное главнее ИИ), состав остаётся из ИИ (умолчание вопроса
    «Протокол с шапкой без строк»). Объект А, прогон 9: № 55504.26-19-Отх, ИИ дал
    дату окончания исследований 20.07.2026 — в справке о составе и инвентаризации
    стояло «от 20.07.2026» при протоколе от 03.08.2026 (лист 57). Пометка
    происхождения — в note записи; расхождение с ИИ — сомнение (возвращается)."""
    from ecodoc.parsers import protocol_tables as PT
    from ecodoc.core.waste_agg import norm_fkko
    doubts: list[str] = []
    page = head.get("page")
    h_date = str(head.get("date") or "").strip()
    if h_date:
        ai_date = str(item.get("date") or "").strip()
        ai_norm = PT.ai_date_for_record({}, ai_date) or ai_date
        if ai_date and ai_norm != h_date:
            doubts.append(f"дата протокола по ИИ {ai_date} ≠ по шапке {h_date} — взята по шапке")
        item["date"] = h_date
    h_fkko = norm_fkko(head.get("fkko") or "")
    if len(h_fkko) == 11:
        ai_fkko = norm_fkko(item.get("fkko") or "")
        if len(ai_fkko) == 11 and ai_fkko != h_fkko:
            doubts.append(f"код ФККО по ИИ {ai_fkko} ≠ по шапке {h_fkko} — взят по шапке")
            item["object_raw"] = str(item.get("object") or "")
            item["object"] = ""
        if ai_fkko != h_fkko:
            item["fkko"] = h_fkko
            PT._object_from_code(item)          # наименование — по коду шапки
    if isinstance(page, int) and page:
        item["page"] = page
    # prot-8 (волна ЗП-6): пометка — по фактически взятым из шапки полям (было:
    # «дата и код — по шапке» и у шапки с одним номером, без даты и кода)
    taken = [w for w, ok in (("дата", bool(h_date)), ("код", len(h_fkko) == 11)) if ok]
    if taken:
        where = f"листа {page}" if isinstance(page, int) and page else "протокола"
        note = (f"состав — из ИИ-разбора (таблица {where} не прочитана), {' и '.join(taken)} — по шапке "
                f"протокола")
        item["note"] = "; ".join(x for x in (str(item.get("note") or ""), note) if x)
    return "; ".join(doubts)


# поля ИИ-записи протокола с местом отбора / адресом объекта (П4-13)
_LAB_PLACE_KEYS = ("sample_place", "place", "sampling_place", "address", "object_address", "object")
_CADASTRAL_RX = re.compile(r"(?<!\d)\d{2}:\d{2}:\d{6,7}:\d+(?!\d)")
# Волна ЗП-6 (F:AI-F10): адрес места отбора — метка улицы рядом с именем
# собственным («ул. Заводская», «пл. Ленина», «Тверская ул.», «13-я линия»),
# населённый пункт («г. Алексин») или кадастровый номер. Одиночные «линия»,
# «пл.», «д.», «проезд» внутри наименования отхода или площадки («Шлам,
# технологическая линия № 2», «площадка накопления пл. 20 м2», «строительная
# площадка, корп. 2, д. 1») — не адрес (было: сомнение «протокол другого
# объекта?», при чужом заказчике — отказ).
# Второй заход (ревью ЗП-6): метка без пробела («ул.Ленина», «г.Тула»,
# «пос.Товарково») и улица с номером («ул. 1-я Советская», «ул. 1-го Мая»,
# «ул. 8 Марта», «пр-кт 50 лет Октября», «ул. 50-летия Победы») — тоже адрес
# (было: не адрес, протокол другого объекта с чужим заказчиком принимался
# молча). Число без порядкового окончания — только перед словом с заглавной
# буквы («пл. 20 м2», «площадь 20 кв. м» — не адрес)
_LAB_STREET_NAME = (r"(?:[«\"]?[а-яё][а-яё-]{2,}"
                    r"|\d{1,3}\s?-?\s?(?:я|й|ая|яя|ий|ый|ой|ое|ее|го)(?![а-яё])\s+[«\"]?[а-яё][а-яё-]{2,}"
                    r"|\d{1,3}\s?-?\s?лет(?:ия|ие)?\s+[«\"]?[а-яё][а-яё-]{2,}"
                    r"|\d{1,3}\s+(?-i:[«\"]?[А-ЯЁ][а-яё-]{2,}))")
# Волна ЗП-7 (REV6-AI-5): в метки добавлены «пр-т», «пр-д», «туп.», «тупик»
# («пр-т Победы», «Кузнецкий пр-т», «Ленинский пр-д», «туп. Садовый»); «кв-л» /
# «квартал» — с номером («квартал 12»); «пр.» — только перед именем собственным
# с заглавной буквы («пр. Мира») и после прилагательного с заглавной («Невский
# пр.»): «пр. 2», «пр. материалы» (прочие) — не адрес
_LAB_STREET_NAMED_RX = re.compile(
    r"(?<![а-яa-z])(?:ул|улица|пр-кт|пр-т|пр-д|просп|проспект|пер|переулок|ш|шоссе|наб|набережная|"
    r"б-р|бульвар|проезд|аллея|тракт|пл|площадь|мкр|микрорайон|туп|тупик)(?:\.\s*|\s+)(?!№)"
    + _LAB_STREET_NAME, re.I)
_LAB_STREET_POST_RX = re.compile(
    r"[а-яё]{3,}(?:ая|яя|ий|ый|ой|ое|ее)\s+(?:ул|улица|пр-кт|пр-т|пр-д|просп|проспект|пер|переулок|"
    r"ш|шоссе|наб|набережная|б-р|бульвар|проезд|аллея|тракт|пл|площадь|туп|тупик)\.?(?![а-яa-z])", re.I)
_LAB_PR_RX = re.compile(r"(?<![а-яa-zА-ЯЁA-Z])пр\.\s*[«\"]?[А-ЯЁ][а-яё-]{2,}|"
                        r"[А-ЯЁ][а-яё]{2,}(?:ий|ый|ой)\s+пр\.?(?![а-яa-zА-ЯЁA-Z])")
# Второй заход (ревью ЗП-7): «квартал» — период, а не адрес, если перед ним
# номер квартала (римский «IV квартал», порядковый «3-й квартал», «2 квартал»)
# или за ним год («квартал 2026», «I квартал 2026 г.»): было — адрес, слово
# «квартал:2026» не совпадало с площадкой, протокол с чужим заказчиком
# отклонялся «другого объекта/лица»
_LAB_QUARTER_RX = re.compile(
    r"(?<![а-яa-z\d])(?<!\d\s)(?<![ivx]\s)(?<!-й\s)(?<!\dй\s)(?<!-ий\s)(?:кв-л|квартал)\.?\s*№?\s*"
    r"(?!(?:19|20)\d{2}(?!\d))\d{1,4}(?!\d|[.,]\d)", re.I)
# период-квартал в месте отбора («за IV квартал 2026», «3-й квартал 2025 г.»,
# «квартал 2026») — из слов адреса убирается (site_address_tokens дал бы
# «квартал:2026» / «квартал:3» и слова вокруг)
_LAB_PERIOD_QUARTER_RX = re.compile(
    r"(?:(?<![а-яa-z])(?:за|в|во)\s+)?"
    r"(?:(?<![а-яa-z\d])(?:[ivx]{1,4}|[1-4]\s*-?\s*(?:й|ий|го|м)?|перв[а-я]*|втор[а-я]*|трет[а-я]*|"
    r"четв[её]рт[а-я]*)\s+(?:кв-л|квартал)[а-я]*\.?(?:\s*(?:19|20)\d{2}(?!\d)(?:\s*(?:г\.?|года?)(?![а-я]))?)?"
    r"|(?<![а-яa-z\d])(?:кв-л|квартал)[а-я]*\.?\s*(?:19|20)\d{2}(?!\d)(?:\s*(?:г\.?|года?)(?![а-я]))?)",
    re.I)
_LAB_LINE_RX = re.compile(r"(?<!\d)\d{1,3}\s*-?\s*(?:я|й)?\s+(?:линия|линии)(?![а-яa-z])", re.I)
# населённый пункт: «г. Тула», «пос. Товарково»; волна ЗП-7 (REV6-AI-5) —
# сокращения «с.», «д.», «п.», «х.», «р.п.» — только перед словом с заглавной
# буквы («с. Лебедевка», «д. Ивановка»), не перед числом («д. 3» — дом)
_LAB_SETTLEMENT_RX = re.compile(
    r"(?<![а-яa-z])(?:г|гор|город|пгт|пос|посёлок|поселок|село|дер|деревня|ст-ца|станица)(?:\.\s*|\s+)"
    r"[А-ЯЁ][а-яё-]{2,}|"
    # волна ЗП-9 (М7-32): «т. д.», «т. п.» («бумага и т. д. Петров») — не метка
    # деревни или посёлка
    r"(?<![а-яa-zА-ЯЁA-Z.])(?<!т\.\s)(?:с|д|п|х|р\.\s?п)\.\s*[А-ЯЁ][а-яё-]{2,}")
# адресная запись «имя собственное, д./дом номер» («Ленинский, д. 10»,
# «Садовая 5, дом 3») — общий признак адреса без метки улицы (REV6-AI-5 (2));
# слова площадки и наименований («Площадка, д. 1», «Цех, д. 2») — не имя улицы
_LAB_NAME_HOUSE_RX = re.compile(
    r"(?<![а-яёa-z])([А-ЯЁ][а-яё-]{3,})(?:\s+\d{1,4})?\s*,?\s*(?:д\.|дом)\s*№?\s*\d{1,4}(?![\d.,]\d)")
_LAB_NOT_STREET_WORDS = ("площад", "цех", "участ", "корп", "склад", "контейнер", "территор", "отход",
                         "объект", "здани", "сооружен", "помещен", "строен", "лини", "мест", "отбор",
                         "проб", "емкост", "ёмкост", "резервуар", "бункер", "секци", "блок",
                         # второй заход (ревью ЗП-7): здания и помещения площадки
                         # («Котельная, д. 3», «Мастерская, дом 1») — не имя улицы
                         "котельн", "мастерск", "гараж", "бокс", "насосн", "офис", "лаборатор",
                         "подстанц", "компрессорн", "павильон", "навес", "котлован", "проходн",
                         "общежит", "установк", "очистн", "трансформатор", "хранилищ", "кладов",
                         "сварочн", "окрасочн", "покрасочн", "столов", "прачечн", "душев")
# Волна ЗП-9 (REV7-AI-3, М7-32): адресом запись «имя, д. N» считается только при
# положительном признаке имени улицы — окончании прилагательного («Ленинский»,
# «Садовая», «Заречье» → «-ья») или родительного падежа фамилии («Гагарина»,
# «Чехова», «Королёва», «Островского»). Было: любое слово с заглавной буквы вне
# списка исключений — класс открыт («Полигон, д. 1», «Карьер, д. 2», «Ангар,
# д. 2», «Депо, д. 1», «Мусор, д. 5», «Протокол, д. 1» — адрес, протокол с
# чужим заказчиком отклонялся). Одиночное «имя, д. N» без этого признака (есть
# и однословные улицы) — не отказ, а самое большее сомнение (_lab_name_house_weak)
_LAB_STREET_FORM_RX = re.compile(r"(?:ая|яя|ий|ый|ой|ое|ья|ова|ева|ёва|ина|ого)$", re.I)
# поле object ИИ-записи — наименование объекта/отхода; адрес в нём — только после
# «место отбора / по адресу / адрес:»
_LAB_PLACE_MARK_RX = re.compile(r"(?:мест[оа]\s+отбора(?:\s+проб[ы]?)?|по\s+адресу|адрес)\s*[:\-–—]?\s*", re.I)


def _lab_place_address(value: str, key: str = "") -> str:
    """F:AI-F10: адресная часть места отбора поля ИИ-записи протокола — строка,
    если это адрес (улица с именем, населённый пункт, кадастровый номер), иначе
    "". У поля object — только часть после «место отбора / по адресу / адрес»."""
    v = str(value or "").strip()
    if not v:
        return ""
    if key == "object":
        m = _LAB_PLACE_MARK_RX.search(v)
        if not m:
            return ""
        v = v[m.end():].strip(" ,;.")
    # период («за IV квартал 2026») — не часть адреса (второй заход ЗП-7)
    chk = _lab_strip_period(v)
    low = chk.replace("ё", "е").replace("Ё", "Е")
    if (_CADASTRAL_RX.search(chk) or _LAB_SETTLEMENT_RX.search(chk)
            or _LAB_STREET_NAMED_RX.search(low) or _LAB_STREET_POST_RX.search(low)
            or _LAB_LINE_RX.search(low) or _LAB_PR_RX.search(chk) or _LAB_QUARTER_RX.search(low)):
        return v
    # волна ЗП-10 (T9-12, М9-37): запись «имя, д. N» без второго признака
    # адреса (метки улицы или населённого пункта, кадастрового номера) — не
    # адрес при любой форме слова: «Электрощитовая, д. 1», «Сушильная, д. 4»
    # морфологически не отличить от «Садовая, д. 7», а список помещений не
    # замкнут — самое большее сомнение (_lab_name_house_weak)
    return ""


def _lab_strip_period(value: str) -> str:
    """Место отбора без периода-квартала («отходы за IV квартал 2026» →
    «отходы»; «3-й квартал 2025», «квартал 2026», «II квартал») — номер
    квартала года не адрес (второй заход ЗП-7). «квартал 12», «12 квартал» —
    адрес, остаются."""
    return re.sub(r"\s{2,}", " ", _LAB_PERIOD_QUARTER_RX.sub(" ", str(value or ""))).strip(" ,;")


def _lab_name_house(value: str) -> list[str]:
    """REV6-AI-5 (2): имена собственные адресной записи «имя, д./дом номер»
    («Ленинский, д. 10» → ['Ленинский']); слова площадки и наименований
    («Площадка накопления, д. 1», «Цех, д. 2») — не имя улицы. [] — записи нет.
    Волна ЗП-9: только имя с формой названия улицы (_LAB_STREET_FORM_RX);
    прочие («Полигон, д. 1») — _lab_name_house_weak."""
    return [w for w in _lab_name_house_all(value) if _LAB_STREET_FORM_RX.search(w)]


def _lab_name_house_all(value: str) -> list[str]:
    """Имена записи «имя, д./дом номер» без слов площадки и наименований
    (_LAB_NOT_STREET_WORDS) — и с формой названия улицы, и без неё."""
    out = []
    for m in _LAB_NAME_HOUSE_RX.finditer(str(value or "")):
        w = m.group(1)
        if not any(w.lower().replace("ё", "е").startswith(s.replace("ё", "е")) for s in _LAB_NOT_STREET_WORDS):
            out.append(w)
    return out


def _lab_name_house_weak(value: str, key: str = "") -> list[str]:
    """Волна ЗП-9 (REV7-AI-3): имена записи «имя, д. N» без формы названия
    улицы («Полигон, д. 1», «Арбат, д. 3»), когда других признаков адреса
    (метки улицы, населённого пункта, кадастрового номера — _lab_place_address)
    в поле нет: однословная улица бывает, но и название объекта площадки тоже —
    основание самое большее для сомнения, не для отказа. У поля object — только
    часть после «место отбора / по адресу / адрес».

    Волна ЗП-10 (T9-12, М9-37): и имена с формой названия улицы («Садовая,
    д. 7», «Электрощитовая, д. 1») — одиночная запись «имя, д. N» без второго
    признака адреса сомнительна при любой форме слова."""
    v = str(value or "").strip()
    if not v or _lab_place_address(v, key):
        return []
    if key == "object":
        m = _LAB_PLACE_MARK_RX.search(v)
        if not m:
            return []
        v = v[m.end():].strip(" ,;.")
    return _lab_name_house_all(_lab_strip_period(v))


def _lab_site_only_legal(ctx: ReportContext) -> bool:
    """AI-R3 (волна ЗП-6): адрес площадки известен только из юридического
    адреса организации (подстановка site_address_for) — нет ни адреса или
    кадастрового номера у объектов, ни ручного адреса площадки, ни адреса
    стройплощадки. Головной офис в другом городе — обычное дело: отказа
    «протокол другого объекта/лица» по такому адресу нет, только сомнение."""
    if any(str(getattr(o, "address", "") or "").strip() or str(getattr(o, "cadastral", "") or "").strip()
           for o in (ctx.objects or [])):
        return False
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    if str(extra.get("site_address") or "").strip():
        return False
    try:
        from ecodoc.core.waste_refdata import site_address_source
        return site_address_source(ctx) in ("org", "")
    except Exception:
        return True


def _lab_site_addrs(ctx: ReportContext) -> list[str]:
    """Адреса площадки: адреса и кадастровые номера всех объектов, ручной адрес
    площадки extra.site_address и адрес места образования (waste_refdata.
    site_address_for: ручной адрес → объект НВОС → стройплощадка → юр. адрес)."""
    from ecodoc.core.waste_refdata import site_address_for
    addrs = [f"{getattr(o, 'address', '') or ''} {getattr(o, 'cadastral', '') or ''}"
             for o in (ctx.objects or [])]
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    addrs.append(str(extra.get("site_address") or ""))
    try:
        addrs.append(site_address_for(ctx) or "")
    except Exception:          # пустая база: адреса площадки нет — сравнивать не с чем
        pass
    return [a for a in addrs if a.strip()]


def _addr_token_match(a: str, b: str) -> bool:
    """Слово адреса места отбора — то же, что слово адреса площадки: равно,
    либо (слова от 5 букв) похоже с допуском OCR (ratio ≥ 0,75: «Заводскою» ≈
    «Заводского» — 0,84; «Тверская» ≉ «Заводская» — 0,59). Номера (дом,
    участок) признаком площадки не считаются: «д. 51» есть в любом городе."""
    if a.isdigit() or b.isdigit():
        return False
    if a == b:
        return True
    if min(len(a), len(b)) < 5:
        return False
    import difflib
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.75


def _site_tokens(fn, addr: str, settlements: bool) -> set[str]:
    """sanitize_records.site_address_tokens(addr, settlements=…); без этого
    параметра (прежняя подпись) — без населённых пунктов."""
    try:
        return set(fn(addr, settlements=settlements))
    except TypeError:
        return set(fn(addr))


def _lab_foreign_site(ctx: ReportContext, item: dict) -> tuple[str, str]:
    """П4-13 / AI-7 (б) (волна ЗП-5): ИИ-запись протокола другого объекта —
    место отбора (или объект) названо адресом с улицей/домом, и ни одно его
    значимое слово (site_address_tokens) не совпало с адресами площадки
    (_lab_site_tokens). (отказ, сомнение):
      * заказчик — другое лицо (waste_refdata.customer_rank == 2: ИНН не наш
        или имя не нашей организации) — отказ «протокол другого объекта/лица»;
      * заказчик не прочитан или похож на нашу организацию (ранг 1), либо
        наша организация (ранг 0, другая площадка) — сомнение.
    Адреса места отбора в записи нет (на проверке: у ИИ-записей адреса нет; объект
    «Отходы…»; «участок изысканий» — не адрес), у площадки адреса нет — ("", "").
    Слова сравниваются с допуском OCR (_addr_token_match: «ул. Заводскою» в
    протоколе площадки на ул. Заводского — та же улица); кадастровый номер места отбора,
    равный номеру площадки, — та же площадка."""
    from ecodoc.core.sanitize_records import site_address_tokens
    from ecodoc.core.waste_refdata import customer_rank
    places = []
    for k in _LAB_PLACE_KEYS:
        # F:AI-F10 (волна ЗП-6): адрес — улица с именем, населённый пункт или
        # кадастровый номер; у поля object — только часть после «место отбора»
        v = _lab_place_address(item.get(k), k)
        if not v:
            continue
        # волна ЗП-7 (REV6-AI-5): слова улицы — site_address_tokens (с «пр-т»,
        # «Кузнецкий пр-т», «пр.» — проспект); улицы нет — населённый пункт
        # («с. Лебедевка», settlements=True); и его нет — имя адресной записи
        # «Ленинский, д. 10» (_lab_name_house)
        # второй заход: слова адреса — без периода-квартала («за IV квартал 2026»
        # давал «квартал:2026» и «отходы»)
        tv = _lab_strip_period(v)
        toks = {t for t in site_address_tokens(tv) if not t.isdigit()}
        if not toks:
            toks = {t for t in _site_tokens(site_address_tokens, tv, True) if not t.isdigit()}
        if not toks:
            toks = {w.lower().replace("ё", "е") for w in _lab_name_house(tv)}
        if toks:
            places.append((v, toks))
    # волна ЗП-9 (REV7-AI-3): «имя, д. N» без формы названия улицы и без других
    # признаков адреса — самое большее сомнение при чужом заказчике, не отказ
    weak = []
    if not places:
        for k in _LAB_PLACE_KEYS:
            names = _lab_name_house_weak(item.get(k), k)
            if names:
                weak.append((str(item.get(k) or "").strip(), {w.lower().replace("ё", "е") for w in names}))
    if not places and not weak:
        return "", ""
    addrs = _lab_site_addrs(ctx)
    site = set()
    for a in addrs:
        site |= _site_tokens(site_address_tokens, a, True)
    if not site:
        return "", ""
    site_cad = {c for a in addrs for c in _CADASTRAL_RX.findall(a)}
    for v, toks in places or weak:
        if site_cad & set(_CADASTRAL_RX.findall(v)):
            return "", ""
        if any(_addr_token_match(t, s) for t in toks for s in site):
            return "", ""
    where = (places or weak)[0][0]
    no = str(item.get("protocol_no") or "").strip()
    ref = f"протокол № {no}" if no else "протокол"
    rank = customer_rank(item, ctx.organization)
    if not places:
        if rank != 2:
            return "", ""
        cust = str(item.get("customer") or "").strip() or f"ИНН {item.get('customer_inn')}"
        return "", (f"{ref} другого объекта? место отбора «{where[:80]}» — возможно, адрес без улицы и "
                    f"населённого пункта, не совпадающий с адресом площадки (заказчик «{cust[:60]}» — не "
                    f"наша организация) — проверьте, к этой ли площадке относится протокол")
    legal_only = _lab_site_only_legal(ctx)
    if rank == 2 and not legal_only:
        cust = str(item.get("customer") or "").strip() or f"ИНН {item.get('customer_inn')}"
        return (f"{ref} другого объекта/лица: место отбора «{where[:80]}» — не адрес площадки, "
                f"заказчик «{cust[:60]}» — не наша организация"), ""
    if rank == 2:
        # AI-R3 (волна ЗП-6): адрес площадки — только юридический адрес
        # организации; сравнивать надёжно не с чем — сомнение, запись принята
        # (было: отказ — протокол КХА отхода завода терялся)
        cust = str(item.get("customer") or "").strip() or f"ИНН {item.get('customer_inn')}"
        who = (f"заказчик «{cust[:60]}» — не наша организация; адрес площадки известен только "
               f"из юридического адреса организации")
    else:
        who = ("заказчик — наша организация" if rank == 0
               else "заказчик не прочитан или не подтверждён ИНН")
    return "", (f"{ref} другого объекта? место отбора «{where[:80]}» — не адрес площадки "
                f"({who}) — проверьте, к этой ли площадке относится протокол")


_NO_SERIES_RX = re.compile(r"^(\d{4,6})-(\d{1,3})-(Т?Отх)$", re.I)
_NO_SUFFIX_RX = re.compile(r"^(\d{4,5})\.(\d{2})-(\d{1,2})$")


def _infer_series_no(ctx: ReportContext, src: str, no: str, kind: str = "") -> str:
    """ИИ потерял серию в номере лаборатории серии «NNNNN.NN-N-Отх»: «55501-2-Отх»
    при записях того же файла «55501.26-N-Отх» → «55501.26-2-Отх». Серия берётся
    только если у всех записей файла с этой заявкой она одна; иначе номер как есть.

    ИИ потерял суффикс («55502.26-6», «55502.26-8» — пакет 55502, объект Б,
    К4): «-Отх» (состав) / «-ТОтх» (биотест — по kind) дописывается, если в
    базе уже есть запись той же серии с таким суффиксом по маске лаборатории
    (так нумерует эта лаборатория); иначе номер как есть."""
    from ecodoc.parsers import protocol_tables as PT
    s = str(no or "").strip()
    m = _NO_SERIES_RX.match(s)
    if m:
        base = PT.src_file(src)
        series = set()
        for rec in (ctx.extra.get("lab_results") or []) if isinstance(ctx.extra, dict) else []:
            if not isinstance(rec, dict) or PT.src_file(rec.get("_src")) != base:
                continue
            mm = re.match(rf"^{m.group(1)}\.(\d{{2}})-\d{{1,3}}-Т?Отх$", str(rec.get("protocol_no") or ""), re.I)
            if mm:
                series.add(mm.group(1))
        if len(series) != 1:
            return no
        return f"{m.group(1)}.{series.pop()}-{m.group(2)}-{m.group(3)}"
    m2 = _NO_SUFFIX_RX.match(PT.norm_protocol_no(s))
    if m2:
        want = "ТОтх" if PT.is_biotest_kind(kind) else "Отх"
        ser = f"{m2.group(1)}.{m2.group(2)}"
        for rec in (ctx.extra.get("lab_results") or []) if isinstance(ctx.extra, dict) else []:
            if not isinstance(rec, dict):
                continue
            rno = PT.norm_protocol_no(rec.get("protocol_no"))
            if PT.is_lab_mask_no(rno) and PT.protocol_series(rno) == ser and rno.endswith("-" + want):
                return f"{ser}-{m2.group(3)}-{want}"
    return no


def _lab_item_from_pages(item: dict, pages, span) -> str:
    """Реквизиты ИИ-записи состава, которых ИИ не прочитал, — с листов её
    чанка, детерминированно по тексту документа: код ФККО (find_fkko, по
    каталогу) и наименование отхода (_waste_name) — только с листов того же
    протокола. Какие листы «того же протокола»:
      * у записи есть номер и в чанке есть листы с этим номером — они и
        соседние с ними листы без номера (лист протокола + «Результат
        расчёта…», акт перед ними);
      * иначе (номера у записи нет — ревью C3 28.10: раньше перебирались
        все листы чанка, и запись без номера получала код -5 с листа 15 при
        компонентах лома -7 на листе 20) — только лист, на котором стоят её
        компоненты (composition_page), и следующие листы с тем же номером
        протокола, что на этом листе; лист с компонентами не найден — ничего
        не берётся, возвращается сомнение в отчёт приёма.
    Объект «Отходы»/«Отхолы» — поле «Объект исследований», не наименование:
    при прочитанном коде имя берётся по каталогу (_object_from_code),
    прочитанное — в object_raw. Пакет 55502 (К4): записи -6/-7 «хим» без
    ФККО с объектом «Отхолы» при кодах 82491111204 / 46101001205 на листах
    18/21. Без листов (pages пуст) — ничего. Возвращает сомнение или пусто."""
    from ecodoc.parsers import protocol_tables as PT
    from ecodoc.core.waste_agg import norm_fkko
    if not pages or not isinstance(item, dict):
        return ""
    lo = max(1, int(span[0]) if span else 1)
    hi = min(len(pages), int(span[1]) if span else len(pages))
    own = str(item.get("protocol_no") or "")
    obj = str(item.get("object") or "").strip()
    need_fkko = len(norm_fkko(item.get("fkko") or "")) != 11
    need_obj = not obj or PT.is_generic_object(obj) or not PT._clean_object(obj)
    doubt = ""
    if need_fkko or need_obj:
        nos = {i: PT._protocol_no(PT.norm_text(pages[i - 1] or ""))[0] for i in range(lo, hi + 1)}
        anchors = [i for i in range(lo, hi + 1) if own and nos[i] and PT.same_protocol_no(nos[i], own)]
        usable: list[int] = []
        if anchors:
            usable = sorted(set(anchors) | {j for a in anchors for j in (a - 1, a + 1)
                                            if lo <= j <= hi and not nos[j]})
        else:
            subs = [s for s in (item.get("substances") or []) if isinstance(s, dict)]
            page, page_no = PT.composition_page(pages, span, subs)
            if not page:
                if not own:
                    doubt = (f"у ИИ-записи нет номера протокола, а лист с её компонентами в чанке "
                             f"(листы {lo}–{hi}) не найден — код ФККО и наименование отхода с "
                             f"листов не взяты, проверьте протокол")
            elif own and page_no and not PT.same_protocol_no(own, page_no):
                usable = []                   # компоненты на листе чужого протокола — решит _foreign_composition
            else:
                usable = [page]
                ref = page_no or own
                for j in range(page + 1, hi + 1):
                    if ref and nos[j] and PT.same_protocol_no(nos[j], ref):
                        usable.append(j)
                    else:
                        break
        for i in usable:
            if not (need_fkko or need_obj):
                break
            text = PT.norm_text(pages[i - 1] or "")
            if need_fkko:
                code = PT.find_fkko(text)
                if code:
                    item["fkko"] = code
                    need_fkko = False
            if need_obj:
                name = PT._waste_name(text)
                if name and PT._clean_object(name) and not PT.is_generic_object(name):
                    item["object_raw"] = obj or item.get("object_raw") or ""
                    item["object"] = name
                    need_obj = False
    if PT.is_generic_object(item.get("object")) and len(norm_fkko(item.get("fkko") or "")) == 11:
        item["object_raw"] = str(item.get("object") or "")
        item["object"] = ""
    PT._object_from_code(item)
    if not item.get("object") and item.get("object_raw"):
        item["object"] = item.pop("object_raw")       # кода нет — хоть что-то
    return doubt


def _ai_lab_twin(ctx: ReportContext, item: dict, src: str, exclude: dict | None = None) -> dict | None:
    """Запись lab_results того же протокола серии «NNNNN.NN-N-Отх» (ключ «заявка, проба»
    номера, тот же род — состав/биотест, лаборатории не расходятся), уже
    принятая из этого или другого файла; None — нет. exclude — запись, которая
    двойником не считается (М5-7: табличная запись с другим кодом ФККО)."""
    from ecodoc.parsers import protocol_tables as PT
    no = PT.norm_protocol_no(item.get("protocol_no"))
    if not no or not PT.protocol_key(no)[1]:
        return None
    bio = PT.is_biotest_kind(item.get("kind"))
    for old in (ctx.extra.get("lab_results") or []) if isinstance(ctx.extra, dict) else []:
        if not isinstance(old, dict) or old is item or (exclude is not None and old is exclude):
            continue
        if PT.is_biotest_kind(old.get("kind")) != bio:
            continue
        if not bio and not PT.is_composition_kind(old.get("kind")):
            continue
        ono = PT.norm_protocol_no(old.get("protocol_no"))
        # rec_has_no (передача B12, Х-239): запись с сомнением в номере
        # (ocr_no_unsure, «Ю» при акте другого номера) — только точный номер
        if not ono or not PT.protocol_key(ono)[1] or not PT.rec_has_no(old, no):
            continue
        la, lb = PT._lab_key(old.get("lab")), PT._lab_key(item.get("lab"))
        if la and lb and la != lb:
            continue
        if _lab_act_mismatch(item, old):
            continue                    # AI-2: акт приёмки другой пробы — другой протокол
        return old
    return None


def _merge_lab_items(keep: dict, item: dict, subs: list) -> None:
    """Дописать в принятую запись протокола реквизиты новой ИИ-записи того же
    протокола, которых там нет (дата — только нормализованная и не дата акта/
    работ; код — только 11 знаков); наименование — если в принятой его нет
    или там общее «Отходы»; состав — если в принятой его нет либо он неполный,
    а новый полный (99–101 %)."""
    from ecodoc.parsers import protocol_tables as PT
    from ecodoc.core.waste_agg import norm_fkko
    for k in ("date", "lab", "lab_attestation", "fkko", "customer", "customer_inn",
              "method", "method_doc", "test_organisms", "medium", "result", "safe_dilution",
              "hazard_class", "sample_act", "sample_act_date"):
        if keep.get(k) not in (None, "", []) or item.get(k) in (None, "", []):
            continue
        if k == "date":
            d = PT.ai_date_for_record(keep, item.get("date"))
            if d:
                keep["date"] = d
            continue
        if k == "fkko" and len(norm_fkko(item.get("fkko") or "")) != 11:
            continue
        keep[k] = item[k]
    new_obj = str(item.get("object") or "").strip()
    if new_obj and not PT.is_generic_object(new_obj) and (
            not keep.get("object") or PT.is_generic_object(keep.get("object"))):
        keep["object"] = new_obj
    old_subs = [s for s in (keep.get("substances") or []) if isinstance(s, dict)]
    if subs and (not old_subs or (not PT.is_complete(PT.total_percent(old_subs))
                                  and PT.is_complete(PT.total_percent(subs)))):
        keep["substances"] = list(subs)
        if "incomplete" in keep:
            keep["incomplete"] = not PT.is_complete(PT.total_percent(subs))


def _table_on_same_pages(ctx: ReportContext, src: str, pages, span, subs: list,
                         item: dict) -> dict | None:
    """Табличная запись состава из этого файла с листа внутри чанка ИИ-записи
    (span), о том же протоколе: тот же состав (same_composition), не меньше
    половины словарных имён компонентов общие (и не меньше двух: один общий
    компонент «Бумага» есть почти в каждом составе — ЗА-7, закрытие волны A)
    при не противоречащих наименованиях отхода («Макулатура» против «Мусор»
    — разные отходы, по компонентам не отождествляются), либо тот же отход
    по наименованию. None — такой нет (или листов/чанка нет)."""
    from ecodoc.parsers import protocol_tables as PT
    from ecodoc.core.waste_refdata import _name_key, canonical_component
    if not pages or not span:
        return None
    lo, hi = max(1, int(span[0])), min(len(pages), int(span[1]))

    def _keys(ss):
        out = set()
        for s in ss or []:
            if isinstance(s, dict) and s.get("name"):
                c = canonical_component(str(s["name"]))
                if c:
                    out.add(_name_key(c))
        return out

    def _stems(name) -> set[str]:
        # ядра слов наименования отхода (как _names_agree у актов): «грунта» ~ «грунт»
        return ({w[:5] for w in re.findall(r"[а-яa-z]{4,}", _name_key(str(name or "")))}
                - {"отход", "работ", "прочи", "проче"})

    mine = _keys(subs)
    obj = str(item.get("object") or "").strip()
    named = bool(obj) and not PT.is_generic_object(obj)
    for t in PT.table_records(ctx, src, False):
        tp = t.get("page")
        if not (isinstance(tp, int) and lo <= tp <= hi):
            continue
        tsubs = t.get("substances") or []
        theirs = _keys(tsubs)
        if PT.same_composition(subs, tsubs):
            return t
        tobj = str(t.get("object") or "").strip()
        other_waste = bool(named and tobj and not PT.is_generic_object(tobj)
                           and _stems(obj) and _stems(tobj) and not (_stems(obj) & _stems(tobj)))
        common = mine & theirs
        if mine and theirs and len(common) >= 2 and len(common) * 2 >= len(mine) and not other_waste:
            return t
        if named and PT.match_waste(t, "", obj):
            return t
    return None


def _foreign_composition(ctx: ReportContext, item: dict, src: str, pages, span,
                         subs: list) -> tuple[str, str]:
    """(отказ, сомнение): состав ИИ-записи принадлежит другому протоколу.

    Отказ — только по надёжным признакам: номер в шапке листа с компонентами
    распознан по маске лаборатории («NNNNN.NN-N-Отх») и по ключу
    отличается от номера записи, либо состав дословно повторяет таблицу
    другого протокола этого файла. Номер иного вида на листе («1000/01»,
    «125/Б-24» — другая лаборатория, запасной поиск «№ …» менее надёжен),
    не совпавший с номером записи, — сомнение: запись принимается с
    пометкой (ревью Opus К3: раньше такой состав отбрасывался целиком, и
    паспорт уходил без состава)."""
    from ecodoc.parsers import protocol_tables as PT
    if not subs:
        return "", ""
    own = str(item.get("protocol_no") or "")
    doubt = ""
    if pages:
        page, page_no = PT.composition_page(pages, span, subs)
        if page and page_no:
            if own and not PT.same_protocol_no(own, page_no):
                if PT.is_lab_mask_no(page_no):
                    return (f"компоненты стоят на листе {page} протокола № {page_no}, "
                            f"а запись — о протоколе № {own}: состав чужого протокола"), ""
                doubt = (f"на листе {page} с компонентами номер протокола читается "
                         f"как № {page_no}, а запись — о протоколе № {own}: "
                         f"сверьте, тот ли это протокол")
            if not own:
                item["protocol_no"] = page_no
                own = page_no
    for other in PT.table_records(ctx, src, False):
        ono = str(other.get("protocol_no") or "")
        if own and ono and PT.rec_has_no(other, own):          # передача B12, Х-239
            continue
        if PT.same_composition(subs, other.get("substances") or []):
            return (f"состав дословно повторяет таблицу протокола № {ono or '—'} "
                    f"({other.get('object') or 'другой отход'}) — приписан "
                    f"№ {own or '—'} ошибочно"), ""
    return "", doubt


# приоритет источника состава отхода (см. _merge_passports)
_PASSPORT_PRIORITY = {"passport": 3, "protocol_kha": 2, "biotest": 2,
                      "oos": 1, "pnoolr": 1, "inventory_waste": 1}


def _merge_passports(ctx: ReportContext, data: dict, src: str,
                     rep: ExtractionReport):
    """Паспорта отходов → extra.waste_passports (справочник по ФККО).

    Дедуп по коду ФККО; состав дополняется, если в базе его ещё нет.
    Паспорта — справочные данные (наименование/класс/состав), движение
    отходов они НЕ создают (движение — только из справок-актов).

    Запись помечается `_kind` — классом файла-источника (по имени: текста
    здесь уже нет). Приоритет источников состава: паспорт > протокол >
    ООС/ПНООЛР/инвентаризация > прочее; состав из более важного источника
    заменяет уже принятый из менее важного (об этом — в rep.accepted)."""
    from ecodoc.core.waste_agg import norm_fkko
    from ecodoc.core.sanitize_records import passport_source_ok
    from ecodoc.intake.classify import classify_name
    store = ctx.extra.setdefault("waste_passports", [])
    src_kind = classify_name(src).kind

    def _prio(kind: str) -> int:
        return _PASSPORT_PRIORITY.get(kind or "", 0)

    def _kind_of(item: dict) -> str:
        return item.get("_kind") or classify_name(str(item.get("_src") or "")).kind

    # состав и класс отхода берём только из документов, где они установлены
    # (паспорт, протокол КХА/биотест, ООС, ПНООЛР, инвентаризация, скан
    # паспорта); из расчёта платы, журнала или жалобы — это не паспорт
    if not passport_source_ok(src):
        for p in data.get("waste_passports") or []:
            rep.rejected.append(Rejected(
                "паспорт отхода", f"{p.get('fkko') or '—'} {p.get('name') or ''}",
                "источник — не паспорт/протокол/ООС/ПНООЛР (состав отсюда не берём)", src))
        return
    from ecodoc.parsers import protocol_tables as PT
    for p in data.get("waste_passports") or []:
        fkko = norm_fkko(str(p.get("fkko") or ""))
        name = str(p.get("name") or "").strip()
        if not fkko and not name:
            continue
        existing = next((x for x in store
                         if norm_fkko(str(x.get("fkko") or "")) == fkko and fkko),
                        None)
        comps = [c for c in (p.get("components") or [])
                 if isinstance(c, dict) and c.get("name")]
        # таблица протокола из этого же файла главнее ИИ-строк состава
        # (замечание эколога 08.09.2026): состав — из неё, как есть
        table = PT.find_in_file(ctx, src, fkko, name)
        if table is not None and table.get("substances"):
            comps = PT.as_components(table)
            rep.accepted.append(Accepted(
                f"состав отхода {fkko or name} — из таблицы протокола",
                f"№ {table.get('protocol_no') or '—'}: {len(comps)} комп."
                + (f", {table.get('note')}" if table.get("incomplete") else ""), src))
        origin = str(p.get("origin") or "").strip()
        agg = str(p.get("aggregate_state") or "").strip()
        if existing is None:
            # класс — по 11-му знаку валидного кода (класс документа ≠ коду →
            # сомнение; пачка 6, F: паспорта по «…5» с классом 4 от ИИ)
            hz = (hazard_by_code(fkko, p.get("hazard_class"), f"паспорт отхода {fkko}", rep, src)
                  if len(fkko) == 11 and fkko[-1] in "12345" else (p.get("hazard_class") or ""))
            item = {"fkko": fkko, "name": name,
                    "hazard_class": hz,
                    "components": comps, "_src": src, "_kind": src_kind}
            if origin:
                item["origin"] = origin
            if agg:
                item["aggregate_state"] = agg
            store.append(item)
            rep.accepted.append(Accepted(
                "паспорт отхода → extra.waste_passports",
                f"{fkko or '—'} {name}" + (f", состав: {len(comps)} комп."
                                           if comps else ""), src))
        else:
            # дозаполняем только пустое — паспорт в базе главнее…
            if not existing.get("name") and name:
                existing["name"] = name
            if not existing.get("origin") and origin:
                existing["origin"] = origin
            if not existing.get("aggregate_state") and agg:
                existing["aggregate_state"] = agg
            if not existing.get("components") and comps:
                existing["components"] = comps
                existing["_kind"] = src_kind
                rep.accepted.append(Accepted(
                    f"состав отхода {fkko} → extra.waste_passports",
                    f"{len(comps)} комп.", src))
            # …кроме состава из источника важнее прежнего: паспорт главнее
            # протокола, протокол — ООС/ПНООЛР
            elif comps and _prio(src_kind) > _prio(_kind_of(existing)):
                existing["components"] = comps
                existing["_kind"] = src_kind
                rep.accepted.append(Accepted(
                    f"состав отхода {fkko} → extra.waste_passports",
                    f"состав заменён: {src} ({len(comps)} комп.)", src))
            existing.setdefault("_kind", _kind_of(existing))


_SRC_UNIT_LABEL = {"g_s": "г/с", "t_year": "т/год"}

# слова наименования ИЗАВ, которые о самом источнике ничего не говорят: «№0001
# Неорганизованный источник» и «Строительная площадка» — не «разные имена»
_SRC_NAME_GENERIC = {"источ", "неорг", "орган", "изав", "выбро", "загря", "вещес", "номер",
                     "прочи", "проче", "участ", "объек"}


# М6-38 (волна ЗП-7): приставки сложных слов, после которых первые 5 букв слова
# одного наименования внутри слова другого — то же слово («Автостоянка» ~
# «Стоянка автотранспорта», «Электросварочные работы» ~ «Сварочный пост»).
# «под-», «пере-», «де-» («Трансформаторная подстанция» ≠ «Насосная станция»,
# «Перезаправка картриджей» ≠ «Заправка топливом», «Декомпрессор» ≠
# «Компрессорная») и «газо-», «термо-» («Газогенератор» ≠ «Дизель-генератор»,
# «Термообработка» ≠ «Цех механической обработки» — примеры проверки REV6) — нет
_SRC_COMPOUND_PREFIXES = ("авто", "электро", "мото", "вело", "авиа")


def _source_names_differ(a, b, shared: bool = False) -> bool:
    """Х-304: наименования двух записей ИЗАВ с одним номером — заведомо о
    разных источниках: оба непусты, у обоих есть значимые слова (от 4 букв,
    кроме общих «источник», «неорганизованный», «участок»…), и ни одного
    общего (по первым 5 буквам: «труба» ~ «трубы»). «Бассейн 25х11м» и
    «Системы центрального кондиционирования…» — разные; «Котельная» и
    «Дымовая труба котельной» — нет; общее имя у одной из записей — судить
    нельзя (не разные).

    Волна ЗП-6 (F:AI-F3): общее слово — и часть сложного слова («Автостоянка»
    ~ «Стоянка автотранспорта», «Покраска» ~ «Окрасочная камера»): первые 5
    букв слова внутри слова другого наименования.

    Волна ЗП-7 (М6-38): «первые 5 букв внутри другого слова» было слишком
    широким («станц» в «подстанция», «транс» в «автотранспорта») — разные
    источники с одним номером сливались, ИИ-вещества доливались в чужой
    источник. Теперь такое совпадение засчитывается, только если у записей
    есть общее вещество (shared — признак одного источника) или часть слова
    стоит после приставки сложного слова (_SRC_COMPOUND_PREFIXES: «авто-»,
    «электро-»…); иначе — прежнее правило общих начал слов."""
    from ecodoc.core import sanitize_sources as ss
    from ecodoc.core.sanitize import norm_name

    def words(x) -> list[str]:
        n = norm_name(ss._cyr(str(x or "")))
        return [w for w in re.findall(r"[а-яa-z]{4,}", n) if w[:5] not in _SRC_NAME_GENERIC]

    def inner(x: str, y: str) -> bool:
        """первые 5 букв x — внутри слова y (не в начале)."""
        if len(x) < 5:
            return False
        i = y.find(x[:5], 1)
        while i > 0:
            if shared or y[:i] in _SRC_COMPOUND_PREFIXES:
                return True
            i = y.find(x[:5], i + 1)
        return False

    def same(x: str, y: str) -> bool:
        return x[:5] == y[:5] or inner(x, y) or inner(y, x)

    wa, wb = words(a), words(b)
    return bool(wa and wb and not any(same(x, y) for x in wa for y in wb))


def _source_value_conflicts(dup: dict, polls: list, other_partial: bool = False) -> list[tuple]:
    """Х-20 (служебные поля → приём): значения веществ ИИ-записи источника,
    которые слияние (sanitize_sources.merge_into — заполняет только пустое)
    молча отбросит: у того же вещества источника в базе уже стоит ДРУГОЕ число
    г/с или т/год. → [(код или имя вещества, единица, в базе, пришло)].

    Не расхождение: запись базы — таблица УПРЗА (текстовая запись главнее ИИ по
    правилу), значение базы — часть источника от подномера («_partial»), а
    пришло значение самого ИЗАВ (оно перекроет), и равные числа в разной записи
    («0.0200» и «0.02»)."""
    from ecodoc.core import sanitize_sources as ss
    if ss.is_text_record(dup):
        return []
    have = {ss._pkey(p): p for p in (dup.get("pollutants") or []) if isinstance(p, dict)}
    out: list[tuple] = []
    for p in polls or []:
        if not isinstance(p, dict):
            continue
        cur = have.get(ss._pkey(p))
        if cur is None:
            continue
        if cur.get("_partial") and not (p.get("_partial") or other_partial):
            continue                        # значение самого ИЗАВ перекроет часть от подномера
        for u in ss._UNIT_KEYS:
            old, new = cur.get(u), p.get(u)
            if old in (None, "") or new in (None, ""):
                continue
            a, b = _dec(old), _dec(new)
            same = (a == b) if (a is not None and b is not None) else (str(old).strip() == str(new).strip())
            if not same:
                out.append((str(p.get("code") or p.get("name") or "—"), u, str(old), str(new)))
    return out


def _merge_sources(ctx: ReportContext, data: dict, src: str,
                   rep: ExtractionReport, doc=None):
    """Источники выбросов (инвентаризация/ООС/НДВ) → extra.emission_sources.

    Сквозная проверка (объекты В, А): у источника появились стадия
    (строительство/эксплуатация) и метка происхождения («ООС» — проектные
    массы); коды веществ источника приводятся к четырём знакам и дедуплятся
    сразу при приёме (иначе «301» и «0301» двоили строки инвентаризации);
    том «Защита от шума»/акустический расчёт источников не даёт вовсе; дубль
    ищется по (номер, стадия) — № 6001 стройки и № 6001 эксплуатации не
    сливаются. После приёма массы веществ пересчитываются от источников.

    doc — ExtractedDoc документа: стадия записи без стадии — по листу-
    источнику (раздел ООС, из которого пришёл чанк), стадия ИИ против листа
    заменяется с сомнением; таблица УПРЗА главнее листа (_resolve_stage;
    волна A, зона G2, К5). Без doc — как раньше."""
    from ecodoc.core import sanitize
    from ecodoc.core import sanitize_sources as ss
    items = [s for s in (data.get("emission_sources") or []) if isinstance(s, dict)]
    if not items:
        return
    doc_type = str(data.get("doc_type") or "")
    if ss.is_noise_document(src, doc_type):
        rep.rejected.append(Rejected(
            "источники выбросов", f"{len(items)} зап.",
            "документ — том «Защита от шума» / акустический расчёт: источники "
            "шума и техника с уровнями звука в перечень ИЗАВ не идут", src))
        return
    kind_doc, project = _doc_kind(src)
    origin = ss.source_label(kind_doc, project, src)
    store = ctx.extra.setdefault("emission_sources", [])
    added = 0
    restage: dict = {}                  # фрагмент → (стадия ИИ, стадия дубля)
    # перечень ИЗАВ этого документа уже прочитан из таблицы УПРЗА (parsers/
    # oos_air_tables): ИИ-запись заводится только как подтверждение
    # табличной (тот же номер и стадия; «604»/«1»/участок с именем табличного
    # ИЗАВ — в него), остальное — сомнение, а не источник (пачка 6, зона G);
    # техника от ИИ — не ИЗАВ при любом номере. Документ без таблиц
    # (инвентаризация, ПЭК, ручной ввод) — как раньше
    table = ss.text_records_of(store, src)
    sheet, sheet_why, sheet_firm = _sheet_stage(doc, src)
    for s in items:
        raw_number = str(s.get("number") or "").strip()
        # «6001 (движение техники)» — подномер: источник выделения внутри
        # ИЗАВ 6001; «Участок №1» в графе номера — не номер (пусто)
        num, sub_note = ss.split_source_number(raw_number)
        name = str(s.get("name") or "").strip()
        if not num and not name:
            rep.rejected.append(Rejected("источник выбросов", "—",
                                         "запись без номера и наименования", src))
            continue
        kind = str(s.get("kind") or "").strip()
        # стадия — из документа; по названию угадывается только у источников
        # проектных документов (ООС/НДВ), учётные источники (инвентаризация,
        # отчёт ПЭК) стадии по словам не получают (ревью Opus, К1: «асфальт»
        # делал стройку из АБЗ)
        # «6001 (строительство)» — стадия в графе номера (тоже из документа)
        own_stage = ss.norm_stage(s.get("stage")) or ss.stage_in_number(raw_number)
        # стадия по листу-источнику: таблица УПРЗА > твёрдый раздел документа
        # > ИИ > заголовок текстовой части (совещательно, только в пустую)
        sheet_note, st_origin = "", "ИИ"
        if sheet or (table and num and not own_stage):
            own_stage, sheet_note, st_origin = _resolve_stage(table, num, own_stage, sheet,
                                                              sheet_why, sheet_firm)
        stage = own_stage or (ss.infer_stage(name) if origin else "")
        if own_stage and st_origin == "лист" and not sheet_firm:
            # нетвёрдый признак — не «документ»: явной такая стадия не считается
            stage_from = ss.STAGE_FROM_SHEET
        else:
            stage_from = (ss.STAGE_FROM_DOC if own_stage
                          else ss.STAGE_FROM_NAME if stage else "")
        if sheet_note:
            rep.doubts.append(Rejected("источник выбросов", f"№{num or raw_number or '—'} {name}",
                                       sheet_note, src))
        polls, notes = ss.normalize_pollutants(s.get("pollutants"))
        for note in notes:
            rep.doubts.append(Rejected(f"источник №{num or '—'}: вещество",
                                       note.split(":")[0], note, src))
        # санитар: двери из тома ПБ, источники шума, физические факторы,
        # техника (источники выделения), вентсистемы из ИОС и
        # вещества-как-источники в перечень ИЗАВ не идут
        v = ss.check_source(raw_number, name, polls, kind, doc_has_table=bool(table))
        if not v.ok:
            rep.rejected.append(Rejected("источник выбросов",
                                         f"№{num or raw_number or '—'} {name}", v.reason, src))
            continue
        if v.suspect and v.reason:
            rep.doubts.append(Rejected("источник выбросов",
                                       f"№{num or raw_number or '—'} {name}", v.reason, src))
        if sub_note:
            polls = [dict(p, _partial=True) for p in polls]
        twin_t = None
        if table:
            twin_t = ss.text_twin(table, num, name, stage)
            if twin_t is None:
                rep.doubts.append(Rejected(
                    "источник выбросов", f"№{num or raw_number or '—'} {name}",
                    ss.unconfirmed_reason(ss.doc_of(src), table, raw_number, name, stage), src))
                continue
            dup, num = twin_t, ss.norm_source_number(twin_t.get("number"))
            if num != ss.norm_source_number(raw_number):
                rep.doubts.append(Rejected(
                    "источник выбросов", f"№{raw_number or '—'} {name}",
                    f"«{raw_number or '—'} {name[:40]}» от ИИ — это ИЗАВ №{num} "
                    f"«{str(twin_t.get('name') or '')[:40]}» таблицы УПРЗА "
                    f"({twin_t.get('_src') or '—'}): отдельная запись не заведена, слита с ним",
                    src))
        else:
            # дубль: тот же номер и совместимая стадия; без номера — то же имя;
            # «1 Строительная площадка» (УПРЗА печатает № 1) — тот же 6001
            dup, num = ss.find_duplicate(store, num, name, stage)
            # волна ЗП-6 (AI-R2): ворота Х-304 — для записи таблицы УПРЗА
            # (детерминированный разбор, «Бассейн» ↔ «Системы кондиционирования»
            # объекта В); дубль от ИИ или ручного ввода другого проектного
            # документа с синонимичным именем («Сварочный пост» ↔ «Электросварочные
            # работы», «Дизель-генератор» ↔ «ДЭС резервная») при общих веществах
            # сливается, как до ЗП-5 (было: вещества второго документа — в
            # сомнение «другой источник» и мимо расчётов); без общих веществ —
            # другой источник, как прежде
            shared = set()
            if dup is not None:
                shared = ({ss._pkey(p) for p in (dup.get("pollutants") or []) if isinstance(p, dict)}
                          & {ss._pkey(p) for p in polls if isinstance(p, dict)}) - {""}
            names_differ = dup is not None and ss.doc_of(dup.get("_src")) != ss.doc_of(src) \
                and not ss.is_ledger_doc(src, doc_type) \
                and _source_names_differ(dup.get("name"), name, shared=bool(shared))
            if names_differ and not ss.is_text_record(dup) and shared:
                rep.doubts.append(Rejected(
                    "источник выбросов", f"№{num or raw_number or '—'} {name}",
                    f"№{num or raw_number} «{name[:60]}» в «{ss.doc_of(src)}» — в базе под тем же номером "
                    f"«{str(dup.get('name') or '')[:60]}» из «{ss.doc_of(dup.get('_src')) or 'ручного ввода'}»: "
                    f"наименования разные, общие вещества есть — слито как тот же источник; проверьте", src))
            if names_differ and (ss.is_text_record(dup) or not shared):
                # Х-304 (волна ЗП-5): тот же номер в ДРУГОМ документе, но
                # наименования без общих значимых слов — другой источник, а не
                # дубль (объект В, прогон 9: №0001 «Системы центрального
                # кондиционирования…» из «ООС.2.pdf» доливал 0301 в №0001 «Бассейн
                # 25х11м» таблицы УПРЗА «ООС .pdf» — плата табл. 10.1.2 10,95
                # вместо 10,42): не заводится и не сливается — сомнение. ИИ-запись
                # учётного документа (инвентаризация, ПЭК: «Котельная» ↔ «Дымовая
                # труба») сливается, как прежде — учёт имена пишет по-своему, факт
                # не теряется (то же правило «учёт доливает», что у зоны SS)
                codes = ", ".join(str(p.get("code") or p.get("name") or "") for p in polls[:6]) \
                    + (f" и ещё {len(polls) - 6}" if len(polls) > 6 else "")
                rep.doubts.append(Rejected(
                    "источник выбросов", f"№{num or raw_number or '—'} {name}",
                    f"№{num or raw_number} «{name[:60]}» в «{ss.doc_of(src)}» — под тем же номером в "
                    f"базе «{str(dup.get('name') or '')[:60]}» из «{ss.doc_of(dup.get('_src')) or 'ручного ввода'}»: "
                    f"другой источник, не слит" + (f" (вещества ИИ-записи {codes} не взяты)" if codes else "")
                    + "; если это тот же источник — допишите вещества вручную", src))
                continue
        kind = ss.number_kind(num) or kind
        if dup is None:
            # тот же источник из другого фрагмента ЭТОГО документа под другим
            # номером/именем: те же вещества и значения г/с и т/год —
            # приложение с расчётом повторяет сводную таблицу (объект Б:
            # «0001 Труба вентиляции» = «6001 Въезд/выезд»)
            twin = ss.values_twin({"_src": src, "number": num, "name": name,
                                   "pollutants": polls}, store)
            if twin is not None:
                dropped = ss.merge_into(twin, {"pollutants": polls, "_src": src})
                if dropped:
                    codes = ", ".join(str(p.get("code") or p.get("name") or "") for p in dropped[:6])
                    rep.doubts.append(Rejected(
                        "источник выбросов", f"№{num or raw_number or '—'} {name}",
                        f"вещества {codes} у ИИ-записи — в таблице УПРЗА этого документа у "
                        f"№{twin.get('number') or '—'} их нет, не взяты (таблица главнее)", src))
                t_stage = ss.norm_stage(twin.get("stage"))
                rep.doubts.append(Rejected(
                    "источник выбросов", f"№{num or '—'} {name}",
                    f"те же вещества и значения г/с и т/год, что у №{twin.get('number') or '—'} "
                    f"«{str(twin.get('name') or '')[:40]}» ({twin.get('_src') or ''}) — "
                    f"расчёт того же источника напечатан ещё раз, вторая запись не "
                    f"заведена" + (f"; стадия «{stage}» в этом фрагменте сомнительна — "
                                   f"у источника стадия «{t_stage}»"
                                   if stage and t_stage and stage != t_stage else ""),
                    src))
                if stage_from == ss.STAGE_FROM_DOC and ss.stage_is_explicit(twin) \
                        and stage and t_stage and stage != t_stage:
                    restage[src] = (stage, t_stage, num)
                continue
        if dup is not None:
            # тот же номер и стадия из другого документа — не вторая запись,
            # а доливка веществ (и единиц), которых у первой ещё не было;
            # в запись таблицы УПРЗА того же документа (text) лишние
            # вещества ИИ не доливаются — таблица главнее (пачка 5, ревью)
            was_stub = dup.get("_sub_note") == ss.STUB_NOTE
            # Х-20: два фрагмента дали одному источнику и веществу РАЗНЫЕ числа —
            # merge_into оставит первое (заполняет только пустое); второе не
            # пропадает молча: сомнение на каждое расхождение
            for code, unit, old, new in _source_value_conflicts(dup, polls, bool(sub_note)):
                add_doubt(rep, f"источник №{num or '—'}, вещество {code}",
                          f"{_SRC_UNIT_LABEL.get(unit, unit)}: {old} и {new}",
                          f"в документе два значения {_SRC_UNIT_LABEL.get(unit, unit)} — {old} "
                          f"({dup.get('_src') or 'база'}) и {new} ({src}) — принято первое, сверьте", src)
            # source / _doc_type — учётный ли документ ИИ-записи (Х-304, зона SS,
            # ЗП-5): в запись таблицы УПРЗА вещества доливает только учёт
            had = {ss._pkey(p) for p in (dup.get("pollutants") or []) if isinstance(p, dict)}
            dropped = ss.merge_into(dup, {"pollutants": polls, "stage": stage, "name": name,
                                          "_sub_note": sub_note, "_src": src,
                                          "source": origin, "_doc_type": doc_type})
            if ss.is_text_record(dup) and ss.doc_of(dup.get("_src")) != ss.doc_of(src):
                # В-072 (умолчание подтверждено пользователем 26.11.2026): в запись
                # таблицы УПРЗА другого документа учётный документ дописал вещества
                # (пометка _from_doc остаётся) — перечень дописанного виден в
                # сомнении, а не только общей строкой «вещества долиты»
                added_from = [p for p in (dup.get("pollutants") or []) if isinstance(p, dict)
                              and ss._pkey(p) not in had and p.get("_from_doc") == ss.doc_of(src)]
                if added_from:
                    codes = ", ".join(str(p.get("code") or p.get("name") or "") for p in added_from[:10]) \
                        + (f" и ещё {len(added_from) - 10}" if len(added_from) > 10 else "")
                    add_doubt(rep, "источник выбросов", f"№{num or raw_number or '—'} {name}",
                              f"к №{num or raw_number} «{str(dup.get('name') or '')[:60]}» таблицы УПРЗА "
                              f"«{ss.doc_of(dup.get('_src'))}» дописаны вещества {codes} из учётного "
                              f"документа «{ss.doc_of(src)}» — в таблице проекта их нет; проверьте", src)
            if was_stub and not sub_note:
                # заготовку по строке «источник — вещество» перекрывает сам
                # перечень ИЗАВ: его происхождение, лист и тип — иначе
                # источник из отчёта об инвентаризации, чья таблица читалась
                # раньше перечня, навсегда оставался «проектным» (ревью
                # пачки 5, второй заход: итог зависел от порядка листов)
                dup["source"], dup["_src"] = origin, src
                if kind:
                    dup["kind"] = kind
                dup.pop("_sub_note", None)
            if dropped:
                codes = ", ".join(str(p.get("code") or p.get("name") or "") for p in dropped[:6])
                same = ss.doc_of(dup.get("_src")) == ss.doc_of(src)
                rep.doubts.append(Rejected(
                    "источник выбросов", f"№{num or raw_number or '—'} {name}",
                    f"у ИИ-записи есть вещества {codes}, которых нет у №{num} в таблице "
                    f"УПРЗА {'этого' if same else 'другого'} документа ({dup.get('_src') or '—'}) "
                    f"— не взяты (таблица главнее"
                    + ("" if same else "; ИИ-запись не из учётного документа — инвентаризации, "
                       "ПЭК") + "); проверьте документ", src))
            if stage and not dup.get("_stage_from") and dup.get("stage") == stage:
                dup["_stage_from"] = stage_from
            # учётная запись (инвентаризация, ПЭК) чужую проектную метку не
            # получает — иначе выпадала из масс (пачка 5, ревью, критично)
            ss.adopt_origin(dup, origin)
            if sub_note:
                rep.doubts.append(Rejected(
                    "источник выбросов", f"№{raw_number} {name}",
                    f"«{raw_number}» — источник выделения внутри ИЗАВ №{num}, а не "
                    f"отдельный источник: вещества, которых у №{num} не было, добавлены "
                    f"к нему (без суммирования)", src))
            elif dup is twin_t:
                # принято + отклонено + сомнения = пришло: подтверждение
                # табличного ИЗАВ тем же номером — в отчёт, не молча (ревью
                # пачки 6; с таблицей УПРЗА это основной путь каждой записи)
                rep.accepted.append(Accepted(
                    "источник выбросов → подтверждение таблицы УПРЗА",
                    f"№{num} {name} — подтверждение ИЗАВ №{num} "
                    f"«{str(dup.get('name') or '')[:40]}» таблицы УПРЗА ({dup.get('_src') or '—'}): "
                    f"отдельная запись не заведена, недостающие единицы долиты", src))
            else:
                rep.accepted.append(Accepted(
                    "источник выбросов → extra.emission_sources (дубль)",
                    f"№{num} {name} — источник уже есть в базе из "
                    f"«{ss.doc_of(dup.get('_src')) or 'ручного ввода'}»: вторая запись не "
                    f"заведена, недостающие вещества и единицы долиты", src))
            continue
        item = {"number": num, "name": name, "kind": kind, "stage": stage,
                "source": origin, "pollutants": polls, "_src": src,
                "_stage_from": stage_from}
        if sheet and stage == sheet and st_origin == "лист":
            item["_stage_sheet"] = sheet_why     # откуда стадия: раздел листа
        if sub_note:
            item["_sub_note"] = sub_note
            rep.doubts.append(Rejected(
                "источник выбросов", f"№{raw_number} {name}",
                f"«{raw_number}» — источник выделения внутри ИЗАВ №{num}: запись "
                f"заведена как №{num}, значения самого ИЗАВ (сводная таблица) её "
                f"перекроют", src))
        store.append(item)
        added += 1
        rep.accepted.append(Accepted(
            "источник выбросов → extra.emission_sources",
            f"№{num or '—'} {name} ({len(polls)} ЗВ"
            + (f", {stage}" if stage else "") + (f", {origin}" if origin else "") + ")",
            src))
    for chunk, (wrong, right, trigger) in restage.items():
        # стадия ИИ для этого фрагмента опровергнута дублем — соседям по
        # фрагменту с той же стадией и занятым в стадии дубля номером
        # ставится стадия дубля (с сомнением), и они вливаются в тёзку
        changed = ss.restage_chunk(store, chunk, wrong, right, trigger_num=trigger)
        absorbed = {id(it): dup for it, dup in ss.absorb_restaged(store, changed)}
        for it in changed:
            dup = absorbed.get(id(it))
            rep.doubts.append(Rejected(
                "источник выбросов", f"№{it.get('number') or '—'} {it.get('name') or ''}",
                it.pop("_stage_note", "")
                + (f"; слита с №{dup.get('number') or '—'} «{str(dup.get('name') or '')[:40]}» "
                   f"той же стадии" if dup is not None else "") + " — проверьте стадию", src))
    if added:
        # стадия соседей из того же фрагмента документа — тем, у кого её нет
        ss.assign_stages(store)
    _apply_air_rebuild(ctx, rep, src)


_ORG_LABEL = {"name": "наименование организации", "short_name": "краткое наименование",
              "inn": "ИНН", "kpp": "КПП", "ogrn": "ОГРН", "okpo": "ОКПО",
              "oktmo": "ОКТМО", "okved": "ОКВЭД", "address": "адрес",
              "director_name": "руководитель", "phone": "телефон", "email": "e-mail"}


AIR_PROJECT_MASS_REASON = (
    "масса выброса из проектного документа: в базу идёт пересчётом по источникам и сводным строкам "
    "отчётной стадии (extra.air_substances, extra.emission_sources), не автоприёмом")


def _collect(sink, data: dict, quotes: dict, pages: dict, docname: str,
             model: str, span, ctx: ReportContext | None = None, *,
             text_kind: str | None = None, text: str = "", doc=None,
             object_issues: dict | None = None) -> None:
    """Разложить ответ модели по кандидатам: значение + файл + лист + цитата.
    text_kind — вид документа по заголовкам текста (doc_text_kind): гейты
    актов и перечня отходов те же, что у прямого слияния. text — текст листа
    (чанка), из которого пришёл ответ: по нему реквизиты организации проходят
    те же гейты, что в _merge_org_fields (org_text_gate, ЗБ-77) — значение
    рядом с чужим ИНН и контакт из блока другой стороны договора идут
    кандидатом «отклонён» с причиной, а не «новым» на автоприём. doc —
    ExtractedDoc документа: единицы концентрации у масс веществ — по тексту
    листов чанка (тот же гейт веществ, что у _merge_pollutants)."""
    from ecodoc.intake.candidates import NEW, REJECTED

    def page_of(qkey: str) -> tuple[int, bool]:
        info = pages.get(qkey) or {}
        return int(info.get("page") or span[0]), bool(info.get("exact"))

    doc_type = str(data.get("doc_type") or "")

    def put(key, value, label, qkey, unit="", state=NEW, reason="", stale=False):
        if value in (None, "", []):
            return
        page, exact = page_of(qkey)
        if state == NEW and not reason:
            # цитата модели в тексте не найдена — значение не подтверждено:
            # не кандидат на автоприём (общее правило для всех полей, пачка 6)
            reason = quote_unverified(quotes, qkey)
            if reason:
                state = REJECTED
        added = getattr(sink, "added", None)
        seen_run = {id(c) for c in added} if (stale and added is not None) else set()
        n_before = len(added) if added is not None else 0
        sink.add(key, value, label=label, doc="", file=docname, page=page,
                 exact=exact, quote=str(quotes.get(qkey) or ""), method="ai",
                 model=model, unit=unit, state=state, reason=reason)
        if stale and state == REJECTED and reason and added is not None and len(added) > n_before:
            # кандидат того же значения из того же файла, оставшийся без решения
            # (NEW) с приёма до правила ЗБ-77, получает отказ программы с причиной
            # — иначе auto_apply записал бы его при этом же приёме (как
            # extractor._sink_add/_migrate_old_candidates детерминированного пути).
            # Решения пользователя (ACCEPTED/REJECTED) и кандидат, уже пришедший
            # «новым» в этом приёме (другой лист того же файла — там значение
            # стоит у нашего ИНН), не трогаются
            cand = added[-1]
            if cand.state == NEW and id(cand) not in seen_run:
                cand.state, cand.reason = REJECTED, reason

    org = data.get("organization") or {}
    # чужие реквизиты (проектировщик из ООС, контрагент из договора) в базу
    # не предлагаем — но и не прячем: кандидат сразу «отклонён» с причиной,
    # чтобы в карте «что откуда взято» было видно, что и почему не взято
    prob = (org_block_problem(ctx, org, docname, doc_type)
            if (ctx is not None and org) else "")
    lab = _is_lab_source(docname, doc_type)
    contract = _two_party_doc(docname)      # то же правило, что у _merge_org_fields
    own_inn = str(ctx.organization.inn or "") if ctx is not None else ""

    def text_reason(block: dict, attr: str, val) -> str:
        """Отказ/сомнение гейтов по тексту листа — те же, что у прямого слияния
        (_merge_org_fields): без него кандидат «новый» шёл на автоприём в обход
        отказа слияния (ЗБ-77)."""
        return org_text_gate(attr, val, own_inn or str(block.get("inn") or ""), text, contract)[1]

    for attr, val in org.items():
        if attr in _ORG_LABEL:
            # контакты из протокола лаборатории — не кандидат на автоприём
            # (иначе auto_apply вернул бы телефон заказчика в базу в обход
            # сомнения из _merge_org)
            reason = prob or (_lab_contact_reason(attr) if lab and attr in _CONTACT_ATTRS else "")
            by_text = "" if reason else text_reason(org, attr, val)
            reason = reason or by_text
            put(f"organization.{attr}", val, _ORG_LABEL[attr],
                f"organization.{attr}",
                state=REJECTED if reason else NEW, reason=reason, stale=bool(by_text))
    # стороны договора: кандидаты только от нашей стороны (ИНН / ЗАКАЗЧИК);
    # контакты из протокола лаборатории и этим путём — не на автоприём
    parties = data.get("parties") or []
    if ctx is not None and parties:
        party, _why = pick_party(ctx, parties)
        if party is not None:
            i = parties.index(party)
            for attr, val in party.items():
                if attr in _ORG_LABEL:
                    reason = _lab_contact_reason(attr) if lab and attr in _CONTACT_ATTRS else ""
                    by_text = "" if reason else text_reason(party, attr, val)
                    reason = reason or by_text
                    put(f"organization.{attr}", val,
                        f"{_ORG_LABEL[attr]} (договор, {party.get('role') or 'сторона'})",
                        f"parties[{i}].{attr}",
                        state=REJECTED if reason else NEW, reason=reason, stale=bool(by_text))
    for i, ow in enumerate(data.get("oos_wastes") or []):
        if not isinstance(ow, dict):
            continue
        fkko = re.sub(r"\D", "", str(ow.get("fkko") or ""))
        if len(fkko) != 11 or ow.get("mass_t") in (None, ""):
            continue
        # норматив ООС — НЕ факт образования: в wastes.generated его не предлагаем
        # (в отчётности выходило «образовано 32 373 т» при нуле актов); он живёт
        # в extra.oos_wastes и показывается как норматив
        _ = ow
    from ecodoc.core import nvos as _nvos
    if object_issues is None and text and data.get("objects"):
        _, object_issues = _verified_objects(data, text, quotes, docname, ExtractionReport())
    for i, o in enumerate(data.get("objects") or []):
        if not isinstance(o, dict):
            continue
        code = _nvos.normalize(str(o.get("code") or "").strip())
        # только коды объектов НВОС: модель клала сюда коды ФККО из протоколов
        # и кадастровые номера — и они становились «объектами» (проверка 19.09.2026)
        if code and _nvos.is_valid(code):
            for field, value, label in (("code", code, f"объект НВОС {code}"),
                                        ("name", o.get("name"), f"объект {code}: наименование")):
                qkey = f"objects[{i}].{field}"
                reason = (object_issues or {}).get(qkey, "")
                put(f"objects[code={code}].{field}", value, label, qkey,
                    state=REJECTED if reason else NEW, reason=reason, stale=True)
    from ecodoc.core import sanitize
    # движение (образовано/передано/…) из ПРОЕКТНОГО документа (ООС/ПНООЛР/
    # ПОС) — норматив, а не факт за период: _merge_wastes его в движение не
    # пишет (сомнение «проектный норматив»), и кандидатом он тоже не идёт —
    # иначе crosscheck.auto_apply (одно значение, поле пусто, не критично)
    # через candidates.write заводил WasteFlow и generated в обход
    # _merge_wastes (объект Б, пачка 5: эксплуатационные отходы из ООС
    # с нормативом как фактом — и по ним паспорта). Норматив живёт в
    # extra.oos_wastes (подсказка модели: «ТОЛЬКО в oos_wastes»).
    # Пачка 6 (F): протокол лаборатории и прочие неучётные документы — то же
    # правило movement_source_problem, но кандидат виден как «отклонён» с
    # причиной (у протокола другого канала нет); проектный норматив, как и в
    # пачке 5, кандидатом не идёт вовсе — он уже в extra.oos_wastes и в
    # сомнениях _merge_wastes
    _kind_c, _project_c, _lab_c = source_kind(docname, doc_type)
    from ecodoc.intake.crosscheck import _base_year
    mass_prob = movement_source_problem(
        docname, doc_type, base_year=_base_year(ctx) if ctx is not None else None,
        text="\n".join(str(p or "") for p in list(getattr(doc, "pages", None) or [])[:2]) or str(text or ""))
    # договор/реквизиты/лицензия… (в т.ч. договор с нейтральным именем — по
    # заголовкам текста) перечень не пополняют — как в _merge_wastes: иначе
    # auto_apply заводил отход через candidates.write в обход слияния
    np_prob = wastes_source_problem(docname, doc_type, text_kind=text_kind)
    # AI-1/AI-6 (волна ЗП-5): документ-акт — по имени или по содержанию (вид
    # «other» с записями акта файла), причина — та же функция, что у _merge_wastes
    # (_act_waste_reason по _file_act_codes/_act_covers); _collect идёт ДО
    # _merge_acts — ИИ-строки актов ответа, которые слияние примет, учитываются
    # (pending). Раньше кандидат всегда получал ACT_WASTE_VIA_ACTS, даже когда
    # акт не разобран, и только по имени файла
    # волна ЗП-9 (REV7-INT-1): бухгалтерский документ по имени — ворота Х-281,
    # как у _merge_wastes (_accounting_waste_reason)
    # волна ЗП-10 (INT9-9, М9-35): и счёт на оплату по воротам перечня — как
    # у _merge_wastes
    np_kind_c = not_primary_kind(docname, doc_type, acts=False, text_kind=text_kind)[0]
    acc_c = _kind_c == "accounting" or np_kind_c == "accounting"
    c_act_codes = (_file_act_codes(ctx, data, docname, pending=True, text=text, text_kind=text_kind)
                   if ctx is not None and (_kind_c in ("act", "other", "accounting") or acc_c) else [])
    # ревью ЗП-5: «other» — акт по тому же правилу, что у _merge_wastes
    # (_other_doc_is_act); заголовок — по тексту документа, без него — по тексту чанка
    c_is_act = _kind_c == "act" or (_kind_c == "other" and ctx is not None and _other_doc_is_act(
        ctx, docname, doc_type, c_act_codes,
        head=str(getattr(doc, "text", "") or "") if doc is not None else text,
        wastes=data.get("wastes"), acts=data.get("disposal_acts")))
    # волна ЗП-10 (INT9-1, INT9-8): то же правило заголовка, что у _merge_wastes
    c_head_gate = (_other_head_gate(str(getattr(doc, "text", "") or "") if doc is not None else text,
                                    data.get("wastes"))
                   if _kind_c == "other" and not c_is_act and not c_act_codes else "")
    for i, w in enumerate(data.get("wastes") or []):
        if not isinstance(w, dict):
            continue
        fkko = re.sub(r"\D", "", str(w.get("fkko") or ""))
        if len(fkko) != 11:
            continue
        if _project_c:
            continue
        # тот же санитар, что и на прямом слиянии: путь кандидатов раньше шёл
        # мимо него, и отбракованный там мусор возвращался в базу отсюда
        chk = sanitize.check_waste(fkko, w.get("name"), w.get("hazard_class"))
        if not chk.ok:
            continue
        name = w.get("name") or fkko
        # Х-281: масса перечня wastes[] из акта — через акты, не кандидатом
        # (иначе auto_apply записал бы её через candidates.write в обход
        # _merge_wastes, и акт снова не свернулся бы в проектный код)
        if acc_c:
            w_np = "" if (np_kind_c == "accounting" and _waste_row_has_mass(w)) else np_prob
            w_prob = w_np or _accounting_waste_reason(
                docname, c_act_codes, fkko, str(w.get("name") or "").strip(), mass_prob)
        else:
            w_prob = np_prob or mass_prob or c_head_gate or (
                _act_waste_reason(c_act_codes, fkko, str(w.get("name") or "").strip()) if c_is_act else "")
        for attr in ("generated", "transferred", "used", "neutralized"):
            put(f"wastes[fkko={fkko}].{attr}", w.get(attr),
                f"отход {name}: {attr}", f"wastes[{i}].{attr}", unit="т",
                state=REJECTED if w_prob else NEW, reason=w_prob)
    # ПЛ-36 (P8-55, шаг 1): масса выброса из ПРОЕКТНОГО документа (ООС, НДВ,
    # ПОС, ПНООЛР — метка происхождения sanitize_sources.source_label не пуста;
    # инвентаризация и отчёт ПЭК — учёт) кандидатом на автоприём не идёт: в
    # ctx.pollutants её пишет только пересчёт rebuild_air_masses по источникам и
    # сводным строкам отчётной стадии. Объект А, прогон 6: кандидаты 1061 и 0322
    # листа 380 ООС (без цитаты) auto_apply записал в перечень стройплощадки,
    # хотя у ИЗАВ стройки этих веществ нет. Кандидат виден «отклонён» с причиной
    from ecodoc.core import sanitize_sources as _ss
    from ecodoc.core.models import Medium as _Medium
    air_project = bool(_ss.source_label(_kind_c, _project_c, docname))
    # ЗП3-1 (ревью): остальное — то же правило, что у прямого слияния
    # (_ai_pollutant_gate, не второе правило): вода из проектного документа,
    # код воздуха у сброса, лимит не из разрешения на выброс/сброс, значение в
    # единицах концентрации — кандидат «отклонён» с причиной гейта, auto_apply
    # его не пишет (объект А, прогон 7: «дождевой сток» 0,5/0,008 из ООС отклонены
    # только из-за отсутствия цитаты — с цитатой ушли бы в базу). Единицы — по
    # тексту листов документа (doc + метка листов чанка), без doc — по тексту чанка
    if doc is not None and span:
        g_src = f"{docname} (листы {span[0]}–{span[1]})"
        g_doc = doc
    else:
        from types import SimpleNamespace
        g_src, g_doc = docname, (SimpleNamespace(pages=[text]) if text else None)
    for medium, key in (("air", "pollutants_air"), ("water", "pollutants_water")):
        g_medium = _Medium.AIR if medium == "air" else _Medium.WATER
        for i, p in enumerate(data.get(key) or []):
            if not isinstance(p, dict):
                continue
            v = sanitize.check_substance(p.get("code"), p.get("name"), medium)
            if not v.ok:
                continue               # работы, потоки стоков, группы суммации
            code = v.code              # нормализованный: «301» → «0301»
            sel = f"code={code}" if code else f"name={p.get('name', '')}"
            proj = medium == "air" and air_project
            whole = "" if proj else _ai_pollutant_gate(ctx, p, g_medium, g_src, g_doc)
            for attr in ("mass_norm", "mass_limit", "mass_over"):
                if proj:
                    reason = AIR_PROJECT_MASS_REASON
                elif whole or p.get(attr) in (None, "", []):
                    reason = whole
                else:
                    reason = _ai_pollutant_gate(ctx, p, g_medium, g_src, g_doc, attr)
                put(f"pollutants[{medium};{sel}].{attr}", p.get(attr),
                    f"{p.get('name') or code}: {attr}", f"{key}[{i}].{attr}",
                    unit="т", state=REJECTED if reason else NEW,
                    reason=reason, stale=bool(reason))
    # акты — только из учётных документов: кандидат из таблиц ООС/протокола
    # лаборатории сразу «отклонён» с причиной (объект А, пачка 6:
    # auto_apply заводил по таким кандидатам WasteAct без периода и класса)
    act_prob = act_source_problem(docname, doc_type, text_kind=text_kind)
    for i, a in enumerate(data.get("disposal_acts") or []):
        if not isinstance(a, dict):
            continue
        raw_code = str(a.get("fkko") or "").strip()
        fkko = re.sub(r"\D", "", raw_code)
        mass = a.get("mass_t")
        if len(fkko) != 11 or mass in (None, ""):
            continue
        from ecodoc.intake.candidates import act_key
        base = act_key(fkko, a.get("date"), a.get("counterparty"), mass)
        # гейт строки — тот же, что в _merge_acts: шаблонный/некаталожный код,
        # масса 0 или меньше нуля — кандидат сразу «отклонён» с причиной (ревью
        # гейта актов, замечание 2: кандидат «-1,5 т» был «новым», auto_apply
        # заводил WasteAct с отрицательной массой)
        reason = act_prob or sanitize.fkko_code_problem(raw_code) or _act_mass_problem(mass)
        if not reason and text and not _act_mass_confirmed(a, text):
            reason = MASS_NOT_IN_TEXT           # Х-18: то же правило, что у слияния актов
        if not reason:
            reason = _act_evidence_issue(ctx, docname, a, i, quotes, text)
        put(f"{base}.mass", mass,
            f"акт {a.get('date') or ''} {fkko}: масса", f"disposal_acts[{i}].mass_t",
            unit="т", state=REJECTED if reason else NEW, reason=reason, stale=True)


# Служебные поля ответа модели (06.11.2026; найдено вторым заходом гейта актов).
# Поля с «_» в записях — внутренние метки программы, по ним слияние решает,
# главнее ли запись ИИ-пересказа: «_method» («text» — запись разбора текста,
# «user» — ручной ввод), «_merged_into»/«_merged_note» (ИИ-запись протокола слита
# с другой записью), «_kind» (вид файла-источника паспорта — приоритет состава),
# «_src» (файл и листы), «_partial»/«_sub_note»/«_line_of»/«_stage_from» (слияние
# источников выбросов), «_text_name», «_page»… Ставит их только код. Модель (или
# текст документа, пересказанный в ответ) прислать их может: «_merged_into» у
# lab_results делал запись «слитой» — в базу она не шла, а в отчёте стояло ложное
# «✓ … № X», «_partial» у вещества источника отдавал его г/с и т/год следующему
# фрагменту документа. В схеме ответа (SYSTEM) полей с «_» нет ни на одном уровне,
# поэтому белого списка нет; появится такое поле в схеме — исключить его из среза
# (тест схемы — tests/test_ai_private_fields.py).
PRIVATE_FIELDS_DOUBT = "ответ модели: служебные поля"
# Х-294 (волна ЗП-5): фрагмент больше 2 листов, у всех ответивших моделей —
# оборванный JSON (объект В, прогон 8: gemini-3.5-flash-lite и ovh/gpt-oss-120b,
# «Expecting ',' delimiter» на «листы 233–239») или ответ обрезан пределом длины
# (Х-305, зона PR), — разбирается половинами по листам; строка в отчёте приёма
SPLIT_DOUBT = "ответ модели: фрагмент разобран половинами"
SPLIT_BROKEN = "ответ целиком обрывался"
SPLIT_TRUNCATED = "ответ обрезан пределом длины"


def _merge_half_answers(parts: list) -> dict:
    """Х-294: ответы модели по двум половинам фрагмента → один ответ, как будто
    модель разобрала фрагмент целиком: списки (wastes, lab_results,
    emission_sources…) — подряд; вложенные объекты (organization…) — пустые поля
    из следующей половины; простые поля — первое непустое. Карта quotes —
    общая, пути списков второй половины («wastes[0].used») сдвинуты на длину
    списка первой («wastes[3].used»), чтобы цитата осталась у своей записи."""
    out: dict = {}
    quotes: dict = {}
    for part in parts:
        if not isinstance(part, dict):
            continue
        offs: dict[str, int] = {}
        for k, v in part.items():
            if k == "quotes":
                continue
            if isinstance(v, list):
                cur = out.setdefault(k, [])
                if isinstance(cur, list):
                    offs[k] = len(cur)
                    cur.extend(v)
            elif isinstance(v, dict):
                cur = out.setdefault(k, {})
                if isinstance(cur, dict):
                    for kk, vv in v.items():
                        if cur.get(kk) in (None, "", [], {}):
                            cur[kk] = vv
            elif out.get(k) in (None, "", [], {}):
                out[k] = v
        q = part.get("quotes")
        for qk, qv in (q.items() if isinstance(q, dict) else []):
            m = re.match(r"^([A-Za-z_]\w*)\[(\d+)\](.*)$", str(qk))
            if m and m.group(1) in offs:
                qk = f"{m.group(1)}[{int(m.group(2)) + offs[m.group(1)]}]{m.group(3)}"
            quotes.setdefault(qk, qv)
    if quotes:
        out["quotes"] = quotes
    return out
# Х-53а: фрагмент разобран не первой ответившей моделью (её ответ — без JSON
# или JSON с ошибкой разбора) — строка-сомнение на фрагмент: кто пробовался
MODEL_RETRY_DOUBT = "ответ модели: повтор на следующей модели"


def _strip_model_private_fields(data) -> list[tuple[str, str, object]]:
    """Срезать из ответа модели ВСЕ ключи, начинающиеся с «_», на любом уровне:
    верхний уровень, записи, их вложенные списки и словари (вещества источника,
    состав паспорта, вещества протокола), карта quotes. Меняет data на месте и
    возвращает срезанное в порядке ответа: [(путь, ключ, значение)], путь вида
    «lab_results[0]._merged_into». Только для ответа модели (analyze_docs):
    записи текстовых разборов (parsers/*, act_text, protocol_tables, oos_tables,
    oos_air_tables) сюда не попадают и свои «_»-поля сохраняют. Обход — явным
    стеком: глубина ответа не упирается в предел рекурсии."""
    cut: list[tuple[str, str, object]] = []
    stack: list[tuple[object, str]] = [(data, "")]
    while stack:
        node, path = stack.pop()
        if isinstance(node, dict):
            for k in [k for k in node if isinstance(k, str) and k.startswith("_")]:
                cut.append((f"{path}.{k}" if path else k, k, node.pop(k)))
            kids = [(v, f"{path}.{k}" if path else str(k)) for k, v in node.items()
                    if isinstance(v, (dict, list))]
        elif isinstance(node, list):
            kids = [(v, f"{path}[{i}]") for i, v in enumerate(node) if isinstance(v, (dict, list))]
        else:
            continue
        stack.extend(reversed(kids))          # потомки — по порядку ответа
    return cut


# Метки табличной записи протокола — без «_» (ревью служебных полей, 06.11.2026).
# У записей lab_results «method»: «table» ставит только детерминированный разбор
# листов (parsers/protocol_tables): по нему table_records/find_in_file/
# _cross_file_twin и генераторы паспорта и справки о составе считают запись
# таблицей протокола, которая главнее ИИ-строк; «incomplete» — флаг полноты той
# же табличной записи (waste_passport.lab_result_for верит ему раньше суммы
# состава, _better в merge_into — вместе с «total_pct»). В схеме ответа (SYSTEM)
# у lab_results нет ни «method», ни «incomplete». Пробник до правки: ИИ-запись
# 12345-1 с «method»: «table» становилась «табличной» — вторая ИИ-строка того же
# протокола отклонялась «состав взят из таблицы протокола…» без следа в отчёте,
# состав паспорта отхода из того же файла заменялся её ИИ-составом («✓ состав
# отхода … — из таблицы протокола», _merge_passports), а с «incomplete»: false и
# «total_pct»: 100 настоящая таблица того же протокола из другого файла («Морф
# лом черн мет.pdf», 55502.26-7-Отх) в базу не шла («дубль протокола»).
# Настоящая методика в «method» (М-27-2023, ПНД Ф …) остаётся: _lab_item_verdict
# и protocol_tables.merge_into переносят её в method_doc табличной записи.
# «total_pct», «page», «rows_bad» и прочие поля табличной записи читаются только у
# записей с method == "table" — после среза метки у ИИ-записи не действуют.
def _strip_model_table_marks(data) -> list[tuple[str, str, object]]:
    """Срезать из ИИ-записей lab_results ответа модели метки табличной записи
    протокола: «method», равный «table» (регистр и пробелы по краям не важны;
    другое значение — методика, остаётся), и «incomplete» (любой), а также
    примечание «note» (Х-19: его пишет только программа). Меняет data на
    месте; возвращает срезанное как _strip_model_private_fields:
    [(путь, ключ, значение)], путь вида «lab_results[0].method» (пустой «note»
    срезается без строки в отчёте)."""
    from ecodoc.parsers import protocol_tables as PT
    cut: list[tuple[str, str, object]] = []
    labs = data.get("lab_results") if isinstance(data, dict) else None
    for i, item in enumerate(labs if isinstance(labs, list) else []):
        if not isinstance(item, dict):
            continue
        if "method" in item and str(item["method"] or "").strip().lower() == PT.METHOD:
            cut.append((f"lab_results[{i}].method", "method", item.pop("method")))
        if "incomplete" in item:
            cut.append((f"lab_results[{i}].incomplete", "incomplete", item.pop("incomplete")))
        if "note" in item:
            # Х-19: «note» записи протокола пишет только программа (её сомнения о
            # составе — _store_extras, protocol_tables); текст модели в этом поле
            # генераторы печатали голосом программы («[состав распознан не
            # полностью: <note>]» — паспорт отхода, справка о составе). В схеме
            # ответа (SYSTEM) у lab_results поля «note» нет
            val = item.pop("note")
            if val not in (None, "", [], {}):
                cut.append((f"lab_results[{i}].note", "note", val))
        for key in ("substances_from", "table_pct"):
            # ПЛ-40: происхождение состава и сумму таблицы ставит только программа
            if key in item:
                val = item.pop(key)
                if val not in (None, "", [], {}):
                    cut.append((f"lab_results[{i}].{key}", key, val))
    return cut


def analyze_docs(docs: list[ExtractedDoc], ctx: ReportContext,
                 cfg: AIConfig | None = None, scope: str = "all",
                 sink=None) -> ExtractionReport:
    """Прогнать документы через LLM и слить результат в контекст.

    scope — какую категорию данных принимать из этих документов (раздельная
    загрузка: счета-фактуры не загрязняют реквизиты и т.п.):
      "all"       — всё (авто);
      "org"       — только реквизиты организации и объекты НВОС (ЕГРЮЛ/карточка);
      "acts"      — только справки-акты на отходы;
      "passports" — только паспорта отходов (ФККО/наименование/класс/состав);
      "air"       — вещества-выбросы (ООС/НДВ) и источники выбросов;
      "water"     — только вещества-сбросы (НДС/водхоз);
      "other"     — прочие документы: только extras (акты/протоколы целиком).

    Запросы к модели идут ПАРАЛЛЕЛЬНО (сетевые вызовы — потоки дают большой
    выигрыш, особенно на облачном провайдере). Слияние результатов в общий
    контекст — потом, последовательно (потокобезопасно).

    Служебные поля «_…» (метки программы: «_method», «_merged_into», «_kind»,
    «_src», «_partial»…) из ответа модели срезаются целиком сразу после разбора
    ответа — до кандидатов и любого слияния (_strip_model_private_fields), там
    же у записей lab_results — метки табличной записи протокола «method»:
    «table» и «incomplete» (_strip_model_table_marks); что срезано — одной
    строкой-сомнением на документ (PRIVATE_FIELDS_DOUBT).
    """
    import os
    from concurrent.futures import ThreadPoolExecutor

    if cfg is None:
        # «из коробки»: если ИИ ещё не настроен — настроить автоматически
        # (бесплатное облако по ключу, иначе локальная Ollama)
        from ecodoc.ai.detect import ensure_configured
        try:
            cfg = ensure_configured()
        except Exception:
            cfg = load_config()
    rep = ExtractionReport()
    rep.configured = f"{cfg.provider}/{cfg.model}".rstrip("/")
    if not cfg.provider:
        rep.errors.append("ИИ не настроен: задайте бесплатный ключ Cohere "
                          "(Сервис → Выбор ИИ) или установите Ollama; "
                          "в командной строке — `python -m ecodoc ai setup`")
        rep.failed_files.update(d.path.name for d in docs)
        for d in docs:                      # ПЛ-37: документ целиком без анализа
            rep.unprocessed.append({"file": d.path.name, "pages": None, "kind": AI_NOT_SET,
                                    "reason": "ИИ не настроен (Сервис → Выбор ИИ)", "models": []})
        return rep

    # список задач: чанки нарезаны ПО СТРАНИЦАМ — так у каждого найденного
    # значения есть лист-источник (для показа скана страницы пользователю)
    tasks = []
    by_name = {}
    for doc in docs:
        by_name[doc.path.name] = doc
        chunks = page_chunks(doc)
        for chunk, p_from, p_to in chunks:
            if not chunk.strip():
                continue
            where = (f" (лист {p_from})" if p_from == p_to
                     else f" (листы {p_from}–{p_to})")
            label = doc.path.name + ("" if len(chunks) == 1 else where)
            tasks.append((label, doc.path.name, chunk, p_from, p_to))

    # фрагменты, разобранные не первой ответившей моделью: {метка: ([(модель, причина)], ответившая)}
    retried: dict[str, tuple[list, str]] = {}
    # ПЛ-37: фрагменты без анализа — {метка: (вид, причина, [модели])}
    failed: dict[str, tuple[str, str, list]] = {}
    chain_models = [f"{cfg.provider}/{cfg.model}".rstrip("/")] + [
        f"{f.get('provider')}/{f.get('model') or ''}".rstrip("/")
        for f in (cfg.fallbacks or []) if isinstance(f, dict) and f.get("provider")]
    # ПЛ-68: модели, которые по фрагменту не ответили или не спрашивались —
    # {метка: [(модель, причина)]} (последняя попытка фрагмента)
    skips: dict[str, list] = {}
    # Х-294: фрагменты, разобранные половинами — {метка: (почему, [((с, по), отказ|None)])}
    split: dict[str, tuple[str, list]] = {}
    from ecodoc.ai import providers as _prov
    t_batch = _prov.now()

    def _user(task) -> str:
        _label, docname, chunk, p_from, p_to = task
        where = (f"страница {p_from}" if p_from == p_to
                 else f"страницы {p_from}–{p_to}")
        return f"Документ «{docname}», {where}:\n\n{chunk}"

    # общий на пул срок ожидания пробы модели, отложенной по 429 «в минуту»
    # (четвёртый заход ПЛ-68): поток пула ждёт её окна, а не сдаёт фрагмент сразу
    # в повтор в конце партии (он идёт одним потоком)
    pool_wait = _prov.WaitBudget(POOL_WAIT_MAX)

    def _failure(e) -> tuple[str, str, list]:
        """(вид, причина, модели) фрагмента без анализа по отказу e (ПЛ-37)."""
        if isinstance(e, NoJsonError):
            whys = " ".join(w for _m, w in e.tried).lower()
            models = [m for m, _w in e.tried]
            bad = ("ответ оборван или испорчен" if "json с ошибкой" in whys
                   else "ответ без данных (не JSON)")
            rest = [(str(m), str(w)) for m, w in (getattr(e, "skipped", None) or [])]
            if getattr(e, "transient", False):
                # волна ЗП-6 (Х-314): негодный ответ одной модели, а остальные не
                # ответили временно (обрыв, тайм-аут, 5xx, очередь лимита) —
                # «ИИ не ответил»: фрагмент — в повтор конца партии, где
                # спрашиваются только остальные модели (было: «ответ ИИ не
                # разобран» без повтора — объект А ЭКОДОК-10, листы 121–122)
                head = ("JSON с ошибкой" if "json с ошибкой" in whys else "ответ без JSON")
                return (AI_NO_ANSWER,
                        f"{', '.join(models)} — {head}; остальные не ответили ("
                        + "; ".join(f"{m} — {w}" for m, w in rest) + ")",
                        models + [m for m, _w in rest if m not in models])
            if getattr(e, "truncated", ""):
                # волна ЗП-6 (AI-R1): цепочку после негодного ответа оборвала
                # обрезка ответа пределом длины — причина «ответ обрезан…», а не
                # «ответ без данных»; модели — и обрезавшая
                cut = [m for m, w in rest if _prov.TRUNCATED_REASON in w]
                return (AI_BAD_ANSWER, _prov.TRUNCATED_REASON, models + [m for m in cut if m not in models])
            return (AI_BAD_ANSWER, bad, models)
        if isinstance(e, AIError) and _prov.truncation_reason(e):
            # ревью ЗП-5 (зона PR, точечная правка в зоне AI): ответ обрезан
            # пределом длины (Х-305) — модель ответила, ответ негоден, как
            # оборванный JSON до Х-305: не в повтор конца партии (при
            # temperature 0 обрежется снова); фрагмент больше 2 листов до этого
            # дробится на половины (Х-294, _ask_halves)
            cut = [m for m, w in (getattr(e, "skipped", None) or [])
                   if _prov.TRUNCATED_REASON in str(w)]
            if not cut and getattr(e, "model", ""):
                cut = [str(e.model)]
            return (AI_BAD_ANSWER, _prov.TRUNCATED_REASON, cut or list(chain_models[:1]))
        if isinstance(e, AIError):
            # метка звена без модели («lmstudio/») — без косой черты, как в
            # сводке пропусков (_skipped_summary): одна модель — одно имя в отчёте
            sk = [(str(s[0]).rstrip("/"), str(s[1])) for s in (getattr(e, "skipped", None) or [])
                  if isinstance(s, (tuple, list)) and len(s) > 1]
            cut = [m for m, w in sk if _prov.TRUNCATED_REASON in w]
            if cut:
                # волна ЗП-6 (Х-313, P-1): обрезала одна модель, а другая не
                # ответила временно (truncation_reason — "", правка зоны PR) — это
                # не обрезка: фрагмент идёт в повтор конца партии, причина
                # называет оба вида отказа (было: «ответ обрезан…» без повтора)
                return (AI_NO_ANSWER,
                        f"ответ обрезан у {', '.join(cut)}; "
                        + "; ".join(f"{m} не ответила ({w})" for m, w in sk if m not in cut),
                        list(chain_models))
            if sk and not any(_may_answer_later(s) for s in sk) and not _prov.transient_failure(e):
                # волна ЗП-7 (REV6-AI-3): ни одна модель цепочки не отказала
                # временно (ушла в рассуждения, фильтр модели, пустой ответ,
                # ключ, оплата, суточная квота…) — при temperature 0 ответ будет
                # тем же: «ответ ИИ не разобран», в повтор конца партии не идёт
                # (было: «ИИ не ответил» и до трёх кругов повтора — у OVH по два
                # запроса на круг через окно 2 запроса в минуту)
                # Волна ЗП-9 (М7-33): причина — по всем моделям записей skipped,
                # а не по последней ошибке цепочки; ни одна модель не ответила
                # (ключ, оплата, квота — 401, 402…) — «ИИ не ответил (отказ
                # провайдера, без повтора)», а не «ответ ИИ не разобран»
                models_sk = list(dict.fromkeys(m for m, _w in sk))
                why = _skipped_reason(e, sk)
                if any(_model_answered(w) for _m, w in sk):
                    return (AI_BAD_ANSWER, why, models_sk)
                return (AI_REFUSED, why, models_sk)
            return (AI_NO_ANSWER, ai_failure_reason(e), list(chain_models))
        return (AI_BAD_ANSWER, ai_failure_reason(e), list(chain_models[:1]))

    def _halves(task) -> list:
        """Х-294: две половины фрагмента больше 2 листов по листам документа —
        [(метка, файл, текст, с листа, по лист)]; [] — дробить нельзя (2 листа
        и меньше, листов документа нет)."""
        _label, docname, _chunk, p_from, p_to = task
        if p_to - p_from + 1 <= 2:
            return []
        pages = list(getattr(by_name.get(docname), "pages", None) or [])
        if len(pages) < p_to:
            return []
        mid = p_from + (p_to - p_from + 1) // 2 - 1
        out = []
        for a, b in ((p_from, mid), (mid + 1, p_to)):
            text = "\n".join(p for p in pages[a - 1:b] if (p or "").strip())
            out.append((f"{docname} ({'лист ' + str(a) if a == b else f'листы {a}–{b}'})",
                        docname, text, a, b))
        return out

    def _split_why(e) -> str:
        """Х-294: почему фрагмент дробится — ответ обрезан пределом длины
        (Х-305, providers.truncation_reason) либо у ВСЕХ ответивших моделей
        «JSON с ошибкой разбора» (оборванный JSON); иначе ""."""
        if isinstance(e, AIError) and _prov.truncation_reason(e):
            return SPLIT_TRUNCATED
        if getattr(e, "truncated", ""):
            # волна ЗП-6 (AI-R1): негодный ответ первой модели, а цепочку дальше
            # оборвала обрезка ответа (NoJsonError с признаком truncated)
            return SPLIT_TRUNCATED
        if isinstance(e, NoJsonError) and e.tried and all(
                "JSON с ошибкой разбора" in str(w) for _m, w in e.tried):
            return SPLIT_BROKEN
        return ""

    # Волна ЗП-6 (Х-314): модели, давшие по фрагменту негодный JSON, когда
    # остальные не ответили временно, — {метка: [модели]}: в повторе конца партии
    # фрагмент спрашивается только у остальных моделей цепочки; их негодные
    # ответы — {метка: [(модель, причина)]} — остаются в отчёте приёма
    exclude: dict[str, list] = {}
    prior: dict[str, list] = {}
    # Волна ЗП-7 (REV6-AI-2, REV6-AI-3, М6-40): общее правило повтора вместо
    # частного Х-314 — в повторе конца партии фрагмент (и половина дроблёного
    # фрагмента) спрашивается только у моделей, отказавших по нему ВРЕМЕННО
    # (providers.transient_failure: обрыв, тайм-аут, 5xx, очередь лимита).
    # Модели с негодным JSON (prior), обрезкой ответа, «ушла в рассуждения»,
    # фильтром модели, пустым ответом, долгим отказом (prior_skip) — в exclude:
    # при temperature 0 они ответят так же; их отказы остаются в отчёте приёма.
    # Половины — свои записи по метке половины (half_exclude, half_prior,
    # half_prior_skip). Временного не осталось — фрагмент в повтор не идёт.
    prior_skip: dict[str, list] = {}
    half_exclude: dict[str, list] = {}
    half_prior: dict[str, list] = {}
    half_prior_skip: dict[str, list] = {}
    # REV6-AI-1 / REV6-AI-2 (3): элементы очереди повтора, которые так и не
    # спрашивались — остывание их цепочки дольше бюджета повтора:
    # {индекс фрагмента | (индекс, с, по): (секунд до конца остывания, моделей)}
    not_retried: dict = {}
    # Волна ЗП-6 (М5-23, AI-F11): половины дроблёного фрагмента без ответа по
    # временной причине (вид AI_NO_ANSWER) — {метка: [половина]}: в повтор конца
    # партии, как целые фрагменты; модели, разобравшие половины, —
    # {метка: {(с, по): модель}} (Х-318: модели по фрагментам); половины,
    # которые в повторе спрашивались, — {(метка, с, по)}; фрагмент, у которого
    # ни одна половина не разобрана, но хоть одна — по временной причине, —
    # {метка: (вид, причина, модели)}: целиком в повтор
    half_again: dict[str, list] = {}
    half_models: dict[str, dict] = {}
    half_retried: set = set()
    halves_failed: dict[str, tuple] = {}

    def _lab_of(a: dict) -> str:
        return f"{a.get('provider', '')}/{a.get('model', '') or ''}"

    def _chain_without(drop) -> AIConfig | None:
        """Цепочка cfg без моделей drop; никого не осталось — None (спрашивать
        некого: все модели цепочки отказали по фрагменту не временно)."""
        drop = set(drop or [])
        if not drop:
            return cfg
        chain = [{"provider": cfg.provider, "model": cfg.model}] + [
            dict(f) for f in (cfg.fallbacks or []) if isinstance(f, dict) and f.get("provider")]
        keep = [a for a in chain if _lab_of(a) not in drop and _lab_of(a).rstrip("/") not in drop
                and not (not a.get("model") and any(d.startswith(f"{a.get('provider')}/") for d in drop))]
        if not keep:
            return None
        if len(keep) == len(chain):
            return cfg
        return AIConfig(**{**cfg.__dict__, "provider": keep[0]["provider"],
                           "model": keep[0].get("model", "") or "", "fallbacks": keep[1:]})

    def _cfg_for(label: str) -> AIConfig | None:
        """Цепочка фрагмента без моделей, отказавших по нему не временно
        (exclude: негодный JSON — Х-314; обрезка, рассуждения, фильтр, пустой
        ответ, долгий отказ — волна ЗП-7); None — никого не осталось."""
        return _chain_without(exclude.get(label))

    def _note_failure(e, records: list, excl: dict, pri: dict, pri_skip: dict, key: str):
        """Волна ЗП-7: запомнить по фрагменту (половине) key модели, отказавшие
        не временно, — в exclude (повтор их не спрашивает) и их отказы — для
        отчёта: негодный JSON (NoJsonError.tried) — в pri, прочие (обрезка,
        рассуждения, фильтр, пустой ответ, долгий отказ; записи skipped этой
        попытки — records и поле skipped отказа) — в pri_skip."""
        bad_json = [tuple(t) for t in (getattr(e, "tried", None) or [])
                    if isinstance(t, (tuple, list)) and len(t) > 1] if isinstance(e, NoJsonError) else []
        recs = [tuple(s) for s in list(records or []) + list(getattr(e, "skipped", None) or [])
                if isinstance(s, (tuple, list)) and len(s) > 1]
        json_models = {str(m) for m, _w in bad_json}
        bad_skip = []
        for m, w in recs:
            if str(m) in json_models or _may_answer_later((m, w)):
                continue
            if all(str(x) != str(m) for x, _y in bad_skip):
                bad_skip.append((str(m), str(w)))
        if bad_json:
            have = list(pri.get(key) or [])
            pri[key] = have + [t for t in bad_json if t not in have]
        if bad_skip:
            have = list(pri_skip.get(key) or [])
            pri_skip[key] = have + [t for t in bad_skip if all(t[0] != x for x, _y in have)]
        new = [str(m) for m, _w in bad_json] + [m for m, _w in bad_skip]
        if new:
            excl[key] = list(dict.fromkeys(list(excl.get(key) or []) + new))

    def _with_prior(e, key: str, pri: dict, pri_skip: dict):
        """Отказ повтора e фрагмента (половины) key — с отказами моделей, которые
        в повторе не спрашивались (pri — негодный JSON, pri_skip — прочие не
        временные): М6-39 — текст называет все спрошенные модели («JSON не дала
        ни одна модель цепочки …; пробовались: A/m — …, B/m — …»), а не «других
        моделей в цепочке нет»; поля skipped / truncated / transient — по
        записям повтора и прежним отказам."""
        p_json = list(pri.get(key) or [])
        p_skip = list(pri_skip.get(key) or [])
        if not (p_json or p_skip) or not isinstance(e, (AIError, NoJsonError)):
            return e
        rest = [tuple(s) for s in (getattr(e, "skipped", None) or [])
                if isinstance(s, (tuple, list)) and len(s) > 1]
        if not isinstance(e, NoJsonError) and not p_json:
            # прежние отказы — обрезка / рассуждения / фильтр: отказ цепочки с
            # ними (_failure называет обрезку и временный отказ остальных)
            e.skipped = [s for s in p_skip if all(s[0] != x[0] for x in rest)] + rest
            return e
        tried = [tuple(t) for t in p_json]
        if isinstance(e, NoJsonError):
            tried += [tuple(t) for t in e.tried if tuple(t) not in tried]
            rest_txt = ("; ".join(f"{m} — {w}" for m, w in rest) if rest else "")
        else:
            rest_txt = str(e)
        skipped = [s for s in p_skip if all(s[0] != x[0] for x in rest)] + rest
        listed = "; ".join(f"{m} — {w}" for m, w in tried + [s for s in p_skip if s not in tried])
        msg = ("JSON не дала ни одна модель цепочки — фрагмент остался без анализа; пробовались: "
               + listed + (f"; остальные модели цепочки не ответили ({rest_txt})" if rest_txt else ""))
        trunc = getattr(e, "truncated", "") if isinstance(e, NoJsonError) else _prov.truncation_reason(e)
        transient = (any(_prov.transient_failure(s) for s in rest) if rest
                     else (bool(getattr(e, "transient", False)) if isinstance(e, NoJsonError)
                           else _prov.transient_failure(e)))
        return NoJsonError(msg, tried, skipped=skipped, truncated=trunc, transient=transient)

    def _half_cfg(hl: str) -> AIConfig | None:
        """Цепочка половины hl без моделей, отказавших по ней не временно (М6-40:
        модель, давшая по половине негодный JSON, в повторе не спрашивается)."""
        return _chain_without(half_exclude.get(hl))

    def _ask_half(h, wait, sk: list):
        """Одна половина фрагмента обычной цепочкой (без повторного дробления) —
        (с, по, данные, модель, отказ, пробовались). Волна ЗП-7: цепочка — без
        моделей, отказавших по этой половине не временно (повтор половины);
        отказ запоминается (_note_failure), отказ повтора — с прежними отказами
        (_with_prior)."""
        hl, _dn, text, a, b = h
        if not text.strip():
            return (a, b, {}, "", None, [])
        c_half = _half_cfg(hl)
        if c_half is None:
            return (a, b, None, "", NoJsonError(
                "JSON не дала ни одна модель цепочки — фрагмент остался без анализа; пробовались: "
                + "; ".join(f"{m} — {w}" for m, w in list(half_prior.get(hl) or [])
                            + list(half_prior_skip.get(hl) or [])),
                list(half_prior.get(hl) or []), skipped=list(half_prior_skip.get(hl) or [])), [])
        take_json_skipped()
        got: list = []
        try:
            try:
                with _prov.wait_budget(wait):
                    data, model, tried = chat_json(c_half, SYSTEM, _user(h))
            finally:
                got = take_json_skipped()
                sk.extend(got)
            tried = list(half_prior.get(hl) or []) + [t for t in tried if t not in (half_prior.get(hl) or [])]
            return (a, b, data, model, None, list(tried))
        except (AIError, ValueError, json.JSONDecodeError) as he:
            he = _with_prior(he, hl, half_prior, half_prior_skip)
            _note_failure(he, got, half_exclude, half_prior, half_prior_skip, hl)
            return (a, b, None, "", he, [])

    def _ask_halves(task, why: str, wait, sk: list):
        """Х-294: каждую половину фрагмента — один раз (обычной цепочкой, без
        повторного дробления); ответы склеиваются (_merge_half_answers). Ни одна
        половина не разобрана — None (фрагмент без анализа, как прежде).
        Волна ЗП-6 (М5-23): половина без ответа по временной причине — в
        half_again (повтор конца партии); ни одна не разобрана, но хоть одна — по
        временной причине, — вид фрагмента «ИИ не ответил» (halves_failed).
        Волна ЗП-7 (REV6-AI-2): тогда в повтор конца партии идут эти ПОЛОВИНЫ
        (half_again, split), а не фрагмент целиком: целый фрагмент обрезался бы
        снова (temperature 0), а модель, обрезавшая его, половину разобрать может."""
        label, docname, chunk, p_from, p_to = task
        hs = _halves(task)
        n_sk = len(sk)
        parts = [_ask_half(h, wait, sk) for h in hs]
        ok = [p for p in parts if p[4] is None]
        no_answer = [(h, p) for h, p in zip(hs, parts)
                     if p[4] is not None and _failure(p[4])[0] == AI_NO_ANSWER]
        if not [p for p in ok if p[3]]:
            if no_answer:
                halves_failed[label] = _failure(no_answer[0][1][4])
                split[label] = (why, [((a, b), err) for a, b, _d, _m, err, _t in parts])
                half_models[label] = {}
                half_again[label] = [h for h, _p in no_answer]
            return None
        model = next(p[3] for p in ok if p[3])
        # волна ЗП-7 (REV6-AI-9): каждая модель, чей ответ по половинам не
        # пригодился, — в строке «повтор на следующей модели» один раз (было: по
        # разу на половину), и названа модель, обрезавшая ответ (запись skipped
        # половины), — её раньше в строке не было
        tried = []
        seen: set = set()
        cut_recs = [tuple(s) for s in sk[n_sk:] if isinstance(s, (tuple, list)) and len(s) > 1
                    and _prov.TRUNCATED_REASON in str(s[1])]
        for m, w in [t for p in ok for t in p[5]] + cut_recs:
            if str(m) in seen or (str(m) == model and (m, w) in cut_recs):
                continue
            seen.add(str(m))
            # причина без длины ответа («(ответ 18 знаков)», «; ответ 40 знаков»):
            # у половин она разная, модель и вид отказа — одни
            tried.append((m, re.sub(r"\s*\(ответ \d+ знак\w*\)|;\s*ответ \d+ знак\w*", "", str(w)).strip()))
        if tried:
            retried[label] = (tried, model)
        split[label] = (why, [((a, b), err) for a, b, _d, _m, err, _t in parts])
        half_models[label] = {(p[0], p[1]): p[3] for p in ok if p[3]}
        if no_answer:
            half_again[label] = [h for h, _p in no_answer]
        return (label, docname, chunk, _merge_half_answers([p[2] for p in ok]), model, None,
                (p_from, p_to))

    def _ask(task, wait=None):
        label, docname, chunk, p_from, p_to = task
        sk: list = []
        skips[label] = sk
        take_json_skipped()                     # чужое от прошлого фрагмента потока — не наше
        split.pop(label, None)
        half_again.pop(label, None)
        half_models.pop(label, None)
        halves_failed.pop(label, None)
        # Х-294: у фрагмента больше 2 листов обрезанный пределом длины ответ
        # (Х-305) — сразу отказ цепочки, остальные модели на нём не спрашиваются
        # (каждая — до минуты): фрагмент дробится на половины
        stop = bool(_halves(task))
        c_frag = _cfg_for(label)
        if c_frag is None:
            # все модели цепочки отказали по фрагменту не временно (повтор их
            # не спрашивает — очередь повтора такой фрагмент пропускает)
            e = _with_prior(AIError("все модели цепочки отказали по фрагменту"), label, prior, prior_skip)
            failed[label] = _failure(e)
            return (label, docname, chunk, None, "", str(e), (p_from, p_to))
        try:
            # Х-53а: негодный ответ (нет JSON / JSON с ошибкой) — повтор фрагмента
            # на следующей модели цепочки; какие модели пробовались — в отчёт.
            # ПЛ-68: пропущенные модели — take_json_skipped (не аргументом:
            # подмена chat_json в тестах приёма — с прежней подписью)
            try:
                with _prov.wait_budget(wait), _prov.truncation_stops_chain(stop):
                    data, model, tried = chat_json(c_frag, SYSTEM, _user(task))
            finally:
                sk.extend(take_json_skipped())
            tried = list(prior.get(label) or []) + list(tried)
            if tried:
                retried[label] = (tried, model)
            return (label, docname, chunk, data, model, None, (p_from, p_to))
        except (AIError, ValueError, json.JSONDecodeError) as e:
            # Х-314 / волна ЗП-7: в повторе конца партии модели, отказавшие по
            # фрагменту не временно (негодный JSON, обрезка, рассуждения, фильтр,
            # пустой ответ), не спрашивались — отказ называет и их (М6-39: «JSON
            # не дала ни одна модель цепочки …; пробовались: A/m — …, B/m — …»,
            # было «других моделей в цепочке нет»)
            e = _with_prior(e, label, prior, prior_skip)
            # модели этой попытки, отказавшие не временно, — в exclude: повтор
            # их не спрашивает (sk — записи skipped этого вызова chat_json)
            _note_failure(e, list(sk), exclude, prior, prior_skip, label)
            # Х-294 (объект В, прогоны 8/10 «Раздел ПД № 8 ООС .pdf (листы 233–239)»: у
            # всех ответивших моделей оборванный JSON / ответ обрезан пределом
            # длины) — фрагмент больше 2 листов дробится на две половины по листам,
            # каждая спрашивается один раз; ни одна не разобрана — как прежде
            why = _split_why(e) if stop else ""
            if why:
                got = _ask_halves(task, why, wait, sk)
                if got is not None:
                    return got
            failed[label] = halves_failed.pop(label, None) or _failure(e)
            return (label, docname, chunk, None, "", str(e), (p_from, p_to))

    # локальный провайдер (ollama) — без параллелизма (перегрузит одну модель);
    # облачный — до 6 одновременных запросов. Лимит запросов в минуту бесплатных
    # ключей (Cohere — 20/мин) держит ограничитель запросов (ПЛ-68,
    # providers._rate_acquire), поэтому и при выбранной Cohere — 6 потоков (было
    # 4: ревью живого прогона тома ООС 15.11.2026 — месячная квота пробного ключа
    # Cohere исчерпана, фрагменты разбирали запасные, а потоков было 4)
    local = cfg.provider in ("ollama", "lmstudio")
    workers = 1 if local else 6
    with ThreadPoolExecutor(max_workers=workers) as ex:
        results = list(ex.map(lambda t: _ask(t, pool_wait), tasks))

    # ПЛ-68 (P9-5, шаг 2): фрагменты с отказом ПРОВАЙДЕРОВ («Все провайдеры
    # недоступны»: 429, 5xx, тайм-аут; не NoJsonError — негодным ответом
    # занимается chat_json) — ещё раз в конце партии, одним потоком. Если
    # остывает вся цепочка — ждём конца ближайшего остывания, но не дольше
    # RETRY_WAIT_MAX на партию; остывание дольше оставшегося — повтор бесполезен
    # (спросили бы те же отложенные модели). Модель, отложенная по 429 «в
    # минуту» без названного сервером срока, ждёт не конца остывания (120 с —
    # дольше 90 с, и повтор не делался вовсе: ревью четвёртого захода), а конца
    # окна лимита сервера — минуты от последнего запроса к ней: её спросят
    # пробным запросом (chain_cooldown_left(probe=True), providers._probe_ok).
    # Ответ заменяет ошибку (и запись «ОТЧЁТ ПРИЁМА НЕПОЛНЫЙ» снимается — она
    # строится по итоговым результатам)
    # Фрагмент, не получивший ответа и при повторе, — снова в конец очереди
    # повтора (не больше RETRY_TRIES раз): пока модели не спрашиваются на каждом
    # фрагменте в пуле (пробный запрос к отложенной — раз в окно), её отказы
    # приходятся на повтор, и одна попытка на фрагмент оставляла их без ответа
    def _retry_half(i: int, h) -> tuple[bool, bool]:
        """М5-23: половина дроблёного фрагмента results[i] — ещё раз; ответ
        доливается в ответ фрагмента (_merge_half_answers), отказ «без ответа»
        снимается. → (ответ получен, снова в очередь — отказ временный)."""
        label = results[i][0]
        a, b, data, model, err, tried = _ask_half(h, None, skips.setdefault(label, []))
        half_retried.add((label, a, b))
        why, halves = split.get(label, ("", []))
        if err is None and model:
            r = results[i]
            # волна ЗП-7: фрагмент без разобранных половин (результат — отказ)
            # первой разобранной половиной становится разобранным; модель
            # фрагмента — ответившая на неё
            results[i] = (r[0], r[1], r[2], _merge_half_answers([r[3], data]), r[4] or model, None, r[6])
            if r[5]:
                failed.pop(label, None)
            split[label] = (why, [((x, y), None if (x, y) == (a, b) else he) for (x, y), he in halves])
            half_models.setdefault(label, {})[(a, b)] = model
            if tried:
                retried[label] = (list((retried.get(label) or ([], ""))[0]) + list(tried), r[4] or model)
            return True, False
        if err is not None:
            split[label] = (why, [((x, y), err if (x, y) == (a, b) else he) for (x, y), he in halves])
        return False, err is not None and _failure(err)[0] == AI_NO_ANSWER

    # очередь повтора: (вид, индекс фрагмента, половина | None) — целые
    # фрагменты с отказом провайдеров и (волна ЗП-6, М5-23) половины дроблёных
    # фрагментов с таким же отказом
    # Волна ЗП-7: фрагмент, у которого ни одна половина не разобрана, но хоть
    # одна — по временной причине, — в очередь его половинами (half_again)
    again = [("frag", i, None) for i, r in enumerate(results)
             if r[5] and (failed.get(r[0]) or ("",))[0] == AI_NO_ANSWER and not half_again.get(r[0])]
    again += [("half", i, h) for i, r in enumerate(results)
              for h in half_again.get(r[0]) or []]
    budget, tries, answered = float(RETRY_WAIT_MAX), {}, {}
    # первый пробный запрос к модели, отложенной по 429 «в минуту», — через окно
    # лимита после последнего запроса пула; следующие — через паузу повтора на
    # месте (_RATE_WAIT), пока есть бюджет ожидания
    gap = None
    # снова в очередь — только пока повтор идёт не дольше RETRY_WAIT_MAX вместе с
    # самими запросами (живой прогон 15.11.2026: Mistral и Z.ai рвали долгие ответы
    # через ~52 с, и каждая новая попытка того же фрагмента стоила ~104 с — повтор
    # шёл 564 с); первая попытка каждого фрагмента — всегда, как прежде
    t_retry = _prov.now()
    # REV6-AI-1: элемент, чья цепочка остывает дольше бюджета, один раз уходит в
    # конец очереди (пока повторяются остальные, время идёт — к его очереди
    # остывание может уложиться в бюджет), потом пропускается с пометкой
    deferred: set = set()
    while again:
        what, i, h = again.pop(0)
        label = results[i][0]
        key = i if what == "frag" else (i, h[3], h[4])
        # волна ЗП-7: цепочка повтора — только модели, отказавшие по фрагменту
        # (половине) временно; никого — не повторяется (ответ был бы тем же)
        c_left = _cfg_for(label) if what == "frag" else _half_cfg(h[0])
        if c_left is None:
            continue
        # модели, которым фрагмент больше предела (HTTP 413), не в счёт: их
        # «не остывание» не повод спрашивать сразу — они его не примут
        left = _prov.chain_cooldown_left(c_left, size=len(SYSTEM) + len(_user(h or tasks[i])),
                                         probe=True, gap=gap)
        if left > budget:
            # REV6-AI-1 (регрессия ЗП-6): было «break» — очередь обрывалась на
            # фрагменте с суженной цепочкой (или большим запросом), остальные
            # фрагменты партии не повторялись, итог зависел от порядка листов
            if key not in deferred and again:
                deferred.add(key)
                again.append((what, i, h))
            elif key not in tries:
                n_models = 1 + len([f for f in (c_left.fallbacks or [])
                                    if isinstance(f, dict) and f.get("provider")])
                not_retried[key] = (left, n_models)
            continue
        if left > 0:
            _prov.sleep(left)
            budget -= left
        not_retried.pop(key, None)
        new_halves = []
        if what == "frag":
            failed.pop(label, None)
            with _prov.probe_gap(gap):
                results[i] = _ask(tasks[i])
            ok = not results[i][5]
            more = not ok and (failed.get(results[i][0]) or ("",))[0] == AI_NO_ANSWER
            if ok or half_again.get(label):
                # фрагмент разобран половинами, и снова половина — без ответа;
                # волна ЗП-7: ни одна половина не разобрана, хоть одна — по
                # временной причине — дальше повторяются половины, не целый
                new_halves = [("half", i, hh) for hh in half_again.get(label) or []]
                more = more and not new_halves
        else:
            with _prov.probe_gap(gap):
                ok, more = _retry_half(i, h)
        gap = _prov._RATE_WAIT
        tries[key] = tries.get(key, 0) + 1
        answered[key] = ok
        in_time = _prov.now() - t_retry < RETRY_WAIT_MAX
        if more and tries[key] < RETRY_TRIES and in_time:
            again.append((what, i, h))
        if in_time:
            again.extend(n for n in new_halves if n not in again)
    asked = len(tries)
    got = sum(1 for k in tries if answered.get(k))
    if asked:
        rep.retry_note = (f"повторно спрошено {asked} {_frag_word(asked)} в конце партии, "
                          f"ответ получен на {got}")
    # REV6-AI-2 (3): почему фрагмент (половина) без ответа не повторялся —
    # {метка | (метка, с, по): «модель отложена на N с»}
    deferred_why: dict = {}
    for k, (secs, n_models) in not_retried.items():
        word = "модель отложена" if n_models == 1 else "модели отложены"
        note = f"{word} на {int(-(-float(secs) // 1))} с"
        if isinstance(k, tuple):
            deferred_why[(results[k[0]][0], k[1], k[2])] = note
        else:
            deferred_why[results[k][0]] = note
    rep.skipped = _skipped_summary(results, skips, chain_models, rep.configured, t_batch)

    # служебные поля «_…» ответа модели — срез сразу после разбора ответа, до
    # кандидатов и любого слияния, во всех записях и вложенных списках (срез
    # «_» у disposal_acts в _merge_acts/_store_extras остался для их прямых
    # вызовов); у lab_results — и метки табличной записи протокола без «_»
    # («method»: «table», «incomplete» — ревью служебных полей). Не молча: одна
    # строка-сомнение на документ — что и где срезано
    cut_by_doc: dict[str, list[tuple[str, str]]] = {}
    for label, docname, _chunk, data, _model, err, _span in results:
        if err or not isinstance(data, dict):
            continue
        sheet = label[len(docname):].strip() if label.startswith(docname) else ""
        for path, key, val in _strip_model_private_fields(data) + _strip_model_table_marks(data):
            shown = val if isinstance(val, str) else json.dumps(val, ensure_ascii=False, default=str)
            shown = re.sub(r"\s+", " ", shown).strip()          # отчёт — построчный
            if len(shown) > 40:
                shown = shown[:39] + "…"
            if len(path) > 80:                                   # глубокая вложенность — хвост пути
                path = "…" + path[-79:]
            cut_by_doc.setdefault(docname, []).append(
                (key[:40], f"{path} «{shown}»" + (f" {sheet}" if sheet else "")))
    for docname, cut in cut_by_doc.items():
        keys = list(dict.fromkeys(k for k, _ in cut))
        names = ", ".join(f"«{k}»" for k in keys[:10]) + (f" и ещё {len(keys) - 10}" if len(keys) > 10 else "")
        listed = "; ".join(s for _, s in cut[:6]) + (f"; … ещё {len(cut) - 6}" if len(cut) > 6 else "")
        why = []
        if any(k.startswith("_") for k in keys):
            why.append("поля с «_» (метки записи разбора текста или ручного ввода, слияния записей, "
                       "вида и файла-источника, частичной строки вещества) ставит только программа")
        marks = [m for m in ("method", "incomplete") if m in keys]
        if marks:
            why.append(" и ".join("«method»: «table»" if m == "method" else f"«{m}»" for m in marks)
                       + " у протокола лаборатории — " + ("метки" if len(marks) > 1 else "метка")
                       + " записи разбора таблицы протокола (её программа считает главнее ИИ-строк)")
        if "note" in keys:
            # Х-19
            why.append("«note» у протокола лаборатории — примечание записи пишет только программа "
                       "(свои сомнения о составе); текст модели в нём печатался бы в паспорте отхода и "
                       "справке о составе как «состав распознан не полностью: …»")
        add_doubt(rep, PRIVATE_FIELDS_DOUBT, listed,
                  f"ответ модели содержал служебные поля {names} — срезаны: " + "; ".join(why)
                  + ", в схеме ответа модели их нет; записи приняты по общим правилам как записи ИИ",
                  docname)

    # слияние — последовательно, в порядке документов; scope определяет,
    # какие категории данных принимаются из этой партии
    from ecodoc.core.models import Medium
    # вид документа по заголовкам его текста (договор / акт, УПД… / молчит) —
    # один раз на документ: при нейтральном имени гейты актов и перечня
    # отходов решают по нему, а не по типу от ИИ (ревью гейта актов, замечание 4)
    text_kinds: dict[str, str | None] = {}
    for label, docname, chunk, data, model, err, span in results:
        if err:
            rep.errors.append(f"{label}: {err}")
            rep.failed_files.add(docname)
            kind, why, models = failed.get(label) or (AI_NO_ANSWER, ai_failure_reason(err), [])
            late = deferred_why.get(label) or next(
                (v for k, v in deferred_why.items() if isinstance(k, tuple) and k[0] == label), "")
            if late:
                # REV6-AI-2 (3): повтор не состоялся — цепочка фрагмента (его
                # половин) остывала дольше бюджета повтора (было: без пометки)
                why = f"{why}; не повторялся — {late}"
            rep.unprocessed.append({"file": docname, "pages": tuple(span) if span else None,
                                    "kind": kind, "reason": why, "models": models})
            continue
        # Х-318 (волна ЗП-6): модели по фрагментам — целый фрагмент или каждая
        # разобранная половина (было: одна модель — последнего фрагмента)
        if label in split:
            for m in (half_models.get(label) or {model: model}).values():
                rep.used_models[m] += 1
        else:
            rep.used_models[model] += 1
        if label in split:
            # Х-294: фрагмент разобран половинами — в отчёт приёма (листы и
            # почему); половина без ответа — без анализа, как отдельный фрагмент.
            # Волна ЗП-6 (М5-23): половина без ответа по временной причине, не
            # спрошенная в повторе конца партии, — «половина не повторялась»
            why, halves = split[label]

            def _half_note(a, b, err) -> str:
                if not err:
                    return ""
                if (label, a, b) not in half_retried and _failure(err)[0] == AI_NO_ANSWER:
                    late = deferred_why.get((label, a, b))
                    return " — без ответа, половина не повторялась" + (f" — {late}" if late else "")
                return " — без ответа"
            add_doubt(rep, SPLIT_DOUBT, f"листы {span[0]}–{span[1]}",
                      f"фрагмент листов {span[0]}–{span[1]} разобран половинами ({why}): "
                      + ", ".join(f"листы {a}–{b}" + _half_note(a, b, err) for (a, b), err in halves)
                      + "; сверьте принятое из этого фрагмента", label)
            for (a, b), err in halves:
                if err is None:
                    continue
                h_label = f"{docname} ({'лист ' + str(a) if a == b else f'листы {a}–{b}'})"
                rep.errors.append(f"{h_label}: {err}")
                rep.failed_files.add(docname)
                kind, h_why, models = _failure(err)
                if (label, a, b) in deferred_why:
                    h_why = f"{h_why}; не повторялась — {deferred_why[(label, a, b)]}"
                rep.unprocessed.append({"file": docname, "pages": (a, b), "kind": kind,
                                        "reason": h_why, "models": models})
        if label in retried:
            # Х-53а: фрагмент разобран не той моделью, что ответила первой, —
            # в отчёте приёма видно, какие модели пробовались и почему
            tried, _answered = retried[label]
            sheet = label[len(docname):].strip(" ()") if label.startswith(docname) else ""
            add_doubt(rep, MODEL_RETRY_DOUBT,
                      (f"{sheet}: " if sheet else "") + "; ".join(f"{m} — {why}" for m, why in tried),
                      f"фрагмент разобран следующей моделью цепочки — {model} (ответ "
                      + ("предыдущей модели" if len(tried) == 1 else "предыдущих моделей")
                      + " не разобрался); сверьте принятое из этого фрагмента", label)
        # служебные поля «_…» (и «_method» строк актов — замечание 1 ревью гейта
        # актов) из ответа модели уже срезаны — выше, до кандидатов и слияния
        raw_quotes = data.get("quotes")
        quotes = _verify_quotes(raw_quotes if isinstance(raw_quotes, dict) else {}, chunk)
        # лист-источник для каждой цитаты: пригодится и в отчёте, и для показа
        # скана страницы; при отсутствии цитаты берём первый лист чанка
        doc_obj = by_name.get(docname)
        if docname not in text_kinds:
            text_kinds[docname] = doc_text_kind(doc_obj) if doc_obj is not None else None
        text_kind = text_kinds[docname]
        doc_pages = getattr(doc_obj, "pages", None) or [chunk]
        pages_seen = rep.pages.setdefault(docname, {})
        for key, q in quotes.items():
            page, exact = page_of_quote(doc_pages, q, span)
            pages_seen[key] = {"page": page, "exact": exact}
        rep.page_span[label] = span
        if data.get("objects") and not isinstance(data["objects"], list):
            add_doubt(rep, "objects", "неверный формат", "ожидается список объектов", label)
            data["objects"] = []
        objects, object_issues = (_verified_objects(data, chunk, quotes, label, rep)
                                  if data.get("objects") else ([], {}))
        # находки → кандидаты (пользователь потом выберет, что взять в базу)
        if sink is not None:
            # text=chunk: реквизиты проходят гейты по тексту листа и на пути
            # кандидатов (ЗБ-77: чужое рядом с чужим ИНН шло через auto_apply)
            _collect(sink, data, quotes, pages_seen, docname, model, span, ctx=ctx,
                     text_kind=text_kind, text=chunk, doc=doc_obj, object_issues=object_issues)
        if scope in ("all", "org"):
            _merge_org(ctx, data, quotes, label, rep, text=chunk)
            _merge_parties(ctx, data, quotes, label, rep, text=chunk)
            _merge_objects(ctx, {"objects": objects}, label, rep)
        if scope in ("all", "acts", "waste", "passports"):
            _merge_oos_wastes(ctx, data, label, rep)
        # новые структуры этапа 1 (МВНО, водный раздел, договоры на отходы):
        # текстовые парсеры уже отработали до ИИ, здесь — только дописать пустое
        if scope in ("all", "acts", "waste", "other"):
            _merge_accumulation_sites(ctx, data, label, rep)
            _merge_waste_contracts(ctx, data, label, rep)
        if scope in ("all", "water", "other") and data.get("water"):
            water = _verified_water(data, quotes, doc_obj, span, chunk, label, rep)
            if water:
                _merge_water(ctx, {"water": water}, label, rep)
        # Кандидат выше уже отмечен отклонённым. Не возвращать эту же запись
        # в акт / extra другим путём после отклонения её цитаты.
        if (data.get("disposal_acts")
                and not act_source_problem(label, str(data.get("doc_type") or ""), text_kind=text_kind)):
            kept = []
            for i, act in enumerate(data["disposal_acts"]):
                key = f"disposal_acts[{i}].mass_t"
                if not isinstance(act, dict):
                    continue
                problem = _act_evidence_issue(ctx, label, act, i, quotes, chunk)
                if problem.startswith(ACT_REVISION):
                    rep.rejected.append(Rejected("акт, изменение массы", str(act.get("mass_t")),
                                                 problem, label))
                elif problem:
                    add_doubt(rep, key, act.get("mass_t"), problem, label)
                else:
                    kept.append(act)
            data["disposal_acts"] = kept
        # «waste» — категория «отходы» целиком: ООС/ПНООЛР/паспорта/протоколы/
        # акты (эколог: пункт частично перекрывает прочие — так и задумано)
        if scope in ("all", "acts", "waste"):
            _merge_acts(ctx, data, label, rep, text_kind=text_kind, text=chunk)
            _merge_wastes(ctx, data, quotes, label, rep, text_kind=text_kind, doc=doc_obj)
        if scope in ("all", "acts", "passports", "waste"):
            _merge_passports(ctx, data, label, rep)
        if scope in ("all", "air"):
            # doc_obj — стадия строк/источников по листу-источнику (К5)
            _merge_pollutants(ctx, data, Medium.AIR, label, rep, doc=doc_obj)
            _merge_sources(ctx, data, label, rep, doc=doc_obj)
        if scope in ("all", "water"):
            # doc_obj — единицы концентрации по тексту листов (ЗП3-1, п. 4), как у воздуха
            _merge_pollutants(ctx, data, Medium.WATER, label, rep, doc=doc_obj)
        if scope in ("all", "acts", "other", "waste"):
            _store_extras(ctx, data, label, rep, pages=doc_pages, span=span,
                          text_kind=text_kind, chunk=chunk)
    # Х-318: used_model (для совместимости — struct приёма, прогон) — модель
    # большинства разобранных фрагментов
    if rep.used_models:
        rep.used_model = rep.used_models.most_common(1)[0][0]
    if scope in ("all", "acts", "other", "waste"):
        # H-3 (волна ЗП-6): ИИ-«биотест», принятый раньше протоколов своей серии,
        # теперь — акт приёмки/отбора проб: снимается, причина — строкой «✖»
        rep.rejected.extend(recheck_ai_biotest_acts(ctx))
    # свернуть собранные акты в движение (акты первичны)
    if scope in ("all", "acts", "waste") and ctx.waste_acts:
        from ecodoc.core.waste_agg import aggregate_acts, apply_acts, period_breakdown, report_period
        year, quarter = report_period(ctx)
        # Х-96: свёртка — тем же правилом, что при загрузке базы (apply_acts:
        # акт с кодом той же группы — на проектный код, при квартальном периоде
        # масса прошлого пересчёта за другой период снимается, получатели,
        # предупреждения свёртки). Было: aggregate_acts + _merge_flows напрямую —
        # масса 2 кв. оставалась в движении 3 кв. до перезагрузки базы, и
        # документы, собранные сразу после приёма, брали её
        apply_acts(ctx)
        wastes, _receivers = aggregate_acts(ctx.waste_acts, year=year, quarter=quarter)
        per = f"за {year} год" if year else "период не задан (укажите год!)"
        if quarter:
            per = f"за {quarter} кв. {year}"
        rep.accepted.append(Accepted(
            "движение отходов", f"рассчитано из {len(ctx.waste_acts)} актов "
            f"({len(wastes)} видов) {per}", "агрегация"))
        # разбивка по кварталам (для контроля «данные по периодам»)
        # В-048 п. (4) (волна ЗП-7): акт-двойник перевозчика — по правилу базы
        # (waste_agg.carrier_rule: умолчание (б) — в сумму не входит, «sum» — входит),
        # как в aggregate_acts / apply_acts; было: разбивка складывала его второй раз
        from ecodoc.core.waste_agg import carrier_rule
        try:
            bd = period_breakdown(ctx.waste_acts, year, carrier=carrier_rule(ctx))
        except TypeError:                   # прежняя подпись period_breakdown
            bd = period_breakdown(ctx.waste_acts, year)
        if year and bd["total"]:
            # числа — обычной записью (_plain_num, Х-53г: «{v:g}» печатал суммы от
            # миллиона с экспонентой и округлял до шести значащих цифр)
            qs = " | ".join(f"{q}кв {_plain_num(v)}т" for q, v in bd["quarters"].items() if v)
            skipped_c = bd.get("carrier_skipped") or 0
            rep.accepted.append(Accepted(
                "по кварталам", f"{qs or 'даты актов не распознаны'}; "
                f"всего {_plain_num(bd['total'])} т" + (f"; без даты {_plain_num(bd['no_date'])} т"
                if bd["no_date"] else "")
                + (f"; акт перевозчика (та же масса, что у акта приёмщика) в сумму не включён: "
                   f"{_plain_num(skipped_c)} т" if skipped_c else ""), "агрегация"))
        if not year:
            # F:AI-F7 (волна ЗП-6): предупреждение, не ошибка ИИ — не в errors
            # (было: под «Ошибки ИИ и разбора: 1 (данные этих листов в базу не
            # попали)», хотя все листы разобраны и акт принят)
            rep.warnings.append("⚠ Отчётный год НЕ задан — во вкладке «Отчётность» "
                                "укажите год; отчётность формируется за конкретный год.")
    return rep
