"""Слежение за изменениями форм: снимки страниц-источников и сравнение.

`ecodoc watch check` (и плашка «Проверка при запуске») скачивает каждую
страницу из sources.json, приводит к тексту (без тегов/пробелов), считает
хэш и сравнивает со снимком в ~/.ecodoc/watch/ (<id>.json — хэш, дата,
адрес; <id>.txt — текст страницы). Хэш — только сигнал: «ИЗМЕНИЛОСЬ»
ставится, если по сравнению с сохранённым текстом изменился текст документа
или редакция акта (`revisor.compare_content`), с цитатой «было … → стало …»;
сменились баннер, меню или подвал сайта — снимок обновляется молча; пустая
или служебная страница сайта (анти-бот, ошибка) — «не проверено», сохранённый
текст ею не затирается. Это
сторожок, а не парсер права: он не толкует изменения, он их замечает. У
ревизора (`ecodoc revise`) свои тексты и снимки — изменение, которое первой
увидела плашка, ревизор всё равно покажет решением.

Дополнительно `--xsd <папка>`: следит за локальной папкой XSD-схем ЛКПП
(появление новых версий файлов).
"""
from __future__ import annotations

import hashlib
import json
import re
import ssl
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

from ecodoc.ai.config import config_dir

SOURCES_PATH = Path(__file__).parent / "sources.json"
SNAP_DIR = config_dir() / "watch"

_UA = {"User-Agent": "Mozilla/5.0 (compatible; EcoDoc form-watcher)"}


def load_sources() -> list[dict]:
    data = json.loads(SOURCES_PATH.read_text(encoding="utf-8-sig"))
    return data.get("sources", [])


def _fetch_text(url: str, timeout: int = 20,
                allow_insecure: bool = False) -> str:
    req = urllib.request.Request(url, headers=_UA)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
    except urllib.error.URLError as e:
        # госсайты РФ с сертификатами Минцифры: без проверки сертификата —
        # если источник помечен "allow_insecure" или это домен gov.ru/gov.spb.ru
        # (замечание 09.09: Росстат падал с CERTIFICATE_VERIFY_FAILED)
        host = urllib.parse.urlparse(url).netloc.lower()
        gov = host.endswith((".gov.ru", "gov.spb.ru", ".lenobl.ru", "rosstat.gov.ru"))
        if "SSL" not in str(e) or not (allow_insecure or gov):
            raise
        ctx = ssl._create_unverified_context()
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
            raw = r.read()
    try:
        html = raw.decode("utf-8")
    except UnicodeDecodeError:
        html = raw.decode("cp1251", "replace")
    # выкинуть скрипты/стили/теги и лишние пробелы — остаётся содержимое
    html = re.sub(r"(?is)<(script|style|noscript).*?</\1>", " ", html)
    text = re.sub(r"(?s)<[^>]+>", " ", html)
    return re.sub(r"\s+", " ", text).strip()


def _snap_path(source_id: str) -> Path:
    return SNAP_DIR / f"{source_id}.json"


def _text_path(source_id: str) -> Path:
    """Текст страницы рядом со снимком хэша: по нему сторож сравнивает
    следующую загрузку по содержанию (P8-52)."""
    return SNAP_DIR / f"{source_id}.txt"


QUOTE_LEN = 200     # цитата изменения на плашке и в `watch check`


def check_source(src: dict, save: bool = True) -> dict:
    """Вернуть {'id', 'name', 'status': new|same|changed|error, 'detail', 'quote'}.

    Хэш страницы — только сигнал (P8-52, 14.11.2026): хэш другой — текст
    сравнивается с сохранённым `<id>.txt` по содержанию
    (`revisor.compare_content`: текст документа без меню, подвала и заглушек
    сайта и редакция акта в заголовке). Сменилась одна обвязка — `same`,
    снимок обновляется молча; изменилось содержание — `changed`, в `detail` —
    цитата «было … → стало …» (до QUOTE_LEN знаков) и пояснение. Снимок
    прежней версии без текста (только хэш) или карточка сменила адрес — один
    раз `new` с записью текста, без «ИЗМЕНИЛОСЬ». Пустая страница или
    страница профильного сайта без текста документа (`revisor.page_usable`:
    анти-бот, ошибка с HTTP 200) — `error` «не проверено», снимок и текст не
    тронуты; сохранённый текст сам без текста документа — `new`.

    save=False — только сравнить, снимок и текст не трогать: так сверка
    бланков по НПА не «съедает» изменение, которое должен показать штатный
    `watch check`."""
    out = {"id": src["id"], "name": src["name"], "status": "same", "detail": "", "quote": ""}
    try:
        text = _fetch_text(src["url"],
                           allow_insecure=bool(src.get("allow_insecure")))
    except Exception as e:
        out["status"], out["detail"] = "error", str(e)
        return out
    # импорт внутри функции: ревизор сам импортирует сторожа
    from ecodoc.core.revisor import compare_content, content_view, page_usable
    usable, why_bad = page_usable(src, text)
    if not usable:
        # пустая страница или служебная страница сайта без текста документа
        # (анти-бот, ошибка с HTTP 200): не сравниваем и не затираем ею текст —
        # иначе ложное «ИЗМЕНИЛОСЬ», второе на возврате настоящей страницы и
        # потерянная база сравнения (ревью ЗП-1 X2, 14.11.2026)
        out["status"] = "error"
        out["detail"] = (f"не проверено: {why_bad}; снимок и текст не тронуты — проверим "
                         f"при следующем запуске")
        return out
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    snap_file, text_file = _snap_path(src["id"]), _text_path(src["id"])
    try:
        prev = json.loads(snap_file.read_text(encoding="utf-8")) \
            if snap_file.exists() else None
    except (OSError, ValueError):
        prev = None
    if not isinstance(prev, dict):
        prev = None
    keep_old_text = False
    if prev is not None and prev.get("sha256") == digest and prev.get("url") in (None, "", src["url"]):
        # страница та же: сохранённый текст — эта же страница или прежний
        # полный текст при заглушке сайта; переписать — только если текста нет
        keep_old_text = text_file.exists()
    if prev is None:
        out["status"] = "new"
    elif prev.get("url") and prev["url"] != src["url"]:
        out["status"] = "new"
        out["detail"] = ("адрес карточки сменился — снимок снят заново, сравнивать будет "
                         "следующий запуск")
    elif prev.get("sha256") != digest:
        try:
            old = text_file.read_text(encoding="utf-8") if text_file.exists() else ""
        except OSError:
            old = ""
        old_ok, old_why = page_usable(src, old) if old else (False, "")
        if not old:
            out["status"] = "new"
            out["detail"] = ("прежний снимок — только хэш, без текста: текст записан, "
                             "сравнение по содержанию — со следующего запуска")
        elif not old_ok:
            # сохранённый текст сам без текста документа (служебная страница,
            # записанная до этой проверки) — сравнивать не с чем
            out["status"] = "new"
            out["detail"] = (f"сохранённый текст не годился в базу сравнения ({old_why}; "
                             f"снимок от {prev.get('date', '?')}) — текст записан заново, "
                             f"сравнение по содержанию — со следующего запуска")
        else:
            verdict, quote, why = compare_content(src, old, text)
            if verdict == "same":
                # заглушка сайта (consultant.ru по будням до 20:00) с той же
                # редакцией не затирает сохранённый полный текст: с ним
                # сравнит следующая загрузка полного текста
                keep_old_text = (content_view(src, text)["stub"]
                                 and not content_view(src, old)["stub"])
            else:
                q = str(quote or "")[:QUOTE_LEN]
                out["status"], out["quote"] = "changed", q
                out["detail"] = ((q or "текст документа отличается")
                                 + f" [снимок от {prev.get('date', '?')}"
                                 + (f"; {why}" if why else "") + "]")
    if not save:
        return out
    SNAP_DIR.mkdir(parents=True, exist_ok=True)
    if not keep_old_text:       # сначала текст: обрыв между записями не теряет сравнение
        text_file.write_text(text, encoding="utf-8")
    snap_file.write_text(json.dumps(
        {"sha256": digest, "date": date.today().isoformat(),
         "url": src["url"], "length": len(text)},
        ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def check_xsd_dir(xsd_dir: Path) -> list[str]:
    """Следить за папкой с XSD ЛКПП: новые/изменённые файлы с прошлого раза."""
    reg_file = SNAP_DIR / "xsd_local.json"
    prev = json.loads(reg_file.read_text(encoding="utf-8")) \
        if reg_file.exists() else {}
    cur, changes = {}, []
    for f in sorted(Path(xsd_dir).glob("**/*.xsd")):
        digest = hashlib.sha256(f.read_bytes()).hexdigest()
        cur[str(f)] = digest
        if str(f) not in prev:
            changes.append(f"новый XSD: {f.name}")
        elif prev[str(f)] != digest:
            changes.append(f"изменён XSD: {f.name}")
    for old in prev:
        if old not in cur:
            changes.append(f"удалён XSD: {Path(old).name}")
    SNAP_DIR.mkdir(parents=True, exist_ok=True)
    reg_file.write_text(json.dumps(cur, ensure_ascii=False, indent=2),
                        encoding="utf-8")
    return changes


def _friendly(detail: str) -> str:
    d = str(detail or "")
    if "502" in d or "503" in d or "504" in d:
        return "сайт временно недоступен (" + d.split(":")[-1].strip()[:40] + ") — проверим при следующем запуске"
    if "CERTIFICATE_VERIFY_FAILED" in d:
        return "сертификат сайта не проверяется (госсайт) — прочитан без проверки"
    if "timed out" in d:
        return "сайт не ответил вовремя — проверим при следующем запуске"
    return d


def run_check_struct(xsd_dir: str | None = None) -> dict:
    """То же, что run_check, но структурой для плашки на экране:
    {changed:[{id,name,forms,url,detail,quote}], errors:[{id,name,detail}],
     same:[name], new:[name], summary, text, checked_at}."""
    from datetime import datetime
    res = {"changed": [], "errors": [], "same": [], "new": []}
    for src in load_sources():
        r = check_source(src)
        # _friendly — только для ошибок сети: цитата изменения с «№ 503» или
        # «504» не должна превращаться в «сайт временно недоступен»
        detail = str(r.get("detail", "") or "")
        item = {"id": src.get("id", ""), "name": r["name"], "url": src.get("url", ""),
                "forms": list(src.get("forms", [])),
                "detail": _friendly(detail) if r["status"] == "error" else detail,
                "quote": str(r.get("quote", "") or "")}
        if r["status"] == "changed":
            res["changed"].append(item)
        elif r["status"] == "error":
            res["errors"].append(item)
        elif r["status"] == "new":
            res["new"].append(r["name"])
        else:
            res["same"].append(r["name"])
    n_ch, n_err = len(res["changed"]), len(res["errors"])
    res["summary"] = (f"изменилось: {n_ch}" if n_ch else "изменений нет") + \
        (f"; недоступно: {n_err}" if n_err else "") + \
        f"; без изменений: {len(res['same'])}"
    res["text"] = run_check_text(res)
    res["checked_at"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    return res


def run_check_text(res: dict) -> str:
    lines = ["── Проверка изменений форм и источников ──"]
    for c in res.get("changed") or []:
        lines.append(f"  ⚠ ИЗМЕНИЛОСЬ     {c['name']}" + (f" — {c['detail']}" if c.get("detail") else ""))
        if c.get("forms"):
            lines.append(f"      затрагивает формы: {', '.join(c['forms'])}")
        lines.append(f"      проверьте: {c.get('url', '')}")
    for e in res.get("errors") or []:
        lines.append(f"  ✖                {e['name']} — {e.get('detail', '')}")
    for n in res.get("same") or []:
        lines.append(f"  =                {n}")
    lines.append("")
    lines.append("⚠ Обнаружены изменения — сверьте формы перед сдачей!"
                 if res.get("changed") else "Изменений не обнаружено.")
    return "\n".join(lines)


def run_check(xsd_dir: str | None = None) -> str:
    lines = ["── Проверка изменений форм и источников ──"]
    changed = 0
    for src in load_sources():
        r = check_source(src)
        mark = {"same": "=", "new": "＋ снимок создан",
                "changed": "⚠ ИЗМЕНИЛОСЬ", "error": "✖"}[r["status"]]
        note = f" — {r['detail']}" if r["detail"] else ""
        lines.append(f"  {mark:<16} {r['name']}{note}")
        if r["status"] == "changed":
            changed += 1
            forms = ", ".join(src.get("forms", []))
            lines.append(f"      затрагивает формы: {forms}")
            lines.append(f"      проверьте: {src['url']}")
    if xsd_dir:
        xsd_changes = check_xsd_dir(Path(xsd_dir))
        lines.append("  XSD (локальная папка):")
        lines += [f"    ⚠ {c}" for c in xsd_changes] or ["    = без изменений"]
    lines.append("")
    lines.append("⚠ Обнаружены изменения — сверьте формы перед сдачей!"
                 if changed else "Изменений не обнаружено.")
    return "\n".join(lines)
