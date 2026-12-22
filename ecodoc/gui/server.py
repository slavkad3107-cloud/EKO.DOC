"""HTTP-сервер GUI: JSON-API поверх существующих модулей ЭКО.DOC.

Слушает ТОЛЬКО 127.0.0.1. Работа с файлами ограничена рабочим
пространством. Долгие операции (ИИ-интейк, сторож форм) идут в потоках
ThreadingHTTPServer — интерфейс не блокируется.
"""
from __future__ import annotations

import base64
import json
import os
import re
import tempfile
import threading
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from ecodoc import __version__
from ecodoc.core import registry, serialize, workspace

INDEX = Path(__file__).parent / "index.html"


def render_index() -> bytes:
    """index.html с подставленной версией — интерфейс сверяет её с API и
    просит Ctrl+F5, если браузер показал устаревшую страницу."""
    return INDEX.read_bytes().replace(b"__ECODOC_VERSION__", __version__.encode("utf-8"))
SOURCE = Path(__file__).parent / "source.html"   # просмотр листа-источника


def _forms() -> list[dict]:
    registry.load_all()
    return [{"code": code,
             "title": cls.title,
             "domain": getattr(cls, "domain", "reporting"),
             "implemented": bool(getattr(cls, "implemented", True)),
             "devdoc": bool(getattr(cls, "devdoc", False))}
            for code, cls in registry.all_reports().items()]


def _ctx_path(org: str, site: str) -> Path:
    p = workspace.site_dir(org, site) / "context.json"
    if not p.exists():
        raise FileNotFoundError(f"Нет площадки {org}/{site}")
    return p


# ── обработчики API: name -> fn(params, body) -> dict ────────────────────

def api_meta(params, body):
    from ecodoc.ai.config import load_config
    cfg = load_config()
    return {"version": __version__,
            "forms": _forms(),
            "workspace": str(workspace.root().resolve()),
            "results": str(workspace.results_root()),
            "startup": dict(STARTUP_NOTES),
            "ai": {"provider": cfg.provider, "model": cfg.model,
                   "fallbacks": cfg.fallbacks,
                   "picked_by": (cfg.detected or {}).get("picked_by", "")
                   if isinstance(cfg.detected, dict) else "",
                   "auto_pick": (cfg.detected or {}).get("auto_pick", True) is not False
                   if isinstance(cfg.detected, dict) else True}}


def api_orgs(params, body):
    return {"orgs": workspace.list_tree()}


def api_org_lookup(params, body):
    """Реквизиты по ИНН из ЕГРЮЛ (открытый сервис ФНС)."""
    from ecodoc.parsers.egrul import lookup
    return {"requisites": lookup(body["inn"])}


def api_org_add(params, body):
    known = ("short_name", "inn", "kpp", "ogrn", "oktmo", "address",
             "director_name", "director_position")
    name = (body.get("name") or "").strip()
    req = {k: body.get(k, "") for k in known}
    if not name and body.get("inn"):
        # только ИНН — подтягиваем реквизиты из ЕГРЮЛ
        from ecodoc.parsers.egrul import lookup
        found = lookup(body["inn"])
        name = found.get("short_name") or found.get("name", "")
        for k in known:
            req[k] = req[k] or found.get(k, "")
        # ОКТМО по адресу: оффлайн-справочник (бесплатно) → DaData (если токен);
        # не нашли — тихо пропускаем, впишется вручную
        if req.get("address") and not req.get("oktmo"):
            try:
                from ecodoc.parsers.oktmo import by_address
                req["oktmo"] = by_address(req["address"]).get("oktmo", "")
            except Exception:
                pass
    if not name:
        return {"error": "Укажите название или ИНН."}
    path = workspace.add_org(name, **req)
    # площадка — по полному адресу (свой ввод или юрадрес из ЕГРЮЛ)
    site_addr = (body.get("site_address") or "").strip() or req.get("address", "")
    out = {"ok": True, "path": str(path), "org": workspace.slug(name), "site": ""}
    if site_addr:
        site_name = (body.get("site_name") or "").strip() or site_addr
        workspace.add_site(name, site_name, address=site_addr)
        out["site"] = workspace.slug(site_name)
    else:
        out["note"] = ("Площадка не создана: укажите полный адрес площадки "
                       "(поле «адрес площадки»).")
    return out


def api_site_add(params, body):
    address = (body.get("address") or "").strip()
    name = (body.get("name") or "").strip() or address
    if not name:
        return {"error": "Укажите полный адрес площадки."}
    path = workspace.add_site(body["org"], name, address=address or name)
    return {"ok": True, "path": str(path),
            "org": workspace.slug(body["org"]),
            "site": workspace.slug(name)}


def api_site_del(params, body):
    dest = workspace.delete_site(body["org"], body["site"])
    return {"ok": True, "trash": str(dest)}


def api_org_del(params, body):
    dest = workspace.delete_org(body["org"])
    return {"ok": True, "trash": str(dest)}


def api_site_backups(params, body):
    """Дежурные копии базы площадки (ПЛ-56, P9-20): [{date, date_ru, size,
    size_text, files}], свежие первыми — для «Сервис → Восстановить базу
    площадки» и плашки повреждённой базы."""
    from ecodoc.core import base_backup
    src = body if (body or {}).get("org") else params
    org, site = src["org"], src["site"]
    rows = [{"date": b["date"], "date_ru": base_backup.ru_date(b["date"]),
             "size": b["size"], "size_text": b["size_text"], "files": b["files"]}
            for b in base_backup.list_backups(org, site)]
    return {"backups": rows, "folder": str(base_backup.backup_root(org, site))}


def api_site_restore(params, body):
    """Восстановить базу площадки из дежурной копии {org, site, date} — только
    по решению пользователя (окно спрашивает подтверждение: правки после даты
    копии теряются; повреждённый файл остаётся рядом как
    context.json.битый-<время>). Нет копии / копия не читается — {"error"};
    идёт приём — SiteBusy → {"error", "busy": true} (_route)."""
    from ecodoc.core import base_backup
    org, site = body["org"], body["site"]
    date = str(body.get("date") or "").strip() or None
    try:
        res = base_backup.restore(org, site, date)
    except (FileNotFoundError, ValueError) as e:
        return {"error": str(e)}
    _ISSUES_CACHE.pop((org, site), None)
    res["version"] = _ctx_version(workspace.site_dir(org, site) / "context.json")
    return res


def _ctx_version(p: Path) -> str:
    """Отпечаток файла данных: по нему ловим правку из другого окна/компьютера."""
    try:
        st = p.stat()
        import hashlib
        org_path = p.parent.parent / "org.json"
        card = hashlib.sha256(org_path.read_bytes()).hexdigest() if org_path.is_file() else "-"
        digest = hashlib.sha256(str(p.resolve()).encode("utf-8"))
        digest.update(p.read_bytes())
        return f"{int(st.st_mtime_ns)}-{st.st_size}-{card}-{digest.hexdigest()}"
    except OSError:
        return ""


def _refuse_if_busy(org: str, site: str) -> dict | None:
    """Ранний отказ сохраняющего действия окна, пока по площадке идёт приём
    документов (ПЛ-55, P9-23, шаг 2): до работы, до резервных копий и до
    запроса к модели. Приём другого потока этого окна, другого окна или
    командной строки — {"error": текст site_lock.SiteBusy, "busy": True};
    свободно — None. Вне рабочего пространства (org/site пусты) — None."""
    from ecodoc.core import site_lock
    from ecodoc.intake import intake
    if not (org and site):
        return None
    try:
        site_lock.write_guard(org, site)
    except site_lock.SiteBusy as e:
        return {"error": str(e), "busy": True}
    if intake.is_busy(org, site):          # прежний признак (подменяется в тестах)
        return {"error": str(site_lock.SiteBusy(site=site, org=org)), "busy": True}
    return None


def api_form_drafts(params, body):
    from ecodoc.core.form_drafts import recent
    return {"drafts": recent(params["org"], params["site"])}


def api_form_draft_save(params, body):
    from ecodoc.core.form_drafts import put
    put(body["org"], body["site"], body)
    return {"ok": True}


def api_org_history(params, body):
    from ecodoc.core.org_history import history
    return history(params["org"])


def api_org_repair(params, body):
    from ecodoc.core.org_history import restore_broken
    return restore_broken(body["org"], body["version"], body["id"])


def api_context_get(params, body):
    p = _ctx_path(params["org"], params["site"])
    # повреждённая / пустая / не скачанная из OneDrive база — BrokenBaseError
    # с понятным текстом и списком дежурных копий (ПЛ-56, P9-20; _route
    # отдаёт его окну как broken_base — плашка «Восстановить копию от …»)
    from dataclasses import asdict
    version = _ctx_version(p)
    data = workspace.read_context_data(params["org"], params["site"])
    if (p.parent.parent / "org.json").is_file():
        try:
            data["organization"] = asdict(workspace.read_org(params["org"]))
        except (TypeError, ValueError):
            return {"error": "Повреждена общая карточка организации. "
                             "Откройте «ОРГАНИЗАЦИЯ» и сравните копии реквизитов.",
                    "broken_org": True}
    if not version or version != _ctx_version(p):
        return {"error": "Данные изменились во время чтения. Перечитайте площадку.", "conflict": True}
    # ПЛ-227 (Х-60): база, записанная до ПЛ-226, хранит малые массы строкой
    # str(Decimal) — «9E-7»; так их и показывало поле формы. Число с
    # экспонентой — обычной записью (core.num.plain: «0.0000009»); прочие
    # строки (текст, коды, даты) не меняются; «Сохранить» вернёт ту же массу
    _plain_numbers(data)
    # подпись периода для каждого акта («3 кв 2025», «март 2025», дата) —
    # GUI группирует акты по годам и показывает период вместо сырой даты;
    # считаем здесь, чтобы у старых актов без полей year/quarter/month
    # подпись тоже была (разбор даты/текста периода)
    try:
        from ecodoc.core.models import WasteAct
        from ecodoc.core.waste_agg import act_period, period_label
        for a in data.get("waste_acts") or []:
            if not isinstance(a, dict):
                continue
            act = WasteAct(date=str(a.get("date") or ""), year=int(a.get("year") or 0),
                           quarter=int(a.get("quarter") or 0), month=int(a.get("month") or 0))
            y, q, mo = act_period(act)
            a["year"], a["quarter"], a["month"] = y, q, mo
            a["period_label"] = period_label(act)
    except Exception:
        pass
    # Предпросмотр строится по тому же снимку, что и форма, без повторного
    # чтения базы. В context эти служебные поля никогда не попадают.
    from ecodoc.core import serialize, site_profile
    try:
        saved = serialize.from_dict({k: data[k] for k in ("organization", "objects", "extra")
                                     if k in data})
        preview = site_profile.document_preview(saved)
    except (TypeError, ValueError, AttributeError, KeyError):
        preview = {"issues": ["Не удалось прочитать адрес. Проверьте данные объектов."]}
    return {"context": data, "path": str(p), "version": version, "site_preview": preview}


def _plain_numbers(node, depth: int = 0) -> None:
    """Строки-числа с экспонентой («9E-7», «3.5E+2») во всей структуре базы —
    обычной записью (core.num.plain), на месте. Прочие значения — как есть
    (num.plain меняет только строку, целиком похожую на число с
    экспонентой). ПЛ-227."""
    from ecodoc.core import num
    if depth > 40:
        return
    if isinstance(node, dict):
        for k, v in node.items():
            if isinstance(v, str):
                if "e" in v.lower():
                    node[k] = num.plain(v)
            elif isinstance(v, (dict, list)):
                _plain_numbers(v, depth + 1)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            if isinstance(v, str):
                if "e" in v.lower():
                    node[i] = num.plain(v)
            elif isinstance(v, (dict, list)):
                _plain_numbers(v, depth + 1)


def api_context_save(params, body):
    # идёт приём — отказ сразу (правки и приём перезаписали бы друг друга);
    # сверка версии и запись — под коротким замком площадки: быстрое действие
    # другого потока / окна не вклинится между ними (ПЛ-55, P9-23)
    from ecodoc.core import site_lock
    busy = _refuse_if_busy(body["org"], body["site"])
    if busy:
        return busy
    with site_lock.update(body["org"], body["site"]), site_lock.update(body["org"], "org.json"):
        return _context_save(body)


def _context_save(body):
    p = _ctx_path(body["org"], body["site"])
    # база лежит в общей папке OneDrive и открывается с нескольких компьютеров:
    # если файл изменился с момента чтения, молча затирать чужие правки нельзя
    want = str(body.get("version") or "")
    have = _ctx_version(p)
    if not have or (want and want != have):
        return {"error": "Данные этой площадки изменились в другом окне или на "
                         "другом компьютере после того, как вы их открыли. "
                         "Чтобы не затереть чужие правки, нажмите «Перечитать», "
                         "сверьте и внесите своё заново.",
                "conflict": True, "version": have}
    # прогон через модель: битый JSON/типы отловятся до записи
    incoming = body["context"]
    if not isinstance(incoming, dict) or not isinstance(incoming.get("organization"), dict):
        return {"error": "Отсутствует карточка организации. Перечитайте данные площадки.",
                "conflict": True}
    if (p.parent.parent / "org.json").is_file():
        from dataclasses import asdict
        incoming = {**incoming, "organization": {
            **asdict(workspace.read_org(body["org"])), **incoming["organization"]}}
    ctx = serialize.from_dict(incoming)
    # вкладка ОБЪЕКТ: поле объекта, изменённое вручную (против базы на диске),
    # получает запись о происхождении «user» — РНС/выписка его не
    # перезаписывают, расхождение идёт в отчёт приёма (К3, ревью A2 28.10.2026)
    try:
        prev = serialize.from_json(p) if p.exists() else None
    except Exception:
        prev = None
    if prev is not None and (p.parent.parent / "org.json").is_file():
        prev.organization = workspace.read_org(body["org"])
        if not want and prev.organization != ctx.organization:
            return {"error": "Для правки реквизитов перечитайте карточку организации.",
                    "conflict": True, "version": have}
    # поле «Гигиенические нормативы сверены (дата)» (карточка площадки):
    # изменённое значение — только календарная дата сверки не позже сегодня
    # (refdata.hygiene_checked_value), иначе отказ до записи (ЗП-9, GEN-2)
    bad = _hygiene_checked_on_save(prev, ctx)
    if bad:
        return {"error": bad, "field": "hygiene_norms_checked"}
    workspace.note_user_object_edits(prev, ctx)
    # вкладка ВЫБРОСЫ: масса вещества, изменённая вручную, — источник «user»
    # (ПЛ-49, зона B14: иначе масса автоприёма, поправленная руками, по записи
    # «by ai» считалась бы не ручной и пересчёт мог убрать вещество)
    try:
        from ecodoc.core import sanitize_sources as _ss
        _ss.note_user_mass_edits(prev, ctx)
    except Exception:
        pass
    # вкладка ОТХОДЫ (М5-17): масса движения позиции отхода, изменённая
    # вручную, — источник «user» со значением (иначе карточка «масса из акта
    # от ИИ» по прежней записи ИИ снова предлагала бы «снять значение», а
    # автоприём считал бы поле не ручным)
    try:
        _note_user_waste_edits(prev, ctx)
    except Exception:
        pass
    # вкладка ОРГАНИЗАЦИЯ (ПЛ-228, Х-87 п. 1): поле карточки, изменённое
    # вручную (против базы на диске), — в сведения сверки реквизитов
    # (workspace.note_user_org_edits → record_org_evidence, зона S1): источник
    # «введено пользователем (вкладка ОРГАНИЗАЦИЯ), ДД.ММ.ГГГГ», и страж
    # реквизитов больше не ставит «не сверено» (provenance называл прежний
    # документ). Расходится с документом — запись документа остаётся, в
    # ответе предупреждение
    org_ev: dict = {}
    try:
        org_ev = workspace.note_user_org_edits(prev, ctx) if prev is not None else {}
    except Exception as e:                       # сверка не мешает сохранению
        org_ev = {"error": str(e)[:200]}
    # вкладка СБРОСЫ: сведения о воде из ООС, которых нет в присланных данных
    # (страница окна старой версии из кэша браузера заменяла extra.water
    # целиком), — из базы на диске, с пометкой в ответе (ПЛ-54)
    kept_water = _keep_water_from_disk(prev, ctx, body.get("water_drop"))
    # пустые строки актов («+ акт» без заполнения) в базу не пишем
    before = len(ctx.waste_acts)
    ctx.waste_acts = [a for a in ctx.waste_acts
                      if (a.fkko_code or "").strip() or (a.name or "").strip()
                      or a.mass or a.volume_m3]
    dropped = before - len(ctx.waste_acts)
    # save_context также пишет реквизиты организации в org.json (иначе
    # правки блока organization во вкладке «Данные» терялись бы)
    workspace.save_context(body["org"], body["site"], ctx)
    _ISSUES_CACHE.pop((body["org"], body["site"]), None)
    out = {"ok": True, "version": _ctx_version(p), "dropped_empty_acts": dropped}
    if kept_water:
        out["note"] = _water_kept_note(kept_water)
        out["water_kept"] = kept_water
    _org_evidence_answer(out, org_ev)
    return out


def _hygiene_checked_on_save(prev, ctx) -> str:
    """Приём даты сверки гигиенических нормативов при «Сохранить» (поле окна
    refdata.HYGIENE_CHECKED_LABEL → extra.hygiene_norms_checked; волна ЗП-9,
    GEN-2): значение изменилось против базы на диске — пишется только то, что
    принимает refdata.hygiene_checked_value (полная дата не позже сегодня, в
    виде ДД.ММ.ГГГГ); пустое — ключ снимается (поле очищено). Не дата
    («завтра», один год, будущая дата) — текст ошибки, ничего не пишется:
    иначе напоминание о сроке СанПиН снималось бы без сверки. Прежнее
    значение, которое не меняли, не проверяется (не мешает сохранить другое).
    → '' или текст ошибки."""
    from ecodoc.core import refdata
    key = "hygiene_norms_checked"
    extra = ctx.extra if isinstance(getattr(ctx, "extra", None), dict) else None
    if extra is None or key not in extra:
        return ""
    raw = extra.get(key)
    pex = getattr(prev, "extra", None) if prev is not None else None
    if isinstance(pex, dict) and key in pex and pex.get(key) == raw:
        return ""                                   # не меняли — как было
    if raw is None or str(raw).strip() == "":
        extra.pop(key, None)                        # поле очищено
        return ""
    got = refdata.hygiene_checked_value(raw)
    if got is None:
        label = getattr(refdata, "HYGIENE_CHECKED_LABEL", "Гигиенические нормативы сверены (дата)")
        return (f"«{label}»: «{raw}» — не дата сверки. Укажите число, когда нормативы сверены, "
                f"в виде ДД.ММ.ГГГГ, не позже сегодняшнего; данные не сохранены.")
    extra[key] = got
    return ""


WASTE_TAB_SRC = "вкладка ОТХОДЫ"
_WASTE_MOVE_ATTRS = ("generated", "transferred", "used", "neutralized")


def _note_user_waste_edits(prev, ctx) -> list[str]:
    """Поля движения позиций отхода (образовано / передано / утилизировано /
    обезврежено), изменённые вручную во вкладке ОТХОДЫ (ctx против prev —
    базы на диске до сохранения), получают запись источника
    provenance[«wastes[fkko=<код>].<поле>»] = {src «введено пользователем
    (вкладка ОТХОДЫ), ДД.ММ.ГГГГ», by user, via manual, value[, name | pos]}
    — как sanitize_sources.note_user_mass_edits у масс выбросов (М5-17).
    Ключ — код ФККО (новый, после правки), общий у позиций одного кода.
    Сопоставление позиций (ЗП-7, М6-52):
      • число позиций то же — по месту в перечне только те места, где
        позиция осталась той же (_waste_same_places: то же наименование либо
        тот же код без сдвига перечня): ручное — только поле, значение
        которого изменилось. Правка одного кода (наименования) массы не
        «вводит»: записи источника полей позиции переходят со старого кода
        на новый (_move_waste_provenance), привязка записи — на новое место;
      • остальные позиции (добавлена, удалена; в одном «Сохранить» одну
        удалили, другую добавили — перечень сдвинулся, ревью ЗП-7) — внутри
        кода по значениям (новые ненулевые значения): нетронутая позиция не
        получает выдуманной записи «введено пользователем», а новая —
        чужого документного источника.
    Привязка к позиции (ЗП-7, OBJUI6-7; контракт — insight.waste_position /
    _user_rec_for_position): запись получает наименование позиции (или номер
    позиции внутри кода — _waste_bind), и ввод второй позиции кода не делает
    «введённым пользователем» поле первой. Поле изменено в нескольких
    позициях кода сразу — запись без привязки (ко всем позициям кода, как
    прежде). Значение, которое даёт пересчёт актов периода (insight.
    _act_backed_values — правка акта, а не поля), ручным вводом поля не
    считается. prev None (площадки на диске ещё нет) — ничего не
    помечается. → список ключей, получивших запись «user»."""
    from ecodoc.core.waste_agg import norm_fkko
    from ecodoc.intake.crosscheck import PROV_BY_USER, PROV_VIA_MANUAL
    if prev is None or ctx is None:
        return []
    old_rows = list(getattr(prev, "wastes", None) or [])
    new_rows = list(getattr(ctx, "wastes", None) or [])

    def code_of(w) -> str:
        return norm_fkko(getattr(w, "fkko_code", "") or "") if w is not None else ""

    # {(код, поле): [(номер позиции в ctx.wastes, новое значение)]}
    changes: dict[tuple[str, str], list] = {}
    same = _waste_same_places(old_rows, new_rows)  # число позиций другое — все False
    if any(same):
        _move_waste_provenance(prev, ctx, same)
    paired = {i for i, ok in enumerate(same) if ok}
    for i in sorted(paired):                         # та же позиция на том же месте
        o, n = old_rows[i], new_rows[i]
        code = code_of(n)
        if not code:
            continue
        for attr in _WASTE_MOVE_ATTRS:
            v = _fix_dec(getattr(n, attr, None))
            if v is not None and v != _fix_dec(getattr(o, attr, None)):
                changes.setdefault((code, attr), []).append((i, v))
    # остальные — внутри кода по значениям (как при добавлении и удалении)
    before: dict[str, list] = {}
    for j, o in enumerate(old_rows):
        if j not in paired and code_of(o):
            before.setdefault(code_of(o), []).append(o)
    rest_new = [i for i, n in enumerate(new_rows) if i not in paired and code_of(n)]
    for code in dict.fromkeys(code_of(new_rows[i]) for i in rest_new):
        idx = [i for i in rest_new if code_of(new_rows[i]) == code]
        for attr in _WASTE_MOVE_ATTRS:
            rest = [_fix_dec(getattr(o, attr, None)) for o in before.get(code, [])]
            for i in idx:
                v = _fix_dec(getattr(new_rows[i], attr, None))
                if v in rest:
                    rest.remove(v)
                elif v:                              # пустое поле новой позиции — не ввод
                    changes.setdefault((code, attr), []).append((i, v))
    for got in changes.values():
        got.sort(key=lambda t: t[0])
    if not changes:
        return []
    try:
        from ecodoc.intake import insight
        backed = insight._act_backed_values(ctx)
    except Exception:
        backed = {}
    noted: list[str] = []
    for (code, attr), got in changes.items():
        # значение даёт пересчёт актов — правка акта, а не поля
        got = [(i, v) for i, v in got if v not in backed.get(code, {}).get(attr, ())]
        if not got:
            continue
        i, val = got[-1]
        if not isinstance(getattr(ctx, "provenance", None), dict):
            ctx.provenance = {}
        key = f"wastes[fkko={code}].{attr}"
        rec = {"src": workspace.user_source(WASTE_TAB_SRC), "page": 0, "quote": "",
               "by": PROV_BY_USER, "via": PROV_VIA_MANUAL, "value": _fix_plain(val)}
        if len(got) == 1:
            rec.update(_waste_bind(ctx, i))
        ctx.provenance[key] = rec
        noted.append(key)
    return noted


def _waste_same_places(old_rows, new_rows) -> list[bool]:
    """Какие места перечня позиций отхода — та же позиция до и после
    «Сохранить» (ЗП-7, М6-52; ревью ЗП-7): [bool по местам ctx.wastes].
    Число позиций другое — все False (сопоставление по значениям). Место i —
    не та же позиция, если перечень на нём сдвинулся (одну позицию удалили,
    другую добавили в одном «Сохранить»): позиция (код, наименование),
    стоявшая здесь до правки, есть после правки на другом месте, либо
    позиция, стоящая здесь теперь, была до правки на другом месте (у
    одинаковых позиций место не определить — тоже не та же). Иначе место i —
    та же позиция, если у prev.wastes[i] и ctx.wastes[i]:
      • одно наименование (без регистра и лишних пробелов) — правка кода;
      • либо один код и наименование не «переехало» к другой позиции —
        правка наименования.
    Код и наименование поменялись оба — не та же позиция (как удаление и
    добавление)."""
    from ecodoc.core.waste_agg import norm_fkko
    from ecodoc.intake.insight import _pos_name
    old_rows, new_rows = list(old_rows or []), list(new_rows or [])
    if len(old_rows) != len(new_rows):
        return [False] * len(new_rows)

    def code_of(w) -> str:
        return norm_fkko(getattr(w, "fkko_code", "") or "") if w is not None else ""

    def name_of(w) -> str:
        return _pos_name(getattr(w, "name", "")) if w is not None else ""

    on, nn = [name_of(o) for o in old_rows], [name_of(n) for n in new_rows]
    ok_ = [(code_of(o), on[j]) for j, o in enumerate(old_rows)]
    nk_ = [(code_of(n), nn[j]) for j, n in enumerate(new_rows)]
    out: list[bool] = []
    for i, (o, n) in enumerate(zip(old_rows, new_rows)):
        shifted = any(nk_[j] == ok_[i] for j in range(len(nk_)) if j != i) \
            or any(ok_[j] == nk_[i] for j in range(len(ok_)) if j != i)
        if o is None or n is None or shifted:
            out.append(False)
        elif on[i] and on[i] == nn[i]:
            out.append(True)
        elif code_of(o) and code_of(o) == code_of(n):
            moved = (nn[i] and any(on[j] == nn[i] for j in range(len(on)) if j != i)) \
                or (on[i] and any(nn[j] == on[i] for j in range(len(nn)) if j != i))
            out.append(not moved)
        else:
            out.append(False)
    return out


def _waste_bind(ctx, i: int) -> dict:
    """Привязка записи ручного ввода к позиции ctx.wastes[i] (ЗП-7, OBJUI6-7;
    контракт — insight.waste_position / _user_rec_for_position):
    {"name": наименование}, если у позиций этого кода оно одно такое (не
    ломается при удалении и добавлении позиций); иначе {"pos": номер позиции
    внутри кода[, "name"]}. Позиции нет — {}."""
    from ecodoc.core.waste_agg import norm_fkko
    from ecodoc.intake import insight
    try:
        pos, name = insight.waste_position(ctx, i)
    except Exception:
        return {}
    if pos is None:
        return {}
    rows = list(getattr(ctx, "wastes", None) or [])
    code = norm_fkko(getattr(rows[i], "fkko_code", "") or "")
    key = insight._pos_name(name)
    same = [w for w in rows if w is not None and norm_fkko(getattr(w, "fkko_code", "") or "") == code
            and insight._pos_name(getattr(w, "name", "")) == key]
    if key and len(same) == 1:
        return {"name": name}
    return {"pos": pos, **({"name": name} if key else {})}


def _waste_rec_bound(rec) -> bool:
    """Запись источника привязана к позиции (поля "pos" / "name")."""
    return isinstance(rec, dict) and (rec.get("pos") not in (None, "") or bool(str(rec.get("name") or "").strip()))


def _move_waste_provenance(prev, ctx, places: list | None = None) -> int:
    """Число позиций отхода то же (ЗП-7, М6-52): у позиции, которой во
    вкладке ОТХОДЫ поправили код ФККО (наименование, место внутри кода),
    записи источника её полей provenance[«wastes[fkko=<код>].<поле>»]
    переходят под новый код (иначе масса из документа под новым кодом была
    бы без источника, а запись под старым — сиротой):
      • запись с привязкой к позиции (pos / name) — к той позиции, к которой
        относилась (insight._user_rec_for_position), с новым номером и
        наименованием;
      • запись без привязки (общая у позиций кода) — копия под каждый новый
        код позиций, ушедших со старого; старая снимается, когда позиций
        старого кода не осталось. Запись ручного ввода (by user /
        user-accepted) со значением ("value") — копия только к ушедшей
        позиции, у которой поле (до или после правки) равно этому
        значению, с привязкой к ней
        (_waste_bind): правка одного кода не даёт позиции чужого «введено
        пользователем» (волна ЗП-9, OBJUI7-2); не равно ни у одной — не
        копируется;
      • записи ИИ provenance.ai_values «отход <код>.<поле>» (масса, которую
        ИИ взял из документа, — карточка «масса из акта от ИИ» ищет их по
        коду позиции) — копия с полем под новым кодом и пометкой code_was
        (прежний код), если её значение равно полю ушедшей позиции; старая
        снимается, когда у позиций старого кода такого значения поля не
        осталось (волна ЗП-9, H-8: иначе сомнение пропадало молча).
    Переносится только по местам, где позиция та же (places — из
    _waste_same_places; не задано — считается здесь): место, где перечень
    сдвинулся (одну позицию удалили, другую добавили), записи чужой позиции
    не получает (ревью ЗП-7). Запись под новым кодом уже есть — не
    затирается. → число перенесённых (записи источника и записи ИИ)."""
    from ecodoc.core.waste_agg import norm_fkko
    from ecodoc.intake import insight
    from ecodoc.intake.candidates import parse_key
    from ecodoc.intake.crosscheck import PROV_BY_USER, PROV_BY_USER_ACCEPTED
    prov = ctx.provenance if isinstance(getattr(ctx, "provenance", None), dict) else None
    old_rows = list(getattr(prev, "wastes", None) or [])
    new_rows = list(getattr(ctx, "wastes", None) or [])
    if not prov or len(old_rows) != len(new_rows):
        return 0
    if places is None or len(places) != len(new_rows):
        places = _waste_same_places(old_rows, new_rows)
    if not any(places):
        return 0

    def code_of(w) -> str:
        return norm_fkko(getattr(w, "fkko_code", "") or "") if w is not None else ""

    olds = [(code_of(o), *insight.waste_position(prev, i)) for i, o in enumerate(old_rows)]
    news = [(code_of(n), *insight.waste_position(ctx, i)) for i, n in enumerate(new_rows)]
    if olds == news:
        return 0
    codes_now = {c for c, _p, _n in news if c}
    gone_to: dict[str, list[str]] = {}               # старый код → новые коды ушедших позиций
    gone_at: dict[str, list[int]] = {}               # старый код → места ушедших позиций
    for k, ((co, _po, _no), (cn, _pn, _nn)) in enumerate(zip(olds, news)):
        if places[k] and co and cn and co != cn:
            gone_at.setdefault(co, []).append(k)
            if cn not in gone_to.setdefault(co, []):
                gone_to[co].append(cn)

    def same_value(v, w) -> bool:
        """Значение записи равно значению поля позиции: числа — как числа,
        прочее — текстом без регистра и лишних пробелов."""
        if _fix_same(v, w):
            return True
        a, b = " ".join(str(v or "").split()).lower(), " ".join(str(w or "").split()).lower()
        return bool(a) and a == b
    puts: list[tuple[str, str, dict]] = []           # (прежний ключ, новый ключ, запись)
    same: list[tuple[str, dict]] = []                # тот же ключ, новая привязка
    pops: set[str] = set()
    for key, rec in list(prov.items()):
        if not (isinstance(rec, dict) and str(key).startswith("wastes[")):
            continue
        try:
            coll, sel, attr = parse_key(str(key))
        except Exception:
            continue
        co = norm_fkko(sel.get("fkko", "")) if coll == "wastes" else ""
        if not co or not attr:
            continue
        if _waste_rec_bound(rec):
            i = next((j for j, (c, p, n) in enumerate(olds)
                      if c == co and insight._user_rec_for_position(rec, p, n)), None)
            if i is None or not places[i] or not news[i][0] or news[i] == olds[i]:
                continue                             # позиция удалена / место сдвинулось — запись на месте
            cn, pn, nn = news[i]
            new = dict(rec)
            if rec.get("pos") not in (None, ""):
                new["pos"] = pn
            if str(rec.get("name") or "").strip():
                new["name"] = nn
            new_key = f"wastes[fkko={cn}].{attr}"
            if new_key == key:
                same.append((key, new))
            else:
                pops.add(key)
                puts.append((key, new_key, new))
        elif gone_to.get(co):
            if rec.get("by") in (PROV_BY_USER, PROV_BY_USER_ACCEPTED) \
                    and str(rec.get("value") if rec.get("value") is not None else "").strip():
                # ручной ввод со значением — только к позиции с тем же значением
                hit: dict[str, list[int]] = {}
                for k in gone_at.get(co, ()):
                    if same_value(rec.get("value"), getattr(old_rows[k], attr, None)) \
                            or same_value(rec.get("value"), getattr(new_rows[k], attr, None)):
                        hit.setdefault(news[k][0], []).append(k)
                for cn, ks in hit.items():
                    new = dict(rec)
                    if len(ks) == 1:
                        new.update(_waste_bind(ctx, ks[0]))
                    puts.append((key, f"wastes[fkko={cn}].{attr}", new))
            else:
                for cn in gone_to[co]:
                    puts.append((key, f"wastes[fkko={cn}].{attr}", dict(rec)))
            if co not in codes_now:
                pops.add(key)
    saved = {k: prov.pop(k) for k in pops if k in prov}
    for key, new in same:
        prov[key] = new
    moved, done = 0, set()
    for src, new_key, new in puts:
        if new_key in prov:
            continue                                 # запись под новым кодом уже есть — не затирается
        prov[new_key] = new
        done.add(src)
        moved += 1
    for key, rec in saved.items():                  # не перенеслась — остаётся на месте
        if key not in done and key not in prov:
            prov[key] = rec
    return moved + _move_waste_ai_values(prov, gone_at, old_rows, new_rows, news)


def _move_waste_ai_values(prov: dict, gone_at: dict, old_rows: list, new_rows: list, news: list) -> int:
    """Записи ИИ provenance.ai_values «отход <код>.<поле>» за позициями,
    ушедшими со старого кода (_move_waste_provenance; волна ЗП-9, H-8):
    запись, значение которой равно полю ушедшей позиции (до правки), —
    копия под новый код (field «отход <новый код>.<поле>», code_was —
    прежний код); старая снимается, когда ни у одной позиции старого кода
    (после правки) поле не равно её значению. Такая же запись под новым
    кодом уже есть — не дублируется. gone_at — {старый код: места ушедших
    позиций}; news — [(код, номер внутри кода, наименование)] позиций после
    правки. → число скопированных."""
    from ecodoc.core.waste_agg import norm_fkko
    from ecodoc.intake.insight import _AI_WASTE_FIELD
    vals = prov.get("ai_values")
    if not (isinstance(vals, list) and gone_at):
        return 0

    def code_of(w) -> str:
        return norm_fkko(getattr(w, "fkko_code", "") or "") if w is not None else ""

    def ident(r) -> tuple:
        m = _AI_WASTE_FIELD.match(str(r.get("field") or ""))
        code, attr = (norm_fkko(m.group(1)), m.group(2).lower()) if m else ("", "")
        d = _fix_dec(r.get("value"))
        return code, attr, (str(d.normalize()) if d is not None else ""), str(r.get("src") or "").strip()

    have = {ident(r) for r in vals if isinstance(r, dict)}
    out: list = []
    added = 0
    for r in vals:
        if not isinstance(r, dict):
            out.append(r)
            continue
        m = _AI_WASTE_FIELD.match(str(r.get("field") or ""))
        co, attr = (norm_fkko(m.group(1)), m.group(2).lower()) if m else ("", "")
        val = _fix_dec(r.get("value"))
        ks = [k for k in gone_at.get(co, ()) if val and _fix_same(val, getattr(old_rows[k], attr, None))]
        if not ks:
            out.append(r)
            continue
        if any(code_of(w) == co and _fix_same(getattr(w, attr, None), val) for w in new_rows):
            out.append(r)                            # у позиции старого кода то же значение — запись и её
        for cn in dict.fromkeys(news[k][0] for k in ks):
            new = dict(r)
            new["field"] = f"отход {cn}.{attr}"
            new["code_was"] = co
            if ident(new) in have:
                continue
            have.add(ident(new))
            out.append(new)
            added += 1
    prov["ai_values"] = out
    return added


def _org_evidence_answer(out: dict, res: dict | None) -> None:
    """Итог записи сведений сверки реквизитов (workspace.record_org_evidence)
    — в ответ окну: org_evidence {recorded, confirmed, conflicts, cleared} и
    предупреждения «<поле>: значение <v> расходится с …» (ПЛ-228)."""
    if not res:
        return
    brief = {k: res.get(k) for k in ("recorded", "confirmed", "conflicts", "cleared") if res.get(k)}
    if res.get("error"):
        brief["error"] = res["error"]
    if not brief:
        return
    out["org_evidence"] = brief
    from ecodoc.core.org_guard import LABELS
    warn = [f"{LABELS.get(c.get('field'), c.get('field'))} {c.get('value')}: {c.get('note')} — "
            f"введённое значение не подтверждено документом (сверка реквизитов)"
            for c in res.get("conflicts") or []]
    if warn:
        out.setdefault("warnings", []).extend(warn)


# ключи extra.water, которые пишет окно (вкладка СБРОСЫ); всё прочее в
# extra.water — сведения разборщика ООС (parsers/oos_water.FIELDS, evidence,
# src) и незнакомые ключи: окно их не меняет (ПЛ-54, P5-26а)
WATER_UI_KEYS = ("intake", "discharge", "recycled_volume", "used_own")
_WATER_LABELS = {"supply": "водоснабжение", "recycled": "оборотная система",
                 "wheel_wash": "мойка колёс", "wheel_wash_note": "марка мойки колёс",
                 "sanitary": "бытовые стоки", "storm": "ливневые стоки",
                 "discharge_to_water_bodies": "сброс в водные объекты",
                 "intake_from_water_bodies": "забор из водных объектов",
                 "evidence": "листы и цитаты источника", "src": "документ-источник"}


def _keep_water_from_disk(prev, ctx, drop=None) -> list[str]:
    """Страховка сохранения (ПЛ-54): ключи extra.water, которые есть в базе на
    диске (prev) и которых нет в присланной базе (ctx), кроме ключей окна
    (WATER_UI_KEYS) и тех, что окно удалило намеренно (drop — body.water_drop,
    например объём в прежнем ключе recycled, переехавший в recycled_volume),
    возвращаются из базы на диске. Так страница старой версии в кэше браузера
    (foldWater заменял extra.water целиком) сведения ООС не сотрёт. Возвращает
    имена возвращённых ключей ([] — возвращать нечего)."""
    old = (getattr(prev, "extra", None) or {}).get("water") if prev is not None else None
    if not isinstance(old, dict) or not old:
        return []
    if not isinstance(ctx.extra, dict):
        ctx.extra = {}
    new = ctx.extra.get("water")
    if not isinstance(new, dict):
        new = {}
    dropped = {str(k) for k in (drop or []) if isinstance(k, str)} \
        if isinstance(drop, (list, tuple)) else set()
    back = [k for k in old
            if k not in WATER_UI_KEYS and k not in new and k not in dropped]
    if not back:
        return []
    for k in back:
        new[k] = old[k]
    ctx.extra["water"] = new
    return back


def _water_kept_note(keys: list[str]) -> str:
    names = ", ".join(_WATER_LABELS.get(k, k) for k in keys)
    return (f"Сведения о воде из ООС ({names}) в присланных данных отсутствовали — "
            f"оставлены из базы на диске. Вероятно, открыта страница программы "
            f"прежней версии: обновите её (Ctrl+F5).")


def _decode_to_tmp(files: list[dict], tmpdir: Path) -> list[str]:
    paths = []
    for i, f in enumerate(files):
        name = Path(str(f["name"]).replace("\\", "/")).name  # только имя
        if not name or name in (".", ".."):
            name = f"файл_{i + 1}"
        # каждый файл в свой подкаталог: при загрузке «папки целиком»
        # одноимённые файлы из разных подпапок не должны затирать друг друга
        sub = tmpdir / str(i)
        sub.mkdir(exist_ok=True)
        p = sub / name
        p.write_bytes(base64.b64decode(f["b64"]))
        paths.append(str(p))
    return paths


def _save_report(org: str, site: str, report: str) -> None:
    """Отчёт приёма на диск.

    Большая папка грузится частями, и все отчёты за сеанс дописываются в ОДИН
    файл: при метке времени до минуты части затирали друг друга, и список
    непрочитанных файлов терялся."""
    from datetime import datetime
    rep_dir = workspace.site_dir(org, site) / "attachments"
    rep_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now()
    path = rep_dir / f"приём_{now:%Y-%m-%d}.txt"
    head = f"\n\n{'=' * 60}\n[{now:%H:%M:%S}] партия\n{'=' * 60}\n"
    with path.open("a", encoding="utf-8") as f:
        f.write(head + report)


def api_intake(params, body):
    """Небольшой пакет файлов: сохранить + сразу проанализировать."""
    import shutil

    from ecodoc.intake import intake
    # второй приём той же площадки — отказ до раскладки файлов (ПЛ-55)
    busy = _refuse_if_busy(body["org"], body["site"])
    if busy:
        return busy
    tmpdir = Path(tempfile.mkdtemp(prefix="ecodoc_upload_"))
    try:
        paths = _decode_to_tmp(body.get("files", []), tmpdir)
        report = intake.run(paths, org=body["org"], site=body["site"],
                            use_ai=bool(body.get("ai")),
                            scope=body.get("scope", "all"))
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    _save_report(body["org"], body["site"], report)
    return {"report": report}


def _upload_result(body, names, log):
    """Квитанции для проверки следующего запроса анализа на той же площадке."""
    from ecodoc.intake import intake
    org, site = body["org"], body["site"]
    rows, _, _ = intake._load_registry(workspace.site_dir(org, site) / "attachments")
    selected = set(names)
    receipts = {r["file"]: r["sha1"] for r in rows if r.get("file") in selected}
    return {"stored": names, "log": log,
            "upload": {"org": org, "site": site, "receipts": receipts}}


def api_intake_upload(params, body):
    """Партия файлов большой папки: только сохранить в attachments."""
    import shutil

    from ecodoc.intake import intake
    tmpdir = Path(tempfile.mkdtemp(prefix="ecodoc_upload_"))
    try:
        paths = _decode_to_tmp(body.get("files", []), tmpdir)
        names, log = intake.store(paths, body["org"], body["site"],
                                  batch=str(body.get("batch") or ""))
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    return _upload_result(body, names, log)


def api_intake_run(params, body):
    """Анализ ранее сохранённых файлов (после всех партий).

    names — имена файлов в приёме или sha1 документов (analyze_stored);
    ПЛ-203 (Х-63): «↻ Переразобрать» передаёт sha1 документа строки
    (body.sha1 или sha1 в names) — под одним именем бывают разные документы,
    по имени разбирался бы последний принятый."""
    from ecodoc.intake import intake
    if intake.is_busy(body["org"], body["site"]):
        return {"error": "Приём по этой площадке уже идёт — дождитесь окончания.",
                "busy": True}
    names = [str(n) for n in (body.get("names") or []) if str(n or "").strip()]
    sha = _body_sha1(body)
    if sha is None:
        return {"error": "неверный идентификатор документа (sha1)"}
    if sha and sha not in names:
        names.append(sha)
    upload = body.get("upload")
    check = {}
    if upload is not None:
        if (not isinstance(upload, dict) or upload.get("org") != body["org"]
                or upload.get("site") != body["site"] or not isinstance(upload.get("receipts"), dict)):
            return {"error": "Загрузка принадлежит другой площадке. Анализ не начат."}
        check["receipts"] = upload["receipts"]
    struct: dict = {}
    report = intake.analyze_stored(names,
                                   body["org"], body["site"],
                                   use_ai=bool(body.get("ai")),
                                   scope=body.get("scope", "all"),
                                   struct=struct, **check)
    _save_report(body["org"], body["site"], report)
    return {"report": report, "sections": struct}


def api_models_refresh(params, body):
    """Обновить список моделей OpenRouter вручную (Сервис → Выбор ИИ)."""
    from ecodoc.ai import detect
    res = detect.refresh_openrouter_models(timeout=int(body.get("timeout") or 15))
    STARTUP_NOTES["models"] = res
    return res


def api_ai_autopick(params, body):
    """Кнопка «Автовыбор по результатам проверки»: взять свежие результаты
    (или проверить заново), применить лучшую и подтвердить."""
    from ecodoc.ai import health
    from ecodoc.ai import registry as _reg
    from ecodoc.ai.config import load_config, save_config
    results = health.fresh() if not body.get("recheck") else []
    if not results:
        results = health.check_all(_reg.all_specs())
    cfg = health.apply_best(results)
    working = health.ranked_working(results)
    note = _ai_note(cfg, results, f"выбрана оптимальная: {cfg.provider}/{cfg.model} "
                    f"(рабочих моделей {len(working)} из {len(results)})", False)
    STARTUP_NOTES["ai"] = note
    # автовыбор по кнопке — снова «авто» (галочку не трогаем)
    c2 = load_config()
    det = c2.detected if isinstance(c2.detected, dict) else {}
    det["picked_by"] = "health"
    c2.detected = det
    save_config(c2)
    return note


def _body_sha1(body) -> str | None:
    """sha1 документа из запроса окна (body.sha1, для совместимости body.sha):
    '' — не передан; None — передан, но это не sha1 (40 шестнадцатеричных)."""
    sha = str(body.get("sha1") or body.get("sha") or "").strip().lower()
    if not sha:
        return ""
    return sha if re.fullmatch(r"[0-9a-f]{40}", sha) else None


def api_intake_forget(params, body):
    """Удалить файл из приёма вместе с тем, что из него взято (ЗАГРУЗКА).

    ПЛ-203 (Х-63): под одним именем бывают разные документы — окно передаёт
    sha1 документа строки (body.sha1), удаляется только он (intake.forget по
    sha1, зона B9 ПЛ-204); имя — для совместимости: без sha1 и с несколькими
    документами под именем forget отказывает с перечнем ambiguous (окно
    предлагает выбрать документ). sha1 без имени — имя из реестра источников."""
    from ecodoc.intake import intake, sources
    org, site = body["org"], body["site"]
    if intake.is_busy(org, site):
        return {"error": "Идёт приём по этой площадке — дождитесь окончания.", "busy": True}
    sha = _body_sha1(body)
    if sha is None:
        return {"error": "неверный идентификатор документа (sha1) — ничего не удалено"}
    name = Path(str(body.get("file") or "").replace("\\", "/")).name
    if sha and not name:
        name = str((sources.doc_by_sha(workspace.site_dir(org, site), sha) or {}).get("file") or "")
    if not name:
        return {"error": "не указан файл"}
    return intake.forget(org, site, name, sha1=sha or None)


def api_intake_unexclude(params, body):
    """Снять исключение с документа (после «удалить файл»), чтобы его можно
    было загрузить заново."""
    from ecodoc.intake import sources
    sha = str(body.get("sha") or "").lower()
    if not _SHA_RE.match(sha):
        return {"error": "неверный идентификатор документа"}
    ok = sources.unexclude(workspace.site_dir(body["org"], body["site"]), sha)
    return {"ok": ok}


def _get_form(code: str):
    registry.load_all()
    try:
        return registry.get(code)
    except KeyError:
        raise ValueError(f"Неизвестная форма: {code}")


def api_validate(params, body):
    cls = _get_form(body["form"])
    ctx = workspace.load_context(body["org"], body["site"])
    issues = cls(ctx).validate()
    return {"issues": [{"level": i.level, "field": i.field, "message": i.message}
                       for i in issues]}


def api_validate_all(params, body):
    """Проверить контекст сразу под все реализованные формы."""
    registry.load_all()
    ctx = workspace.load_context(body["org"], body["site"])
    out = {}
    for code, cls in registry.all_reports().items():
        if not getattr(cls, "implemented", True):
            continue
        issues = cls(ctx).validate()
        out[code] = [{"level": i.level, "field": i.field, "message": i.message}
                     for i in issues]
    return {"results": out}


def _inside(target: Path, root: Path) -> bool:
    try:
        target.relative_to(root)      # строго внутри (префикс-трюки не проходят)
        return True
    except ValueError:
        return False


def _keep_previous(out_dir: Path, stem: str, out: dict) -> None:
    """Отложить прежнюю версию документа вместо молчаливой перезаписи.

    Готовую форму часто дорабатывают руками в Excel; повторная генерация
    затирала её без следа. Прежний файл переименовывается с меткой времени.

    Имя файла формы зависит от статуса: генератор сам ставит ЧЕРНОВИК_
    (реквизиты не подтверждены — 2-ТП (воздух), ПЭК) и НЕ_ТРЕБУЕТСЯ_ (форма
    объекту не нужна — 2-ТП (воздух); остальным формам — api_generate через
    _mark_form_not_required). Прежняя версия ЛЮБОГО варианта имени
    откладывается в «<вариант>_до-<время>»: раньше искался только «<stem>.*» —
    «НЕ_ТРЕБУЕТСЯ_…» и «ЧЕРНОВИК_…» перезаписывались без копии, а после смены
    применимости или исправления реквизитов рядом со свежим файлом оставался
    устаревший с другим префиксом (Х-42)."""
    from datetime import datetime
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    olds = [(prefix, ext, out_dir / f"{prefix}{stem}{ext}") for prefix in _status_prefixes(stem)
            for ext in (".xlsx", ".xml", ".pdf")]
    olds = [(prefix, ext, p) for prefix, ext, p in olds if p.exists()]
    # ПЛ-73 (P9-19 п. 3): сначала — не занят ли ХОТЬ ОДИН прежний файл
    # (переименование файла в самого себя у открытого в Excel / Word без
    # общего доступа падает сразу, WinError 32). Раньше откладывались те, что
    # свободны (xml уже «_до-…»), а занятый xlsx давал сырой PermissionError
    # после ожидания — половина комплекта. Занят — ничего не трогаем
    for _prefix, _ext, old in olds:
        try:
            os.rename(old, old)
        except OSError as e:
            out["busy"] = _busy_file_text(e) or _busy_file_phrase(old)
            out["busy_file"] = old.name
            return
    saved = []
    for prefix, ext, old in olds:
        try:
            keep = out_dir / f"{prefix}{stem}_до-{stamp}{ext}"
            n = 2
            while keep.exists():
                # две генерации в одну секунду — прежняя копия не затирается
                keep = out_dir / f"{prefix}{stem}_до-{stamp}-{n}{ext}"
                n += 1
            old.replace(keep)
            saved.append(keep.name)
        except OSError as e:
            # заняли между проверкой и переносом — человеческим языком
            out["busy"] = _busy_file_text(e) or _busy_file_phrase(old)
            out["busy_file"] = old.name
    if saved:
        out["kept"] = saved


def _busy_file_phrase(path) -> str:
    """Фраза о занятом файле (ПЛ-73, P9-19): имя, что сделать, папка."""
    p = Path(str(path))
    return (f"Файл {p.name} открыт в другой программе (Word, Excel, просмотр PDF) или занят "
            f"синхронизацией OneDrive — закройте его и повторите. Папка: {p.parent}")


def _busy_file_text(e: BaseException) -> str:
    """Одна точка сообщений о занятом файле (ПЛ-73, P9-19; ПЛ-57, P9-24 п. 5).
    BusyFileError (core/atomic: база / настройки не записаны после повторов)
    — его собственный текст (без «Errno»); PermissionError или OSError с
    winerror 5 / 32 / 33 и непустым именем файла — _busy_file_phrase
    («Файл <имя> открыт в другой программе (Word, Excel, просмотр PDF) или
    занят синхронизацией OneDrive — закройте его и повторите. Папка: …»);
    иначе пусто (ошибка идёт прежним общим путём)."""
    try:
        from ecodoc.core.atomic import BusyFileError
    except ImportError:                      # pragma: no cover
        BusyFileError = None                 # noqa: N806
    if BusyFileError is not None and isinstance(e, BusyFileError):
        return str(e)
    if not isinstance(e, OSError):
        return ""
    name = getattr(e, "filename", None)
    if not name:
        return ""
    if not (isinstance(e, PermissionError) or getattr(e, "winerror", None) in (5, 32, 33)):
        return ""
    return _busy_file_phrase(name)


def _status_prefixes(stem: str) -> list[str]:
    """Префиксы статуса, с которыми файл формы «<stem>» мог выйти: без
    префикса, ЧЕРНОВИК_, НЕ_ТРЕБУЕТСЯ_, НЕ_ТРЕБУЕТСЯ_ЧЕРНОВИК_ (порядок —
    как у генераторов и drop_stale_not_required). Префикс, с которого stem
    уже начинается (имя без года «ЧЕРНОВИК_<форма>_год-не-указан»), не
    повторяется."""
    out: list[str] = []
    draft = stem.startswith(DRAFT_FILE_PREFIX)
    for prefix in ("", DRAFT_FILE_PREFIX, NOT_REQUIRED_PREFIX,
                   NOT_REQUIRED_PREFIX + DRAFT_FILE_PREFIX):
        if draft and prefix.endswith(DRAFT_FILE_PREFIX):
            prefix = prefix[:-len(DRAFT_FILE_PREFIX)]
        if prefix not in out:
            out.append(prefix)
    return out


def _mark_form_not_required(out: dict, warn: str) -> None:
    """Форма отчётности объекту не нужна (core/applicability: applicable is
    False) — штамп и префикс НЕ_ТРЕБУЕТСЯ_ на ВСЕ её файлы (XML и печатная
    форма; правило волны: штамп и префикс на все файлы документа — как у
    документов «Разработки», api_devdoc → mark_not_required_all). Раньше
    префикс ставила только 2-ТП (воздух) сама, а отчёт ПЭК объекта IV
    категории, 2-ТП (водхоз) без водопользования, декларация о плате по
    объектам IV категории и отменённая отчётность III категории выходили
    «pek_2026.xml» — как готовые к подаче (Х-42). Файл, которому генератор
    префикс уже поставил (2-ТП (воздух): и свой штамп с итогом выбросов),
    не трогается — штамп сервера переписал бы его текст. Занятый файл
    (Excel, OneDrive) остаётся без префикса — не молча, в warnings."""
    for key in ("xml", "print"):
        p = out.get(key)
        if not p:
            continue
        path = Path(str(p))
        if path.name.startswith(NOT_REQUIRED_PREFIX) or not path.is_file():
            continue
        stamp_not_required(path, warn)
        new = mark_not_required(path)
        out[key] = new
        if not Path(new).name.startswith(NOT_REQUIRED_PREFIX):
            out.setdefault("warnings", []).append(
                f"файл {path.name} не переименован в {NOT_REQUIRED_PREFIX}{path.name} — он "
                f"открыт в другой программе или занят OneDrive; форма объекту не нужна, "
                f"закройте файл и сформируйте заново")


def _render_issues(report) -> list[dict]:
    """Предупреждения, возникшие при самом рендере формы (report.
    render_issues — журнал учёта отходов: бланк из «Формы», состав отхода,
    не напечатанный в графу 7 прил. 1), в виде out['issues'] {level, field,
    message}; у формы без render_issues — []. Общий помощник окна
    (api_generate) и командной строки (cli._cmd_generate), В-049."""
    out: list[dict] = []
    for i in getattr(report, "render_issues", None) or []:
        msg = str(getattr(i, "message", "") or "").strip()
        if msg:
            out.append({"level": str(getattr(i, "level", "") or "warning"),
                        "field": str(getattr(i, "field", "") or ""), "message": msg})
    return out


def _add_issues(out: dict, extra: list[dict]) -> None:
    """Дописать замечания extra в out['issues'] без повторов."""
    if not extra:
        return
    have = out.setdefault("issues", [])
    seen = {(i.get("level"), i.get("field"), i.get("message")) for i in have if isinstance(i, dict)}
    for i in extra:
        k = (i.get("level"), i.get("field"), i.get("message"))
        if k not in seen:
            seen.add(k)
            have.append(i)


def render_issues_unique(report) -> list[dict]:
    """Замечания самого рендера формы (_render_issues) без повторов по
    (level, field, message) — одна выдача для окна (api_generate), командной
    строки (cli._cmd_generate) и пакета к подаче (submit/package.
    build_package): код ФККО, записанный в базе двумя записями, давал в
    командной строке одну и ту же строку дважды, а пакет замечаний рендера не
    читал совсем (волна ЗП-9, GEN7-5, М7-50)."""
    out: dict = {}
    _add_issues(out, _render_issues(report))
    return out.get("issues", [])


def _review_output(out: dict, *, errors=False) -> dict:
    """Готовность к проверке отделена от оформления файлов и применимости."""
    from ecodoc.submit.package import _is_draft_name
    files = _answer_paths(out)
    if out.get("error"):
        return out
    if out.get("applicable") is False or any(p.name.startswith(NOT_REQUIRED_PREFIX) for p in files):
        state, text = "not_required", "Не требуется для выбранного объекта. Не подавайте эти файлы."
    elif errors or out.get("draft") or any(_is_draft_name(p) for p in files):
        state, text = "draft", "Есть черновики. Проверьте причины перед утверждением и подачей."
    elif out.get("gaps"):
        state = "review"
        text = f"Требуется проверка. Нерешённых вопросов — {len(out['gaps'])}. Сверьте их до утверждения."
    elif ("applicable" in out and out["applicable"] is None) or out.get("applicability"):
        state, text = "review", "Уточните применимость документа к объекту."
    elif out.get("issues") or out.get("pdf_error"):
        state, text = "review", "Файлы сформированы с замечаниями. Проверьте результат."
    else:
        state, text = "generated", "Файлы сформированы. Сверьте их перед использованием."
    out["review"] = {"state": state, "message": text}
    return out


def api_generate(params, body):
    cls = _get_form(body["form"])
    ctx = workspace.load_context(body["org"], body["site"])
    report = cls(ctx)
    # применимость формы к объекту — в КАЖДОМ ответе, включая каркас, ошибки
    # и ЧЕРНОВИК без года (объект А: 2-ТП (воздух) вышел черновиком,
    # и ответ ничего не говорил о применимости): «applicability» — текст
    # предупреждения («не требуется» / «не определена», как показывает GUI),
    # «applicable» + «applicability_reason» — решение и основание всегда
    from ecodoc.core import applicability
    app = applicability.check(ctx, body["form"])
    out = {"applicable": app["applicable"], "applicability_reason": app["reason"],
           "applicability_norm": app["norm"]}
    warn = applicability.warning_for(ctx, body["form"])
    if warn:
        out["applicability"] = warn
    if not getattr(report, "implemented", True):
        out["error"] = f"Форма «{report.title}» — каркас, генерация недоступна."
        return out
    issues = report.validate()
    errors = [i for i in issues if i.level == "error"]
    out["issues"] = [{"level": i.level, "field": i.field, "message": i.message}
                     for i in issues]
    from ecodoc.calendar.engine import deadline_note
    # ctx — для документа «на год вперёд» (декларация о сточных водах: год
    # декларации, а не отчётный год базы; ЗП-8, зона OO)
    note = deadline_note(body["form"], ctx.period.year, ctx=ctx)
    if note:
        out["deadline"] = note
    if errors and not body.get("force"):
        out["error"] = "Есть ошибки — исправьте данные или включите «принудительно»."
        return out
    out_dir = workspace.results_dir(body["org"], body["site"])
    # без отчётного года документ сдать нельзя: помечаем его черновиком, а не
    # выпускаем молча с «XXXX» в имени и нулевым годом внутри
    year = ctx.period.year
    stem = (f"{body['form']}_{year}" if year
            else f"ЧЕРНОВИК_{body['form']}_год-не-указан")
    if not year:
        out["draft"] = ("Отчётный год не указан — выпущен ЧЕРНОВИК. Заполните "
                        "год во вкладке ОТЧЁТНОСТЬ и сгенерируйте заново.")
    elif errors:
        stem = DRAFT_FILE_PREFIX + stem
        out["draft"] = "Принудительный выпуск с ошибками проверки. Не подавайте эти файлы."
    _keep_previous(out_dir, stem, out)
    if out.get("busy"):
        # ПЛ-73 (P9-19 п. 3): прежний файл открыт в другой программе — сразу
        # ответ человеческим языком, без рендера (раньше — сырой
        # PermissionError после ожидания и половина комплекта)
        out["error"] = out["busy"]
        return out
    if getattr(report, "has_xml", True):
        out["xml"] = str(report.render_xml(out_dir / f"{stem}.xml"))
    else:
        out["xml_note"] = "форма не выгружается в ЛКПП — только печатная форма"
    try:
        print_path = report.render_print(out_dir / f"{stem}.xlsx")
        out["print"] = str(print_path)
    except NotImplementedError:
        print_path = None
    # предупреждения самого рендера (журнал учёта отходов: бланк, состав,
    # не напечатанный в графу 7 прил. 1, — В-049, умолчание «не печатать,
    # пометка» подтверждено 26.11.2026): validate() их знать не может — в
    # out['issues'] после рендера, иначе пользователь видел пустую графу без причины
    _add_issues(out, render_issues_unique(report))
    if app["applicable"] is False:
        # форма объекту не нужна — штамп и НЕ_ТРЕБУЕТСЯ_ на XML и печатную
        # форму до PDF: PDF из печатной формы получает и штамп, и префикс (Х-42)
        _mark_form_not_required(out, warn)
        if print_path is not None:
            print_path = Path(out["print"])
    if print_path is not None and body.get("pdf"):
        from ecodoc.render import pdf as render_pdf
        try:
            pdf_path, how = render_pdf.convert_using(print_path)
            out["pdf"] = str(pdf_path)
            if how == render_pdf.METHOD_SNAPSHOT:
                # нет Office 2007+ и LibreOffice — PDF без оформления формы (ПЛ-31, P8-53)
                out["pdf_note"] = render_pdf.snapshot_note(print_path)
        except RuntimeError as e:
            out["pdf_error"] = str(e)
        except NotImplementedError:
            pass
    from ecodoc.submit import package
    files = {k: out[k] for k in ("print", "xml") if out.get(k)}
    reasons = package.draft_reasons(report, files, year=year)
    if reasons:
        out.setdefault("draft", " · ".join(reasons))
        out["draft_reasons"] = reasons
    dest = package._package_destination(body["form"], files, "unverified", issued=True)
    out["destination"] = {k: dest.get(k) for k in ("where", "xml_label", "xml_import")}
    return _review_output(out, errors=bool(errors))


def api_submit(params, body):
    """Собрать пакет к подаче в ЛКПП: XML + печать + МЧД + ЧЕКЛИСТ.md.

    Применимость формы к объекту — как в api_generate, в каждом ответе
    (applicable, applicability_reason, applicability_norm; «applicability» —
    текст предупреждения). Форма объекту не нужна (applicable is False):
    без «принудительно» пакет не собирается (blocked); с ним — файлы пакета
    получают штамп и НЕ_ТРЕБУЕТСЯ_ (_mark_form_not_required), а ЧЕКЛИСТ —
    строку «не подавайте» в начале. Раньше «Пакет к подаче» для ПЭК объекта
    IV категории собирал «<ИНН>_pek_2026\\pek_2026.xml» — как готовый к
    подаче в ЛКПП, хотя «Сформировать» ту же форму уже помечал (ревью Х-42)."""
    cls = _get_form(body["form"])
    ctx = workspace.load_context(body["org"], body["site"])
    report = cls(ctx)
    return submit_form(report, ctx, body["form"],
                       lambda: workspace.results_dir(body["org"], body["site"]),
                       force=bool(body.get("force")))


def submit_form(report, ctx, form: str, out_dir, force: bool = False) -> dict:
    """Пакет к подаче одной формы с проверкой применимости — общий для окна
    (api_submit) и командной строки (cli submit; Х-94 п. 1: CLI собирал пакет
    без проверки применимости). out_dir — папка результатов или функция,
    которая её даёт (папка не создаётся, если пакет не собирается). Ответ —
    как у api_submit."""
    from ecodoc.core import applicability
    from ecodoc.submit import build_package
    app = applicability.check(ctx, form)
    head = {"applicable": app["applicable"], "applicability_reason": app["reason"],
            "applicability_norm": app["norm"]}
    warn = applicability.warning_for(ctx, form)
    if warn:
        head["applicability"] = warn
    if not getattr(report, "implemented", True):
        return {**head, "error": f"Форма «{report.title}» — каркас, подача недоступна."}
    if app["applicable"] is False and not force:
        issues = report.validate()
        return {**head, "dir": "", "files": {}, "checklist": "",
                "issues": [{"level": i.level, "field": i.field, "message": i.message}
                           for i in issues],
                "errors": sum(1 for i in issues if i.level == "error"),
                "blocked": True,
                "note": (f"Пакет не собран: форма объекту не нужна — {app['reason']} "
                         f"({app['norm']}). Если это не так — исправьте данные объекта; "
                         f"собрать всё равно — «принудительно»: файлы получат префикс "
                         f"{NOT_REQUIRED_PREFIX} и штамп «не требуется».")}
    out_dir = out_dir() if callable(out_dir) else Path(out_dir)
    res = build_package(report, out_dir, force=force)
    out = {**head, "dir": str(res["dir"])}
    files = {k: str(v) for k, v in res["files"].items()}
    if app["applicable"] is False and files:
        marked = dict(files)
        _mark_form_not_required(marked, warn)
        out["warnings"] = marked.pop("warnings", [])
        files = marked
    _drop_package_variants(files, out)
    if res.get("checklist"):
        _checklist_applicability(Path(str(res["checklist"])), app["applicable"], warn,
                                 {Path(str(v)).name: Path(files[k]).name
                                  for k, v in res["files"].items() if k in files})
    out.update({
        "files": files,
        "checklist": str(res["checklist"]),
        "issues": [{"level": i.level, "field": i.field, "message": i.message}
                   for i in res["issues"]],
        "errors": len(res["errors"]),
        "blocked": bool(res.get("blocked")),
        "note": res.get("note", ""),
        # куда и как подаётся форма ({where, xml_import, lkpp, next}) — по нему
        # GUI пишет итоговую строку вместо «можно загружать в ЛКПП» для всех
        # форм (ЗП-1, зона SUB)
        "destination": res.get("destination") or {},
        # П4-16 (волна ЗП-5): пакет из ЧЕРНОВИК_-файлов — не «готов к подаче»:
        # окно и CLI пишут «⛔ пакет — ЧЕРНОВИК: не подавайте…» вместо «✅»
        "draft": bool(res.get("draft")),
        "draft_reasons": list(res.get("draft_reasons") or []),
    })
    if app["applicable"] is False and out["draft"] and out["destination"].get("draft"):
        # форма объекту не нужна (собрана принудительно) и ещё черновик: итог
        # CLI/окна — «не нужна — не подавайте; кроме того, черновик: …», а не
        # «устраните и соберите пакет заново» (F:GEN-4 (б), как в ЧЕКЛИСТ.md)
        from ecodoc.submit.package import draft_next
        out["destination"] = {**out["destination"],
                              "next": draft_next(out["draft_reasons"], not_required=True)}
    if not out.get("warnings"):
        out.pop("warnings", None)
    return out


def _drop_package_variants(files: dict, out: dict) -> None:
    """В папке пакета к подаче — только файлы текущей сборки формы. Пакет
    собирается в одну и ту же папку «<ИНН>_<форма>_<год>» и всегда
    перезаписывался без копии; но файл с другим префиксом статуса (прошлая
    сборка, когда форма была не нужна, — «НЕ_ТРЕБУЕТСЯ_pek_2026.xml», или
    наоборот «2tp-air_2026.xml» рядом с нынешним «НЕ_ТРЕБУЕТСЯ_…») оставался
    рядом и выглядел частью пакета. Он удаляется (как перезапись того же
    имени), удалённые — в out["removed_stale"]; занятый — в warnings."""
    removed: list[str] = []
    for value in files.values():
        p = Path(str(value))
        core = p.name
        for pre in (NOT_REQUIRED_PREFIX, DRAFT_FILE_PREFIX):
            if core.startswith(pre):
                core = core[len(pre):]
        for pre in _status_prefixes(core):
            stale = p.with_name(pre + core)
            if stale == p or not stale.is_file():
                continue
            try:
                stale.unlink()
                removed.append(stale.name)
            except OSError:
                out.setdefault("warnings", []).append(
                    f"файл прошлой сборки пакета {stale.name} не удалён — он открыт в другой "
                    f"программе или занят OneDrive; закройте и удалите его вручную, в пакет "
                    f"он не входит")
    if removed:
        out["removed_stale"] = removed


def _checklist_applicability(path: Path, decided, warn: str, renamed: dict) -> None:
    """ЧЕКЛИСТ.md пакета: имена файлов — после переименования в
    НЕ_ТРЕБУЕТСЯ_ (чек-лист пишется до него), а сразу под заголовком —
    применимость: «не подавайте», если форма объекту не нужна, или
    «применимость не определена — проверьте до подачи». Форма не нужна, а
    файлы ещё и черновик (ПЭК объекта IV категории без кода — П4-R4): блок
    черновика не зовёт «устраните и соберите пакет заново» — «Кроме того,
    файлы выпущены черновиком», причины — справкой
    (package.checklist_not_required_draft, F:GEN-4 (б))."""
    if not warn and not any(a != b for a, b in renamed.items()):
        return
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return
    for old, new in renamed.items():
        if old != new:
            text = text.replace(f"`{old}`", f"`{new}`")
    if warn:
        if decided is False:
            from ecodoc.submit.package import checklist_not_required_draft
            text = checklist_not_required_draft(text)
            line = (f"**⛔ ФОРМА ОБЪЕКТУ НЕ НУЖНА — НЕ ПОДАВАЙТЕ.** {warn[:1].upper()}{warn[1:]}. "
                    f"Пакет собран принудительно: файлы помечены префиксом "
                    f"{NOT_REQUIRED_PREFIX}, печатная форма — штампом «ВНИМАНИЕ».\n")
        else:
            line = (f"**⚠ {warn[:1].upper()}{warn[1:]}** — проверьте, нужна ли форма "
                    f"объекту, до подачи.\n")
        head, sep, rest = text.partition("\n")
        text = head + sep + "\n" + line + (rest if sep else "")
    try:
        path.write_text(text, encoding="utf-8")
    except OSError:
        pass


def api_settings(params, body):
    """Настройки хранения: папка результатов (локальная для этой машины)."""
    if body.get("results_dir"):
        p = Path(body["results_dir"]).expanduser()
        try:
            p.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            return {"error": f"Не удалось создать папку: {e}"}
        workspace.set_results_root(str(p))
    return {"results": str(workspace.results_root()),
            "workspace": str(workspace.root().resolve())}


def api_storage(params, body):
    """Где держать базу: общая (OneDrive) или только на этом компьютере."""
    mode = (body or {}).get("mode")
    if mode:
        try:
            res = workspace.set_storage_mode(mode)
        except Exception as e:
            return {"error": str(e)[:300]}
        return {**res, "results": str(workspace.results_root())}
    return {"mode": workspace.storage_mode(),
            "root": str(workspace.root().resolve()),
            "results": str(workspace.results_root()),
            "onedrive": bool(workspace._onedrive())}


def api_cleanup(params, body):
    """Освободить место в базе: удалить out и старые исходники attachments."""
    res = workspace.cleanup_base(days=int(body.get("days", 7)))
    mb = res["freed"] / (1024 * 1024)
    # Х-133 (передача зоны NUM): исходники, оставленные приёмом для комплектов
    # паспортов, чистка не удаляет — окно говорит об этом (note)
    return {"freed_mb": round(mb, 1), "files": res["files"],
            "kept_lab": res.get("kept_lab", 0), "note": res.get("note", "")}


def api_waste_summary(params, body):
    """Сводная таблица по отходам из справок-актов (форма «Справки-2025»)."""
    from ecodoc.core.waste_summary import build_xlsx
    ctx = workspace.load_context(body["org"], body["site"])
    if not ctx.waste_acts:
        return {"error": "Справок-актов нет — заполните таблицу «Справки-акты» "
                         "в Данных или загрузите справки в Приёме."}
    out_dir = workspace.results_dir(body["org"], body["site"])
    year = ctx.period.year or ""
    path = build_xlsx(ctx, out_dir / f"сводная_отходы_{year or 'все_годы'}.xlsx")
    return {"path": str(path), "acts": len(ctx.waste_acts)}


def api_audit_data(params, body):
    """Разбор данных площадки: что мусор, что спорно, где дубли (не меняет)."""
    from ecodoc.core import sanitize
    src = body if (body or {}).get("org") else params
    ctx = workspace.load_context(src["org"], src["site"])
    return sanitize.audit_context(ctx)


def api_clean_data(params, body):
    """Убрать мусор из данных площадки. Перед правкой — резервная копия."""
    import shutil
    from datetime import datetime

    from ecodoc.core import sanitize, site_lock
    org, site = body["org"], body["site"]
    # идёт приём — отказ до резервной копии и до очистки (ПЛ-55)
    busy = _refuse_if_busy(org, site)
    if busy:
        return busy
    with site_lock.update(org, site):       # прочитал — изменил — записал
        ctx = workspace.load_context(org, site)
        path = workspace.site_dir(org, site) / "context.json"
        backup = ""
        if path.exists():                       # данные эколога — сначала копия
            stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
            bak = path.with_name(f"context.до-очистки-{stamp}.json")
            shutil.copy2(path, bak)
            backup = str(bak)
        only = str(body.get("only") or "")
        if only == "passports":
            # кнопка «Убрать не из паспортов» во вкладке ОТХОДЫ — трогаем только
            # паспорта, остальное (вещества/отходы/акты) не пересматриваем
            from ecodoc.core import sanitize_records as recs
            rep = {"removed_passports": recs.clean_passports(
                ctx, drop_bad_source=body.get("drop_bad", True),
                drop_dupes=body.get("drop_dupes", True))}
        else:
            # Х-101 (ЗП-2): база, принятая до ЗП-1, без записей источника масс
            # (ctx.provenance) — ОЧИСТКА считала массу выброса из проектного
            # документа (вещества 1061, 0322 объекта А) «введённой вручную» и
            # оставляла её в декларации о плате и 2-ТП (воздух). Как приём
            # (intake: после auto_apply) — дописываем источник по принятым
            # кандидатам хранилища площадки; ручной ввод не трогается
            from ecodoc.intake import candidates, crosscheck
            try:
                backfilled = crosscheck.backfill_provenance(
                    ctx, candidates.Store(workspace.site_dir(org, site)))
                backfill_error = ""
            except Exception as e:                # дозапись не рушит очистку
                backfilled, backfill_error = 0, str(e)[:200]
            rep = sanitize.clean_context(
                ctx,
                drop_bad=body.get("drop_bad", True),
                drop_dupes=body.get("drop_dupes", True),
                drop_empty=bool(body.get("drop_empty")))
            rep["provenance_backfilled"] = backfilled
            if backfill_error:
                rep["provenance_backfill_error"] = backfill_error
            # ревью Х-101: масса, не равная принятому кандидату (0322 = 9 т/год
            # у объекта А при 0,0000009 листа N), ОЧИСТКОЙ не убирается —
            # окно называет её отдельно («сверьте массу»), а не среди сомнений
            rep["mass_checks"] = _mass_checks(ctx)
        workspace.save_context(org, site, ctx)
    rep["backup"] = backup
    rep["left"] = {"pollutants": len(ctx.pollutants), "wastes": len(ctx.wastes)}
    return rep


def _mass_checks(ctx) -> list:
    """Вещества воздуха, чья масса (т/год) в базе НЕ равна значению принятого
    кандидата (sanitize_sources.MASS_ORIGIN_MISMATCH: пометку расхождения
    ставит crosscheck.backfill_provenance, либо у записи источника другое
    значение). Кто записал число, неизвестно — ОЧИСТКА массу не трогает и
    вещество остаётся в декларации о плате и 2-ТП (воздух); окно называет
    такие массы отдельной строкой «сверьте массу» (ревью Х-101, ЗП-2:
    объект А, 0322 = 9 т/год при кандидате 0,0000009 листа N —
    сомнение было лишь в mass_doubts, окно его не показывало). Текст причины
    — тот же, что у сомнения пересчёта (окно по нему не повторяет сомнение).
    → [{"code", "label", "value", "candidate", "src", "page", "reason"}]"""
    from ecodoc.core import num
    from ecodoc.core import sanitize_sources as ss
    from ecodoc.core.models import Medium
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    auto = extra.get("air_mass_auto") if isinstance(extra.get("air_mass_auto"), dict) else {}
    out, seen = [], set()
    for p in ctx.pollutants:
        code = ss.norm_code(p.code)
        if p.medium != Medium.AIR or not code or code in seen:
            continue
        seen.add(code)                        # как пересчёт: первая запись кода
        if p.mass_norm is None or str(p.mass_norm).strip() == "":
            continue
        try:
            origin, rec = ss.mass_origin(ctx, code, p.mass_norm, auto, name=p.name)
        except Exception:
            continue
        if origin != ss.MASS_ORIGIN_MISMATCH:
            continue
        rec = rec if isinstance(rec, dict) else {}
        cand = ss.record_value_mismatch(rec, p.mass_norm)
        value = num.plain(p.mass_norm)
        text = getattr(ss, "_mismatch_text", None)
        try:
            reason = text(p.mass_norm, rec) if text else ""
        except Exception:
            reason = ""
        if not reason:
            reason = (f"в базе {value} т/год, а принятый кандидат — {cand} т/год "
                      f"({rec.get('src') or 'файл не записан'}"
                      + (f", лист {rec.get('page')}" if rec.get("page") else "")
                      + "): сверьте массу с листом документа")
        out.append({"code": code, "label": f"{code} {p.name or ''}".strip()[:80], "value": value,
                    "candidate": cand, "src": str(rec.get("src") or ""),
                    "page": int(rec.get("page") or 0) if str(rec.get("page") or "0").isdigit() else 0,
                    "reason": reason})
    return out


def api_disk_usage(params, body):
    """Сколько места занимает база и что именно в ней лежит."""
    root = workspace.root()
    if not root.exists():
        return {"total_mb": 0, "rows": []}

    def size_of(p: Path) -> int:
        if p.is_file():
            return p.stat().st_size
        return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())

    rows, total = [], 0
    for org_d in sorted(root.iterdir()):
        if not org_d.is_dir() or org_d.name.startswith("."):
            continue
        for site_d in sorted(org_d.iterdir()):
            if not site_d.is_dir() or not (site_d / "context.json").exists():
                continue
            att = site_d / "attachments"
            pages = site_d / "pages"
            # дежурные копии базы (ПЛ-56, base_backup «копии») — отдельной
            # графой: «Освободить место» их не трогает, в «данные» не входят
            from ecodoc.core.base_backup import BACKUP_DIR
            bak = site_d / BACKUP_DIR
            src = size_of(att) if att.is_dir() else 0
            pg = size_of(pages) if pages.is_dir() else 0
            bk = size_of(bak) if bak.is_dir() else 0
            data = size_of(site_d) - src - pg - bk
            files = sum(1 for f in att.rglob("*") if f.is_file()) if att.is_dir() else 0
            total += src + pg + data + bk
            rows.append({"org": org_d.name, "site": site_d.name,
                         "sources_mb": round(src / 1048576, 1),
                         "sources_files": files,
                         "pages_mb": round(pg / 1048576, 1),
                         "data_mb": round(data / 1048576, 1),
                         "backups_mb": round(bk / 1048576, 1),
                         "backups": sum(1 for d in bak.iterdir() if d.is_dir())
                         if bak.is_dir() else 0})
    trash = root / ".корзина"
    trash_mb = round(size_of(trash) / 1048576, 1) if trash.is_dir() else 0
    return {"total_mb": round(total / 1048576, 1), "rows": rows,
            "trash_mb": trash_mb, "root": str(root)}


def api_waste_table(params, body):
    """«Табличка по отходам» (т/м³ по классам) — по бланку пользователя."""
    from ecodoc.core.waste_table import build_xlsx, rows
    ctx = workspace.load_context(body["org"], body["site"])
    data = rows(ctx)
    if not data:
        return {"error": "Перечень отходов пуст — загрузите справки-акты или "
                         "заполните вкладку «ОТХОДЫ»."}
    out_dir = workspace.results_dir(body["org"], body["site"])
    year = ctx.period.year or ""
    path = build_xlsx(ctx, out_dir / f"табличка_отходы_{year or 'все_годы'}.xlsx")
    no_rho = sum(1 for r in data if r["mass"] and not r["density"])
    return {"path": str(path), "rows": len(data), "no_density": no_rho}


def api_missing(params, body):
    """Чего не хватает по формам — для чек-листов модулей."""
    from ecodoc.intake import requirements
    src = body if (body or {}).get("org") else params
    ctx = workspace.load_context(src["org"], src["site"])
    out = {}
    for form in requirements.REQUIREMENTS:
        missing, docs_hint = requirements.check(ctx, form)
        out[form] = {"missing": missing, "docs": docs_hint}
    return {"forms": out}


def api_calendar(params, body):
    """Календарь сроков площадки на год. Дни до срока — от «сегодня»
    программы (refdata.today(): одно на программу, тесты его закрепляют;
    волна ЗП-9, SEAM-1). Запись-право (status_hint «info» —
    Obligation.optional: подача по желанию заявителя, например корректировка
    категории объекта НВОС) — статус «info» с пометкой «право, не
    обязанность»: прошедший срок у неё не просрочка (волна ЗП-9, М8-26)."""
    from ecodoc.calendar import engine
    from ecodoc.core import refdata
    ctx = workspace.load_context(params["org"], params["site"])
    year = int(params.get("year") or 0) or \
        (ctx.period.year + 1 if ctx.period.year else 0)
    if not year:
        return {"error": "Укажите год (или заполните period.year в данных)."}
    periodic, possession = engine.build_calendar(ctx, year)
    today = refdata.today()
    optional_note = getattr(engine, "OPTIONAL_NOTE", "право, не обязанность")
    rows = []
    for e in periodic:
        days = (e.due - today).days
        optional = getattr(e, "status_hint", "") == "info"
        if e.done:
            status = "done"
        elif e.status_hint == "check":
            status = "check"
        elif optional:
            status = "info"                          # право: срок прошёл — не просрочка
        else:
            status = ("overdue" if days < 0 else "soon" if days <= 30 else "ok")
        row = {"date": e.due.strftime("%d.%m.%Y"), "title": e.title,
               "where": e.where, "coverage": e.coverage, "code": e.code,
               "days": days, "status": status, "done": e.done,
               "period": (e.due_norm or e.due).isoformat()}
        if optional:
            row["optional"] = True
            row["note"] = optional_note
            row["title"] = f"{e.title} ({optional_note})"   # как в консоли, ics и xlsx
        if e.due_norm and e.due_norm != e.due:
            row["moved_from"] = e.due_norm.strftime("%d.%m")
        rows.append(row)
    docs = [{"title": e.title, "where": e.where, "basis": e.basis}
            for e in possession]
    out = {"rows": rows, "docs": docs, "year": year,
           "text": engine.render_console(ctx, year)}
    if params.get("ics"):
        out["ics"] = engine.export_ics_text(ctx, year)
    return out


def api_mark_submitted(params, body):
    """Отметить обязанность как сданную (или снять отметку)."""
    from ecodoc.core import site_lock
    org, site = body["org"], body["site"]
    code, year = str(body.get("code") or ""), int(body.get("year") or 0)
    if not code or not year:
        return {"error": "не указаны форма и год"}
    busy = _refuse_if_busy(org, site)          # идёт приём — отказ (ПЛ-55)
    if busy:
        return busy
    with site_lock.update(org, site):          # прочитал — изменил — записал
        ctx = workspace.load_context(org, site)
        from ecodoc.calendar.engine import submission_key
        try:
            key = submission_key(code, year, str(body.get("period") or ""))
        except ValueError as exc:
            return {"error": str(exc)}
        marks = ctx.extra.setdefault("submitted", {})
        note = str(body.get("note") or "").strip()
        if note:
            marks[key] = note
        else:
            marks.pop(key, None)
        workspace.save_context(org, site, ctx)
    return {"ok": True, "marks": marks}


def api_reference(params, body):
    """Справочники для автоподстановки: вещества и частые отходы."""
    from ecodoc.core.refdata import common_wastes, substances
    return {"substances": substances(), "wastes": common_wastes()}


def _year_suffix(ctx) -> str:
    """«_2025» или пусто — чтобы в имени файла не болтался хвост «_»."""
    return f"_{ctx.period.year}" if ctx.period.year else ""


def api_devdoc(params, body):
    """Документ разработки + предупреждение о применимости к объекту."""
    out = _api_devdoc(params, body)
    try:
        from ecodoc.core import applicability
        kind = str(body.get("kind") or "")
        ctx = workspace.load_context(body["org"], body["site"])
        warn = applicability.warning_for(ctx, kind)
        not_required = applicability.check(ctx, kind)["applicable"] is False
        if kind == "oos" and not not_required:
            # dex-вердикт В4: раздел ООС уже есть в исходниках площадки —
            # генерировать его «не требуется» твёрдо, а не «не определено»
            st = _oos_status(ctx, workspace.site_dir(body["org"], body["site"]))
            if st.get("has_oos_section"):
                warn = ("для этого объекта документ не требуется: раздел ООС уже загружен "
                        f"в исходниках ({st.get('file') or 'ООС'}) — программа делает по нему "
                        "паспорта и отчётность, а не новый раздел (ПП РФ № 87); если вы готовите "
                        "ООС на новый проект — не обращайте внимания на это предупреждение")
                not_required = True
            elif st.get("section_check"):
                # раздел ООС в исходниках есть, но про другой объект/этап
                # (волна A, М10): штамп «не требуется» не ставится, причина — в подсказке
                warn = ((warn + "; ") if warn else "") + (
                    f"раздел ООС в исходниках ({st.get('file') or 'ООС'}) — {st['section_check']}; "
                    "штамп «не требуется» не ставится")
        if warn and isinstance(out, dict):
            out["applicability"] = warn
            if not_required:
                mark_not_required_all(out, warn)
        if isinstance(out, dict) and not not_required and not out.get("error"):
            # документ снова требуется (категория/данные изменились) — копия
            # «НЕ_ТРЕБУЕТСЯ_…» прошлого запуска рядом со свежим файлом устарела
            # (ЗА-56: после III → II в папке лежали оба комплекта ПНООЛР)
            drop_stale_not_required(out)
    except Exception:
        pass
    return _review_output(out) if isinstance(out, dict) else out


def _answer_paths(out: dict) -> list[Path]:
    """Файлы ответа генератора: path (файл) / docx / xlsx / print / xml / order
    и files (абсолютные пути или имена относительно папки path / папки файла)."""
    seen: list[Path] = []
    path = out.get("path")
    base = None
    if path:
        p = Path(str(path))
        if p.is_dir():
            base = p
        else:
            base = p.parent
            seen.append(p)
    for key in ("docx", "xlsx", "print", "xml", "order"):
        if out.get(key):
            seen.append(Path(str(out[key])))
    for f in out.get("files") or []:
        fp = Path(str(f))
        if not fp.is_absolute() and base is not None:
            fp = base / fp
        seen.append(fp)
    uniq: list[Path] = []
    for p in seen:
        if p.is_file() and p not in uniq:
            uniq.append(p)
    return uniq


def drop_stale_not_required(out: dict) -> list[str]:
    """Убрать «НЕ_ТРЕБУЕТСЯ_<имя>» (и «НЕ_ТРЕБУЕТСЯ_ЧЕРНОВИК_<имя>») рядом с
    только что выпущенным без штампа документом: это копия прошлого запуска,
    когда документ объекту был не нужен (ЗА-56). Удалённые — в
    out["removed_stale"]; занятый файл (открыт в Word, OneDrive) не молчит —
    предупреждение в out["warnings"]. Возвращает имена удалённых."""
    removed: list[str] = []
    for p in _answer_paths(out):
        if p.name.startswith(NOT_REQUIRED_PREFIX):
            continue
        core = p.name[len(DRAFT_FILE_PREFIX):] if p.name.startswith(DRAFT_FILE_PREFIX) else p.name
        for stale in (p.with_name(NOT_REQUIRED_PREFIX + core),
                      p.with_name(NOT_REQUIRED_PREFIX + DRAFT_FILE_PREFIX + core)):
            if stale == p or not stale.is_file():
                continue
            try:
                stale.unlink()
                removed.append(stale.name)
            except OSError:
                out.setdefault("warnings", []).append(
                    f"устаревший файл {stale.name} (документ тогда был не нужен) не удалён — "
                    f"он открыт в другой программе или занят OneDrive; закройте и удалите его вручную")
    if removed:
        out["removed_stale"] = removed
    return removed


NOT_REQUIRED_PREFIX = "НЕ_ТРЕБУЕТСЯ_"
DRAFT_FILE_PREFIX = "ЧЕРНОВИК_"


def _rel_answer_name(new: Path, base: Path, orig: str) -> str:
    """Имя файла в ответе после переименования: голое имя остаётся голым,
    путь с подпапкой («черновики/ЧЕРНОВИК_Паспорт_…») — с подпапкой."""
    if len(Path(orig).parts) <= 1:
        return new.name
    try:
        return new.relative_to(base).as_posix()
    except ValueError:
        return new.name


def _remap_answer_lists(out: dict, renamed: dict) -> None:
    """Списки-описания файлов ответа (ready/drafts/kits: {file|pdf|docx}) —
    на новые имена после переименования, чтобы не указывали мимо."""
    if not renamed:
        return
    for key in ("ready", "drafts", "kits"):
        rows = out.get(key)
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            for fk in ("file", "pdf", "docx"):
                if row.get(fk) in renamed:
                    row[fk] = renamed[row[fk]]


def mark_not_required_all(out: dict, warn: str) -> None:
    """Штамп и префикс — всем файлам ответа: одиночный документ (path) или
    папка с файлами (path + files, как у паспортов и ПНООЛР). Имена в files
    с подпапкой («черновики/…») подпапку сохраняют (раньше оставалось только
    имя, и путь path/имя вёл мимо файла)."""
    path = out.get("path")
    files = out.get("files")
    if isinstance(files, list) and path and Path(str(path)).is_dir():
        base = Path(str(path))
        new_names, renamed = [], {}
        for name in files:
            fp = base / str(name)
            stamp_not_required(fp, warn)
            new = _rel_answer_name(Path(mark_not_required(fp)), base, str(name))
            renamed[str(name)] = new
            new_names.append(new)
        out["files"] = new_names
        _remap_answer_lists(out, renamed)
        return
    # path — файл; files (если есть) — его приложения путями или именами
    # (ПНООЛР: docx + расчётная часть xlsx; ревью Opus В8 / ревизия 28.10 В9:
    # xlsx оставался без НЕ_ТРЕБУЕТСЯ_, а files — со старыми путями). Штамп
    # внутрь — .docx первой строкой, .xlsx первым листом «ВНИМАНИЕ»
    # (stamp_not_required, ЗА-53), префикс — каждому файлу; один и тот же
    # файл под разными ключами переименовывается один раз
    renamed: dict[str, str] = {}

    def _mark(p) -> str:
        key = str(Path(str(p)))
        if key not in renamed:
            stamp_not_required(p, warn)
            renamed[key] = mark_not_required(p)
        return renamed[key]

    if path:
        out["path"] = _mark(path)
    for key in ("docx", "xlsx", "print", "xml", "order"):
        if out.get(key):
            out[key] = _mark(out[key])
    if isinstance(files, list):
        base = Path(str(path)).parent if path else None
        new_files = []
        for f in files:
            fp = Path(str(f))
            relative = not fp.is_absolute() and base is not None
            if relative:
                fp = base / fp
            new = _mark(fp)
            # имя — именем, путь с подпапкой — относительным, абсолютный — абсолютным
            new_files.append(_rel_answer_name(Path(new), base, str(f)) if relative else new)
        out["files"] = new_files


def mark_not_required(path) -> str:
    """Префикс НЕ_ТРЕБУЕТСЯ_ в имени файла (dex-вердикт В4: документ должен
    говорить сам за себя и в списке файлов, и внутри). Папки не трогаем."""
    if not path:
        return str(path or "")
    p = Path(str(path))
    if not p.is_file() or p.name.startswith("НЕ_ТРЕБУЕТСЯ_"):
        return str(p)
    dst = p.with_name("НЕ_ТРЕБУЕТСЯ_" + p.name)
    try:
        if dst.exists():
            dst.unlink()
        p.rename(dst)
        return str(dst)
    except OSError:
        return str(p)


STAMP_HEAD = "ВНИМАНИЕ: "
STAMP_SHEET = "ВНИМАНИЕ"          # первый лист книги .xlsx со штампом «не требуется»


def _stamp_text(warn: str) -> str:
    warn = str(warn or "").strip()
    return STAMP_HEAD + warn[:1].upper() + warn[1:]


def _is_stamp(text) -> bool:
    t = str(text or "").strip()
    return t.startswith(STAMP_HEAD.strip()) and "не требуется" in t.lower()


def stamp_not_required(path, warn: str) -> bool:
    """Предупреждение, что документ объекту не нужен, — внутри самого файла
    (прогон объектов: ПНООЛР/ДВОС/ПЛАРН для стройплощадки III категории выходили без
    единого слова; ответ API эколог в файле не видит, а имя с префиксом
    НЕ_ТРЕБУЕТСЯ_ теряется при копировании и переименовании).

    .docx — первой строкой тела (перед таблицей-титулом тоже); .xlsx — первым
    листом «ВНИМАНИЕ», он открывается первым (вставка строк в чужой лист
    ломала бы объединения и формулы; ЗА-53). Повторный вызов второй штамп не
    ставит (ЗА-57): уже стоящий обновляется, если причина изменилась; штамп,
    который генератор поставил сам («ВНИМАНИЕ: … не требуется» в первых
    строках первого листа — ПНООЛР), не дублируется."""
    if not path or not str(warn or "").strip():
        return False
    low = str(path).lower()
    if low.endswith(".docx"):
        return _stamp_docx(path, _stamp_text(warn))
    if low.endswith(".xlsx"):
        return _stamp_xlsx(path, _stamp_text(warn))
    return False


def _stamp_docx(path, text: str) -> bool:
    try:
        import docx as _docx
        from docx.shared import RGBColor
        d = _docx.Document(str(path))
        body = d.element.body
        first = body[0] if len(body) else None
        if first is not None and first.tag.endswith("}p") and _is_stamp("".join(first.itertext())):
            if "".join(first.itertext()).strip() == text:
                return True                          # уже стоит тот же
            body.remove(first)                       # причина изменилась — заменить
        # в самое начало тела — и перед таблицей-титулом тоже
        para = d.add_paragraph("")
        body.insert(0, para._p)
        run = para.add_run(text)
        run.bold = True
        run.font.color.rgb = RGBColor(0xC0, 0x00, 0x00)
        d.save(str(path))
        return True
    except Exception:
        return False


def _stamp_xlsx(path, text: str) -> bool:
    try:
        import openpyxl
        from openpyxl.styles import Alignment, Font
        wb = openpyxl.load_workbook(str(path))
    except Exception:
        return False                                # не книга Excel / занята
    try:
        first = wb.worksheets[0]
        if first.title == STAMP_SHEET:
            if first["A1"].value == text:
                return True
            first["A1"].value = text
            wb.save(str(path))
            return True
        for row in first.iter_rows(min_row=1, max_row=3, max_col=4, values_only=True):
            if any(_is_stamp(v) for v in row if isinstance(v, str)):
                return True                         # генератор поставил штамп сам
        ws = wb.create_sheet(STAMP_SHEET, 0)
        ws["A1"] = text
        ws["A1"].font = Font(bold=True, color="C00000", size=12)
        ws["A1"].alignment = Alignment(wrap_text=True, vertical="top")
        ws["A3"] = "Сам документ — на следующих листах книги."
        ws.column_dimensions["A"].width = 110
        ws.row_dimensions[1].height = 16 * (len(text) // 95 + 1) + 4
        # открывается первым и один (несколько выделенных листов Excel
        # открыл бы группой — правка ушла бы во все листы)
        for s in wb.worksheets:
            s.sheet_view.tabSelected = False
        ws.sheet_view.tabSelected = True
        wb.active = 0
        wb.save(str(path))
        return True
    except Exception:
        return False


# ── этап 2 в «Разработке»: паспорта, V класс, комплект, состав, класс (В7) ──

def _rel_to(p, base: Path) -> str:
    """Путь файла относительно папки ответа: «Паспорт_….docx» или
    «черновики/ЧЕРНОВИК_Паспорт_….docx» (с подпапкой — иначе путь
    «папка/имя» в интерфейсе ведёт мимо файла)."""
    try:
        return Path(p).resolve().relative_to(Path(base).resolve()).as_posix()
    except (ValueError, OSError):
        return Path(p).name


def _code_from_name(p, marker: str) -> str:
    """Код ФККО из имени файла «[ЧЕРНОВИК_]<marker><код>.docx» (цифры)."""
    from ecodoc.core.waste_agg import norm_fkko
    stem = Path(p).stem
    return norm_fkko(stem.split(marker, 1)[1] if marker in stem else stem)


def _waste_label(code: str, name: str = "") -> dict:
    from ecodoc.core import fkko as _fkko
    return {"fkko": code, "fkko_fmt": _fkko.fmt(code) if code else "без кода", "name": name or ""}


def _counts_summary(ready: int, drafts: int, extra: str = "") -> str:
    """«сформировано N, черновиков M» — черновики в счёт «сформировано» не
    идут (СР-ПАСП № 11)."""
    return f"сформировано {ready}, черновиков {drafts}" + (f", {extra}" if extra else "")


def _passports_answer(ctx, folder: Path, made: list) -> dict:
    """Ответ «паспорта»: папка, files относительно неё (черновики — с
    подпапкой «черновики/»), готовые и черновики с причиной по каждому коду
    (waste_passport.draft_reason — та же, что в имени файла и отметке в
    теле), отходы, на которые паспорт не выпускается (другая стадия), и
    счётчик «сформировано N, черновиков M». Сведения берутся до
    remember_details — как их видела генерация."""
    from ecodoc.development import waste_passport as wp
    ready_p, draft_p = wp.drafts([Path(p) for p in made])
    index = wp.passport_index(ctx)

    def row(p: Path, draft: bool) -> dict:
        code = _code_from_name(p, "Паспорт_")
        w, d = index.get(code, (None, {}))
        r = {"file": _rel_to(p, folder), **_waste_label(code, w.name if w is not None else "")}
        if d.get("_lab_no"):
            r["protocol"] = str(d["_lab_no"])
        if draft:
            r["draft_reason"] = wp.draft_reason(d) if d else "причина не определена — см. «Чего не хватает»"
        return r

    ready = [row(p, False) for p in ready_p]
    drafts = [row(p, True) for p in draft_p]
    from ecodoc.core.waste_agg import norm_fkko
    skipped = [{**_waste_label(norm_fkko(w.fkko_code), w.name), "reason": skip}
               for w, _h, skip in wp.passport_targets(ctx) if skip]
    extra = f"не выпускаются {len(skipped)} (отходы другой стадии)" if skipped else ""
    return {"path": str(folder), "files": [r["file"] for r in ready + drafts],
            "ready": ready, "drafts": drafts, "skipped": skipped,
            "counts": {"ready": len(ready), "drafts": len(drafts), "skipped": len(skipped)},
            "summary": _counts_summary(len(ready), len(drafts), extra)}


def _devdoc_passports(ctx, out_dir: Path, org: str, site: str) -> dict:
    """Паспорта отходов I–IV класса (kind «waste-passport»): готовые — в
    «паспорта», черновики — в «паспорта/черновики» (не в счёт). После
    генерации использованные сведения пишутся в базу (remember_details):
    расчёт класса и справки состава видят паспорта; сбой записи не глушит
    пробелы о молчаливых умолчаниях оформления (ЗА-60) и виден в warnings."""
    from ecodoc.development import waste_passport
    # идёт приём — отказ до генерации: сведения паспортов в базу не записать (ПЛ-55)
    busy = _refuse_if_busy(org, site)
    if busy:
        return busy
    folder = out_dir / "паспорта"
    made = waste_passport.generate(ctx, folder)
    if not made:
        targets = waste_passport.passport_targets(ctx)
        if not targets:
            return {"error": "Нет отходов I–IV класса — паспорта не требуются (для отходов "
                             "V класса — справка о подтверждении V класса).",
                    "counts": {"ready": 0, "drafts": 0, "skipped": 0}}
        ans = _passports_answer(ctx, folder, [])
        return {"error": "Паспорта не выпущены: все отходы I–IV класса в перечне ООС только "
                         "другой стадии и без протокола состава (см. список «не выпускаются»).",
                "skipped": ans["skipped"], "counts": ans["counts"],
                "gaps": waste_passport.gaps(ctx)}
    out = _passports_answer(ctx, folder, made)
    warnings: list[str] = []
    remembered = False
    # использованные сведения (состав в %, происхождение, адрес) — в базу:
    # расчёт класса и справки состава видят сгенерированные паспорта.
    # ПЛ-55 (P9-23): генерация идёт долго, база за это время могла измениться
    # (правка в окне, приём) — под коротким замком площадки база ПЕРЕЧИТЫВАЕТСЯ
    # и в неё пишется только remember_details, а не ctx, загруженный до
    # генерации (иначе он затёр бы сделанное за это время)
    from ecodoc.core import site_lock
    base = ctx
    try:
        with site_lock.update(org, site):
            base = workspace.load_context(org, site) if (org and site) else ctx
            waste_passport.remember_details(base)
            remembered = True
            try:
                # ключ агрегатного состояния в waste_details: старый кириллический
                # → aggregate_state (ТАБЛ §7.5, план О11), старый читается
                from ecodoc.development import waste_composition
                waste_composition.migrate_aggregate_state(base)
                workspace.save_context(org, site, base)
            except Exception as e:
                warnings.append(f"база площадки не сохранена ({type(e).__name__}: {e}) — сведения "
                                f"паспортов останутся до следующей генерации; закройте другие окна "
                                f"с этой площадкой и повторите")
    except Exception as e:
        if not remembered:
            base = ctx
            warnings.append(f"сведения паспортов не записаны в базу ({type(e).__name__}: {e}) — "
                            f"расчёт класса и справки состава их не увидят; повторите генерацию")
    ctx = base
    gaps = waste_passport.gaps(ctx)
    if not remembered:
        # без записи «чем выбраны» (passport_form_used / passport_approval_used)
        # gaps() пробелов об умолчаниях не даёт — ставим их по самим настройкам
        gaps += [g for g in waste_passport.settings_gaps(ctx.extra) if g not in gaps]
    out["gaps"] = gaps
    kits = _kit_pdfs(folder)
    if kits:
        # комплекты PDF собраны по прежним паспортам — рядом с новыми .docx
        # они устарели (комплект собирается заново своей кнопкой)
        warnings.append(f"{_KITS_STALE} ({len(kits)}: "
                        + ", ".join(p.name for p in kits[:6]) + ("…" if len(kits) > 6 else "")
                        + ") — они собраны по прежним паспортам; соберите комплект заново")
    if warnings:
        out["warnings"] = warnings
    return out


_KITS_STALE = "в папке остались комплекты PDF прежнего запуска"


def _kit_pdfs(folder: Path) -> list[Path]:
    """Комплекты PDF в папке паспортов («Паспорт_<код>.pdf» — так их
    называет render/passport_bundle: имя паспорта с расширением .pdf)."""
    try:
        return sorted(p for p in Path(folder).glob("Паспорт_*.pdf") if p.is_file())
    except OSError:
        return []


def _v_class_answer(ctx, folder: Path, made: list) -> dict:
    """Ответ «V класс»: готовые справки, черновики (без номера протокола
    биотестирования / протокол другого лица — то же условие, что у
    префикса ЧЕРНОВИК_ в generate_v_class) и отходы V класса без справки
    (нет протокола биотестирования / «оказывает» токсическое действие)."""
    from ecodoc.core.waste_agg import norm_fkko
    from ecodoc.development import waste_passport as wp
    by_code: dict[str, tuple] = {}
    for w in ctx.wastes:
        try:
            if int(w.hazard_class) != 5:
                continue
        except (TypeError, ValueError):
            continue
        by_code.setdefault(norm_fkko(w.fkko_code), (w, wp.biotest_record_for(ctx, w)))
    ready, drafts, made_codes = [], [], set()
    for p in made:
        p = Path(p)
        code = _code_from_name(p, wp.V_CLASS_PREFIX)
        made_codes.add(code)
        w, bio = by_code.get(code, (None, None))
        bio = bio or {}
        r = {"file": _rel_to(p, folder), **_waste_label(code, w.name if w is not None else "")}
        if bio.get("number"):
            r["protocol"] = str(bio["number"])
        if p.name.startswith(wp.DRAFT_PREFIX):
            # причина — та же, что у префикса ЧЕРНОВИК_ и первой строки тела
            # (wp.v_class_draft_reason: номер / другое лицо / заказчик не
            # подтверждён — ЗБ-69: о сомнении «чей это протокол» ответ говорил
            # «причина не определена»)
            r["draft_reason"] = (wp.v_class_draft_reason(bio)
                                 or "причина не определена — см. «Чего не хватает»")
            drafts.append(r)
        else:
            ready.append(r)
    not_made = []
    for code, (w, bio) in by_code.items():
        if code in made_codes:
            continue
        if not bio:
            why = "нет протокола биотестирования (ТОтх) — V класс не подтверждён"
        elif wp._bio_verdict(bio) == "bad":
            why = (f"по протоколу № {bio.get('number') or '?'} отход оказывает токсическое "
                   f"действие — V класс не подтверждён")
        else:
            why = "справка не сформирована — см. «Чего не хватает»"
        not_made.append({**_waste_label(code, w.name), "reason": why})
    extra = f"без справки {len(not_made)}" if not_made else ""
    return {"path": str(folder), "files": [r["file"] for r in ready + drafts],
            "ready": ready, "drafts": drafts, "not_made": not_made,
            "counts": {"ready": len(ready), "drafts": len(drafts), "not_made": len(not_made)},
            "summary": _counts_summary(len(ready), len(drafts), extra)}


def _composition_answer(ctx, folder: Path, made: list) -> dict:
    """Готовые справки состава и черновики с причиной по коду
    (waste_composition.draft_reasons — то же условие, что у префикса)."""
    from ecodoc.core.waste_agg import norm_fkko
    from ecodoc.development import waste_composition as wc
    items = {}
    for it in wc.prepared(ctx):
        code = norm_fkko(wc.printed_code_name(it)[0])
        items.setdefault(code, it)
    ready, drafts = [], []
    for p in made:
        p = Path(p)
        code = _code_from_name(p, "Состав_")
        it = items.get(code) or {}
        r = {"file": _rel_to(p, folder), **_waste_label(code, it.get("name") or "")}
        if p.name.startswith(wc.DRAFT_PREFIX):
            r["draft_reason"] = "; ".join(wc.draft_reasons(ctx, it)) if it else \
                "причина не определена — см. «Чего не хватает»"
            drafts.append(r)
        else:
            ready.append(r)
    return {"ready": ready, "drafts": drafts,
            "counts": {"ready": len(ready), "drafts": len(drafts)},
            "summary": _counts_summary(len(ready), len(drafts))}


def _passport_key(name) -> str:
    """Ключ паспорта по имени файла (готового или черновика): код ФККО, у
    отхода без кода — имя без префикса ЧЕРНОВИК_ («Паспорт_безкода.docx»)."""
    from ecodoc.development import waste_passport as wp
    return _code_from_name(name, "Паспорт_") or Path(str(name)).name.removeprefix(wp.DRAFT_PREFIX)


def _ready_passports_in(folder: Path) -> dict[str, Path]:
    """Готовые паспорта, которые уже лежат в папке: {_passport_key: путь}
    по «Паспорт_<код>.docx» верхнего уровня (черновики — в подпапке
    «черновики»; файлы-замки Word «~$…» под шаблон не попадают)."""
    out: dict[str, Path] = {}
    try:
        for p in sorted(Path(folder).glob("Паспорт_*.docx")):
            if p.is_file():
                out.setdefault(_passport_key(p.name), p)
    except OSError:
        pass
    return out


def _passport_docx_present(folder: Path) -> bool:
    """В папке паспортов уже есть .docx паспортов — готовые или черновики."""
    from ecodoc.development import waste_passport as wp
    try:
        return any(p.is_file() for p in Path(folder).glob("Паспорт_*.docx")) or any(
            p.is_file() for p in (Path(folder) / wp.DRAFT_DIR).glob(f"{wp.DRAFT_PREFIX}Паспорт_*.docx"))
    except OSError:
        return False


def _docx_lines(path) -> list[str]:
    """Текст .docx по абзацам (и в ячейках таблиц), без оформления: файл в
    папке сравнивается с паспортом, сформированным по текущим данным базы
    (разбивку текста на куски Word меняет, сам текст — нет)."""
    from docx import Document
    from docx.oxml.ns import qn
    out = []
    for p in Document(str(path)).element.body.iter(qn("w:p")):
        t = re.sub(r"\s+", " ", "".join(x.text or "" for x in p.iter(qn("w:t")))).strip()
        if t:
            out.append(t)
    return out


def _passports_vs_folder(ctx, in_folder: dict[str, Path], folder: Path) -> dict:
    """Готовые паспорта в папке ({ключ: путь}, _ready_passports_in) против
    сформированных по текущим данным базы — во временную папку; файлы папки
    не перезаписываются. Готовый по данным паспорт, которого в папке нет,
    кладётся в папку новым файлом (затирать нечего). → {fresh: ответ
    _passports_answer по текущим данным (files — во временной папке, уже
    удалённой), differs: ключи готовых паспортов, чей файл в папке
    отличается от сформированного сейчас (правка в Word или новые данные —
    различить нельзя, решает пользователь), added: {ключ: путь} положенных
    в папку, add_failed / unread: что не записалось / не прочиталось,
    error: почему паспорта по текущим данным не сформировались}."""
    import shutil

    from ecodoc.development import waste_passport as wp
    out: dict = {"fresh": None, "differs": [], "added": {}, "error": ""}
    with tempfile.TemporaryDirectory(prefix="ecodoc_pp_", ignore_cleanup_errors=True) as tmp:
        fresh_dir = Path(tmp) / "паспорта"
        try:
            made = wp.generate(ctx, fresh_dir)
            out["fresh"] = _passports_answer(ctx, fresh_dir, made)
        except Exception as e:
            out["error"] = f"{type(e).__name__}: {e}"
            return out
        for r in out["fresh"]["ready"]:
            key = _passport_key(r["file"])
            p = in_folder.get(key)
            if p is None:
                dst = Path(folder) / r["file"]
                try:
                    if dst.exists():                 # появился между проверками — не трогаем
                        raise FileExistsError(f"{dst.name} уже есть")
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(fresh_dir / r["file"], dst)
                    out["added"][key] = dst
                except OSError as e:
                    out.setdefault("add_failed", []).append(f"{r['file']} ({type(e).__name__}: {e})")
                continue
            try:
                if _docx_lines(p) != _docx_lines(fresh_dir / r["file"]):
                    out["differs"].append(key)
            except Exception as e:
                out.setdefault("unread", []).append(f"{p.name} ({type(e).__name__}: {e})")
    return out


def _devdoc_passport_bundle(ctx, out_dir: Path, org: str, site: str) -> dict:
    """Режим «комплект паспорта» (план 1.2 «Комплект»: паспорт (docx → pdf) +
    листы протокола; О8): PDF по каждому готовому паспорту — паспорт + листы
    протокола, акта и «Результата расчёта» из исходного PDF лаборатории
    (render/passport_bundle); без исходного PDF — только паспорт и пометка,
    почему листы не подшиты; черновики в комплект не идут.

    Комплект собирается из паспортов, которые УЖЕ лежат в папке «паспорта»,
    вместе с правками эколога в Word: .docx паспортов здесь не
    перезаписываются (ревью волны C: кнопка молча формировала паспорта
    заново и затирала правки). Если в папке паспортов нет совсем (ни
    готовых, ни черновиков) — они формируются, как «Сформировать паспорта»;
    готовый по текущим данным паспорт, которого в папке нет, кладётся туда
    новым файлом (затирать нечего). Паспорт в папке, отличный от
    сформированного по текущим данным базы (правка в Word или новые данные),
    и файл, который по данным уже не готов, — предупреждения; решение за
    пользователем («Сформировать паспорта» перезапишет файлы)."""
    from ecodoc.render import passport_bundle as PB
    folder = out_dir / "паспорта"
    warnings: list[str] = []
    if not _passport_docx_present(folder):
        ans = _devdoc_passports(ctx, out_dir, org, site)
        if ans.get("error"):
            return ans
        # «остались комплекты прежнего запуска» — их сейчас пересоберём (ниже)
        warnings += [w for w in ans.get("warnings") or [] if not w.startswith(_KITS_STALE)]
        rows = [{**r, "source": "generated"} for r in ans["ready"]]
        out = {"path": str(folder), "files": [], "kits": [], "drafts": ans["drafts"],
               "skipped": ans["skipped"], "generated": True,
               "passports": ans["summary"] + " — в папке паспортов не было, сформированы сейчас",
               "gaps": ans.get("gaps") or []}
        no_ready = ("Готовых паспортов нет — комплектовать нечего: черновики в комплект не идут "
                    "(причины — в списке черновиков).")
    else:
        rows, out, no_ready = _bundle_rows_from_folder(ctx, folder, warnings)
    site_dir = workspace.site_dir(org, site)
    for r in rows:
        p = folder / r["file"]
        kit = {"docx": r["file"], "fkko": r["fkko"], "fkko_fmt": r["fkko_fmt"], "name": r["name"],
               "source": r["source"]}
        for key in ("differs", "not_ready"):
            if r.get(key):
                kit[key] = r[key]
        try:
            res = PB.bundle_passports(ctx, [p], site_dir=site_dir)
        except Exception as e:
            kit["error"] = f"комплект не собран: {type(e).__name__}: {e}"
            out["kits"].append(kit)
            continue
        for k in res:
            kit.update({"pdf": _rel_to(k["pdf"], folder), "pages": k.get("pages") or 0,
                        "attached": k.get("attached") or [], "note": k.get("note") or ""})
            if k.get("snapshot"):
                kit["snapshot"] = True      # PDF паспорта — текстовый снимок (ПЛ-31)
            if k.get("protocol_no"):
                kit["protocol"] = k["protocol_no"]
            out["files"].append(kit["pdf"])
        out["kits"].append(kit)
    # комплекты прежних запусков по паспортам, которые сейчас не готовы
    # (стали черновиками / ушли из перечня), — устарели: убрать, не молча
    built = {k["pdf"] for k in out["kits"] if k.get("pdf")}
    removed = []
    for p in _kit_pdfs(folder):
        if p.name in built:
            continue
        try:
            p.unlink()
            removed.append(p.name)
        except OSError:
            warnings.append(f"устаревший комплект {p.name} не удалён — он открыт в другой "
                            f"программе или занят OneDrive; закройте и удалите его вручную")
    if removed:
        out["removed_stale"] = removed
    if warnings:
        out["warnings"] = warnings
    with_sheets = sum(1 for k in out["kits"] if k.get("attached"))
    if not rows:
        out["error"] = no_ready
    out["summary"] = (f"комплектов {len(out['files'])}, с подшитыми листами протокола "
                      f"{with_sheets}" + (f"; черновики в комплект не идут: {len(out['drafts'])}"
                                          if out["drafts"] else "")
                      + ("" if out.get("generated") else
                         "; паспорта взяты из папки как есть, не перезаписывались"))
    return out


def _bundle_rows_from_folder(ctx, folder: Path, warnings: list) -> tuple[list, dict, str]:
    """Комплект по паспортам, которые уже лежат в папке (они не
    перезаписываются; готовый по данным паспорт без файла кладётся в папку
    новым файлом): строки файлов для комплектов, заготовка ответа
    (черновики, «не выпускаются», пробелы — по текущим данным базы) и текст
    ошибки «комплектовать нечего». Расхождения файлов с данными базы — в
    warnings (решение за пользователем)."""
    from ecodoc.development import waste_passport as wp
    in_folder = _ready_passports_in(folder)
    cmp = _passports_vs_folder(ctx, in_folder, folder)
    fresh = cmp["fresh"] or {"ready": [], "drafts": [], "skipped": []}
    regen = ("«Сформировать паспорта» (файлы паспортов в папке будут перезаписаны), затем "
             "«Комплект паспорта»")
    if cmp["error"]:
        warnings.append(f"паспорта по текущим данным базы не сформировались ({cmp['error']}) — "
                        f"файлы в папке с данными не сравнивались; комплект собран по файлам "
                        f"в папке как есть")
    for u in cmp.get("unread") or []:
        warnings.append(f"паспорт {u} не прочитан — с данными базы не сравнивался")
    fresh_ready = {_passport_key(r["file"]): r for r in fresh["ready"]}
    fresh_drafts = {_passport_key(r["file"]): r for r in fresh["drafts"]}
    names: dict[str, str] = {}
    if cmp["fresh"] is None:
        try:
            names = {c: (w.name or "") for c, (w, _d) in wp.passport_index(ctx).items()}
        except Exception:
            names = {}
    rows, not_ready = [], []
    for key, p in in_folder.items():
        w, d = fresh_ready.get(key), fresh_drafts.get(key)
        code = _code_from_name(p, "Паспорт_")
        row = {"file": _rel_to(p, folder),
               **_waste_label(code, (w or d or {}).get("name") or names.get(code, "")),
               "source": "folder"}
        if key in cmp["differs"]:
            row["differs"] = True
        if cmp["fresh"] is not None and w is None:
            row["not_ready"] = (f"по текущим данным — черновик: {d['draft_reason']}" if d else
                                "по текущим данным паспорта с таким кодом нет (изменились код "
                                "или перечень отходов)")
            not_ready.append(f"{p.name} — {row['not_ready']}")
        rows.append(row)
    added = cmp["added"]
    for key, p in added.items():
        r = fresh_ready[key]
        rows.append({**{k: r[k] for k in ("fkko", "fkko_fmt", "name")},
                     "file": _rel_to(p, folder), "source": "generated"})
    differs = [in_folder[c].name for c in cmp["differs"]]
    if differs:
        warnings.append("паспорта в папке отличаются от сформированных по текущим данным базы "
                        "(правка в Word или изменились данные — настройки, протоколы): "
                        + ", ".join(differs) + ". В комплект взяты файлы из папки как есть — "
                        "они не перезаписаны, правки в них сохранены; чтобы собрать по новым "
                        "данным — " + regen)
    if added:
        # прежний черновик того же отхода рядом с новым готовым — не удаляем
        # (мог быть правлен), говорим
        old = [(folder / wp.DRAFT_DIR / (wp.DRAFT_PREFIX + p.name)) for p in added.values()]
        old = [x.name for x in old if x.is_file()]
        warnings.append("по текущим данным базы паспорта готовы, а в папке их не было — "
                        "сформированы сейчас (остальные файлы не тронуты): "
                        + ", ".join(p.name for p in added.values())
                        + (". В «черновики» остались прежние черновики: " + ", ".join(old)
                           + " — по текущим данным они не нужны" if old else ""))
    for f in cmp.get("add_failed") or []:
        warnings.append(f"паспорт {f} не записан в папку — в комплект не вошёл")
    if not_ready:
        warnings.append("файлы в папке, которые по текущим данным базы не готовы (в комплект "
                        "взяты как есть — проверьте): " + "; ".join(not_ready))
    # черновики (почему не в комплекте) — по текущим данным; путь — только к
    # файлу, который в папке есть
    drafts = []
    for r in fresh["drafts"]:
        r = dict(r)
        if not (folder / r["file"]).is_file():
            r["file"] = ""
        drafts.append(r)
    try:
        gaps = wp.gaps(ctx)
    except Exception as e:
        gaps = [f"пробелы паспортов не определены ({type(e).__name__}: {e})"]
    now = ""
    if cmp["fresh"] is not None:
        now = (f"; по текущим данным базы готовых {len(fresh['ready'])}, черновиков "
               f"{len(fresh['drafts'])}" + (f", не выпускаются {len(fresh['skipped'])}"
                                            if fresh["skipped"] else ""))
    out = {"path": str(folder), "files": [], "kits": [], "drafts": drafts,
           "skipped": fresh["skipped"], "generated": False,
           "passports": (f"в папке готовых {len(in_folder)} — взяты как есть, не "
                         f"перезаписывались" + (f"; сформированы сейчас (их в папке не было): "
                                               f"{len(added)}" if added else "") + now),
           "gaps": gaps}
    no_ready = ("Готовых паспортов нет — комплектовать нечего: черновики в комплект не идут "
                "(причины — в списке черновиков).")
    return rows, out, no_ready


def _devdoc_hazard_batch(org: str, site: str, out_dir: Path) -> dict:
    """Расчёт класса по всем отходам с составом в пакетном режиме (как
    прогон): бесспорные коды ФККО пропускаются — класс по 11-му знаку кода,
    расчёт только для спорных (код вне каталога, класс ≠ коду, конфликт
    кодов); по каждому отходу — документ, пропуск с причиной или ошибка."""
    comps = api_waste_compositions({}, {"org": org, "site": site})
    rows = comps.get("rows") or []
    folder = out_dir / "класс_опасности"
    if not rows:
        return {"error": comps.get("note") or "составов отходов нет — расчёт класса не из чего",
                "computed": [], "skipped": []}
    computed, skipped, errors, warnings, files = [], [], [], [], []
    for row in rows:
        r = _hazard_class_from_passport({"org": org, "site": site, "fkko": row["fkko"],
                                         "passport": row["fkko"], "save": 1, "auto": 1})
        label = _waste_label(row["fkko"], row.get("name") or "")
        if r.get("stale_note"):
            warnings.append(f"{label['fkko_fmt']}: {r['stale_note']}")
        if r.get("error"):
            errors.append({**label, "error": r["error"]})
        elif r.get("skipped"):
            skipped.append({**label, "reason": r["skipped"], "stale": r.get("stale") or []})
        else:
            f = _rel_to(r.get("path") or "", folder) if r.get("path") else ""
            if f:
                files.append(f)
            computed.append({**label, "file": f, "hazard_class": r.get("hazard_class"),
                             "k": r.get("k_total"), "draft_reason": r.get("draft") or ""})
    drafts = sum(1 for c in computed if c["draft_reason"])
    out = {"path": str(folder), "files": files, "computed": computed, "skipped": skipped,
           "errors": errors,
           "summary": (f"рассчитано {len(computed)} (черновиков {drafts}), пропущено "
                       f"{len(skipped)} — класс по коду ФККО" + (f", ошибок {len(errors)}"
                                                                if errors else ""))}
    if warnings:
        out["warnings"] = warnings
    return out


# ── настройки оформления паспортов площадки (ревизия В7; ЗА-54) ─────────────
# Ключи — те, что читают генераторы, без переименований: waste_passport
# (passport_form, passport_approved_date, passport_approval_word,
# passport_year, passport_basis_sheet, passport_seal_line — строка печати
# под грифом, Х-4; site_stage — общий для площадки, по
# нему же фильтруются источники и вещества выбросов) и
# waste_details[код].code_choice (waste_passport и waste_composition).
PASSPORT_SETTINGS = ("passport_form", "passport_approved_date", "passport_approval_word",
                     "passport_year", "passport_basis_sheet", "passport_seal_line",
                     "site_stage")
_STAGE_CHOICES = ("строительство", "эксплуатация", "все")
# «все стадии» в написаниях, которые принимает ядро (sanitize_sources.site_stage,
# waste_passport.site_stage)
_STAGE_ALL_WORDS = ("все", "всё", "all", "*", "обе")
_CODE_CHOICES = ("protocol", "oos")
_BASIS_FLAGS = {"": None, "auto": None, "yes": True, "no": False, "true": True,
                "false": False, "1": True, "0": False}


def _stage_canon(value) -> str | None:
    """Стадия площадки в написании списка настроек: «все» (из «всё», «all»,
    «*», «обе»), «строительство» / «эксплуатация» (sanitize_sources.
    norm_stage: «демонтаж», «реконструкция» → строительство); "" — не
    задана; None — значение ядро не распознаёт. Блок настроек показывал
    «всё» как «авто», и сохранение формы стирало стадию (ревью волны C)."""
    from ecodoc.core import sanitize_sources as SS
    v = str(value or "").strip().lower()
    if not v:
        return ""
    if v in _STAGE_ALL_WORDS:
        return "все"
    return SS.norm_stage(v) or None


def _year_value(value) -> int | None:
    """Год грифа: 2026, «2026», «2026 г.», «2026 год» → 2026 (2000–2100);
    иначе None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if 2000 <= value <= 2100 else None
    m = re.fullmatch(r"\s*(\d{4})\s*(?:г\.?|год|года)?\s*", str(value or ""), re.IGNORECASE)
    if not m:
        return None
    year = int(m.group(1))
    return year if 2000 <= year <= 2100 else None


def _approval_default_label() -> str:
    """Подпись пустого варианта слова грифа — из тех же констант, что у
    генератора паспортов (wp.APPROVAL_BY_FORM, wp._TEXT["seal"],
    wp.seal_line_for): «не задано — по редакции формы: № 1026 — «УТВЕРЖДЕНО»
    без строки «М.П.», № 286 — «УТВЕРЖДАЮ» со строкой «место печати»».
    Прежняя подпись «не задано — «УТВЕРЖДАЮ», как в типовой форме» разошлась
    с генератором после ЗА-44/48 (Х-3)."""
    from ecodoc.development import waste_passport as wp
    parts = []
    for form in (wp.FORM_1026, wp.FORM_286):
        seal = wp._TEXT["seal"][form]
        parts.append(f"№ {form} — «{wp.APPROVAL_BY_FORM[form]}» "
                     + ("со строкой" if wp.seal_line_for(form, {}) else "без строки")
                     + f" «{seal}»")
    return "не задано — по редакции формы: " + ", ".join(parts)


def _seal_auto_label() -> str:
    """Подпись варианта «авто» строки печати: по слову грифа (wp.seal_line_for
    без настройки) — «УТВЕРЖДАЮ» со строкой печати, «УТВЕРЖДЕНО» без."""
    from ecodoc.development import waste_passport as wp
    with_seal = [w for w in wp.APPROVAL_WORDS
                 if wp.seal_line_for(wp.FORM_286, {"passport_approval_word": w})]
    without = [w for w in wp.APPROVAL_WORDS if w not in with_seal]
    seals = " / ".join(f"«{wp._TEXT['seal'][f]}»" for f in (wp.FORM_1026, wp.FORM_286))
    return ("авто — по слову грифа: " + ", ".join(f"«{w}»" for w in with_seal)
            + f" — со строкой печати ({seals}), "
            + ", ".join(f"«{w}»" for w in without) + " — без неё")


# подписи — по плану (1.2, О3–О6), forms_norms и формулировкам генератора
PASSPORT_SETTING_OPTIONS = {
    "passport_form": [
        ["", "по дате утверждения паспорта (без даты — по сегодняшней)"],
        ["1026", "приказ Минприроды России от 08.12.2020 № 1026 (до 01.09.2026)"],
        ["286", "приказ Минприроды России от 15.05.2026 № 286 (с 01.09.2026)"]],
    "passport_approval_word": [
        ["", _approval_default_label()],
        ["УТВЕРЖДАЮ", "УТВЕРЖДАЮ"], ["УТВЕРЖДЕНО", "УТВЕРЖДЕНО"]],
    "passport_basis_sheet": [
        ["auto", "авто — только если листы протокола нечем подшить (у протокола нет файла-источника)"],
        ["yes", "печатать"], ["no", "не печатать"]],
    # строка печати под датой грифа (wp.seal_line_for; ЗА-48, Х-4)
    "passport_seal_line": [
        ["auto", _seal_auto_label()],
        ["yes", "печатать"], ["no", "не печатать"]],
    "site_stage": [
        ["", "авто — по признакам площадки"], ["строительство", "строительство"],
        ["эксплуатация", "эксплуатация"], ["все", "все стадии (без фильтра)"]],
    "code_choice": [
        ["", "не выбрано — паспорт и справка состава только черновиком"],
        ["protocol", "код протокола (паспорт по коду и наименованию протокола, каталог ФККО)"],
        ["oos", "код проекта (ООС)"]],
}


def _apply_passport_settings(ctx, save: dict) -> tuple[list[str], list[str]]:
    """Записать в ctx.extra только то, что выбрал пользователь: пустое
    значение убирает ключ (действует умолчание генератора и его пробел в
    «Чего не хватает»), вычисленное (редакция «по сегодняшней дате», слово по
    умолчанию) фактом не пишется. → (ошибки, изменённые ключи)."""
    from ecodoc.core.waste_agg import norm_fkko
    from ecodoc.development import waste_passport as wp

    if not isinstance(ctx.extra, dict):
        ctx.extra = {}
    extra = ctx.extra
    errors: list[str] = []
    changed: list[str] = []

    def put(key, value):
        if value is None or value == "":
            if key in extra:
                extra.pop(key)
                changed.append(key)
        elif extra.get(key) != value:
            extra[key] = value
            changed.append(key)

    if "passport_form" in save:
        v = "".join(ch for ch in str(save["passport_form"] or "") if ch.isdigit())
        if v and v not in (wp.FORM_1026, wp.FORM_286):
            errors.append(f"редакция формы «{save['passport_form']}» — только 1026 или 286")
        else:
            put("passport_form", v)
    if "passport_approved_date" in save:
        raw = str(save["passport_approved_date"] or "").strip()
        day = wp._parse_date(raw) if raw else None
        if raw and not day:
            errors.append(f"дата утверждения «{raw}» не распознана — нужна ДД.ММ.ГГГГ")
        else:
            put("passport_approved_date", day.strftime("%d.%m.%Y") if day else "")
    if "passport_approval_word" in save:
        word = str(save["passport_approval_word"] or "").strip().upper()
        if word and word not in wp.APPROVAL_WORDS:
            errors.append(f"слово грифа «{save['passport_approval_word']}» — только "
                          + " или ".join(wp.APPROVAL_WORDS))
        else:
            put("passport_approval_word", word)
    if "passport_year" in save:
        raw = str(save["passport_year"] or "").strip()
        year = _year_value(raw) if raw else None
        if raw and year is None:
            errors.append(f"год в грифе «{raw}» — четыре цифры (2000–2100)")
        else:
            # «2026 г.» → 2026: генератор паспортов ждёт число (int(year))
            put("passport_year", year if raw else "")
    if "passport_basis_sheet" in save:
        raw = save["passport_basis_sheet"]
        key = str(raw).strip().lower() if not isinstance(raw, bool) else str(raw).lower()
        if raw is None:
            key = ""
        if key not in _BASIS_FLAGS:
            errors.append(f"лист «Основание…»: «{raw}» — auto / yes / no")
        else:
            flag = _BASIS_FLAGS[key]
            if flag is None:
                put("passport_basis_sheet", None)
            elif extra.get("passport_basis_sheet") is not flag:
                extra["passport_basis_sheet"] = flag
                changed.append("passport_basis_sheet")
    if "passport_seal_line" in save:
        # строка печати под грифом (Х-4): auto — ключ убирается (по слову
        # грифа, wp.seal_line_for), yes / no — True / False. Записанное в базе
        # в другом написании того же значения («да», 1) и записанное как есть
        # (даже нераспознанное — показано отдельным пунктом списка) не
        # переписываются; явный выбор «авто» нераспознанное убирает
        raw = save["passport_seal_line"]
        stored = extra.get("passport_seal_line")
        key = ("" if raw is None else str(raw).lower() if isinstance(raw, bool)
               else str(raw).strip().lower())
        flag = _BASIS_FLAGS.get(key, "?")
        if key and stored is not None and not isinstance(stored, bool) \
                and key == str(stored).strip().lower():
            pass
        elif flag == "?":
            errors.append(f"строка печати под грифом: «{raw}» — auto / yes / no")
        elif flag is None:
            put("passport_seal_line", None)
        elif wp._seal_setting(extra) is not flag:
            extra["passport_seal_line"] = flag
            changed.append("passport_seal_line")
    if "site_stage" in save:
        # стадия общая для площадки (по ней же отбираются источники и вещества
        # выбросов): то же значение в другом написании («все» при записанном
        # «всё», «строительство» при «демонтаж») и записанное как есть (даже
        # нераспознанное) — не переписываются; пустое — решение «авто»
        v = str(save["site_stage"] or "").strip().lower()
        stored = str(extra.get("site_stage") or "").strip().lower()
        canon = _stage_canon(v)
        if v and v == stored:
            pass
        elif canon is None:
            errors.append(f"стадия площадки «{save['site_stage']}» — "
                          + " / ".join(_STAGE_CHOICES))
        elif not (canon and canon == _stage_canon(stored)):
            put("site_stage", canon)
    if "code_choice" in save:
        choices = save["code_choice"]
        if not isinstance(choices, dict):
            errors.append("выбор кода — {код ФККО: protocol | oos}")
            choices = {}
        wastes = {norm_fkko(w.fkko_code): w for w in ctx.wastes if norm_fkko(w.fkko_code)}
        for code, choice in choices.items():
            c, ch = norm_fkko(code), str(choice or "").strip().lower()
            if c not in wastes:
                errors.append(f"отхода с кодом {code} в перечне нет")
                continue
            if ch and ch not in _CODE_CHOICES:
                errors.append(f"выбор кода «{choice}» — protocol или oos")
                continue
            details = extra.get("waste_details")
            if not isinstance(details, dict):
                if not ch:
                    continue
                details = extra["waste_details"] = {}
            # все записи этого кода (в любом написании) — одно решение:
            # паспорт читает запись по коду перечня, справка состава — первую
            keys = [k for k, v in details.items() if norm_fkko(k) == c and isinstance(v, dict)]
            if ch and not keys:
                details[wastes[c].fkko_code] = {}
                keys = [wastes[c].fkko_code]
            for k in keys:
                if ch and details[k].get("code_choice") != ch:
                    details[k]["code_choice"] = ch
                    changed.append(f"code_choice:{c}")
                elif not ch and "code_choice" in details[k]:
                    details[k].pop("code_choice")
                    changed.append(f"code_choice:{c}")
    return errors, list(dict.fromkeys(changed))


def _passport_settings_state(ctx) -> dict:
    """Настройки как заданы (settings — в написании списков формы: «всё» →
    «все», «демонтаж» → «строительство», «2026 г.» → 2026; нераспознанная
    стадия — отдельным пунктом списка options), что применят генераторы и
    почему (effective: редакция и её источник — настройка / дата / сегодня;
    слово грифа — настройка / умолчание; строка печати под грифом — печатается
    ли, её текст и источник: настройка / слово грифа; год; стадия и
    причина), problems —
    записанное в базе, чего генераторы не поймут, normalize — что «Сохранить»
    запишет в другом написании, конфликты кодов ООС ↔ протокол с текущим
    выбором, что есть для паспортов, V класса и справок состава — по этому
    интерфейс включает кнопки и пишет подсказки."""
    from ecodoc.core import fkko as _fkko
    from ecodoc.core import refdata as _refdata
    from ecodoc.core import sanitize_sources as SS
    from ecodoc.core import waste_refdata as R
    from ecodoc.core.waste_agg import norm_fkko
    from ecodoc.development import waste_passport as wp

    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    approved = wp._parse_date(extra.get("passport_approved_date"))
    approved_raw = str(extra.get("passport_approved_date") or "").strip()
    basis = extra.get("passport_basis_sheet")
    year_stored = extra.get("passport_year")
    year_raw = str(year_stored or "").strip()
    year = _year_value(year_stored) if year_raw else None
    try:
        int(year_stored)                  # так год читает генератор паспортов
        year_int_ok = not isinstance(year_stored, bool)
    except (TypeError, ValueError):
        year_int_ok = False
    stage_raw = str(extra.get("site_stage") or "").strip().lower()
    stage_canon = _stage_canon(stage_raw)
    # строка печати под грифом (Х-4): настройка так, как её читает генератор
    # (wp._seal_setting: True/False, «да»/«нет», 1/0); записанное в базе, чего
    # генератор не понимает, — как есть, своим пунктом списка и в problems
    seal_stored = extra.get("passport_seal_line")
    seal_flag = wp._seal_setting(extra)
    seal_raw = "" if seal_stored is None or isinstance(seal_stored, bool) else str(seal_stored).strip()
    seal_bad = bool(seal_raw) and seal_flag is None
    # значения — в написании списков формы («всё» → «все», «2026 г.» → 2026):
    # иначе список показывал «авто» и сохранение формы стирало настройку
    settings = {
        "passport_form": "".join(ch for ch in str(extra.get("passport_form") or "") if ch.isdigit()),
        "passport_approved_date": approved.strftime("%d.%m.%Y") if approved else approved_raw,
        "passport_approval_word": str(extra.get("passport_approval_word") or "").strip().upper(),
        "passport_year": str(year) if year else year_raw,
        "passport_basis_sheet": "auto" if basis is None else ("yes" if basis else "no"),
        "passport_seal_line": seal_raw if seal_bad else (
            "auto" if seal_flag is None else ("yes" if seal_flag else "no")),
        "site_stage": stage_raw if stage_canon is None else stage_canon,
    }
    options = PASSPORT_SETTING_OPTIONS
    problems: list[str] = []
    normalize: dict[str, str] = {}        # что запишется при «Сохранить» в другом написании
    if seal_bad:
        options = {**options, "passport_seal_line": PASSPORT_SETTING_OPTIONS["passport_seal_line"]
                   + [[seal_raw, f"«{seal_raw}» — записано в базе, программа не распознаёт "
                                 f"(строка печати — по слову грифа)"]]}
        problems.append(f"строка печати под грифом записана в базе как «{seal_raw}» — программа "
                        f"такое значение не распознаёт, строка печати идёт по слову грифа; "
                        f"выберите значение из списка и сохраните")
    if stage_canon is None:
        # нераспознанное — своим пунктом списка, не «авто» (конфликт
        # показываем, не решаем: сохранение формы его не трогает)
        options = {**options, "site_stage": PASSPORT_SETTING_OPTIONS["site_stage"]
                   + [[stage_raw, f"«{stage_raw}» — записано в базе, программа не распознаёт"]]}
        problems.append(f"стадия площадки записана в базе как «{stage_raw}» — программа такое "
                        f"значение не распознаёт (документы могут отобрать отходы, источники и "
                        f"вещества по-разному); выберите стадию из списка и сохраните")
    if year_raw and not year_int_ok:
        stop = "" if approved else " и паспорта не сформирует"
        if year:
            normalize["passport_year"] = str(year)
            problems.append(f"год в грифе записан в базе как «{year_raw}» — генератор паспортов "
                            f"ждёт число{stop}; при сохранении настроек будет записано {year}")
        else:
            problems.append(f"год в грифе записан в базе как «{year_raw}» — это не год (четыре "
                            f"цифры), генератор паспортов ждёт число{stop}; исправьте или "
                            f"очистите поле и сохраните")
    elif year_raw and not year:
        problems.append(f"год в грифе записан в базе как «{year_raw}» — ожидается четыре цифры "
                        f"(2000–2100); исправьте или очистите поле и сохраните")
    if approved_raw and not approved:
        problems.append(f"дата утверждения записана в базе как «{approved_raw}» — не распознана "
                        f"(нужна ДД.ММ.ГГГГ): в гриф не попадает, редакция формы выбирается без "
                        f"неё; исправьте или очистите поле и сохраните")
    stage = wp.site_stage(ctx)
    if stage_canon == "все":
        stage_text = "все стадии — задано, фильтра нет"
    elif stage_canon is None:
        stage_text = f"«{stage_raw}» — записано в базе, но не распознано"
    elif stage:
        stage_text = stage + (" — задано" if stage_raw else " — определена программой")
    else:
        stage_text = "не определена — фильтра стадий нет, паспорта на все отходы I–IV класса"
    if stage_canon and stage_raw != stage_canon:
        stage_text += f" (в базе записано «{stage_raw}»)"
    form_now = wp.form_for(None, extra)
    effective = {
        "form": form_now, "form_source": wp.form_source(None, extra),
        "approval_word": wp.approval_word(extra), "approval_source": wp.approval_source(extra),
        # строка печати под датой грифа — как напечатает генератор
        # (wp.seal_line_for); источник — настройка или слово грифа (Х-4)
        "seal_line": wp.seal_line_for(form_now, extra),
        "seal_text": wp._TEXT["seal"].get(form_now, ""),
        "seal_source": "setting" if seal_flag is not None else "word",
        # год по умолчанию — от «сегодня» программы (refdata.today(), ЗП-9 SEAM-1)
        "year": approved.year if approved else (year or _refdata.today().year),
        "year_source": "date" if approved else (
            "today" if not year_raw else ("setting" if year and year_int_ok else "invalid")),
        "site_stage": stage, "site_stage_text": stage_text,
        "stage_reason": SS.stage_reason(ctx),
    }
    conflicts: list[dict] = []
    ready = drafts = skipped = 0
    for w, _hz, skip in wp.passport_targets(ctx):
        if skip:
            skipped += 1
            continue
        d = wp._details(ctx, w)
        if wp.draft_reason(d):
            drafts += 1
        else:
            ready += 1
        tcode = str(d.get("_code_conflict") or "")
        if tcode:
            choice = str(d.get("code_choice") or "").strip().lower()
            if choice == "project":       # то же, что «oos» (waste_passport.draft_reason)
                choice = "oos"
            conflicts.append({
                **_waste_label(norm_fkko(w.fkko_code), w.name),
                "protocol_code": norm_fkko(tcode), "protocol_code_fmt": _fkko.fmt(tcode),
                "protocol_name": R.catalog_name(tcode) or "",
                "protocol": str(d.get("_lab_no") or ""),
                "choice": choice if choice in _CODE_CHOICES else ""})
    def _is_v(w) -> bool:
        try:
            return int(w.hazard_class) == 5
        except (TypeError, ValueError):
            return False
    v_wastes = [w for w in ctx.wastes if _is_v(w)]
    v_bio = sum(1 for w in v_wastes if wp.biotest_record_for(ctx, w))
    labs = [x for x in extra.get("lab_results") or [] if isinstance(x, dict)]
    prefs = [x for x in extra.get("waste_passports") or [] if isinstance(x, dict)]
    return {"settings": settings, "effective": effective,
            "options": options, "problems": problems, "normalize": normalize,
            "conflicts": conflicts,
            "passports": {"targets": ready + drafts, "ready": ready, "drafts": drafts,
                          "skipped": skipped},
            "v_class": {"wastes": len(v_wastes), "with_biotest": v_bio},
            "composition": {"wastes": len(ctx.wastes), "protocols": len(labs),
                            "passport_refs": len(prefs)}}


def api_passport_settings(params, body):
    """Настройки оформления паспортов площадки (вкладка «Разработка →
    Отходы»). Без body.save — состояние (_passport_settings_state); с
    body.save {ключ: значение, code_choice: {код: protocol|oos|""}} —
    проверка значений и запись только выбранного пользователем в
    context.json площадки (с защитой от затирания правок другого окна —
    отпечаток body.version, как в api_context_save). Ответ — новое
    состояние и version."""
    org, site = body["org"], body["site"]
    path = _ctx_path(org, site)
    saved: dict = {}
    if body.get("save") is not None:
        from ecodoc.intake import intake
        if intake.is_busy(org, site):
            return {"error": "Идёт приём документов по этой площадке — дождитесь "
                             "окончания и сохраните настройки ещё раз.", "busy": True}
        if not isinstance(body["save"], dict):
            return {"error": "настройки — словарь {ключ: значение}"}
        from ecodoc.core import site_lock
        # сверка версии, чтение и запись — под коротким замком площадки (ПЛ-55)
        with site_lock.update(org, site):
            want, have = str(body.get("version") or ""), _ctx_version(path)
            if want and have and want != have:
                return {"error": "Данные этой площадки изменились в другом окне или на другом "
                                 "компьютере после того, как вы их открыли. Нажмите «Перечитать» "
                                 "и задайте настройки заново.",
                        "conflict": True, "version": have}
            ctx = workspace.load_context(org, site)
            errors, changed = _apply_passport_settings(ctx, body["save"])
            if errors:
                return {"error": "Настройки не сохранены: " + "; ".join(errors),
                        "errors": errors}
            if changed:
                workspace.save_context(org, site, ctx)
                _ISSUES_CACHE.pop((org, site), None)
        saved = {"saved": changed}
    ctx = workspace.load_context(org, site)
    return {**_passport_settings_state(ctx), **saved, "version": _ctx_version(path)}


def _api_devdoc(params, body):
    """Сгенерировать документ разработки (.docx): НМУ или программа ПЭК."""
    from ecodoc.core import docx_base
    ctx = workspace.load_context(body["org"], body["site"])
    out_dir = workspace.results_dir(body["org"], body["site"])
    kind = body.get("kind")
    # НМУ / ТУ / ООС / ПЛАРН / ДВОС / заявка НВОС — политика черновика как у
    # паспортов, расчёта класса, инвентаризации выбросов и ПЭК (Ф1, ревью
    # № 5): gaps() пуст (или body.draft=false) → чистовик без пометок;
    # пробелы есть → ЧЕРНОВИК_<имя> с «[требуется: …]» в теле и первой
    # строкой «ЧЕРНОВИК — не для утверждения: …» (docx_base.devdoc)
    draft_arg = body.get("draft")
    # напоминания, которые документ черновиком не делают (В-043, умолчание
    # «чистовик с напоминанием «не сверено»» подтверждено 26.11.2026):
    # реквизит не сверен с документом без блокировки — не в gaps, а в ответ
    # 'notes' (docx_base.devdoc(notes=…)); окно показывает их напоминаниями
    if kind == "nmu":
        from ecodoc.development import nmu
        return docx_base.devdoc(nmu.generate, ctx, out_dir, "план_НМУ.docx",
                                nmu.gaps(ctx), draft=draft_arg, notes=nmu.notes(ctx))
    elif kind == "nmu-package":
        # пакет на согласование плана НМУ (З5; ревью W4, замечание 4 — раньше
        # из программы выдавался только план): план + сопроводительное письмо
        # (+ доверенность — body.with_attorney или extra.nmu.power_of_attorney,
        # В-006 п. 24) в папке «пакет_НМУ»; ответ — files, documents, gaps,
        # attachments (что приложить), notes; «не требуется» — штамп и
        # НЕ_ТРЕБУЕТСЯ_ на все файлы ставит сам nmu.package
        from ecodoc.development import nmu
        wa = body.get("with_attorney")
        return nmu.package(ctx, out_dir / "пакет_НМУ", draft=draft_arg,
                           with_attorney=None if wa is None else bool(wa))
    elif kind == "pek-program":
        # напоминания «не сверено» (notes) — отдельным ключом ответа, как у
        # заявки НВОС и плана НМУ: в gaps их больше нет (волна ЗП-9, H-R4)
        from ecodoc.development import pek_program
        path = pek_program.generate(ctx, out_dir / "программа_ПЭК.docx")
        return {"path": str(path), "gaps": pek_program.gaps(ctx), "notes": pek_program.notes(ctx)}
    elif kind == "waste-inventory":
        # отчёт .docx (титул, разделы, таблицы) + перечень .xlsx рядом;
        # body.draft — как у остальных документов «Разработки» (раньше не
        # передавался: черновик по запросу действовал только через
        # extra.waste_inventory.draft — Х-7); не задан — extra, по умолчанию
        # чистовик; чужие реквизиты — черновик при любом флаге (draft_state)
        from ecodoc.development import waste_inventory
        return _with_notes(waste_inventory.generate_all(ctx, out_dir, draft=docx_base.as_flag(draft_arg)),
                           waste_inventory.notes, ctx)
    elif kind == "air-inventory":
        # отчёт по № 871: .xlsx + .docx + приказ о проведении инвентаризации
        # рядом; gaps — в ответ (раньше GUI/_результаты.json их не видели,
        # СР-ИНВ № 27)
        from ecodoc.development import air_inventory
        path = air_inventory.generate(
            ctx, out_dir / f"инвентаризация_выбросов{_year_suffix(ctx)}.xlsx")
        draft = air_inventory.is_draft(ctx)
        # черновик (нет источников / расхождение масс / флаг) — и отчёт, и
        # приказ рядом выходят с префиксом ЧЕРНОВИК_
        order = path.with_name(air_inventory.order_filename(draft))
        return {"path": str(path), "docx": str(path.with_suffix(".docx")),
                "order": str(order) if order.exists() else "",
                "draft": draft,
                "gaps": air_inventory.gaps(ctx), "notes": air_inventory.notes(ctx)}
    elif kind == "ndv":
        # проект НДВ (Книга 2) из «Разработки» без выгрузки УПРЗА: том
        # собирается из инвентаризации, расчёт рассеивания — пробел
        # «выгрузка УПРЗА» (СР-ИНВ № 5); с выгрузками — вкладка УПРЗА
        # (api_volume). Черновик — и в имени файла, и в теле (К7 волны 2):
        # ndv_project.build(draft=True) ставит «[требуется: выгрузка …УПРЗА…]»
        # в таблицах 3.5/3.6 и служебный лист «ЧЕГО НЕ ХВАТАЕТ» (раньше тело
        # было чистовиком, статус был виден только по имени файла и JSON);
        # статус и причины — в ответе (status, draft_reasons)
        from ecodoc.development import ndv_project
        inputs = ndv_project.NdvInputs()
        gaps = ndv_project.gaps(ctx, inputs)
        note = ("нет выгрузки УПРЗА (результаты расчёта рассеивания, расчётные точки, "
                "вклады источников) — проект выпущен ЧЕРНОВИКОМ: загрузите выгрузки "
                "«Эколога» во вкладке УПРЗА и соберите том заново")
        gaps = [note] + [g for g in gaps if g != note]
        # К1: чужие / расходящиеся с выпиской реквизиты организации — ещё одна
        # причина черновика (core/org_guard через ndv_project.draft_reasons)
        reasons = ndv_project.draft_reasons(ctx, inputs)
        path = ndv_project.build(ctx, inputs,
                                 out_dir / f"ЧЕРНОВИК_проект_НДВ{_year_suffix(ctx)}.docx",
                                 draft=True)
        status = "черновик: нет выгрузки УПРЗА" + (
            "; реквизиты организации не подтверждены" if reasons else "")
        return {"path": str(path), "draft": True, "status": status,
                "draft_reasons": [note] + reasons, "gaps": gaps}
    elif kind == "pnoolr":
        # текстовая часть .docx по редакции МУ (1021/228) + расчётная часть .xlsx
        from ecodoc.development import pnoolr
        return _with_notes(pnoolr.generate_all(ctx, out_dir), pnoolr.notes, ctx)
    elif kind == "tu-waste":
        from ecodoc.development import tu_waste
        receiver = str(body.get("receiver") or "")
        stage = str(body.get("stage") or "строительство")
        return docx_base.devdoc(tu_waste.generate, ctx, out_dir,
                                f"запрос_ТУ{_year_suffix(ctx)}.docx",
                                tu_waste.gaps(ctx, receiver, stage), draft=draft_arg,
                                notes=tu_waste.notes(ctx),
                                receiver=receiver, purpose=str(body.get("purpose") or ""),
                                stage=stage)
    elif kind == "oos":
        from ecodoc.development import oos
        return docx_base.devdoc(oos.generate, ctx, out_dir,
                                f"раздел_ООС{_year_suffix(ctx)}.docx", oos.gaps(ctx),
                                draft=draft_arg, stage=body.get("stage", "эксплуатация"))
    elif kind == "plarn":
        from ecodoc.development import plarn
        return docx_base.devdoc(plarn.generate, ctx, out_dir, "ПЛАРН.docx",
                                plarn.gaps(ctx), draft=draft_arg)
    elif kind == "dvos":
        from ecodoc.development import dvos
        return docx_base.devdoc(dvos.generate, ctx, out_dir, f"ДВОС{_year_suffix(ctx)}.docx",
                                dvos.gaps(ctx), draft=draft_arg)
    elif kind == "waste-passport":
        # паспорта I–IV класса: files — пути относительно папки «паспорта»
        # (черновики — «черновики/ЧЕРНОВИК_…»), готовые / черновики с причиной
        # по коду, «сформировано N, черновиков M» (ревизия В7)
        return _devdoc_passports(ctx, out_dir, body["org"], body["site"])
    elif kind == "passport-bundle":
        # комплект: паспорт (PDF) + листы протокола лаборатории (план О8)
        return _devdoc_passport_bundle(ctx, out_dir, body["org"], body["site"])
    elif kind == "waste-composition":
        # справка о составе по ООС/ПНООЛР — проект для протокола КХА
        from ecodoc.development import waste_composition
        site_dir = workspace.site_dir(body["org"], body["site"])
        folder = out_dir / "состав_отходов"
        made = waste_composition.generate(ctx, folder, site_dir=site_dir)
        note = _oos_note(ctx, site_dir)
        if not made:
            return {"error": "Нет отходов с компонентным составом — загрузите "
                             "ООС/ПНООЛР или протоколы КХА.",
                    "note": note, "gaps": [note] * bool(note) + waste_composition.gaps(ctx)}
        return {"path": str(folder), "files": [_rel_to(p, folder) for p in made],
                "note": note, "gaps": waste_composition.gaps(ctx),
                # служебные строки «откуда состав» (файл, лист) — не в тело
                # справки, а в ответ (СР-СОСТ D18)
                "sources": waste_composition.sources(ctx),
                **_composition_answer(ctx, folder, made)}
    elif kind == "v-class":
        # справка о подтверждении V класса по биотестированию (СР-СОСТ D13):
        # только отходы V класса с протоколом -ТОтх; без биотеста — пробел
        from ecodoc.development import waste_passport
        folder = out_dir / "V_класс"
        made = waste_passport.generate_v_class(ctx, folder)
        gaps = waste_passport.v_class_gaps(ctx)
        ans = _v_class_answer(ctx, folder, made)
        if not made:
            return {"error": "Нет отходов V класса с протоколом биотестирования — "
                             "справка о подтверждении V класса не формируется.",
                    "gaps": gaps, "not_made": ans["not_made"], "counts": ans["counts"]}
        return {**ans, "gaps": gaps}
    elif kind == "hazard-class":
        # расчёт класса по всем отходам с составом (пакетный режим, В-006 п. 21)
        return _devdoc_hazard_batch(body["org"], body["site"], out_dir)
    elif kind == "nvos-application":
        # заявка о постановке объекта НВОС на учёт — приказ МПР № 633 (с 01.03.2026)
        from ecodoc.development import nvos_application
        return docx_base.devdoc(nvos_application.generate, ctx, out_dir,
                                f"заявка_НВОС{_year_suffix(ctx)}.docx",
                                nvos_application.gaps(ctx), draft=draft_arg,
                                notes=nvos_application.notes(ctx))
    elif kind == "ww-declaration":
        # декларация о составе и свойствах сточных вод абонента — приложение
        # № 1(1) к Правилам ХВС и ВО (ПП РФ № 644); ввод — extra.ww_declaration
        # (окно: «Отчётность» → «Вода»); год в имени — год декларации, а не
        # отчётный год базы; политика черновика — как у заявки НВОС
        from ecodoc.development import ww_declaration
        return docx_base.devdoc(ww_declaration.generate, ctx, out_dir,
                                f"декларация_сточные_воды_{ww_declaration.decl_year(ctx)}.docx",
                                ww_declaration.gaps(ctx), draft=draft_arg,
                                notes=ww_declaration.notes(ctx))
    else:
        return {"error": f"неизвестный документ: {kind}"}
    return {"path": str(path)}


def _with_notes(res, notes_fn, ctx):
    """Ответ документа «Разработки» всегда несёт 'notes' — напоминания,
    которые документ черновиком не делают (В-043: «не сверено» без
    блокировки; волна ЗП-9, H-R4): генератор их не вернул — notes_fn(ctx)."""
    if isinstance(res, dict) and "notes" not in res and not res.get("error"):
        res["notes"] = list(notes_fn(ctx) or [])
    return res


def _hazard_class_from_passport(body):
    """Режим «по паспорту» (замечание эколога «не работает»): тело
    {org, site, passport: <ФККО|индекс>|fkko, passport_name?, wi?: {имя: Wi},
    save?} → состав из базы (ручной ввод → протокол состава → паспорт →
    ООС, приведён к 100 %) → Ci = % × 10 000, Wi из справочника
    waste_refdata → K и класс → .docx в out_dir/класс_опасности/.
    Ответ: {k, k_total, hazard_class, components, warnings, missing_wi,
    note, source, path, draft?, biotest?} либо {error}.

    Незавершённый расчёт (hazard_class None: нет Wi / сумма ≠ 100 %) в
    выдачу не кладётся как готовый — файл только с префиксом ЧЕРНОВИК_
    (СР-СОСТ D10; В-006 п. 21). Биотест отхода (протокол -ТОтх) печатается
    в документе вместо «подлежит подтверждению» (D20). Протокол
    биотестирования другого лица в документ не передаётся (ни номер, ни
    заказчик — «подлежит подтверждению»), предупреждение — в warnings и gaps;
    с неподтверждённым заказчиком или с сомнением — ЧЕРНОВИК_ с причиной
    (В-006 п. 22)."""
    from ecodoc.core.models import WasteFlow
    from ecodoc.development.hazard_class import (DRAFT_PREFIX, biotest_for,
                                                 calculate, calculation_policy,
                                                 components_from_percent,
                                                 for_waste, generate,
                                                 stamp_draft)
    ctx = workspace.load_context(body["org"], body["site"])
    selector = body.get("passport")
    if selector in (None, ""):
        selector = body.get("fkko") or ""
    info = for_waste(ctx, selector)
    if info.get("error") and "не найден" in info["error"] and body.get("passport_name"):
        by_name = for_waste(ctx, str(body["passport_name"]))
        if not by_name.get("error"):
            info = by_name
    if info.get("error"):
        return info
    # В-006 п. 21: по умолчанию класс считается только по кнопке (явный
    # запрос) или для спорных кодов; в пакетном режиме (прогон / «Разработка»
    # по всем отходам подряд — body.auto) бесспорный код ФККО пропускается
    # без документа, ответ говорит почему
    needed, why = calculation_policy(info)
    if body.get("auto") and not needed:
        skip = {"skipped": why, "fkko": info.get("fkko"), "name": info.get("name"),
                "declared_class": info.get("hazard_class"),
                "note": f"расчёт класса не выполнялся: {why}"}
        # расчёт прежнего запуска по этому коду остаётся в папке — не молча
        # (ЗА-58: готовый расчёт_класса_<код> с номером чужого протокола жил
        # рядом с пропуском, пока не нажата кнопка именно по этому коду)
        folder = workspace.results_dir(body["org"], body["site"]) / "класс_опасности"
        # и расчёт этого же отхода под другим кодом (до выбора кода при
        # конфликте он выходил под кодом проекта — Х-13)
        names = [f"расчёт_класса_{c}.docx"
                 for c in [_hazard_file_code(info), *_hazard_other_codes(ctx, info)]]
        old = [p for name in names for p in (folder / name, folder / (DRAFT_PREFIX + name))
               if p.is_file()]
        if old:
            note = (f"в папке «класс_опасности» остался расчёт прежнего запуска "
                    f"({', '.join(p.name for p in old)}) — по текущим данным расчёт класса для "
                    f"этого кода не делается, класс — по коду ФККО")
            foreign = str(info.get("foreign_protocol") or "")
            if foreign and str(info.get("comp_kind") or "") == "protocol" \
                    and any(not p.name.startswith(DRAFT_PREFIX) for p in old):
                note += (f"; состав отхода сейчас — по протоколу другого лица ({foreign}), "
                         f"готовый расчёт по нему недействителен")
            note += "; удалите файл или пересчитайте кнопкой «Оформить расчёт по паспорту»"
            skip.update({"stale": [p.name for p in old], "stale_note": note, "warnings": [note]})
        return skip
    comps, missing = components_from_percent(info["components"], body.get("wi"))
    if not comps:
        return {"error": f"у отхода {info.get('fkko')} {info.get('name')} нет "
                         f"компонентов с числовым содержанием"}
    r = calculate(comps)
    out = {"k": r.k_total, "k_total": r.k_total, "hazard_class": r.hazard_class,
           "declared_class": info.get("hazard_class"),
           "components": r.components, "warnings": list(r.warnings),
           "missing_wi": missing, "source": info["source"],
           "name": info["name"], "fkko": info["fkko"],
           "note": " ; ".join(x for x in (
               f"состав — {info['source']}", info.get("note") or "") if x)}
    if missing:
        out["warnings"].append(
            "без Wi (в K не учтены): " + ", ".join(missing)
            + " — введите Wi из БДО и пересчитайте")
    # черновик — состав не подтверждён (протокол другого лица, конфликт кодов,
    # имена не по словарю, неполный состав — те же причины, что у паспорта:
    # waste_passport.draft_reason; В-006 п. 22, ревизия 28.10 К1) и/или
    # расчёт не завершён (нет Wi / сумма ≠ 100 %)
    reasons: list[str] = []
    comp_reason = str(info.get("draft_reason") or "")
    if comp_reason:
        reasons.append(comp_reason)
        out["warnings"].append(f"{comp_reason} — расчёт выпущен как {DRAFT_PREFIX}")
    if r.hazard_class is None:
        reasons.append(f"{r.unfinished} — класс не определён")
    # пробелы сведений об отходе (чужой протокол, аттестат, адрес…) — как у
    # паспорта; политика расчёта (В-006 п. 21) — справочно
    out["gaps"] = list(info.get("gaps") or [])
    out["policy"] = why
    try:
        dc = int(info.get("hazard_class") or 0)
    except (TypeError, ValueError):
        dc = 0
    bio = gen_bio = None
    if dc == 5 or r.hazard_class == 5:
        bio = biotest_for(ctx, WasteFlow(fkko_code=str(info.get("fkko") or ""),
                                         name=str(info.get("name") or ""),
                                         hazard_class=5))
        gen_bio = bio
        if bio:
            out["biotest"] = {k: bio.get(k) for k in ("number", "date", "lab",
                                                       "lab_attestation", "result",
                                                       "test_organisms", "foreign",
                                                       "doubt", "no_unsure",
                                                       "result_doubt", "ref")}
            # свой протокол биотестирования с сомнением — номер прочитан
            # нечётко (no_unsure) или выводы листов расходятся (result_doubt):
            # V класс он не подтверждает (в теле — «подлежит подтверждению»,
            # строка ⚠ с причиной — только в черновике, hazard_class.generate),
            # справка о V классе по той же записи — ЧЕРНОВИК_ (waste_passport.
            # v_class_draft_reason); расчёт класса — тоже ЧЕРНОВИК_ с той же
            # причиной, а не готовый документ рядом с черновиком справки
            # (М5-27, PROT-4)
            from ecodoc.development.hazard_class import (biotest_unconfirmed_reason,
                                                         foreign_biotest_warning)
            org_name = ctx.organization.short_name or ctx.organization.name
            unconfirmed = "" if bio.get("foreign") else biotest_unconfirmed_reason(bio)
            if unconfirmed:
                reasons.append(unconfirmed)
                # в пробелы — каждая причина своей строкой (тем же текстом, что
                # у справки о V классе: «протокол биотестирования: номер …» /
                # «выводы листов протокола биотестирования расходятся (…)»)
                for key in ("no_unsure", "result_doubt"):
                    if bio.get(key):
                        out["gaps"].append(biotest_unconfirmed_reason({key: bio[key]}))
            if bio.get("foreign"):
                # протокол другого лица (чужая серия) подтверждением V класса не
                # считается и в документ не печатается ни номером, ни датой, ни
                # лабораторией, ни заказчиком (В-006 п. 22, умолчание «чужое не
                # печатать, только предупреждать» подтверждено 26.11.2026): в
                # теле — «подлежит подтверждению» (генератору — только признак
                # чужого протокола), предупреждение с реквизитами — в warnings
                # и gaps ответа
                warn = foreign_biotest_warning(bio, org_name)
                out["warnings"].append(warn)
                out["gaps"].append(warn)
                gen_bio = {"foreign": True}
            elif bio.get("doubt") or unconfirmed:
                # заказчик биотеста не подтверждён (doubt, ЗА-20 / ЗБ-69) или
                # свой протокол с сомнением: в ответе — предупреждение (тот же
                # текст, что строка ⚠ в теле), документ — ЧЕРНОВИК_ с причиной:
                # пометка ⚠ печатается только в черновике (В-006 п. 22, doubt /
                # unconfirmed — черновик с пометкой)
                warn = foreign_biotest_warning(bio, org_name)
                out["warnings"].append(warn)
                if bio.get("doubt"):
                    out["gaps"].append(f"протокол биотестирования: {bio['doubt']}")
                    reasons.append(warn)
            elif bio.get("by_file"):
                # заказчик биотеста на листе не прочитан, свой по файлу-источнику
                out["gaps"].append(f"протокол биотестирования: {bio['by_file']}")
    is_draft = bool(reasons)                       # с причинами биотеста
    if is_draft:
        out["draft"] = "; ".join(reasons) + f"; документ выпущен как {DRAFT_PREFIX}"
    if body.get("save", 1):
        out_dir = workspace.results_dir(body["org"], body["site"]) / "класс_опасности"
        code = _hazard_file_code(info)
        # незавершённый расчёт — только «ЧЕРНОВИК_расчёт_класса_<код>.docx»
        # (префикс всему имени файла, как у паспортов и справок состава)
        fname = f"расчёт_класса_{code}.docx"
        if is_draft:
            fname = DRAFT_PREFIX + fname
        proto = info.get("protocol") or {}
        foreign = str(info.get("foreign_protocol") or "")
        if foreign:
            # протокол другого лица на площадке: ни номера, ни реквизитов в
            # теле при любом источнике состава (В-006 п. 22; ревизия 28.10 К1:
            # расчёт класса печатал номер протокола другого лица готовым
            # документом)
            proto = {}
        src_text = info["source"] + (f" ({proto.get('lab')})" if proto.get("lab") else "")
        if foreign and str(info.get("comp_kind") or "") == "protocol":
            # состав взят из чужого протокола (черновик — то же условие, что у
            # waste_passport.draft_reason): в основании — чей он и какой нужен.
            # Ручной ввод / паспорт / ООС — состав не из протокола: готовый
            # документ о протоколе не говорит, пробел о чужом остаётся в gaps
            # (ревью S2 № 1: готовый расчёт требовал протокол при ручном вводе).
            # Не приводятся номер протокола и лаборатория — так и сказано; чьё
            # это лицо, назван (как в draft_reason паспорта): прежнее «его
            # реквизиты не приводятся» рядом с названием и ИНН противоречило
            # само себе (ЗА-59; печатать ли название — решение владельца, В-006 п. 22)
            src_text = (f"{info['source']} — протокол выписан на другое лицо "
                        f"({foreign}); номер протокола и лаборатория в расчёте не "
                        f"приводятся; нужен протокол для "
                        f"{ctx.organization.short_name or ctx.organization.name}")
        basis = (f"Компонентный состав отхода — {src_text}"
                 + "; содержание приведено к 100 % и переведено в мг/кг; "
                   "Wi — по приложению № 4 и п. 11 Критериев (пр. № 158), "
                   "справочные значения БДО помечены в графе «Источник Wi».")
        path = generate(comps, out_dir / fname,
                        waste_name=info.get("name", ""), fkko=info.get("fkko", ""),
                        org_name=ctx.organization.name, org_inn=ctx.organization.inn,
                        basis=basis, protocol=proto, missing_wi=missing,
                        declared_class=info.get("hazard_class"), biotest=gen_bio,
                        draft=is_draft)
        if is_draft:
            # отметка «ЧЕРНОВИК — …» первой строкой тела (как у паспорта, М2)
            stamp_draft(path, "; ".join(reasons))
        out["path"] = str(path)
        # готовый расчёт вытесняет свой прежний черновик и наоборот; файл
        # занят (Word, OneDrive) — устаревший двойник остаётся, но не молча (ЗА-58)
        twin = path.with_name(path.name[len(DRAFT_PREFIX):] if is_draft
                              else DRAFT_PREFIX + path.name)
        try:
            if twin.exists():
                twin.unlink()
        except OSError:
            note = (f"устаревший файл {twin.name} не удалён — он открыт в другой программе "
                    f"или занят OneDrive; закройте и удалите его вручную, актуален {path.name}")
            out["warnings"].append(note)
            out["stale_note"] = note
        # выбор кода при конфликте (code_choice) меняет код расчёта: код
        # проекта ↔ код протокола (Х-13) — расчёт этого же отхода под другим
        # кодом остался от прежнего запуска и убирается, как прежний паспорт
        # (waste_passport._remove_stale)
        for old_code in _hazard_other_codes(ctx, info):
            for old in (out_dir / f"расчёт_класса_{old_code}.docx",
                        out_dir / f"{DRAFT_PREFIX}расчёт_класса_{old_code}.docx"):
                try:
                    if old.is_file():
                        old.unlink()
                        out.setdefault("removed", []).append(old.name)
                except OSError:
                    out["warnings"].append(
                        f"устаревший файл {old.name} (расчёт под прежним кодом) не удалён — "
                        f"он открыт в другой программе; удалите его вручную, актуален {path.name}")
    return out


def _hazard_file_code(info: dict) -> str:
    """Код в имени файла расчёта класса: цифры ФККО, без кода — наименование."""
    return re.sub(r"\D", "", str(info.get("fkko") or "")) or re.sub(
        r'[\\/:*?"<>|]', "_", str(info.get("name") or "отход"))[:60]


def _hazard_other_codes(ctx, info: dict) -> list[str]:
    """Другие коды, под которыми расчёт класса ЭТОГО отхода мог выйти в
    прежнем запуске: при конфликте кодов проекта и протокола выбор
    пользователя (code_choice) меняет код расчёта (hazard_class.for_waste,
    Х-13) — код проекта, если расчёт сейчас под кодом протокола, и наоборот.
    Код протокола, который сам стоит в перечне отходов или в справочнике
    паспортов, — отдельный отход: его расчёт не «другой код этого же»."""
    code = _hazard_file_code(info)
    listed = {re.sub(r"\D", "", str(w.fkko_code or "")) for w in ctx.wastes}
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    listed |= {re.sub(r"\D", "", str(p.get("fkko") or ""))
               for p in extra.get("waste_passports") or [] if isinstance(p, dict)}
    project = re.sub(r"\D", "", str(info.get("project_fkko") or ""))
    conflict = re.sub(r"\D", "", str(info.get("code_conflict") or ""))
    out = []
    for c in (project, conflict if conflict not in listed else ""):
        if c and c != code and c not in out:
            out.append(c)
    return out


_CADASTRAL_RX = re.compile(r"\d{2}:\d{2}:\d{6,7}:\d{1,6}")
_OOS_TITLE_PAGES = 6        # титул: имя объекта — в первых листах раздела
# титул и «Общие сведения» (первые листы + лист с этим заголовком): здесь
# ищутся улики ЧУЖОГО объекта — кадастровый номер, адрес другого объекта;
# свой кадастр и свой адрес ищутся по всему разделу (ЗА-62: адрес объекта
# только на 21-м листе делал свой ООС «чужим»)
_OOS_INFO_PAGES = 15
_OOS_GENERAL_RX = re.compile(r"^\s*\d{0,2}\.?\s*Общие сведения", re.M | re.I)
# слова адреса, по которым объект не узнать (есть в любом адресе)
_ADDR_STOP = frozenset({
    "санкт", "петербург", "санкт-петербург", "город", "города", "муниципальный",
    "муниципальное", "округ", "образование", "внутригородское", "федерального", "значения",
    "земельный", "участок", "область", "район", "улица", "литера", "дом", "корпус",
    "строение", "помещение", "территория", "адресу", "российская", "федерация", "обл",
    "тер", "вн", "наб", "набережная", "проспект", "шоссе", "пер", "переулок", "ул", "пр",
    "кадастровый", "номер", "квартал", "строительство", "строительства",
})
# без «москв», «ленинград», «петерб», «санкт»: это и начало названий улиц
# («Ленинградское шоссе», «Московский пр.», «Петербургское шоссе» — ЗА-61);
# регион и город отсекает разбор адреса по частям (_addr_parts), а не префикс
_ADDR_STOP_PREFIX = ("област", "муницип", "внутригор", "федеральн", "земельн", "участ",
                     "городск")
# обороты адреса без улицы: «муниципальный округ Правобережный», «внутригородское
# муниципальное образование города федерального значения Санкт-Петербурга» —
# имя округа объект не узнаёт (объект А: адрес объекта — только округ)
_ADDR_PHRASES = re.compile(
    r"внутригородск\w*\s+муниципальн\w*\s+образовани\w*(?:\s+города\s+федерального\s+значения)?"
    r"(?:\s+санкт-петербурга?)?|муниципальн\w*\s+округ\w*\s+\S+|муниципальн\w*\s+образовани\w*\s+\S+|"
    r"город\w*\s+федерального\s+значения|российск\w*\s+федераци\w*|ленинградск\w*\s+област\w*|"
    r"санкт-петербург\w*", re.I)
# Части адреса (ЗА-55, 61): регион/район/страна, город, посёлок — не признак
# объекта («тульская», «тула» есть в адресе любого объекта города и сходили
# за улицу); улица — часть с типом улицы; номер — основной (дом, владение,
# участок, здание) и корпус/строение. Текст — в нижнем регистре.
_ADDR_STREET = (r"(?:ул|улица|пр-кт|пр-т|просп|проспект|пр|ш|шоссе|наб|набережная|пер|переулок|б-р|"
                r"бульвар|бул|пл|площадь|проезд|пр-д|линия|тупик|аллея|тракт|мкр|микрорайон)")
# тип ПОСЛЕ имени («Заводская ул.», «Сенная пл., д. 2»): без «линия» —
# «Кабельная линия 10 кВ», «Воздушная линия» — не улицы (ревью U1: титул
# «Кабельная линия 10 кВ» делал свой ООС чужим); «пл» после имени — только с
# пометкой дома («Промышленная пл. 2» — площадка, не площадь)
_ADDR_STREET_AFTER = (r"(?:ул|улица|пр-кт|пр-т|просп|проспект|пр|ш|шоссе|наб|набережная|пер|переулок|б-р|"
                      r"бульвар|бул|пл|площадь|проезд|пр-д|тупик|аллея|тракт|мкр|микрорайон)")
# «домовладение 4», «дома 3 и 5» (несколько домов одного адреса — ревью U1)
_ADDR_HOUSE = (r"(?:земельн\w*\s+участ\w*|домовлад\w*|дома|д|дом|вл|влад\w*|уч|участ\w*|з/у|зд|здан\w*|"
               r"соор\w*)")
_ADDR_HOUSE2 = r"(?:корп\w*|к|стр|строен\w*)"
# номер целиком: «12/1», «25а» (буква без дефиса: «3-я линия» — порядковое число)
_ADDR_NO = r"\d{1,4}(?:[а-я](?![а-я\d]))?(?:/\d{1,4}(?:[а-я](?![а-я\d]))?)?"
# конец номера дома: не кусок дроби/кода, не «22-й км» и не величина
# («10 кВ», «5 м», «3 т»; «д. 5 кв. 12» — квартира, номер дома остаётся)
_ADDR_NO_END = (r"(?![\d.,:]\d)(?!\s*-?\s*(?:й|ой|ый|ий)?\s*км(?![а-я]))"
                r"(?!\s*(?:кв(?![а-я.])|(?:квт|мвт|мва|ква|мм|см|кг|шт|м|т)(?![а-я])|%|°))")
# «22-й км» перед номером дома («Киевское шоссе, 22-й км, вл. 4»)
_ADDR_KM = r"(?:\d{1,3}\s*-?\s*(?:й|ой|ый|ий)?\s*км\.?\s*,?\s*)"
_ADDR_HOUSE_RX = re.compile(rf"(?<![а-я]){_ADDR_HOUSE}(?:\.\s*|\s+|(?=\d))№?\s*(?P<no>{_ADDR_NO})(?![\d.,:]\d)")
_ADDR_HOUSE2_RX = re.compile(rf"(?<![а-я]){_ADDR_HOUSE2}(?:\.\s*|\s+|(?=\d))№?\s*(?P<no>{_ADDR_NO})(?![\d.,:]\d)")
_ADDR_TYPE_RX = re.compile(rf"(?<![а-я]){_ADDR_STREET}(?![а-я])")
# слова-типы целиком (не префиксы: «Владимирский пр.», «Строителей ул.» — имена)
_ADDR_TYPE_WORD = re.compile(
    r"ул|улица|пр-кт|пр-т|просп|проспект|пр|ш|шоссе|наб|набережная|пер|переулок|б-р|бульвар|бул|пл|"
    r"площадь|проезд|пр-д|линия|тупик|аллея|тракт|мкр|микрорайон|д|дом|дома|домовладение|вл|влад|"
    r"владение|уч|участок|земельный|з/у|зд|здание|соор|сооружение|корп|корпус|к|стр|строение|лит|"
    r"литер|литера|помещ|помещение|пом|кв|квартира|оф|офис|км")
# окончания прилагательных в названии улицы: «Красная Пресня» ↔ «Красной
# Пресни», «Заводская» ↔ «Заводской» — одна основа (ревью U1)
_ADDR_ADJ_END = re.compile(r"(?:ая|яя|ой|ей|ый|ий|ое|ее|ые|ие|ую|юю|ого|его|ому|ему|ым|им|ых|их)$")
_ADDR_REGION_RX = re.compile(r"(?<![а-я])(?:област\w*|обл|кра[йяюе]\w*|республик\w*|респ|автономн\w*|"
                             r"округ\w*|район\w*|р-н|россия|российск\w*|федераци\w*|рф)(?![а-я])")
_ADDR_CITY_PART = re.compile(r"^(?:г|гор|город)(?:\.\s*|\s+)(?=[а-я])")
_ADDR_VILLAGE_PART = re.compile(r"^(?:пгт|пос|п|поселок|с|село|д|дер|деревня|ст-ца|станица|х|хутор|рп|"
                                r"снт|днп|днт)(?:\.\s*|\s+)(?=[а-я])")
_FED_CITIES = frozenset({"москва", "санкт-петербург", "петербург", "спб", "севастополь"})
# город перед адресом в тексте раздела — «г. тула, ул. ленина» (с запятой
# после имени); «города федерального значения», «2025 г. раздел …» — не город
_ADDR_CITY_RX = re.compile(r"(?<![а-я\d])(?<!\d\s)(?:г\.\s*|г\s+|гор\.\s*|город\s+)"
                           r"(?!муниципальн|федеральн|внутригородск|значени)(?P<city>[а-я][а-я\-]{2,})(?=\s*[,;])")
# адрес в тексте раздела: «ул. ленина, д. 5», «улица пушкина, участок
# 5», «садовая наб., земельный участок 12», «заводская ул., 23»,
# «ленинградское шоссе, вл. 25»; и обратный порядок «дом 2 … по ул. новосёлов»
_ADDR_ST_BEFORE = re.compile(rf"(?<![а-я]){_ADDR_STREET}(?:\.\s*|\s+)(?:им(?:ени|\.)\s*)?"
                             r"(?P<name>(?:\d{1,2}-[а-я]{1,2}\s+)?[а-я][а-я\-]{2,}(?:\s+[а-я][а-я\-]{2,})?)")
_ADDR_ST_AFTER = re.compile(rf"(?<![а-я])(?P<name>(?:[а-я][а-я\-]{{2,}}\s+)?[а-я][а-я\-]{{2,}})\s+"
                            rf"(?P<type>{_ADDR_STREET_AFTER})(?![а-я])\.?")
_ADDR_NO_AFTER = re.compile(rf"\s*,?\s*{_ADDR_KM}?(?:(?P<hm>{_ADDR_HOUSE})(?:\.\s*|\s+|(?=\d))№?\s*)?"
                            rf"(?P<no>{_ADDR_NO}){_ADDR_NO_END}")
# ещё номера того же адреса: «д. 3, д. 5» — с пометкой дома; после «дома»,
# «участки» — и без неё («дома 3 и 5»)
_ADDR_NO_MORE = re.compile(rf"\s*(?:,|и)\s*(?:(?P<hm>{_ADDR_HOUSE})(?:\.\s*|\s+|(?=\d))№?\s*)?"
                           rf"(?P<no>{_ADDR_NO}){_ADDR_NO_END}")
_ADDR_PLURAL_HOUSE = re.compile(r"дома|домов|участки|участков|уч-ки|владения|здания")
_ADDR_NO_BEFORE = re.compile(rf"(?<![а-я]){_ADDR_HOUSE}(?:\.\s*|\s+|(?=\d))№?\s*(?P<no>{_ADDR_NO})"
                             rf"(?:\s*,?\s*(?:{_ADDR_HOUSE2}|лит\w*)\.?\s*[\dа-я]{{1,4}})*\s*,?\s*(?:по|на)\s+"
                             rf"{_ADDR_STREET}(?:\.\s*|\s+)(?P<name>[а-я][а-я\-]{{2,}}(?:\s+[а-я][а-я\-]{{2,}})?)")
# адресный оборот перед улицей без номера («по адресу: …», «адрес объекта:»);
# «участок расположен в квартале, ограниченном: с севера ул. …» — соседние
# улицы, не адрес
_ADDR_CONTEXT_RX = re.compile(r"по\s+адресу|адрес\w*\s*(?:объекта|предприятия|площадки|участка)?\s*:")
# адрес объекта ГЛУБОКО в разделе (за титулом и «Общими сведениями») — только
# полный адрес (с городом) или в адресном обороте («…, расположенный по
# адресу: …», «находится», «адрес»), и не адрес организации сразу после её
# имени: «Отходы передаются ООО «…» (г. Тула, ул. Кирова, д. 8)» — адрес
# получателя, а не объекта (ревью U1)
_ADDR_DEEP_CONTEXT_RX = re.compile(r"адрес|располож\w*|находит\w*|размещ\w*\s+(?:на|по|в)\s")
_ADDR_COUNTERPARTY_RX = re.compile(
    r"(?<![а-я])(?:ооо|ао|пао|зао|оао|ип|фгуп|гуп|муп|гбу|гку|ано|нко)\s*[«\"][^»\"]{1,80}[»\"]\s*[,(]?\s*"
    r"(?:\d{6}\s*,?\s*)?(?:[а-я\-]+\s+(?:обл\.?|област\w*|кра[йя])\s*,?\s*)?(?:(?:г|гор)\.\s*[а-я\-]+\s*,?\s*)?"
    rf"(?:{_ADDR_STREET}(?:\.\s*|\s+))?$")
# «текст раздела читается» (ревью U1): улицы объекта нет нигде в читаемом
# разделе — это улика «раздел другого объекта», а не «проверить нечем».
# Читаемый — не меньше 5 листов с текстом (от 50 букв) и 2000 букв всего,
# мусорных знаков OCR не больше 1 %, битых слов (латиница внутри, цифра между
# буквами, четыре согласных подряд без гласных) не больше 6 %. Калибровка
# (07.11.2026, кэши ООС трёх объектов и протоколов):
# настоящие тексты — 0,05–0,5 % мусора и 0,3–3 % битых слов (приложения с
# таблицами — до 6 %), тот же раздел с порчей 3 % букв (OCR) — 8 % битых слов
_OOS_READ_PAGES = 5
_OOS_READ_LETTERS = 2000
_OOS_READ_JUNK = 0.01
_OOS_READ_BROKEN = 0.06
_OOS_JUNK_RX = re.compile(r"[^а-яa-z0-9\s.,;:!?()«»\"'\-–—/№%+=*°²³×<>\[\]_|…‐−§]")
_OOS_BROKEN_RX = re.compile(r"[a-z]|[а-я]\d|\d[а-я]{1,2}\d|^[^аеиоуыэюя\d]{4,}$")
# реквизиты организаций (проектировщик на титуле, лаборатория): телефон,
# e-mail, ИНН рядом; роль перед адресом без «по адресу» после неё
_ADDR_REQUISITES_RX = re.compile(r"e-?mail|эл\.?\s*почт|(?<![а-я])тел(?:\.|:|ефон)|факс|(?<![а-я])инн(?![а-я])|"
                                 r"огрн|(?<![а-я])кпп(?![а-я])|р/с|(?<![а-я])бик(?![а-я])|www\.|http")
_ADDR_ROLE_RX = re.compile(r"заказчик|застройщик|проектировщик|разработчик|подрядчик|исполнитель|"
                           r"лаборатори|юридическ\w*\s+адрес|почтов\w*\s+адрес")
# «ИП Иванов», «индивидуальный предприниматель Иванов И.И.» в имени объекта —
# имя владельца, а не объекта: на титуле ООС его может не быть («проверить
# нечем», а не «раздел ООС другого объекта»)
_IP_NAME_RX = re.compile(r"(?:[Ии]ндивидуальн\w*\s+[Пп]редпринимател\w*|(?<![А-Яа-яЁё])ИП)\s+[А-ЯЁ][а-яё\-]+"
                         r"(?:\s+[А-ЯЁ]\.\s*(?:[А-ЯЁ]\.)?|(?:\s+[А-ЯЁ][а-яё\-]+){0,2})")
# слова названия объекта, общие для любой стройки: сами по себе объект не
# узнают («Строительство школы на 550 мест» находило «строительство» на титуле
# любого ООС стройки — ревью G2)
_NAME_STOP = frozenset({
    "объект", "объекта", "объектов", "здание", "здания", "зданий", "дом", "дома", "домов",
    "жилой", "жилого", "жилых", "жилое", "нежилое", "нежилого", "нежилых", "сооружение",
    "сооружения", "сооружений", "комплекс", "комплекса", "участок", "участка", "участке",
    "территория", "территории", "помещение", "помещения", "помещений", "работы", "работ",
    "проект", "проекта", "этап", "этапа", "очередь", "очереди", "корпус", "корпуса", "литера",
    "мест", "места", "назначения", "общего", "общественного", "новый", "новое", "новая",
    "размещение", "размещения", "создание", "создания", "возведение", "возведения",
    "санкт-петербург", "санкт-петербурга", "город", "города", "адресу", "адрес", "расположенного",
    "расположенный", "многоквартирный", "многоквартирного", "многоквартирных",
})
_NAME_STOP_PREFIX = ("строительств", "реконструкц", "проектиров", "капитальн", "многоквартирн",
                     "документац", "строящ", "проектируем", "подлежащ")


def _stem(tok: str) -> str:
    """Основа слова для сверки падежей: «школы»/«школа» → «школ»,
    «Заводская»/«Заводской» → «заводск», «обслуживания» → «обслуживан»."""
    if len(tok) >= 8:
        return tok[:-2]
    if len(tok) >= 5:
        return tok[:-1]
    return tok


def _street_stem(tok: str) -> str:
    """Основа слова названия улицы: окончание прилагательного снимается
    целиком («красная»/«красной» → «красн», «заводского» →
    «заводск»; ревью U1: «ул. Красной Пресни» не узнавалась), иначе —
    как _stem («ленина» → «ленин», «мира» → «мира»)."""
    m = _ADDR_ADJ_END.search(tok)
    if m and m.start() >= 3:
        return tok[:m.start()]
    return _stem(tok)


def _house_no(text: str) -> str:
    """Номер дома/участка в одном написании: «12 / 1» → «12/1», «25А» → «25а»."""
    return re.sub(r"\s+", "", str(text or "").lower().replace("ё", "е"))


def _addr_parts(text: str) -> tuple[list[str], list[str]]:
    """(основы слов улицы, номера дома/участка) из адреса объекта.

    Адрес разбирается по частям (между запятыми): регион, район, страна,
    город, индекс, «Санкт-Петербург», «муниципальный округ …» — не признак
    объекта (ЗА-55: «тульская», «тула» есть в адресе любого объекта города
    и сходили за улицу). Улица — часть с типом улицы («ул.», «шоссе», «наб.»,
    …; «Ленинградское шоссе» — улица, а не регион, ЗА-61); такой части нет —
    прочие слова адреса, затем название посёлка/деревни (не города).
    Номера — основной (дом, владение, участок, здание; «12/1», «25а»
    целиком, ЗА-61) первым, затем корпус/строение; номер без пометки
    («Заводская ул., 23») — основной; кадастровый номер и годы номерами не
    считаются. Адрес из одного округа даёт ([], [])."""
    low = str(text or "").lower().replace("ё", "е")
    low = _CADASTRAL_RX.sub(" ", re.sub(r"\s*:\s*", ":", low))
    low = re.sub(r"\([^)]*\)", " ", low)                 # «(кадастровый номер …)»
    low = re.sub(r"(\d)\s*/\s*(\d)", r"\1/\2", low)
    low = _ADDR_PHRASES.sub(",", low)
    street: list[str] = []
    loose: list[str] = []
    village: list[str] = []
    main: list[str] = []
    second: list[str] = []
    for raw in re.split(r"[,;\n]+", low):
        part = f" {raw.strip()} "
        part = re.sub(rf"(?<![\d/]){_ADDR_KM}", " ", part)      # «22-й км» — не номер дома
        for rx, bucket in ((_ADDR_HOUSE_RX, main), (_ADDR_HOUSE2_RX, second)):
            bucket += [_house_no(m.group("no")) for m in rx.finditer(part)]
            part = rx.sub(" ", part)
        part = part.strip(" .-")
        if not part or re.fullmatch(r"\d{6}", part):        # индекс
            continue
        is_street = bool(_ADDR_TYPE_RX.search(part))
        if not is_street:
            if _ADDR_REGION_RX.search(part) or _ADDR_CITY_PART.match(part) or part in _FED_CITIES:
                continue                                     # регион, район, город
            if _ADDR_VILLAGE_PART.match(part):
                village += [_street_stem(t) for t in re.findall(r"[а-я][а-я\-]{3,}",
                                                                _ADDR_VILLAGE_PART.sub("", part))]
                continue
        for tok in re.findall(r"[а-яa-z0-9][а-яa-z0-9/\-]*", part):
            t = tok.strip("-")
            if re.fullmatch(_ADDR_NO, t):
                if not (len(t) == 4 and t[:2] in ("19", "20")):
                    (second if main else main).append(_house_no(t))
                continue
            if len(t) < 4 or t in _ADDR_STOP or t.startswith(_ADDR_STOP_PREFIX) \
                    or _ADDR_TYPE_WORD.fullmatch(t) or re.search(r"\d", t):
                continue
            (street if is_street else loose).append(_street_stem(t))
    words = street or loose or village
    return list(dict.fromkeys(words)), list(dict.fromkeys(main + second))


def _addr_cities(text: str) -> list[str]:
    """Город из адреса объекта («г. Тула» → «тула»; «Москва» отдельной
    частью) — «ул. Ленина, д. 5» другого города своей не считается."""
    low = str(text or "").lower().replace("ё", "е")
    out = [m.group("city") for m in _ADDR_CITY_RX.finditer(low)]
    out += [p.strip(" .") for p in re.split(r"[,;\n]+", low) if p.strip(" .") in _FED_CITIES]
    return list(dict.fromkeys(out))


def _same_word(a: str, b: str) -> bool:
    """Одно слово в разных падежах: «тула»/«тулы», «москва»/«москвы»."""
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n >= 3 and n >= min(len(a), len(b)) - 1


def _street_is(words: list[str], name: str) -> bool:
    """Улица адреса из текста — улица объекта: каждая основа улицы объекта —
    начало слова названия с окончанием до трёх букв («ленин» — «ленина»,
    но не «ленинградское»)."""
    toks = re.findall(r"[а-я0-9\-]+", str(name or ""))
    return bool(words) and all(any(t.startswith(w) and len(t) - len(w) <= 3 for t in toks)
                               for w in words)


def _no_match(ours: str, theirs: str) -> str:
    """Номер дома/участка: «exact» — тот же; «partial» — то же число с
    другой дробью/литерой (12 против 12/1); «» — другой."""
    if not ours or not theirs:
        return ""
    if ours == theirs:
        return "exact"
    a, b = re.match(r"\d+", ours), re.match(r"\d+", theirs)
    return "partial" if a and b and a.group(0) == b.group(0) else ""


def _nos_match(ours: str, nos: list) -> str:
    """_no_match против всех номеров одного адреса («д. 3, д. 5»): «exact»,
    если хоть один тот же; иначе «partial», если хоть один наполовину."""
    hows = {_no_match(ours, n) for n in (nos or [])}
    return "exact" if "exact" in hows else ("partial" if "partial" in hows else "")


def _oos_readable(flat: list[str]) -> bool:
    """Текст раздела ООС читается (ревью U1): листов с текстом и букв
    достаточно, мусорных знаков и битых слов OCR мало (_OOS_READ_*). Нет —
    отсутствие улицы объекта в тексте ничего не доказывает («проверить
    нечем»)."""
    full = [p for p in flat if len(re.findall(r"[а-я]", p)) >= 50]
    if len(full) < _OOS_READ_PAGES:
        return False
    text = " ".join(full)
    if len(re.findall(r"[а-я]", text)) < _OOS_READ_LETTERS:
        return False
    if len(_OOS_JUNK_RX.findall(text)) > _OOS_READ_JUNK * len(re.sub(r"\s", "", text)):
        return False
    words = [w for w in re.findall(r"[а-яa-z0-9]+", text) if re.search(r"[а-я]", w)]
    broken = sum(1 for w in words if _OOS_BROKEN_RX.search(w))
    return bool(words) and broken <= _OOS_READ_BROKEN * len(words)


def _addr_adjacent(text: str, word: str, num: str) -> list[dict]:
    """Слово улицы/посёлка объекта и сразу за ним номер дома — для адресов
    без типа улицы («г. тула, кирова, 8», «д. ивановка, 15», «ул. им.
    кирова (д. 8)»): [{nos, city, start, end, raw}] как у _addr_statements
    (requisites — нет), только то число, что у объекта, целиком или
    наполовину (12 против 12/1)."""
    if not word or not num:
        return []
    base = re.escape(re.match(r"\d+", num).group(0)) if re.match(r"\d+", num) else re.escape(num)
    rx = re.compile(rf"(?<![а-я]){re.escape(word)}[а-я]{{0,3}}\.?\s*[,(]?\s*{_ADDR_KM}?"
                    rf"(?:{_ADDR_HOUSE}(?:\.\s*|\s+|(?=\d))№?\s*)?(?P<no>{base}(?:[а-я](?![а-я\d]))?"
                    rf"(?:/\d{{1,4}}(?:[а-я](?![а-я\d]))?)?){_ADDR_NO_END}(?![\d/])")
    out: list[dict] = []
    for m in rx.finditer(text):
        cm = list(_ADDR_CITY_RX.finditer(text[max(0, m.start() - 60):m.start()]))
        out.append({"name": "", "no": _house_no(m.group("no")), "nos": [_house_no(m.group("no"))],
                    "city": cm[-1].group("city") if cm else "", "start": m.start(), "end": m.end(),
                    "raw": text[m.start():m.end()].strip(" ,.;("),
                    "requisites": _addr_requisites(text, m.start(), m.end())})
    return out


def _addr_requisites(text: str, start: int, end: int) -> bool:
    """Адрес text[start:end] — реквизиты организации: телефон, e-mail,
    ИНН/ОГРН рядом (после адреса или перед ним), проектировщик/заказчик/
    лаборатория перед адресом — без «по адресу» между ними."""
    lead = text[max(0, start - 160):start]
    off = max(0, len(lead) - 120)
    ends = [m.end() for m in _ADDR_ROLE_RX.finditer(lead)]
    ends += [off + m.end() for m in _ADDR_REQUISITES_RX.finditer(lead[off:])]
    return bool(_ADDR_REQUISITES_RX.search(text[end:end + 100])) or any(
        not re.search(r"по\s+адресу", lead[e:]) for e in ends)


def _addr_statements(text: str) -> list[dict]:
    """Адреса в тексте листа раздела ООС (нижний регистр, пробелы
    схлопнуты): улица с типом — с номером дома/участка сразу за ней
    («ул. ленина, д. 5», «садовая наб., земельный участок 12»,
    «заводская ул., 23») или перед ней («дом 2, литера ж по ул. …»), без
    номера — только в адресном обороте («по адресу: …», «г. тула, ул. …»);
    упоминание улицы («с востока – ул. заводская») адресом не считается.
    requisites — реквизиты организации (телефон, e-mail, ИНН/ОГРН рядом —
    после адреса или перед ним; проектировщик/заказчик/лаборатория перед
    адресом; в обоих случаях без «по адресу» между ними): улика «другой
    объект» из них не берётся.
    Номеров у адреса может быть несколько («ул. ленина, д. 3, д. 5», «дома
    3 и 5» — nos); «22-й км» перед номером дома пропускается («киевское
    шоссе, 22-й км, вл. 4»); число с единицей («кабельная линия 10 кв») —
    не номер дома; «линия» после имени — не улица, «пл» после имени —
    улица только с пометкой дома («сенная пл., д. 2», но не «промышленная
    пл. 2» — площадка; ревью U1).
    → [{name, no, nos, city, start, end, raw, requisites}]"""
    found: list[dict] = []

    def add(name: str, nos: list, start: int, end: int) -> None:
        cm = list(_ADDR_CITY_RX.finditer(text[max(0, start - 60):start]))
        city = cm[-1].group("city") if cm else ""
        if not nos and not (city or _ADDR_CONTEXT_RX.search(text[max(0, start - 90):start])):
            return
        found.append({"name": name.strip(), "no": nos[0] if nos else "", "nos": list(nos), "city": city,
                      "start": start, "end": end, "raw": text[start:end].strip(" ,.;"),
                      "requisites": _addr_requisites(text, start, end)})

    for rx in (_ADDR_ST_BEFORE, _ADDR_ST_AFTER):
        for m in rx.finditer(text):
            tail = _ADDR_NO_AFTER.match(text, m.end())
            nos, end = [], m.end()
            if tail and not (tail.group("hm") is None and re.fullmatch(r"(?:19|20)\d\d", tail.group("no"))) \
                    and not ("type" in m.groupdict() and m.group("type") == "пл" and tail.group("hm") is None):
                nos, end = [_house_no(tail.group("no"))], tail.end()
                plural = bool(tail.group("hm") and _ADDR_PLURAL_HOUSE.fullmatch(tail.group("hm")))
                while True:                                  # «д. 3, д. 5», «дома 3 и 5»
                    more = _ADDR_NO_MORE.match(text, end)
                    if not more or not (more.group("hm") or plural):
                        break
                    nos.append(_house_no(more.group("no")))
                    end = more.end()
            add(m.group("name"), nos, m.start(), end)
    for m in _ADDR_NO_BEFORE.finditer(text):
        add(m.group("name"), [_house_no(m.group("no"))], m.start(), m.end())
    out: list[dict] = []
    for s in sorted(found, key=lambda s: (s["start"], -(s["end"] - s["start"]))):
        if out and s["start"] < out[-1]["end"]:            # одна улица двумя выражениями
            if s["no"] and not out[-1]["no"]:
                out[-1] = s
            continue
        out.append(s)
    return out


def _oos_address_verdict(addr: str, flat: list[str], info_idx: list[int], fname: str,
                         cache: dict) -> tuple:
    """Сверка адреса объекта с разделом ООС (шаг 2 _oos_section_match;
    ЗА-55, 61, 62). flat — листы раздела (нижний регистр, пробелы
    схлопнуты), info_idx — титул и «Общие сведения», cache — адреса листов
    (_addr_statements) на все объекты.

    Сначала адрес раздела на титуле (первые листы, не реквизиты
    проектировщика/заказчика): улица и номер объекта — свой; та же улица с
    другим номером, другой адрес, тот же адрес в другом городе — чужой
    (соседние дома той же улицы в «Общих сведениях» — объект А,
    л. 11–15: «ул. заводская, д. 3» — адресом раздела не считаются).
    Адреса на титуле нет — улица и номер объекта где угодно в разделе (ЗА-62:
    адрес только на 21-м листе; за титулом и «Общими сведениями» — только в
    адресном обороте «расположенный по адресу», не адрес получателя отходов
    и не реквизиты), в том числе без типа улицы («д. ивановка, 15»).
    Не нашёлся — чужой: при улике в «Общих сведениях» (та же улица с другим
    номером, адрес другого объекта) и — ревью U1 — когда текст раздела
    читается (_oos_readable): улицы объекта нет нигде либо она есть, но не
    адресом объекта с его номером. (None, "") — проверить нечем: номер
    совпал наполовину (12 против 12/1); текст не читается (OCR, мало
    листов) и улик нет."""
    words, nums = _addr_parts(addr)
    if not words:
        return None, ""
    cities = _addr_cities(addr)
    info_set = set(info_idx)
    order = list(info_idx) + [i for i in range(len(flat)) if i not in info_set]
    rxs = [re.compile(rf"(?<![а-я]){re.escape(w)}[а-я]{{0,3}}(?![а-я])") for w in words]
    seen = [i for i in order if all(rx.search(flat[i]) for rx in rxs)]
    short = addr[:70]

    def stmts(i: int) -> list[dict]:
        if i not in cache:
            cache[i] = _addr_statements(flat[i])
        return cache[i]

    def readable() -> bool:
        if "readable" not in cache:
            cache["readable"] = _oos_readable(flat)
        return cache["readable"]

    def city_ok(s: dict) -> bool:
        return not (cities and s["city"] and not any(_same_word(c, s["city"]) for c in cities))

    def where(i: int) -> str:
        return "" if i in info_set else f" (лист {i + 1})"

    def found() -> tuple:
        return True, f"адрес объекта в разделе ООС: «{words[0]}» и № {nums[0]} рядом"

    def same_street(s: dict) -> tuple:
        return False, (f"в разделе ООС «{fname}» улица объекта («{words[0]}») есть, а номера "
                       f"дома/участка {', '.join(nums)} нет — там «{s['raw']}»: раздел ООС "
                       f"другого объекта на той же улице; сверьте")

    def other_city(s: dict) -> tuple:
        return False, (f"в разделе ООС «{fname}» адрес «{s['raw']}» — в другом городе "
                       f"(«{s['city']}», у объекта — «{cities[0]}»): раздел ООС другого объекта")

    # 1. адрес раздела на титуле
    title = [s for i in range(min(_OOS_TITLE_PAGES, len(flat))) for s in stmts(i)
             if not s["requisites"] and s["nos"]]
    if title:
        ours = [s for s in title if _street_is(words, s["name"])]
        if not nums:
            if any(city_ok(s) for s in ours):
                return True, f"улица объекта («{words[0]}») в разделе ООС (номера в адресе объекта нет)"
            if ours:
                return other_city(ours[0])
            return False, (f"адрес объекта «{short}» в разделе ООС «{fname}» не найден: на титуле — "
                           f"адрес «{title[0]['raw']}»: раздел ООС другого объекта")
        hit = [s for s in ours if _nos_match(nums[0], s["nos"]) == "exact"]
        if any(city_ok(s) for s in hit):
            return found()
        if any(_nos_match(nums[0], s["nos"]) == "partial" and city_ok(s) for s in ours):
            return None, ""                # 12 против 12/1 — тот ли дом, не сказать
        if hit:
            return other_city(hit[0])
        if ours:
            return same_street(ours[0])
        return False, (f"адрес объекта «{short}» в разделе ООС «{fname}» не найден: на титуле — "
                       f"адрес «{title[0]['raw']}»: раздел ООС другого объекта")
    # 2. адреса на титуле нет — по всему разделу
    if not nums:
        if seen:
            return True, f"улица объекта («{words[0]}») в разделе ООС (номера в адресе объекта нет){where(seen[0])}"
    partial, foreign = False, None
    for i in seen if nums else []:
        deep = i not in info_set
        cands = [s for s in stmts(i) if s["nos"] and _street_is(words, s["name"])]
        for w in words:                                               # без типа улицы
            cands += _addr_adjacent(flat[i], w, nums[0])
        for s in cands:
            # за титулом и «Общими сведениями» — полный адрес (с городом) или
            # адресный оборот; не реквизиты и не адрес организации после имени
            if deep:
                lead = flat[i][max(0, s["start"] - 250):s["start"]]
                if s["requisites"] or _ADDR_COUNTERPARTY_RX.search(lead) or \
                        not (s["city"] or _ADDR_DEEP_CONTEXT_RX.search(lead)):
                    continue
            how = _nos_match(nums[0], s["nos"])
            if how == "exact" and city_ok(s):
                ok, why = found()
                return ok, why + where(i)
            if how == "exact":
                foreign = foreign or s
            elif how == "partial" and city_ok(s):
                partial = True
    if partial:
        return None, ""
    if foreign is not None:
        return other_city(foreign)
    info = [s for i in info_idx for s in stmts(i) if not s["requisites"]]
    same = [s for s in info if nums and s["nos"] and _street_is(words, s["name"])]
    if same:
        return same_street(same[0])
    if not seen:
        other = [s for s in info if not _street_is(words, s["name"])]
        if other:
            return False, (f"адрес объекта «{short}» в разделе ООС «{fname}» не найден, а на титуле/"
                           f"в общих сведениях — адрес «{other[0]['raw']}»: раздел ООС другого объекта")
        if readable():                      # ревью U1: читаемый раздел без улицы объекта — чужой
            return False, (f"адрес объекта «{short}» в разделе ООС «{fname}» не найден: «{words[0]}» "
                           f"в тексте раздела нет ни на одном листе — раздел ООС другого объекта")
        return None, ""                    # текст не читается (OCR, мало листов) — проверить нечем
    if readable():
        return False, (f"адрес объекта «{short}» в разделе ООС «{fname}» не найден: «{words[0]}» "
                       f"встречается{where(seen[0]) or ' (титул/общие сведения)'}, но не адресом объекта"
                       f"{' с № ' + nums[0] if nums else ''} — похоже, раздел ООС другого объекта; сверьте")
    return None, ""                        # адреса объекта в разделе не прочитано — проверить нечем


def _name_tokens(text: str) -> list[str]:
    """Основы значимых слов названия объекта/ОКС (от пяти букв, без общих
    слов стройки): «Здание бытового обслуживания» → [«бытово», «обслуживан»]."""
    out: list[str] = []
    for tok in re.findall(r"[а-яa-z\-]+", str(text or "").lower().replace("ё", "е")):
        t = tok.strip("-")
        if len(t) < 5 or t in _NAME_STOP or t.startswith(_NAME_STOP_PREFIX):
            continue
        out.append(_stem(t))
    return list(dict.fromkeys(out))


def _oos_section_match(ctx, site_dir, sha: str, rec: dict) -> tuple:
    """Тот ли раздел ООС лежит в исходниках площадки (волна A, М10; оговорка
    DEX-2 к «твёрдому» has_oos_section): объект базы против текста раздела.

    1. Кадастровый номер — где угодно в разделе; на титуле/в «Общих
       сведениях» чужой номер при отсутствии своего — чужой раздел.
    2. Адрес (ЗА-55, 61, 62; _oos_address_verdict): улица объекта — только
       часть адреса с улицей (регион, город, район улицей не считаются,
       _addr_parts) — и её номер дома/участка в адресе раздела, где угодно в
       разделе (адрес на 21-м листе — тоже свой, в адресном обороте), в том
       же городе; номер — сразу за улицей или с пометкой дома («Раздел 8»,
       «22-й км», «10 кВ» номером дома не считаются), «12/1», «25а» целиком,
       «д. 3, д. 5» — оба. Чужой — при улике на титуле/в «Общих сведениях»
       (та же улица с другим номером, адрес другого объекта; адрес в
       реквизитах проектировщика/заказчика/лаборатории — не улика, тот же
       адрес в другом городе) и когда текст раздела читается, а адреса
       объекта в нём нет (ревью U1: завод с адресом «промзона» без улицы был
       «своим» для любого объекта города). Номер совпал наполовину (12
       против 12/1), текст не читается (OCR, мало листов) и улик нет —
       проверить нечем.
    3. Имя объекта/ОКС на титуле (два значимых слова или самое длинное;
       общие слова стройки и «ИП Фамилия» не считаются) — когда в адресе
       объекта улицы нет; при адресе, который проверить нечем, имя может
       только подтвердить свой раздел.
    (True, почему) — свой; (False, почему) — другого объекта; (None, "") —
    проверить нечем (титул в кэше не сохранён, у объекта нет кадастра/
    адреса/имени, одно случайное слово, адрес не прочитан) — считается своим
    (dex-вердикт В4: твёрдо).
    Годы НЕ сверяются: проектирование 2022/23 → экспертиза → РНС 2026 —
    обычная хронология, корректировка после РНС законна; правило «±3 года от
    РНС» делало свой ООС объекта Б чужим (ревью G2). Оговорка (ЗА-63,
    решение принято): старый ООС того же объекта (тот же кадастр/адрес)
    другого этапа или года — тоже «свой»."""
    from ecodoc.intake import textcache
    objs = list(getattr(ctx, "objects", None) or [])
    if not objs or not sha:
        return None, ""
    doc = textcache.load(site_dir, sha)
    if doc is None:
        return None, ""
    pages = [str(p or "") for p in (getattr(doc, "pages", None) or [])]
    if not any(p.strip() for p in pages):
        return None, ""
    fname = str(rec.get("file") or "ООС")

    def _norm(text: str) -> str:
        return re.sub(r"[ \t]+", " ", text).lower().replace("ё", "е")

    general = [i for i, p in enumerate(pages) if _OOS_GENERAL_RX.search(p)][:2]
    info_idx = list(range(min(_OOS_INFO_PAGES, len(pages))))
    for i in general:
        info_idx += [j for j in (i, i + 1) if j < len(pages) and j not in info_idx]
    title = _norm("\n".join(pages[:_OOS_TITLE_PAGES]))
    info = _norm("\n".join(pages[i] for i in info_idx))

    def _cads(text: str) -> set:
        return set(_CADASTRAL_RX.findall(re.sub(r"\s*:\s*", ":", text)))

    # 1. кадастровый номер — самый надёжный признак объекта (у объектов А и
    #    Б он на листе 7, в «Общих сведениях», не на титуле)
    obj_cad = {re.sub(r"\s+", "", str(getattr(o, "cadastral", "") or "")) for o in objs}
    pe = ctx.extra.get("permit_extract") if isinstance(ctx.extra, dict) else None
    if isinstance(pe, dict):
        obj_cad |= {re.sub(r"\s+", "", str(c)) for c in (pe.get("cadastrals") or [])}
    obj_cad.discard("")
    if obj_cad:
        both = _cads("\n".join(pages)) & obj_cad
        if both:
            return True, f"кадастровый номер {sorted(both)[0]} объекта найден в разделе ООС"
        doc_cad = _cads(info)
        if doc_cad:
            return False, (f"в разделе ООС «{fname}» (титул, общие сведения) кадастровый номер "
                           f"{', '.join(sorted(doc_cad)[:3])}, а у объекта — "
                           f"{', '.join(sorted(obj_cad))}: раздел ООС другого объекта")
    # 2. адрес объекта: улица + номер дома/участка (ЗА-55, 61, 62) — по
    #    объектам; свой хоть у одного — свой, чужой — только если у всех
    #    объектов с улицей в адресе чужой, иначе проверить нечем
    flat = [re.sub(r"(\d)\s*/\s*(\d)", r"\1/\2", re.sub(r"\s+", " ", _norm(p))) for p in pages]
    cache: dict = {}
    addr_checked, unsure, why_not = False, False, ""
    for o in objs:
        addr = str(getattr(o, "address", "") or "")
        if not _addr_parts(addr)[0]:
            continue                        # адрес без улицы (только округ/город)
        addr_checked = True
        verdict, why = _oos_address_verdict(addr, flat, info_idx, fname, cache)
        if verdict is True:
            return True, why
        if verdict is None:
            unsure = True
        elif not why_not:
            why_not = why
    if addr_checked and not unsure:
        return False, why_not
    # 3. имя объекта / ОКС на титуле («ИП Фамилия» — не имя объекта: титул
    #    ООС его не обязан называть)
    names: list[str] = []
    for o in objs:
        names += _name_tokens(_IP_NAME_RX.sub(" ", f"{getattr(o, 'oks_name', '') or ''} "
                                                   f"{getattr(o, 'name', '') or ''}"))
    names = list(dict.fromkeys(names))
    if not names:
        return None, ""
    hits = [t for t in names if t in title]
    if hits and (len(hits) >= 2 or max(names, key=len) in hits):
        return True, "объект на титуле ООС («" + "», «".join(hits[:3]) + "»)"
    if addr_checked:
        return None, ""                     # адрес проверить нечем — имя только подтверждает
    if not hits:
        nm = str(getattr(objs[0], "oks_name", "") or getattr(objs[0], "name", "") or "")[:60]
        return False, (f"объект «{nm}» на титуле раздела ООС «{fname}» не упомянут (нет слов "
                       f"{', '.join('«' + t + '»' for t in names[:4])}): раздел ООС другого объекта")
    return None, ""                         # одно случайное слово — проверить нечем


def _oos_status(ctx, site_dir) -> dict:
    """Состояние ООС по площадке: есть ли документ, извлечены ли нормативы,
    можно ли переразобрать без исходника — и человеческая подсказка.

    has_oos_section — в исходниках именно раздел ООС (doc_type == "oos") и
    он про этот объект (_oos_section_match: кадастр/адрес/имя); при
    нескольких разделах ООС сверяются все: свой — хоть один совпал или
    проверить нечем ни у одного; section_check — почему совпал (или почему не
    совпал первый чужой; пусто — проверить нечем, считается своим); file/sha
    — совпавшего раздела (волна A, М10; ревью G2)."""
    from ecodoc.intake import sources, textcache
    docs = sources.load(site_dir).get("docs") or {}
    oos = [(sha, rec) for sha, rec in docs.items()
           if str(rec.get("doc_type") or "") in ("oos", "pnoolr")
           or any(k in str(rec.get("file") or "").upper() for k in ("ООС", "ПМООС", "ПНООЛР"))]
    have = bool(isinstance(ctx.extra, dict) and ctx.extra.get("oos_wastes"))
    # именно раздел ООС (не ПНООЛР и не файл со словом «ООС» в имени) — и
    # про этот объект (волна A, М10)
    sections = [(sha, rec) for sha, rec in oos if str(rec.get("doc_type") or "") == "oos"]
    checks: list = []                       # (sha, rec, совпал, почему)
    for sha, rec in sections:
        try:
            m, w = _oos_section_match(ctx, site_dir, sha, rec)
        except Exception:                   # сверка титула не рушит статус
            m, w = None, ""
        checks.append((sha, rec, m, w))
    matched = [c for c in checks if c[2] is True]
    rejected = [c for c in checks if c[2] is False]
    chosen = matched[0] if matched else (rejected[0] if rejected else (checks[0] if checks else None))
    st = {"has_norms": have, "has_oos_doc": bool(oos),
          "has_oos_section": bool(sections) and (bool(matched) or not rejected),
          "section_check": (matched[0][3] if matched else rejected[0][3] if rejected else ""),
          "file": "", "sha": "",
          "can_reanalyze": False, "note": "",
          "norms": len(ctx.extra.get("oos_wastes") or []) if isinstance(ctx.extra, dict) else 0}
    if oos:
        sha, rec = (chosen[0], chosen[1]) if chosen is not None else oos[0]
        st["file"], st["sha"] = rec.get("file", ""), sha
        in_att = bool(rec.get("file")) and (Path(site_dir) / "attachments" / rec.get("file", "")).exists()
        st["can_reanalyze"] = textcache.has(site_dir, sha) or in_att
        # что передать в intake_run для «↻ Переразобрать ООС» (ПЛ-203, Х-63):
        # исходник в приёме — по имени файла, иначе — sha1 документа (под одним
        # именем бывают разные документы, по имени разбирался последний)
        st["reanalyze_name"] = rec.get("file", "") if in_att else sha
    if have:
        st["note"] = (f"нормативы из ООС «{st['file']}»: {st['norms']} отход(ов)"
                      if st["file"] else f"нормативы ООС: {st['norms']} отход(ов)")
        return st
    if not oos:
        st["note"] = ("ООС/ПНООЛР не загружен — загрузите его в ЗАГРУЗКЕ с категорией "
                      "«отходы: ООС/ПНООЛР/паспорта/протоколы/акты»")
    elif st["can_reanalyze"]:
        st["note"] = (f"ООС «{st['file']}» разобран прежней версией программы — таблица "
                      f"отходов из него не извлечена: нажмите «Переразобрать ООС»")
    else:
        st["note"] = (f"ООС «{st['file']}» был загружен и разобран прежней версией "
                      f"программы, исходник и текст не сохранены — загрузите файл заново "
                      f"(ЗАГРУЗКА, категория «отходы»)")
    return st


def _oos_note(ctx, site_dir) -> str:
    st = _oos_status(ctx, site_dir)
    return "" if st["has_norms"] else st["note"]


def api_oos_status(params, body):
    org, site = body["org"], body["site"]
    return _oos_status(workspace.load_context(org, site), workspace.site_dir(org, site))


def api_feedback(params, body):
    """Замечание пользователя из шапки → файл в очереди автозадач."""
    from ecodoc.core import feedback
    org, site = str(body.get("org") or ""), str(body.get("site") or "")
    site_dir = workspace.site_dir(org, site) if (org and site) else None
    payload = dict(body)
    payload.setdefault("version", __version__)
    path = feedback.save(payload, site_dir)
    return {"ok": True, "path": str(path), "pending": len(feedback.pending())}


def api_doc_preview(params, body):
    """Предпросмотр сформированного документа (docx/xlsx/xml) в интерфейсе."""
    from ecodoc.gui import preview
    raw = str(body.get("path") or "")
    if not raw:
        return {"error": "не указан файл"}
    p = Path(raw).resolve()
    roots = [workspace.results_root().resolve(), workspace.root().resolve()]
    if not any(str(p).startswith(str(r)) for r in roots):
        return {"error": "предпросмотр только для файлов из папки результатов"}
    return preview.render(p)




def api_waste_forget(params, body):
    """Удалить отход насовсем: позиция, акты, паспорт, сведения, строки ООС,
    кандидаты → отклонено; код исключается (extra.waste_excluded)."""
    from ecodoc.core import waste_exclude
    from ecodoc.core.waste_agg import apply_acts
    from ecodoc.intake import intake
    org, site = body["org"], body["site"]
    if intake.is_busy(org, site):
        return {"error": "Идёт приём по этой площадке — дождитесь окончания.", "busy": True}
    from ecodoc.core import site_lock
    with site_lock.update(org, site):          # прочитал — изменил — записал (ПЛ-55)
        ctx = workspace.load_context(org, site)
        res = waste_exclude.forget(ctx, workspace.site_dir(org, site),
                                   str(body.get("fkko") or ""))
        if res.get("error"):
            return res
        apply_acts(ctx)
        workspace.save_context(org, site, ctx)
    _ISSUES_CACHE.pop((org, site), None)
    return res


def api_waste_restore(params, body):
    from ecodoc.core import site_lock, waste_exclude
    org, site = body["org"], body["site"]
    busy = _refuse_if_busy(org, site)          # идёт приём — отказ (ПЛ-55)
    if busy:
        return busy
    with site_lock.update(org, site):          # прочитал — изменил — записал
        ctx = workspace.load_context(org, site)
        ok = waste_exclude.restore(ctx, str(body.get("fkko") or ""))
        if ok:
            workspace.save_context(org, site, ctx)
    return {"ok": ok}


def api_waste_compositions(params, body):
    """Составы отходов из всех источников (ручные сведения, сгенерированные
    паспорта, паспорта-сканы, протоколы) — для «Оформить расчёт по паспорту»."""
    from ecodoc.core import fkko as _fkko
    from ecodoc.core import waste_refdata as R
    from ecodoc.core.waste_agg import norm_fkko
    from ecodoc.development import waste_passport
    ctx = workspace.load_context(body["org"], body["site"])
    labels = {"manual": "сведения, введённые вручную", "protocol": "протокол состава",
              "passport": "паспорт отхода (скан)", "oos": "ООС/ПНООЛР",
              "pnoolr": "ООС/ПНООЛР", "generated": "сгенерированный паспорт"}
    rows, seen = [], set()
    for w in ctx.wastes:
        code = norm_fkko(w.fkko_code)
        if not code or code in seen:
            continue
        d = waste_passport._details(ctx, w)
        comps = d.get("components") or []
        if not comps:
            continue
        # Х-102 (ЗП-2): состав протокола лаборатории — числами протокола, как
        # печатает паспорт (ПЛ-34: сумма 99–101 %, но не 100, к 100 не
        # пересчитывается). Раньше здесь шёл пересчёт к 100 % — окно и расчёт
        # класса получали 23,04 / 12,87 / 12,17 при 23,1 / 12,9 / 12,2 в
        # протоколе № N и в паспорте; причина расхождения суммы — в
        # note строки
        from_protocol = d.get("_comp_kind") == "protocol"
        norm, note = R.normalize_components(comps, rescale=not from_protocol)
        if not norm:
            continue
        if from_protocol and str(d.get("_sum_mismatch") or "").strip():
            note = str(d["_sum_mismatch"]).strip()
        seen.add(code)
        total = sum(float(str(c.get("percent") or 0).replace(",", ".")) for c in norm)
        rows.append({"fkko": code, "fkko_fmt": _fkko.fmt(code), "name": w.name,
                     "hazard_class": w.hazard_class,
                     "components": [{"name": c.get("name", ""), "percent": c.get("percent", "")}
                                    for c in norm],
                     "source": labels.get(d.get("_comp_kind") or "", d.get("_comp_kind") or "паспорт"),
                     "total": round(total, 2), "note": note or ""})
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    for p in extra.get("waste_passports") or []:
        code = norm_fkko(p.get("fkko") if isinstance(p, dict) else "")
        if not code or code in seen or not (p.get("components") or []):
            continue
        norm, note = R.normalize_components(p["components"])
        if not norm:
            continue
        seen.add(code)
        rows.append({"fkko": code, "fkko_fmt": _fkko.fmt(code), "name": p.get("name", ""),
                     "hazard_class": p.get("hazard_class") or int(code[-1]),
                     "components": [{"name": c.get("name", ""), "percent": c.get("percent", "")}
                                    for c in norm],
                     "source": "паспорт отхода (загруженный)", "total": 100.0, "note": note or ""})
    note = ""
    if not rows:
        if extra.get("passports_generated_at"):
            note = ("паспорта сформированы, но состава нет ни у одного отхода — в них "
                    "состав «определяется по протоколу»: загрузите протоколы состава "
                    "отходов или ООС/ПНООЛР с таблицей характеристики отходов")
        else:
            note = ("составов нет: загрузите протоколы состава отходов, паспорта или "
                    "ООС/ПНООЛР — без состава класс опасности не считается")
    return {"rows": rows, "note": note}


def api_hazard_class(params, body):
    """Расчёт класса опасности (пр. МПР № 158). Два режима:
    * «по паспорту» — без components, но с org/site и passport|fkko
      (см. _hazard_class_from_passport);
    * ручной — components [{name, ci (мг/кг), wi}] (+ save/waste_name/fkko/
      basis/org/site) — контракт калькулятора вкладки «Сервис»; Wi = 0 —
      берётся из справочника waste_refdata, если компонент известен."""
    from ecodoc.development.hazard_class import Component, calculate, generate
    if not body.get("components") and body.get("org") and body.get("site") \
            and (body.get("passport") not in (None, "") or body.get("fkko")):
        return _hazard_class_from_passport(body)
    from ecodoc.core.waste_refdata import wi_for
    import math

    def number(field):
        if isinstance(field, bool):
            return None
        raw = str(field).strip().replace(",", ".")
        if not re.fullmatch(r"(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", raw):
            return None
        value = float(raw)
        return value if math.isfinite(value) else None

    comps = []
    for i, c in enumerate(body.get("components", []), 1):
        name = str(c.get("name") or "").strip()
        if not name and c.get("ci") in (None, "") and c.get("wi") in (None, ""):
            continue
        if not name:
            return {"error": f"Строка {i}. Укажите название компонента."}
        ci = number(c.get("ci"))
        if ci is None or ci > 1_000_000:
            return {"error": f"Строка {i}. Укажите Ci от 0 до 1 000 000 мг/кг числом."}
        wi = 0 if c.get("wi") in (None, "") else number(c.get("wi"))
        if wi is None:
            return {"error": f"Строка {i}. Проверьте Wi или оставьте поле пустым для поиска."}
        src = "задано вручную" if wi else ""
        if not wi:
            found, src_ref, _canon = wi_for(str(c.get("name")))
            if found:
                wi, src = float(found), src_ref
        comps.append(Component(name=name, ci=ci,
                               wi=wi, wi_source=src))
    if not comps:
        return {"error": "Добавьте компоненты отхода (наименование, Ci, Wi)."}
    r = calculate(comps)
    out = {"k_total": r.k_total, "hazard_class": r.hazard_class,
           "components": r.components, "warnings": r.warnings}
    if body.get("save"):                       # оформить расчёт документом
        org_name = org_inn = ""
        if body.get("org") and body.get("site"):
            out_dir = workspace.results_dir(body["org"], body["site"]) / "класс_опасности"
            org = workspace.load_context(body["org"], body["site"]).organization
            org_name, org_inn = org.name, org.inn
        else:                                  # калькулятор без объекта
            out_dir = workspace.results_root() / "расчёты"
        name = re.sub(r'[\\/:*?"<>|]', "_",
                      (body.get("waste_name") or "отход").strip())[:60]
        out["draft"] = r.hazard_class is None
        prefix = "ЧЕРНОВИК_" if out["draft"] else ""
        path = generate(comps, out_dir / f"{prefix}расчёт_класса_{name}.docx",
                        waste_name=body.get("waste_name", ""),
                        fkko=body.get("fkko", ""), org_name=org_name,
                        org_inn=org_inn, basis=body.get("basis", ""),
                        missing_wi=[c.name for c in comps if not c.wi])
        out["path"] = str(path)
    return out


def _discharge_rows(ctx) -> list[list]:
    """Строки таблицы выпусков тома НДС из extra.water.discharge (вкладка
    СБРОСЫ, «Водоотведение»): [№, приёмник, категория, объём]; строки без
    приёмника и объёма пропускаются. Значения — как в базе, без додумывания."""
    w = (ctx.extra or {}).get("water") if isinstance(ctx.extra, dict) else None
    rows = (w or {}).get("discharge") if isinstance(w, dict) else None
    out: list[list] = []
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        recv = str(r.get("receiver") or r.get("name") or "").strip()
        vol = r.get("volume")
        vol = "" if vol is None or isinstance(vol, bool) else str(vol).strip()
        if not (recv or vol):
            continue
        out.append([str(len(out) + 1), recv, str(r.get("quality") or "").strip(), vol])
    return out


VOLUME_BUSY_NOTE = ("⚠ идёт приём документов по площадке — результаты рассеивания в базу не "
                    "записаны (том собран по загруженному файлу); загрузите выгрузку ещё раз "
                    "после приёма")


def store_volume_results(org: str, site: str, src, files: list[str] | None = None,
                         sha1: str = "") -> dict:
    """Записать выгрузку УПРЗА тома НДВ в базу площадки (ПЛ-70, P3-19 шаг 2 /
    P4-37 ч. 2) — общий помощник окна (api_volume) и командной строки
    (cli._cmd_volume). Под замком «прочитал — изменил — записал»: база
    перечитывается (правки за время сборки тома не теряются), блок
    extra.ndv.uprza — volume_builder.store_results (ручной ввод не
    трогается; выгрузка, не разобранная в записи, не пишется), запись —
    workspace.save_context. Идёт приём — база не пишется: {saved: False,
    busy: True, note: VOLUME_BUSY_NOTE, reason}.
    Ответ: {saved, records, substances, points, note} и при записи — version
    (отпечаток файла базы после записи), version_before (до записи: окно
    обновляет свою версию, только если она совпадала) и uprza (блок)."""
    from datetime import datetime

    from ecodoc.core import site_lock
    from ecodoc.development import ndv_project
    from ecodoc.development import volume_builder as vb
    busy = _refuse_if_busy(org, site)
    if busy:
        return {"saved": False, "busy": True, "records": 0, "substances": 0, "points": 0,
                "note": VOLUME_BUSY_NOTE, "reason": busy.get("error", "")}
    p = workspace.site_dir(org, site) / "context.json"
    if not (org and site and p.exists()):
        return {"saved": False, "records": 0, "substances": 0, "points": 0,
                "note": (f"площадки «{org}/{site}» в рабочем пространстве нет — результаты "
                         "рассеивания в базу не записаны")}
    try:
        with site_lock.update(org, site):
            before = _ctx_version(p)
            ctx = workspace.load_context(org, site)
            res = vb.store_results("ndv", ctx, src, list(files or []),
                                   loaded_at=datetime.now().isoformat(timespec="seconds"),
                                   sha1=sha1 or None)
            if res.get("saved"):
                workspace.save_context(org, site, ctx)
                _ISSUES_CACHE.pop((org, site), None)
                res.update(version_before=before, version=_ctx_version(p),
                           uprza=ndv_project.stored_uprza(ctx))
    except site_lock.SiteBusy as e:          # приём начался за время сборки тома
        return {"saved": False, "busy": True, "records": 0, "substances": 0, "points": 0,
                "note": VOLUME_BUSY_NOTE, "reason": str(e)}
    except Exception as e:                   # том уже собран — ответ о нём не теряем
        why = _busy_file_text(e) or f"{type(e).__name__}: {e}"
        return {"saved": False, "records": 0, "substances": 0, "points": 0,
                "note": f"⚠ результаты рассеивания в базу не записаны: {why}"}
    return res


def api_volume(params, body):
    """Собрать том НДВ/НДС/СЗЗ: наши данные + выгрузки УПРЗА «Эколог».

    Контур обмена с УПРЗА: источники выгружаются кнопкой «Выгрузить для
    УПРЗА», расчёт делает аттестованная программа («Эколог»), её Excel-выгрузки
    возвращаются сюда — и том собирается с настоящими таблицами.

    Файлы: sources_file — таблица источников; dispersion_file — книга
    результатов (многолистовая: концентрации, расчётные точки, вклады —
    листы распознаются по названиям); points_file / contrib_file — те же
    таблицы отдельными файлами. Для НДВ в ответ добавляется gaps — перечень
    того, чего не хватает до проекта по Методике № 581, и статус (ЗБ-42):
    draft / status / draft_reasons — без результатов рассеивания том НДВ
    выходит черновиком (ЧЕРНОВИК_<имя>), body.draft задаёт статус явно.
    ПЛ-70: загруженные результаты тома НДВ после сборки сохраняются в базу
    (store_volume_results; ответ — stored, saved, save_note, version,
    version_before, uprza); без файла том берёт сохранённую выгрузку, в notes
    — «использована сохранённая выгрузка УПРЗА <файл> от <дата>»."""
    import hashlib
    import shutil

    from ecodoc.development import volume_builder as vb
    ctx = workspace.load_context(body["org"], body["site"])
    vtype = body.get("vtype") or "ndv"
    src = vb.VolumeSources()
    tmpdir = Path(tempfile.mkdtemp(prefix="ecodoc_volume_"))
    notes = []
    # файлы, давшие результаты расчёта (рассеивание / точки / вклады), и
    # sha1 книги результатов — для снимка выгрузки в базе (ПЛ-70)
    res_files: list[str] = []
    res_sha1 = ""
    try:
        for key, attr in (("sources_file", "sources"),
                          ("dispersion_file", "dispersion"),
                          ("points_file", "points"),
                          ("contrib_file", "contrib")):
            f = body.get(key)
            if not f:
                continue
            try:
                path = Path(_decode_to_tmp([f], tmpdir)[0])
                had = (len(src.dispersion_table), len(src.points_table), len(src.contrib_table))
                # книга результатов «Эколога» многолистовая — раскладываем
                # листы по типам; однолистовая идёт в свой слот как раньше
                sheet_notes = vb.ingest_ecolog_workbook(path, src, default=attr)
                notes.append(f"{f.get('name')}: " + "; ".join(sheet_notes))
                if (len(src.dispersion_table), len(src.points_table),
                        len(src.contrib_table)) != had:
                    res_files.append(str(f.get("name") or path.name))
                    if len(src.dispersion_table) != had[0] or not res_sha1:
                        res_sha1 = hashlib.sha1(path.read_bytes()).hexdigest()
            except Exception as e:
                notes.append(f"⚠ {f.get('name')}: не прочитан ({e})")
        src.appendices = [str(n) for n in body.get("appendices") or []]
        # без выгрузки таблица источников — из своих данных. ПЛ-60 (P7-3, шаг 1б):
        # источники ВЫБРОСОВ из инвентаризации — только НДВ и СЗЗ; у тома НДС
        # «источники» — выпуски сточных вод (extra.water.discharge: приёмник,
        # категория, объём), а не ИЗАВ (раньше в НДС печатались 6501 «Сварочный
        # пост» и т. п.); выпусков нет — в разделе 3 «[требуется: сведения о
        # выпусках сточных вод]» (volume_builder, каркас НДС)
        if not src.sources_table and vtype == "nds":
            rows = _discharge_rows(ctx)
            if rows:
                src.sources_header = ["№", "Приёмник сточных вод", "Категория качества",
                                      "Объём, тыс. м³/год"]
                src.sources_table = rows
                notes.append(f"выпуски сточных вод (вкладка СБРОСЫ): {len(rows)}")
            else:
                notes.append("выпусков сточных вод в базе нет (вкладка СБРОСЫ, "
                             "«Водоотведение») — в разделе 3 тома НДС «[требуется: "
                             "сведения о выпусках сточных вод]»")
        elif not src.sources_table:
            from ecodoc.development.air_inventory import sources as inv_sources
            inv = inv_sources(ctx)
            if inv:
                if vtype == "szz":   # в НДВ таблица 2.6 строится из инвентаризации сама
                    src.sources_header = ["№", "Наименование", "Тип"]
                    src.sources_table = [[s.get("number", ""), s.get("name", ""),
                                          s.get("kind", "")] for s in inv]
                notes.append(f"источники из инвентаризации: {len(inv)}")
        out_dir = workspace.results_dir(body["org"], body["site"])
        names = {"ndv": "НДВ", "nds": "НДС", "szz": "СЗЗ"}
        # ЗБ-42 (К7): том НДВ без результатов расчёта рассеивания — черновик
        # «по умолчанию» (vb.build(draft=None): ЧЕРНОВИК_ в имени файла,
        # «[требуется: выгрузка … УПРЗА …]» в таблицах 3.5/3.6, служебный
        # лист), а не «проект_НДВ_<год>.docx» без единой пометки; body.draft
        # (true/false) — явное решение, как у «Разработки» (_api_devdoc)
        from ecodoc.core import docx_base
        draft_arg = docx_base.as_flag(body.get("draft"))
        path = vb.build(vtype, ctx, src,
                        out_dir / (f"{'проект' if vtype == 'ndv' else 'том'}_"
                                   f"{names.get(vtype, vtype)}"
                                   f"{_year_suffix(ctx)}.docx"), draft=draft_arg)
        reasons = vb.draft_reasons(vtype, ctx, src, draft_arg)
        gaps = vb.gaps(vtype, ctx, src)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    stored = None
    if vtype == "ndv":
        from ecodoc.development import ndv_project
        inputs = vb._ndv_inputs(src)
        if src.dispersion_table:
            # ПЛ-70 (P3-19 шаг 2, P4-37 ч. 2): выгрузка УПРЗА этого вызова — в
            # базу (extra.ndv.uprza) ПОСЛЕ сборки тома: её видят программа ПЭК
            # (п. 9.1.2) и следующая сборка без повторной загрузки файла;
            # ручной ввод extra.ndv.dispersion_results не трогается; во время
            # приёма база не пишется
            stored = store_volume_results(body["org"], body["site"], src, res_files, res_sha1)
            if stored.get("note"):
                notes.append(stored["note"])
        else:
            note = ndv_project.upraza_note(ctx, inputs)
            if note:
                notes.append(note)
        missing = not ndv_project.has_dispersion(ctx, inputs)
    else:
        missing = not src.dispersion_table and vtype != "nds"
    if missing:
        # у тома НДС расчёта рассеивания нет — статус каркаса сказан ниже; у
        # НДВ — по ndv_project.has_dispersion (ручной ввод, выгрузка этого
        # вызова, сохранённая выгрузка), а не только по файлу этого вызова
        notes.append("⚠ результатов рассеивания нет — в томе остаётся "
                     "заглушка: выполните расчёт в УПРЗА и загрузите выгрузку")
    out = {"path": str(path), "notes": notes, "gaps": gaps}
    if stored is not None:
        out["stored"] = {k: v for k, v in stored.items() if k not in ("uprza", "version",
                                                                      "version_before")}
        out["saved"] = bool(stored.get("saved"))
        out["save_note"] = stored.get("note", "")
        for k in ("version", "version_before", "uprza"):
            if stored.get(k) is not None:
                out[k] = stored[k]
    # статус и причины — в ответе (те же ключи, что у _api_devdoc) и строкой в
    # notes: вкладка УПРЗА показывает notes. НДС и СЗЗ — каркасы, всегда
    # черновик «черновик: каркас: содержательный том не формируется» (ПЛ-60,
    # P7-3, шаг 1б; файл ЧЕРНОВИК_ ставит volume_builder.build — ПЛ-17)
    draft = vb.is_draft(path) or vtype in ("nds", "szz")
    if draft and not reasons:
        reasons = ["выпущен черновиком по запросу"]
    out.update(draft=draft, draft_reasons=reasons if draft else [],
               status=("черновик: " + "; ".join(reasons)) if draft else "чистовик")
    if draft:
        notes.append("⚠ том собран ЧЕРНОВИКОМ (" + Path(path).name + "): " + "; ".join(reasons))
    if gaps:
        notes.append(f"чего не хватает ({len(gaps)}): " + "; ".join(gaps[:8])
                     + ("; …" if len(gaps) > 8 else ""))
    return out


def api_soil_class(params, body):
    """Грунт: категория почвы по СанПиН + класс отхода (пр. № 158)."""
    from ecodoc.development.soil_class import (SOIL_NORMS, SOIL_TYPES, SoilComponent,
                                               assess, generate)

    def _kmax(v) -> float:
        try:
            return max(float(str(v).replace(",", ".")), 0.0) if v not in (None, "") else 0.0
        except (TypeError, ValueError):
            return 0.0

    # тип почвы (ОДК металлов, табл. 4.1) — общий для пробы и/или у вещества;
    # Кmax, класс опасности и природа вещества — необязательные графы окна
    soil_type = str(body.get("soil_type") or "").strip()
    comps = [SoilComponent(name=c.get("name", ""),
                           ci=float(c.get("ci") or 0),
                           norm=float(c.get("norm") or 0),
                           background=float(c.get("background") or 0),
                           wi=float(c.get("wi") or 0),
                           soil_type=str(c.get("soil_type") or "").strip(),
                           kmax=_kmax(c.get("kmax")),
                           hazard_class=c.get("hazard_class") or 0,
                           organic=c["organic"] if isinstance(c.get("organic"), bool) else None)
             for c in body.get("components", []) if c.get("name")]
    if not comps:
        return {"error": "Добавьте вещества (наименование и Ci, мг/кг).",
                "norms": SOIL_NORMS, "soil_types": SOIL_TYPES}
    r = assess(comps, soil_type=soil_type)
    out = {"category": r.category, "zc": r.zc, "use": r.use,
           "exceedances": r.exceedances, "hazard_class": r.hazard_class,
           "k_total": r.k_total, "warnings": r.warnings, "norms": SOIL_NORMS,
           "soil_types": SOIL_TYPES, "by_substance": r.by_substance}
    if body.get("save"):
        if body.get("org") and body.get("site"):
            out_dir = workspace.results_dir(body["org"], body["site"])
        else:
            out_dir = workspace.results_root() / "расчёты"
        label = re.sub(r'[\\/:*?"<>|]', "_",
                       (body.get("site_label") or "грунт").strip())[:60]
        path = generate(comps, out_dir / f"оценка_грунта_{label}.docx",
                        site_label=body.get("site_label", ""),
                        basis=body.get("basis", ""), soil_type=soil_type)
        out["path"] = str(path)
    return out


def api_org_short_name(params, body):
    """Предложить краткое наименование из полного («ИП Иванов И.И.»)."""
    from ecodoc.core import sanitize_records as recs
    ctx = workspace.load_context(body["org"], body["site"])
    o = ctx.organization
    return {"short_name": recs.suggest_short_name(o.name, o.inn),
            "problem": recs.short_name_problem(o.name, o.short_name, o.inn)}


def api_passports_check(params, body):
    """Сверка паспортов отходов: источник, каталог, наименование/класс, акты."""
    from ecodoc.core import sanitize_records as recs
    ctx = workspace.load_context(body["org"], body["site"])
    rows = recs.check_passports(ctx)
    return {"rows": rows,
            "totals": {"ok": sum(1 for r in rows if not r["problems"]),
                       "bad": sum(1 for r in rows if r["problems"]),
                       "bad_source": sum(1 for r in rows if not r["src_ok"])}}


def api_waste_crosscheck(params, body):
    """Сверка отходов по источникам: ООС/ПНООЛР ↔ паспорта ↔ протоколы ↔ акты
    (по каждому ФККО — что говорит каждый документ и где расхождения)."""
    from ecodoc.core import waste_crosscheck
    org, site = body["org"], body["site"]
    return waste_crosscheck.build(workspace.load_context(org, site),
                                  workspace.site_dir(org, site))


def api_fkko_fix(params, body):
    """Заменить код ФККО (и при желании наименование/класс) во всех записях."""
    from ecodoc.core import fkko
    from ecodoc.core.waste_agg import norm_fkko
    org, site = body["org"], body["site"]
    old, new = norm_fkko(body.get("old")), norm_fkko(body.get("new"))
    if len(old) != 11 or len(new) != 11:
        return {"error": "коды ФККО — по 11 цифр"}
    name, hazard = body.get("name") or "", body.get("hazard")
    if new != old and not fkko.check(new).ok:
        return {"error": f"код {fkko.fmt(new)} не найден в каталоге ФККО — замена отклонена"}
    busy = _refuse_if_busy(org, site)          # идёт приём — отказ (ПЛ-55)
    if busy:
        return busy
    from ecodoc.core import site_lock
    with site_lock.update(org, site):          # прочитал — изменил — записал
        ctx = workspace.load_context(org, site)
        n = 0
        for coll in (ctx.wastes, ctx.waste_acts):
            for w in coll:
                if norm_fkko(w.fkko_code) == old:
                    w.fkko_code = new
                    if name:
                        w.name = name
                    if hazard:
                        try:
                            w.hazard_class = int(hazard)
                        except (TypeError, ValueError):
                            pass
                    n += 1
        for p in (ctx.extra.get("waste_passports") or []):
            if isinstance(p, dict) and norm_fkko(p.get("fkko")) == old:
                p["fkko"] = new
                if name:
                    p["name"] = name
                n += 1
        workspace.save_context(org, site, ctx)
    return {"replaced": n, "old": old, "new": new}


def _same_name_docs(site_dir, rows: list) -> None:
    """ПЛ-203 (ревью): строка карты приёма одна на ИМЯ файла, её doc — sha1
    последнего принятого документа, а значения в ней — всех документов с этим
    именем. Окно передавало этот sha1, и первый документ нельзя было ни
    переразобрать, ни удалить («Удалить» молча убирал последний). Строке,
    под именем которой больше одного документа, добавляется same_name:
    [{sha, received, batch, doc_type, values, cached, in_intake}] — тот же
    перечень и порядок, что у отказа ambiguous intake.forget (реестр
    источников от раннего к позднему + лежащие в приёме): окно спрашивает,
    какой документ переразобрать или удалить. values — сколько значений
    (кандидатов) взято из документа, cached — текст сохранён (можно
    переразобрать), in_intake — файл лежит в приёме."""
    from ecodoc.intake import candidates, sources, textcache
    from ecodoc.intake.intake import _load_registry
    if not rows:
        return
    reg, _s, _n = _load_registry(Path(site_dir) / "attachments")
    reg_by_file: dict[str, list] = {}
    for r in reg:
        if isinstance(r, dict) and r.get("sha1"):
            reg_by_file.setdefault(str(r.get("file") or ""), []).append(r)
    data = sources.load(site_dir)
    counts: dict[str, int] = {}
    store = None
    for d in rows:
        file = str(d.get("file") or "")
        regrows = reg_by_file.get(file, [])
        named = sources._named(data, file) if file else []
        known = list(dict.fromkeys([sha for sha, _rec in named]
                                   + [str(r.get("sha1")) for r in regrows]))
        if len(known) < 2:
            continue
        if store is None:
            store = candidates.Store(site_dir)
            for c in store.items:
                if c.doc:
                    counts[c.doc] = counts.get(c.doc, 0) + 1
        recs = dict(named)
        out = []
        for sha in known:
            rec = recs.get(sha) or {}
            rr = next((r for r in regrows if str(r.get("sha1")) == sha), {})
            out.append({"sha": sha,
                        "received": str(rec.get("received") or rr.get("received") or ""),
                        "batch": str(rec.get("batch") or rr.get("batch") or ""),
                        "doc_type": str(rec.get("doc_type") or ""),
                        "values": counts.get(sha, 0),
                        "cached": bool(textcache.has(site_dir, sha)),
                        "in_intake": bool(rr)})
        d["same_name"] = out


def api_intake_map(params, body):
    """ЗАГРУЗКА: по каждому файлу — что взято, в какой раздел, с какого листа.
    Под одним именем несколько документов — у строки same_name (ПЛ-203)."""
    from ecodoc.intake import insight
    org, site = body["org"], body["site"]
    site_dir = workspace.site_dir(org, site)
    res = insight.intake_map(workspace.load_context(org, site), site_dir, org, site)
    _same_name_docs(site_dir, res.get("docs") or [])
    return res


_ISSUES_CACHE: dict = {}


def api_data_issues(params, body):
    """Единая проверка данных по категориям с файлом/листом/подсказкой.

    На большой базе (600 файлов) считается 8–10 с — кэшируем по отпечаткам
    context.json / candidates.json / sources.json: пока данные не менялись,
    вкладка открывается мгновенно."""
    from ecodoc.intake import insight
    org, site = body["org"], body["site"]
    sd = workspace.site_dir(org, site)
    stamp = tuple(_ctx_version(sd / n) for n in ("context.json", "candidates.json",
                                                  "sources.json"))
    hit = _ISSUES_CACHE.get((org, site))
    if hit and hit[0] == stamp and not body.get("refresh"):
        return hit[1]
    out = insight.data_issues(workspace.load_context(org, site), sd, org, site)
    _ISSUES_CACHE[(org, site)] = (stamp, out)
    return out


# ── исправление по карточке «Проверки данных» (ЗП3-14, волна ЗП-3, зона B17) ──
# Было: окно умело кнопку только для записей актов (fix drop waste_acts, Х-55,
# правка в окне и «Сохранить»); карточки испорченных веществ прежнего
# автоприёма (фон / доли ПДК таблиц ООС веществами без кода, т/год проекта в
# лимите ВСВ, дождевой сток во вкладке СБРОСЫ) и объекта-фантома из пересказа
# проектного документа (ЗП3-13, intake/insight, зона B9) кнопок не имели —
# исправить уже испорченную базу можно было только руками в таблицах.
# Стало: api_issue_fix выполняет fix такой карточки на сервере — запись
# ищется по адресу карточки (fix.paths[0] / fix.path) и сверяется с fix.match
# (код, наименование, среда, масса; у объекта — пустой код, наименование,
# адрес); не совпало — «Карточка устарела…», база не меняется. Совпало — drop
# убирает запись, clear ставит поле 0 (прочие поля записи не трогаются);
# перед записью — копия context.до-исправления-<время>.json рядом с базой,
# запись — под замком площадки через workspace.save_context (дежурная копия
# дня, отказ при идущем приёме), как у прочих сохранений окна.
# П4-25-GU (волна ЗП-5): ещё clear массы движения отхода, взятой ИИ из
# документа-акта (карточка insight.ai_act_waste_value, зона IN): {"type":
# "clear", "path": "wastes[i].<generated|transferred|used|neutralized>",
# "match": {"fkko", "field" — поле записи provenance.ai_values дословно,
# "value"}} — под замком сверяется код позиции, значение поля, наличие записи
# ИИ с тем же полем и значением, что поле не вводил / не подтверждал
# пользователь и что значение не даёт сам пересчёт актов (иначе «Карточка
# устарела»); совпало — поле = 0, записи ai_values этого поля с этим
# значением снимаются.
FIX_STALE = "Карточка устарела — нажмите «↻ Проверить заново»"
_FIX_PATH = re.compile(r"^(pollutants|objects)\[(\d+)\](?:\.(\w+))?$")
_FIX_CLEAR = {"mass_limit": "лимит", "mass_over": "сверхлимит"}
_FIX_WASTE_PATH = re.compile(r"^wastes\[(\d+)\]\.(generated|transferred|used|neutralized)$")
# поле записи ИИ «отход <код>.<поле>» — то же правило, что у карточки
# (insight._AI_WASTE_FIELD, контракт fix.match.field): одна регулярка на обе
# стороны, своей копии у сервера нет (SEAM5-4)
from ecodoc.intake.insight import _AI_WASTE_FIELD as _FIX_WASTE_FIELD  # noqa: E402
_FIX_WASTE_MOVE = {"generated": "образовано", "transferred": "передано", "used": "утилизировано",
                   "neutralized": "обезврежено"}
_FIX_MEDIUM = {"air": "воздух", "water": "вода"}
_FIX_MASS = ("mass_norm", "mass_limit", "mass_over")


class _FixStale(Exception):
    """Карточка не совпала с базой; текст — что именно разошлось."""


class _FixBad(Exception):
    """fix не по контракту карточки (окно другой версии, ручной запрос)."""


def _fix_text(v) -> str:
    return " ".join(str(v if v is not None else "").split())


def _fix_dec(v):
    """Масса карточки / записи → Decimal (пусто — 0; «6,682823» ≡ «6.682823»);
    не число — None (такое значение ни с чем не совпадает)."""
    from decimal import Decimal, InvalidOperation
    if isinstance(v, bool):
        return None
    if isinstance(v, Decimal):
        return v
    s = str(v if v is not None else "").replace(" ", "").replace(" ", "").replace(",", ".")
    if not s:
        return Decimal(0)
    try:
        d = Decimal(s)
    except (InvalidOperation, ValueError):
        return None
    return d if d.is_finite() else None


def _fix_same(a, b) -> bool:
    """Массы равны как числа; не число с любой стороны — не равны."""
    da, db = _fix_dec(a), _fix_dec(b)
    return da is not None and db is not None and da == db


def _fix_medium(p) -> str:
    return str(getattr(getattr(p, "medium", ""), "value", getattr(p, "medium", "")) or "").strip().lower()


def _fix_target(ctx, path, coll: str, field: str = ""):
    """(номер, запись) по адресу карточки «pollutants[i]» / «objects[i]» /
    «pollutants[i].mass_limit»; адрес не той формы — _FixBad, записи с таким
    номером нет — _FixStale."""
    m = _FIX_PATH.match(str(path or "").strip())
    if not m or m.group(1) != coll or (m.group(3) or "") != field:
        raise _FixBad(f"адрес записи «{path}» не по форме карточки")
    rows = getattr(ctx, coll, None) or []
    i = int(m.group(2))
    if i >= len(rows) or rows[i] is None:
        raise _FixStale(f"записи {path} в базе нет")
    return i, rows[i]


def _fix_need(match: dict, keys: tuple) -> None:
    miss = [k for k in keys if k not in match]
    if miss:
        raise _FixBad("в карточке нет сведений для сверки с базой (" + ", ".join(miss) + ")")


def _fix_check_pollutant(p, match: dict, path: str, field: str = "") -> None:
    """Запись вещества p совпадает с fix.match карточки: код (norm_code),
    наименование, среда, массы (mass_norm / mass_limit / mass_over — какие
    названы), value — у clear поле field, у drop сумма трёх масс записи (как
    value в sanitize_sources.ai_pollutant_suspects). Разошлось — _FixStale."""
    from ecodoc.core import sanitize_sources as ss
    diff = []
    if "code" in match and ss.norm_code(match.get("code")) != ss.norm_code(p.code):
        diff.append(f"код {p.code or '—'}")
    if "name" in match and _fix_text(match.get("name")) != _fix_text(p.name):
        diff.append(f"наименование «{p.name}»")
    if "medium" in match and str(match.get("medium") or "").strip().lower() != _fix_medium(p):
        diff.append(f"среда {_FIX_MEDIUM.get(_fix_medium(p), _fix_medium(p))}")
    for attr in _FIX_MASS:
        if attr in match and not _fix_same(match.get(attr), getattr(p, attr, None)):
            diff.append(f"{attr} = {_fix_mass_text(getattr(p, attr, None))}")
    if "value" in match:
        if field:
            now = _fix_dec(getattr(p, field, None))
        else:
            vals = [_fix_dec(getattr(p, a, None)) for a in _FIX_MASS]
            now = sum(vals) if all(v is not None for v in vals) else None
        if now is None or not _fix_same(match.get("value"), now):
            diff.append(f"{field or 'масса'} = {_fix_mass_text(now)}")
    if diff:
        raise _FixStale(f"в {path} сейчас: " + "; ".join(diff))


def _fix_check_object(o, match: dict, path: str) -> None:
    diff = []
    if _fix_text(getattr(o, "code", "")):
        diff.append(f"код {o.code}")
    for attr in ("name", "address"):
        if _fix_text(match.get(attr)) != _fix_text(getattr(o, attr, "")):
            diff.append(f"{'наименование' if attr == 'name' else 'адрес'} «{getattr(o, attr, '')}»")
    if diff:
        raise _FixStale(f"в {path} сейчас: " + "; ".join(diff))


def _fix_mass_text(v) -> str:
    from ecodoc.core import num
    try:
        return num.plain(v) if v is not None and str(v) != "" else "0"
    except Exception:
        return str(v)


def _fix_mass_ru(v) -> str:
    """Масса для текста «что сделано»: обычной записью с запятой, без
    хвостовых нулей и экспоненты (num.doc: «3,5», «0,88», «350»); пусто — 0;
    не число — как есть (П4-19: текст удаления писал «0.5» с точкой)."""
    from ecodoc.core import num
    d = _fix_dec(v)
    if d is None:
        return str(v)
    return num.doc(d) or "0"


def _fix_drop_mass_text(p) -> str:
    """«масса Σ т (в пределах …; лимит …; сверх …)» удалённой записи вещества
    (П4-19): Σ трёх масс — как value карточки (insight._mass_sum), разбивка —
    ненулевые слагаемые, если масса не только нормативная. Раньше текст
    называл одну mass_norm: запись 0,5 + 2 + 1 = 3,5 т «удалялась массой
    0.5 т»."""
    from decimal import Decimal
    try:
        from ecodoc.intake.insight import _mass_sum
        total = _mass_sum(p)
    except Exception:
        vals = [_fix_dec(getattr(p, a, None)) for a in _FIX_MASS]
        total = sum((v for v in vals if v is not None), Decimal(0))
    parts = [(a, lbl, _fix_dec(getattr(p, a, None)))
             for a, lbl in (("mass_norm", "в пределах"), ("mass_limit", "лимит"), ("mass_over", "сверх"))]
    nonzero = [(a, lbl, v) for a, lbl, v in parts if v]
    text = f"масса {_fix_mass_ru(total)} т"
    if nonzero and [a for a, _l, _v in nonzero] != ["mass_norm"]:
        text += " (" + "; ".join(f"{lbl} {_fix_mass_ru(v)}" for _a, lbl, v in nonzero) + ")"
    return text


def _fix_is_act(src, ctx=None, site_dir=None) -> bool:
    """Документ src («файл (лист N)») — вида «акт» по имени (analyzer.
    source_kind(src, '')[0] == 'act' — то же правило, что у карточки
    insight.ai_act_waste_cards); вид не определён — не акт.
    С базой ctx (ЗП-6, М5-15 — точечная правка зоны IN по ревью: карточка
    узнаёт акт по insight.is_act_doc, а сервер по имени отвечал «не из акта»
    на её же «снять значение») — то же правило, что у карточки:
    insight.is_act_doc(ctx, src, site_dir) — по имени, по виду в реестре
    площадки (site_dir), по записям актов файла и воротам приёма AI-1."""
    if ctx is not None:
        try:
            from ecodoc.intake import insight
            return bool(insight.is_act_doc(ctx, src, site_dir))
        except Exception:
            return False
    try:
        from ecodoc.ai.analyzer import source_kind
        return source_kind(str(src or "").strip(), "")[0] == "act"
    except Exception:
        return False


def _fix_ai_waste_recs(ctx, code: str, attr: str, value, act_only: bool = False, site_dir=None) -> list:
    """Записи provenance.ai_values о поле attr позиции отхода code («отход
    <код>.<поле>», код без пробелов) с тем же значением, что value; act_only —
    только записи из документа-акта (_fix_is_act по базе ctx и папке
    площадки site_dir — правило карточки; ревью ЗП-5: запись ИИ из
    журнала — не «масса из акта», её карточка не снимает)."""
    from ecodoc.core.waste_agg import norm_fkko
    prov = ctx.provenance if isinstance(getattr(ctx, "provenance", None), dict) else {}
    out = []
    for r in prov.get("ai_values") or []:
        if not isinstance(r, dict):
            continue
        m = _FIX_WASTE_FIELD.match(str(r.get("field") or ""))
        if m and norm_fkko(m.group(1)) == code and m.group(2).lower() == attr \
                and _fix_same(r.get("value"), value) \
                and (not act_only or _fix_is_act(r.get("src"), ctx, site_dir)):
            out.append(r)
    return out


def _fix_same_value_left(ctx, code: str, attr: str, value, skip: int | None = None) -> list[int]:
    """Номера позиций отхода code (кроме skip), у которых поле attr всё ещё
    равно value: запись ИИ «отход <код>.<поле>» и запись источника поля общие
    у позиций одного кода (ключ — код, не номер позиции), и пока такая
    позиция есть, записи — её (карточка ai_act_waste_value, М5-25)."""
    from ecodoc.core.waste_agg import norm_fkko
    return [j for j, x in enumerate(getattr(ctx, "wastes", None) or [])
            if x is not None and j != skip and norm_fkko(getattr(x, "fkko_code", "")) == code
            and _fix_same(getattr(x, attr, None), value)]


def _fix_drop_ai_waste(ctx, code: str, attr: str, value, skip: int | None = None, site_dir=None) -> int:
    """Снять записи ИИ об обнулённом поле позиции отхода: provenance.ai_values
    с тем же полем и значением из документа-акта (_fix_ai_waste_recs,
    act_only — запись ИИ из другого документа не трогается) и запись
    источника поля provenance[«wastes[fkko=<код>].<поле>»], кроме записей
    пользователя и разбора текста: значение в записи то же или его в записи
    нет (у записей автоприёма — crosscheck._prov_record — ключа value нет;
    обнулённое поле запись источника теряет — как clear вещества). Записи
    общие у позиций одного кода: пока у другой позиции этого кода (кроме
    skip — снимаемой; вызывать после обнуления её поля) поле равно value,
    ничего не снимается — иначе масса второй позиции осталась бы без следа
    ИИ и без карточки (М5-25). Возвращает число снятых записей ai_values."""
    from ecodoc.core.waste_agg import norm_fkko
    from ecodoc.intake.candidates import parse_key
    from ecodoc.intake.crosscheck import PROV_BY_REGEX, PROV_BY_USER, PROV_BY_USER_ACCEPTED
    prov = ctx.provenance if isinstance(getattr(ctx, "provenance", None), dict) else None
    if prov is None:
        return 0
    if _fix_same_value_left(ctx, code, attr, value, skip):
        return 0
    gone = {id(r) for r in _fix_ai_waste_recs(ctx, code, attr, value, act_only=True, site_dir=site_dir)}
    vals = prov.get("ai_values")
    if isinstance(vals, list) and gone:
        prov["ai_values"] = [r for r in vals if id(r) not in gone]
    for key in list(prov.keys()):
        rec = prov.get(key)
        if not (isinstance(rec, dict) and str(key).startswith("wastes[")):
            continue
        try:
            coll, sel, a = parse_key(str(key))
        except Exception:
            continue
        if coll == "wastes" and a == attr and norm_fkko(sel.get("fkko", "")) == code \
                and rec.get("by") not in (PROV_BY_USER, PROV_BY_USER_ACCEPTED, PROV_BY_REGEX) \
                and ("value" not in rec or _fix_same(rec.get("value"), value)):
            prov.pop(key, None)
    return len(gone)


# Ревью ЗП-5 (П4-25-GU, второй заход): снятие по карточке «масса из акта от
# ИИ» — окончательное. В старых базах (объект В, прогон 16) кандидаты той же
# ИИ-строки акта лежат в хранилище «новыми» (до Х-281 их не отклоняли):
# следующий приём (crosscheck.group + auto_apply по всему хранилищу) видел
# пустое поле и молча возвращал 350 т — а запись ai_values уже снята, карточки
# не было. Кандидаты ИИ этого акта по позиции — «отклонён» с этой причиной
# (settle_* такие не воскрешают), как новый приём отклоняет их сам (Х-281,
# analyzer.ACT_WASTE_VIA_ACTS).
FIX_ACT_CAND_REASON = "снято по карточке «масса из акта от ИИ»: акт учитывается через акты"


def _fix_reject_act_cands(ctx, store, code: str, attr: str, value, files, site_dir=None,
                          pos: int | None = None, name: str | None = None) -> int:
    """Кандидаты хранилища ИИ-строки документа-акта по позиции отхода code →
    REJECTED с FIX_ACT_CAND_REASON (П4-25-GU, ревью ЗП-5): по снятому полю
    attr — с тем же значением из любого акта; по прочим полям движения
    (образовано / передано / утилизировано / обезврежено) — из тех же актов
    files, что дали снятую запись ИИ: после снятия позиция перестаёт быть
    «не только из актов» и акт сворачивается в проектный код (waste_agg.
    apply_acts), а «передано 350» той же ИИ-строки следующий приём завёл бы
    второй позицией. Только «новые» и принятые программой (не ручной ввод,
    не разбор текста, не поле, которое вводил или подтверждал пользователь —
    insight._waste_field_by_user; pos / name — снимаемая позиция: запись
    ручного ввода другой позиции кода не в счёт, ЗП-7 OBJUI6-7). → число
    отклонённых."""
    from ecodoc.core.waste_agg import norm_fkko
    from ecodoc.intake import insight
    from ecodoc.intake.candidates import ACCEPTED, MANUAL, NEW, REJECTED, parse_key
    from ecodoc.intake.crosscheck import to_tonnes
    if store is None:
        return 0
    files = {str(f or "").strip().lower() for f in files or () if str(f or "").strip()}
    items = list(getattr(store, "items", None) or [])
    user: dict[str, bool] = {}
    n = 0
    for c in items:
        if c.state not in (NEW, ACCEPTED) or c.method in (MANUAL, "regex"):
            continue
        try:
            coll, sel, a = parse_key(str(c.key or ""))
        except Exception:
            continue
        if coll != "wastes" or a not in _FIX_WASTE_MOVE or norm_fkko(sel.get("fkko", "")) != code:
            continue
        if not _fix_is_act(c.file, ctx, site_dir):     # правило карточки (insight.is_act_doc)
            continue
        if a == attr:
            if not _fix_same(to_tonnes(c.value, c.unit), value):
                continue
        elif str(c.file or "").split(" (лист")[0].strip().lower() not in files:
            continue
        if a not in user:
            user[a] = bool(insight._waste_field_by_user(ctx, items, code, a, pos=pos, name=name))
        if user[a]:
            continue
        c.state, c.reason = REJECTED, FIX_ACT_CAND_REASON
        n += 1
    return n


def _fix_backup_store(ctx_backup: str, site_dir) -> str:
    """Копия candidates.json рядом с копией базы (clear массы отхода меняет
    и хранилище кандидатов): «candidates.до-исправления-<время>.json» с тем
    же временем, что у копии context; нет файла — ''."""
    import shutil
    from pathlib import Path as _P
    src = _P(site_dir) / "candidates.json"
    if not src.exists() or not ctx_backup:
        return ""
    name = _P(ctx_backup).name.replace("context.", "candidates.", 1)
    bak = src.with_name(name)
    shutil.copy2(src, bak)
    return str(bak)


def _fix_plan_waste(ctx, i: int, attr: str, match: dict, path: str, store_items=(), site_dir=None) -> dict:
    """П4-25-GU: план clear массы движения отхода по карточке
    ai_act_waste_value (insight.ai_act_waste_cards, зона IN). Сверка — как у
    карточки: код позиции, значение поля = match.value, запись ИИ с тем же
    полем и значением есть, поле не вводил и не подтверждал пользователь
    (insight._waste_field_by_user), значение не даёт пересчёт актов
    (insight._act_backed_values — оно вернулось бы при следующей загрузке, а
    законная масса пропала бы до неё, Х-299). Ревью ЗП-5: из записей ИИ хотя
    бы одна — из документа-акта (_fix_is_act, как у карточки), и ту же массу
    не даёт документ, кроме акта (insight._waste_value_confirmed: запись ИИ
    из журнала, разбор текста, кандидат учётного документа). Не совпало —
    _FixStale. В плане ещё "acts" — файлы актов снятых записей ИИ (по ним
    отклоняются кандидаты той же ИИ-строки, _fix_reject_act_cands).
    ЗП-6 (М5-15, правка зоны IN по ревью): акт ли документ — то же правило,
    что у карточки (insight.is_act_doc через _fix_is_act с ctx и site_dir —
    папкой площадки: реестр и кэш текстов); справка-акт с нейтральным именем
    снимается так же, как «Акт …»."""
    from ecodoc.core.waste_agg import norm_fkko
    _fix_need(match, ("fkko", "field", "value"))
    code = norm_fkko(match.get("fkko"))
    mf = _FIX_WASTE_FIELD.match(str(match.get("field") or ""))
    if not code or not mf or norm_fkko(mf.group(1)) != code or mf.group(2).lower() != attr:
        raise _FixBad(f"поле карточки «{match.get('field')}» не совпадает с адресом {path}")
    val = _fix_dec(match.get("value"))
    if val is None or val == 0:
        raise _FixBad(f"масса карточки «{match.get('value')}» — не ненулевое число")
    rows = getattr(ctx, "wastes", None) or []
    if i >= len(rows) or rows[i] is None:
        raise _FixStale(f"записи {path} в базе нет")
    w = rows[i]
    if norm_fkko(getattr(w, "fkko_code", "")) != code:
        raise _FixStale(f"в {path} сейчас: код {getattr(w, 'fkko_code', '') or '—'}")
    if not _fix_same(match.get("value"), getattr(w, attr, None)):
        raise _FixStale(f"в {path} сейчас: {attr} = {_fix_mass_text(getattr(w, attr, None))}")
    recs = _fix_ai_waste_recs(ctx, code, attr, val)
    if not recs:
        raise _FixStale(f"записи ИИ «{_fix_text(match.get('field'))}» = {_fix_mass_text(val)} в базе нет")
    acts = [r for r in recs if _fix_is_act(r.get("src"), ctx, site_dir)]
    if not acts:
        # ревью ЗП-5: то же условие, что у карточки (insight.ai_act_waste_cards) —
        # запись ИИ из журнала / отчёта не «масса из акта»
        raise _FixStale(f"запись ИИ «{_fix_text(match.get('field'))}» = {_fix_mass_text(val)} — не из "
                        f"акта («{_fix_text(recs[0].get('src'))}»): «снять значение» — только для массы "
                        f"из акта, проверьте поле во вкладке ОТХОДЫ")
    from ecodoc.intake import insight
    # запись ручного ввода другой позиции того же кода — не в счёт (ЗП-7, OBJUI6-7)
    pos, pname = insight.waste_position(ctx, i)
    if insight._waste_field_by_user(ctx, store_items or [], code, attr, pos=pos, name=pname):
        raise _FixStale(f"в {path} сейчас: поле вводил или подтверждал пользователь — "
                        f"проверьте его во вкладке ОТХОДЫ")
    try:
        backed = insight._act_backed_values(ctx).get(code, {}).get(attr, set())
    except Exception:
        backed = set()
    if _fix_dec(getattr(w, attr, None)) in backed:
        raise _FixStale(f"в {path} сейчас: {attr} = {_fix_mass_text(getattr(w, attr, None))} "
                        f"даёт пересчёт актов периода — масса не из ИИ-строки")
    # ревью ЗП-5: ту же массу даёт документ, кроме акта (запись ИИ из журнала,
    # разбор текста, кандидат учётного документа) — масса подтверждена, не снимается
    doc = insight._waste_value_confirmed(ctx, store_items or [], code, attr, val, site_dir=site_dir)
    if doc:
        raise _FixStale(f"масса {_fix_mass_ru(val)} т в {path} подтверждена документом «{_fix_text(doc)}» "
                        f"— не только ИИ-строкой акта; проверьте поле во вкладке ОТХОДЫ")
    files = list(dict.fromkeys(str(r.get("src") or "").split(" (лист")[0].strip() for r in acts))
    return {"action": "clear", "collection": "wastes", "items": [(i, w)], "field": attr,
            "code": code, "value": val, "acts": [f for f in files if f], "pos": pos, "name": pname}


def _fix_waste_pos_label(ctx, j: int) -> str:
    """«позиции № 2 «Грунт (участок 2)»» — позиция перечня отходов по номеру
    (с единицы, как строка во вкладке ОТХОДЫ)."""
    rows = getattr(ctx, "wastes", None) or []
    name = _fix_text(getattr(rows[j], "name", "")) if 0 <= j < len(rows) and rows[j] is not None else ""
    return f"позиции № {j + 1}" + (f" «{name[:60]}»" if name else "")


# М5-17: «подтвердить значение» по карточке «масса из акта от ИИ»
# (ai_act_waste_value): пользователь сверил массу движения отхода с документом
# и оставляет её. Действие {"type": "confirm_value", "key": "wastes[fkko=<код>].
# <generated|transferred|used|neutralized>", "path"?: "wastes[i].<поле>",
# "value"?: «350», "match"?: {"fkko", "field", "value"}} (ключ действия —
# общий с зоной IN, kind/type 'confirm_value'). Сервер сверяет позицию и
# значение с базой и пишет запись источника поля provenance[key] by
# user-accepted со значением (как выбор в «Найденных данных», crosscheck.
# decide): карточка по такому полю «снять значение» больше не предлагает
# (insight._waste_field_by_user), снятие по старой карточке сервер не
# выполнит. Поле, запись ИИ и акты не меняются.
FIX_CONFIRM = "confirm_value"
FIX_CONFIRM_VIA = "confirm"


def _fix_plan_confirm(ctx, fix: dict, site_dir=None) -> dict:
    """План «подтвердить значение» (М5-17): ключ — поле движения позиции
    отхода; адрес (если есть) — позиция того же кода; значение карточки
    (fix.value или match.value; без него — текущее поле по адресу) равно полю
    в базе. Не совпало — _FixStale, не по контракту — _FixBad. Документ
    записи (план "src") — документ-акт по правилу карточки (_fix_is_act с
    базой и папкой площадки site_dir: акт, признанный только по реестру
    площадки, — тоже акт; ЗП-7, SEAM6-8), иначе первая запись ИИ. "bind" —
    привязка записи к позиции (ЗП-7, OBJUI6-7; _waste_bind): по адресу
    карточки или единственной позиции с этим значением."""
    from ecodoc.core.waste_agg import norm_fkko
    from ecodoc.intake.candidates import parse_key
    key = _fix_text(fix.get("key"))
    match = fix.get("match") if isinstance(fix.get("match"), dict) else {}
    try:
        coll, sel, attr = parse_key(key)
    except Exception:
        coll, sel, attr = "", {}, ""
    code = norm_fkko(sel.get("fkko", "")) if isinstance(sel, dict) else ""
    if coll != "wastes" or attr not in _FIX_WASTE_MOVE or not code:
        raise _FixBad(f"подтвердить можно только массу движения позиции отхода, а не «{key or '—'}»")
    if _fix_text(match.get("fkko")) and norm_fkko(match.get("fkko")) != code:
        raise _FixBad(f"код карточки «{match.get('fkko')}» не совпадает с ключом {key}")
    if _fix_text(match.get("field")):
        mf = _FIX_WASTE_FIELD.match(str(match.get("field") or ""))
        if not mf or norm_fkko(mf.group(1)) != code or mf.group(2).lower() != attr:
            raise _FixBad(f"поле карточки «{match.get('field')}» не совпадает с ключом {key}")
    rows = getattr(ctx, "wastes", None) or []
    path = _fix_text(fix.get("path"))
    if path:
        mw = _FIX_WASTE_PATH.match(path)
        if not mw or mw.group(2) != attr:
            raise _FixBad(f"адрес «{path}» не совпадает с ключом {key}")
        i = int(mw.group(1))
        if i >= len(rows) or rows[i] is None:
            raise _FixStale(f"записи {path} в базе нет")
        if norm_fkko(getattr(rows[i], "fkko_code", "")) != code:
            raise _FixStale(f"в {path} сейчас: код {getattr(rows[i], 'fkko_code', '') or '—'}")
        cands = [i]
    else:
        cands = [j for j, w in enumerate(rows)
                 if w is not None and norm_fkko(getattr(w, "fkko_code", "")) == code]
        if not cands:
            raise _FixStale(f"позиции отхода {code} в базе нет")
    value = fix.get("value")
    if value in (None, ""):
        value = match.get("value")
    if value in (None, ""):
        if not path:
            raise _FixBad("в карточке нет значения для подтверждения")
        value = getattr(rows[cands[0]], attr, None)
    val = _fix_dec(value)
    if val is None:
        raise _FixBad(f"значение карточки «{value}» — не число")
    hit = [j for j in cands if _fix_same(getattr(rows[j], attr, None), val)]
    if not hit:
        now = getattr(rows[cands[0]], attr, None)
        raise _FixStale(f"в {path or key} сейчас: {attr} = {_fix_mass_text(now)}")
    recs = _fix_ai_waste_recs(ctx, code, attr, val)
    src = next((str(r.get("src") or "").strip() for r in recs if _fix_is_act(r.get("src"), ctx, site_dir)), "") \
        or next((str(r.get("src") or "").strip() for r in recs), "")
    bind = _waste_bind(ctx, hit[0]) if path or len(hit) == 1 else {}
    return {"action": FIX_CONFIRM, "collection": "wastes", "items": [(hit[0], rows[hit[0]])],
            "field": attr, "code": code, "value": val, "key": f"wastes[fkko={code}].{attr}", "src": src,
            "bind": bind}


def _fix_plain(d) -> str:
    """Decimal → «350» / «0.5» (без степени и хвостовых нулей)."""
    from decimal import Decimal
    if not isinstance(d, Decimal):
        return _fix_text(d)
    s = format(d.normalize(), "f")
    return s if s not in ("-0",) else "0"


def _fix_pol_label(p) -> str:
    code = str(getattr(p, "code", "") or "").strip() or "—"
    med = _FIX_MEDIUM.get(_fix_medium(p), _fix_medium(p))
    return f"«{code} {_fix_text(p.name)}» ({med})"


def _fix_plan(ctx, fix: dict, store_items=None, site_dir=None) -> dict:
    """Проверить fix карточки против базы ctx (ничего не меняя) →
    {"action", "collection", "items": [(номер, запись)], "field"} (у clear
    массы отхода — ещё "code", "value"). store_items — кандидаты площадки
    (решения пользователя по полю отхода; П4-25-GU); site_dir — папка
    площадки (реестр и кэш текстов: акт ли документ, ЗП-6 М5-15)."""
    if not isinstance(fix, dict):
        raise _FixBad("не задано исправление (fix)")
    kind = str(fix.get("type") or "")
    if (kind or str(fix.get("kind") or "")) == FIX_CONFIRM:
        return _fix_plan_confirm(ctx, fix, site_dir)    # М5-17: match у действия не обязателен
    match = fix.get("match")
    if not isinstance(match, dict) or not match:
        raise _FixBad("в карточке нет сведений для сверки с базой (match)")
    if kind == "drop":
        coll = str(fix.get("collection") or "")
        if coll not in ("pollutants", "objects"):
            raise _FixBad(f"удаление записей «{coll or '—'}» на сервере не выполняется")
        paths = fix.get("paths")
        if not isinstance(paths, list) or not paths:
            paths = [fix["path"]] if fix.get("path") else []
        if not paths:
            raise _FixBad("в карточке нет адреса записи")
        if fix.get("count") not in (None, "") and str(fix.get("count")) != str(len(paths)):
            raise _FixBad(f"в карточке {fix.get('count')} записей, а адресов {len(paths)}")
        if coll == "objects":
            _fix_need(match, ("code", "name", "address"))
            if _fix_text(match.get("code")):
                # объект с кодом НВОС из «Проверки данных» не удаляется
                raise _FixBad("объект с кодом НВОС удаляется только во вкладке ОБЪЕКТ")
        else:
            _fix_need(match, ("code", "name", "medium"))
            if not any(k in match for k in (*_FIX_MASS, "value")):
                raise _FixBad("в карточке нет массы записи для сверки с базой")
        items, seen = [], set()
        for path in paths:
            i, row = _fix_target(ctx, path, coll)
            if i in seen:
                raise _FixBad(f"адрес {path} в карточке дважды")
            seen.add(i)
            if coll == "objects":
                _fix_check_object(row, match, path)
            else:
                _fix_check_pollutant(row, match, path)
            items.append((i, row))
        return {"action": "drop", "collection": coll, "items": items, "field": ""}
    if kind == "clear":
        path = str(fix.get("path") or "")
        mw = _FIX_WASTE_PATH.match(path.strip())
        if mw:                                 # П4-25-GU: масса движения отхода из акта от ИИ
            return _fix_plan_waste(ctx, int(mw.group(1)), mw.group(2), match, path.strip(),
                                   store_items or [], site_dir=site_dir)
        m = _FIX_PATH.match(path.strip())
        field = (m.group(3) or "") if m else ""
        if not m or m.group(1) != "pollutants" or field not in _FIX_CLEAR:
            raise _FixBad(f"снять можно только лимит или сверхлимит вещества либо массу движения "
                          f"отхода, взятую ИИ из акта, а не «{path}»")
        _fix_need(match, ("code", "medium", "value"))
        i, row = _fix_target(ctx, path, "pollutants", field)
        _fix_check_pollutant(row, match, path, field)
        return {"action": "clear", "collection": "pollutants", "items": [(i, row)], "field": field}
    raise _FixBad(f"исправление вида «{kind or '—'}» на сервере не выполняется")


def _fix_backup(org: str, site: str) -> str:
    """Копия context.json перед исправлением (как «до-очистки» у ОЧИСТКИ);
    одноимённая копия той же секунды не затирается."""
    import shutil
    from datetime import datetime
    path = workspace.site_dir(org, site) / "context.json"
    if not path.exists():
        return ""
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    bak, n = path.with_name(f"context.до-исправления-{stamp}.json"), 2
    while bak.exists():
        bak, n = path.with_name(f"context.до-исправления-{stamp}-{n}.json"), n + 1
    shutil.copy2(path, bak)
    return str(bak)


def _fix_drop_object_provenance(ctx, dropped: list) -> None:
    """Записи происхождения полей удалённого объекта без кода (provenance,
    workspace.note_object_field: у всех объектов без кода общий ключ «») —
    те, что описывают его значения и не нужны оставшемуся объекту без кода с
    тем же значением. Записи с кодом не трогаются."""
    try:
        fields = workspace._object_fields(ctx)
    except Exception:
        return
    if not isinstance(fields, dict):
        return
    left = [o for o in (getattr(ctx, "objects", None) or [])
            if o is not None and not _fix_text(getattr(o, "code", ""))]
    for o in dropped:
        key = _fix_text(getattr(o, "code", ""))
        per = fields.get(key)
        if key or not isinstance(per, dict):
            continue
        for attr in list(per.keys()):
            rec = per.get(attr)
            cur = _fix_text(getattr(o, attr, ""))
            if not isinstance(rec, dict) or "value" not in rec or _fix_text(rec.get("value")) != cur:
                continue
            if any(_fix_text(getattr(x, attr, "")) == cur for x in left):
                continue
            per.pop(attr, None)
        if not per:
            fields.pop(key, None)


def api_issue_fix(params, body):
    """Исправление по карточке «Проверки данных» (ЗП3-14): POST {org, site,
    fix} — fix карточки insight.data_issues (контракт ЗП3-13):
      {"type": "drop", "collection": "pollutants", "count": 1, "paths":
       ["pollutants[i]"], "match": {"code", "name", "medium", "mass_norm"}};
      {"type": "clear", "path": "pollutants[i].mass_limit" | «….mass_over»,
       "match": {"code", "medium", "value"[, "name"]}};
      {"type": "drop", "collection": "objects", "count": 1, "paths":
       ["objects[i]"], "match": {"code": "", "name", "address"}};
      {"type": "clear", "path": "wastes[i].<generated|transferred|used|
       neutralized>", "match": {"fkko", "field", "value"}} (П4-25-GU —
       масса движения отхода из акта, записанная ИИ-строкой);
      {"type": "confirm_value", "key": "wastes[fkko=<код>].<поле>",
       "path"?, "value"?, "match"?} (М5-17 — «подтвердить значение» той же
       карточки: запись источника поля by user-accepted со значением, поле
       не меняется; FIX_CONFIRM).
    Запись по адресу не совпала с match (база изменилась после проверки) —
    {"error": FIX_STALE, "stale": True, "detail"}, база не меняется. fix не
    по контракту — {"error"}. Совпала — {"ok", "action", "collection",
    "done": [что сделано], "text", "backup", "version", "left"}. Акты (fix
    drop waste_acts, Х-55) окно правит у себя и сохраняет «Сохранить» — здесь
    не выполняются."""
    from ecodoc.core import site_lock
    from ecodoc.core import sanitize_sources as ss
    from ecodoc.core.models import Medium
    org, site = body["org"], body["site"]
    fix = body.get("fix")
    busy = _refuse_if_busy(org, site)          # идёт приём — отказ (ПЛ-55)
    if busy:
        return busy
    with site_lock.update(org, site):          # прочитал — сверил — изменил — записал
        ctx = workspace.load_context(org, site)
        store_items, store = [], None
        if isinstance(fix, dict) and str(fix.get("path") or "").strip().startswith("wastes["):
            # решения пользователя по полю отхода (кандидат ручного ввода) —
            # поле, которое он вводил, одним нажатием не снимается (П4-25-GU);
            # кандидаты той же ИИ-строки акта после снятия — «отклонён»
            # (ревью ЗП-5: иначе следующий приём вернул бы массу)
            try:
                from ecodoc.intake import candidates
                store = candidates.Store(workspace.site_dir(org, site))
                store_items = list(store.items)
            except Exception:
                store_items, store = [], None
        try:                                   # реестр и кэш текстов площадки: акт ли документ —
            fix_site = workspace.site_dir(org, site)   # правило карточки (ЗП-6, М5-15)
        except Exception:
            fix_site = None
        try:
            plan = _fix_plan(ctx, fix, store_items, site_dir=fix_site)
        except _FixStale as e:
            return {"error": FIX_STALE, "stale": True, "detail": str(e)}
        except _FixBad as e:
            return {"error": f"Исправление не выполнено: {e}. Нажмите «↻ Проверить заново»; "
                             f"если не поможет — обновите страницу (Ctrl+F5)."}
        try:
            backup = _fix_backup(org, site)
        except OSError as e:
            return {"error": f"Копия базы перед исправлением не сделана ({str(e)[:160]}) — "
                             f"база не изменена."}
        coll, field = plan["collection"], plan["field"]
        done: list[str] = []
        rejected = 0
        if plan["action"] == FIX_CONFIRM:
            # М5-17: значение проверено пользователем — запись источника поля
            # by user-accepted со значением (документ — тот, откуда масса взята)
            from ecodoc.core import fkko as _fkko
            from ecodoc.intake.crosscheck import PROV_BY_USER_ACCEPTED
            from ecodoc.intake.insight import _src_file_page
            if not isinstance(getattr(ctx, "provenance", None), dict):
                ctx.provenance = {}
            from datetime import date as _date
            file, page = _src_file_page(plan["src"]) if plan["src"] else ("", 0)
            stamp = f"подтверждено пользователем («Проверка данных»), {_date.today():%d.%m.%Y}"
            ctx.provenance[plan["key"]] = {
                "src": file or stamp, "page": page, "quote": "",
                "by": PROV_BY_USER_ACCEPTED, "via": FIX_CONFIRM_VIA, "value": _fix_plain(plan["value"]),
                "confirmed": stamp, **(plan.get("bind") or {})}
            done.append(f"Подтверждена масса «{_FIX_WASTE_MOVE[field]}» отхода {_fkko.fmt(plan['code'])}: "
                        f"{_fix_mass_ru(plan['value'])} т — поле отмечено как проверенное пользователем, "
                        f"«снять значение» по нему больше не предлагается; значение и акты не менялись")
        elif plan["action"] == "clear" and coll == "wastes":
            # П4-25-GU: масса движения отхода, взятая ИИ из документа-акта
            from decimal import Decimal
            from ecodoc.core import fkko as _fkko
            _i, w = plan["items"][0]
            was = getattr(w, field, None)
            setattr(w, field, Decimal(0))      # прочие поля позиции и акты — как были
            # запись ИИ и источник поля общие у позиций одного кода: другая
            # позиция этого кода с той же массой — записи остаются (её карточка;
            # правило — в самой _fix_drop_ai_waste, М5-25), ответ её называет
            others = _fix_same_value_left(ctx, plan["code"], field, plan["value"], _i)
            _fix_drop_ai_waste(ctx, plan["code"], field, plan["value"], _i, site_dir=fix_site)
            # ревью ЗП-5: кандидаты той же ИИ-строки акта — «отклонён» (снятие
            # окончательное: следующий приём массу не вернёт); хранилище — с копией
            rejected = _fix_reject_act_cands(ctx, store, plan["code"], field, plan["value"],
                                             plan.get("acts") or [], site_dir=fix_site,
                                             pos=plan.get("pos"), name=plan.get("name"))
            if rejected:
                try:
                    _fix_backup_store(backup, workspace.site_dir(org, site))
                except OSError as e:
                    return {"error": f"Копия кандидатов перед исправлением не сделана "
                                     f"({str(e)[:160]}) — база не изменена."}
            done.append(f"Снята масса «{_FIX_WASTE_MOVE[field]}» отхода {_fkko.fmt(plan['code'])}: "
                        f"{_fix_mass_ru(was)} т → 0 (масса из акта, записанная ИИ-строкой; "
                        f"акт учитывается через акты)"
                        + (f"; кандидаты ИИ-строки акта в «Найденных данных» отклонены ({rejected}) — "
                           f"повторный приём массу не вернёт" if rejected else "")
                        + (f"; запись ИИ об этой массе оставлена — та же масса у "
                           + ", ".join(_fix_waste_pos_label(ctx, j) for j in others)
                           + ": её карточка остаётся, проверьте её отдельно" if others else ""))
        elif plan["action"] == "clear":
            import copy
            from decimal import Decimal
            prev = copy.deepcopy(ctx)
            _i, p = plan["items"][0]
            was = getattr(p, field, None)
            setattr(p, field, Decimal(0))      # прочие поля записи — как были
            done.append(f"Снят {_FIX_CLEAR[field]} {_fix_pol_label(p)}: "
                        f"{_fix_mass_ru(was)} т → 0")
            # источник массы — как у правки во вкладке ВЫБРОСЫ (api_context_save):
            # обнулённое поле запись источника теряет
            try:
                ss.note_user_mass_edits(prev, ctx)
            except Exception:
                pass
        elif coll == "pollutants":
            drop = {i for i, _p in plan["items"]}
            gone = [p for i, p in plan["items"]]
            ctx.pollutants = [p for i, p in enumerate(ctx.pollutants) if i not in drop]
            for p in gone:
                # П4-19: Σ трёх масс записи с запятой (как value карточки), не одна mass_norm
                done.append(f"Удалена запись {_fix_pol_label(p)}, {_fix_drop_mass_text(p)}")
                # вещество воздуха с кодом ушло из перечня совсем — записи
                # источника его масс тоже (как note_user_mass_edits при «Сохранить»)
                code = ss.norm_code(p.code)
                if code and p.medium == Medium.AIR and not any(
                        x.medium == Medium.AIR and ss.norm_code(x.code) == code
                        for x in ctx.pollutants):
                    try:
                        ss.drop_mass_provenance(ctx, code, p.name)
                    except Exception:
                        pass
        else:
            drop = {i for i, _o in plan["items"]}
            gone = [o for i, o in plan["items"]]
            ctx.objects = [o for i, o in enumerate(ctx.objects) if i not in drop]
            _fix_drop_object_provenance(ctx, gone)
            for o in gone:
                done.append(f"Удалён объект «{_fix_text(o.name)}»"
                            + (f" ({_fix_text(o.address)})" if _fix_text(o.address) else ""))
        workspace.save_context(org, site, ctx)
        if rejected and store is not None:
            store.save()                       # после базы: отказ записи базы хранилище не меняет
    _ISSUES_CACHE.pop((org, site), None)
    p = workspace.site_dir(org, site) / "context.json"
    return {"ok": True, "action": plan["action"], "collection": coll, "field": field,
            "done": done, "text": "; ".join(done), "backup": backup,
            "version": _ctx_version(p),
            "left": {"pollutants": len(ctx.pollutants), "objects": len(ctx.objects),
                     "wastes": len(ctx.wastes)},
            "candidates_rejected": rejected}


def api_form_gaps(params, body):
    """Чего не хватает каждой форме и как это закрыть."""
    from ecodoc.intake import insight
    return insight.form_gaps(workspace.load_context(body["org"], body["site"]))


def api_waste_periods(params, body):
    """Разбивка отходов по годам/кварталам/месяцам в т и м³ (из актов)."""
    from ecodoc.core import waste_periods
    ctx = workspace.load_context(body["org"], body["site"])
    return waste_periods.build(ctx)


def api_watch(params, body):
    from ecodoc.watch import watcher
    return {"text": watcher.run_check()}


def api_ai_setup(params, body):
    from ecodoc.ai import detect
    cfg = detect.setup(prefer=body.get("provider", ""))
    return {"text": detect.describe(cfg)}


def api_ai_config(params, body):
    """Всё для панели выбора ИИ: провайдеры, модели, наличие ключей, текущий выбор."""
    from ecodoc.ai import detect
    from ecodoc.ai.config import has_key, load_config
    # панель только ПОКАЗЫВАЕТ конфиг: раньше здесь звался ensure_configured,
    # который заново выбирал «лучшую» модель и молча затирал ручной выбор
    # (замечание 09.09: «сохранить выбор возвращает модель, выбранную автоматом»)
    cfg = load_config()
    if not cfg.provider:
        cfg = detect.ensure_configured()
    providers = []
    for pid in detect.PROVIDER_LABEL:
        local = pid in ("ollama", "lmstudio")
        # облако Ollama: ключ не нужен — в аккаунт ollama.com входит сама Ollama
        keyless = local or pid in ("ollama_cloud", "ovh")   # ovh: OVHcloud без ключа
        providers.append({
            "id": pid, "label": detect.PROVIDER_LABEL[pid],
            "local": local, "keyless": keyless,
            "has_key": True if keyless else has_key(pid),
            "models": detect.known_models(pid),
            "default": detect.CLOUD_DEFAULT_MODEL.get(pid, "")})
    det = cfg.detected if isinstance(cfg.detected, dict) else {}
    return {"provider": cfg.provider, "model": cfg.model,
            "auto_pick": det.get("auto_pick", True) is not False,
            "picked_by": det.get("picked_by", ""),
            "current_health": _model_health(cfg.provider, cfg.model),
            "fallbacks": cfg.fallbacks, "providers": providers,
            "ollama_models": detect._ollama_models(),
            "lmstudio_models": []}


def api_ai_save(params, body):
    """Сохранить выбор провайдера/модели (+ключ и запасной провайдер)."""
    from ecodoc.ai import detect
    from ecodoc.ai.config import (DEFAULT_KEY_ENV, load_config, save_config,
                                  save_key)
    provider = (body.get("provider") or "").strip()
    if provider not in detect.PROVIDER_LABEL:
        return {"error": f"Неизвестный провайдер: {provider}"}
    if body.get("key"):
        # shared=True — ключ в общую базу (OneDrive): один раз на всех компах
        save_key(provider, body["key"].strip(), shared=bool(body.get("shared")))
    cfg = load_config()
    cfg.provider = provider
    cfg.model = (body.get("model") or "").strip() or \
        detect.CLOUD_DEFAULT_MODEL.get(provider, "")
    cfg.key_env = DEFAULT_KEY_ENV.get(provider, "")
    fb = (body.get("fallback") or "").strip()
    cfg.fallbacks = ([{"provider": fb, "model": detect.CLOUD_DEFAULT_MODEL.get(fb, "")}]
                     if fb and fb != provider else [])
    # выбор сделан руками — авто-переход на бесплатное облако больше не нужен
    det = cfg.detected if isinstance(cfg.detected, dict) else {}
    det["free_migrated"] = True
    det["picked_by"] = "user"
    # галочка «выбирать оптимальную автоматически при запуске» (по умолчанию да);
    # снята — выбор закреплён, автопроверка его не перебивает
    det["auto_pick"] = bool(body.get("auto_pick", True))
    cfg.detected = det
    save_config(cfg)
    return {"ok": True, "text": detect.describe(load_config())}


_SHA_RE = re.compile(r"^[0-9a-f]{16,40}$")


def _source_paths(src: dict) -> tuple[Path, str, int, dict]:
    """Проверить параметры запроса листа-источника и вернуть безопасный путь.

    Защита как в api_open: sha1 — только hex, номер листа — целое,
    итоговый путь обязан лежать внутри папки площадки."""
    from ecodoc.intake import sources
    from ecodoc.parsers import page_image
    org, site = src.get("org", ""), src.get("site", "")
    doc = str(src.get("doc", "")).lower()
    if not org or not site or not _SHA_RE.match(doc):
        raise ValueError("неверные параметры листа-источника")
    raw_page = src.get("page")
    try:
        # именно так, а не `or 1`: явный 0 — это ошибка, а не «первый лист»
        page = 1 if raw_page in (None, "") else int(raw_page)
    except (TypeError, ValueError):
        raise ValueError("неверный номер листа")
    if not 1 <= page <= 9999:
        raise ValueError("неверный номер листа")
    site_dir = workspace.site_dir(org, site).resolve()
    rec = sources.doc_by_sha(site_dir, doc) or {}
    name = (rec.get("images") or {}).get(str(page), "")
    if not name:
        return Path(), doc, page, rec
    path = (page_image.pages_dir(site_dir) / name).resolve()
    path.relative_to(site_dir)                     # бросит, если вышли наружу
    return path, doc, page, rec


def api_source_page(params, body):
    """Картинка листа-источника (image/jpeg)."""
    path, _doc, _page, _rec = _source_paths(body if (body or {}).get("doc") else params)
    if not path or not path.is_file():
        return {"error": "лист не сохранён (исходник уже удалён или формат без картинки)"}
    return Raw(path.read_bytes(), "image/jpeg")


def api_source_meta(params, body):
    """Сведения о документе и листе: имя файла, способ разбора, что найдено."""
    src = body if (body or {}).get("doc") else params
    path, doc, page, rec = _source_paths(src)
    ctx = workspace.load_context(src["org"], src["site"])
    found = []
    for fld, info in (ctx.provenance.get("_pages") or {}).get(rec.get("file"), {}).items():
        if isinstance(info, dict) and int(info.get("page") or 0) == page:
            found.append({"field": fld, "exact": bool(info.get("exact"))})
    images = rec.get("images") or {}
    nums = sorted(int(k) for k in images)
    return {"file": rec.get("file", ""), "method": rec.get("method", ""),
            "page_kind": rec.get("page_kind", "page"),
            "pages_total": rec.get("pages_total", 0),
            "doc_type": rec.get("doc_type", ""), "page": page,
            "has_image": bool(path and path.is_file()),
            "found": found, "doc": doc,
            "prev": max([n for n in nums if n < page], default=0),
            "next": min([n for n in nums if n > page], default=0)}


def api_org_verify(params, body):
    """Сверить реквизиты организации с ЕГРЮЛ: что совпало, что разошлось.

    Требование ТЗ: «если есть из загрузки необходимые данные то сверь с базой
    налоговой; если нет предложи ввести ИНН и загрузи»."""
    from ecodoc.parsers.egrul import lookup
    org_name, site = body.get("org", ""), body.get("site", "")
    ctx = workspace.load_context(org_name, site) if org_name and site else None
    org = ctx.organization if ctx else None
    inn = (body.get("inn") or (org.inn if org else "")).strip()
    if not inn:
        return {"error": "Укажите ИНН — по нему подтянем реквизиты из ЕГРЮЛ.",
                "need_inn": True}
    try:
        found = lookup(inn)
    except Exception as e:
        return {"error": f"ЕГРЮЛ недоступен: {str(e)[:160]}"}
    if not found:
        return {"error": f"В ЕГРЮЛ ничего не найдено по ИНН {inn}"}
    fields = ("name", "short_name", "inn", "kpp", "ogrn", "address",
              "director_name", "director_position")
    rows = []
    for f in fields:
        ours = str(getattr(org, f, "") or "") if org else ""
        theirs = str(found.get(f, "") or "")
        if not theirs and not ours:
            continue
        same = _norm_req(ours) == _norm_req(theirs)
        rows.append({"field": f, "ours": ours, "egrul": theirs,
                     "same": same, "empty": not ours})
    labels = {"name": "Полное наименование", "short_name": "Краткое наименование",
              "inn": "ИНН", "kpp": "КПП", "ogrn": "ОГРН/ОГРНИП",
              "address": "Юридический адрес (по ЕГРЮЛ)",
              "director_name": "Руководитель", "director_position": "Должность руководителя"}
    for r in rows:
        r["label"] = labels.get(r["field"], r["field"])
    notes = []
    # прекращение деятельности / недействительная регистрация (даты из ответа
    # ФНС, egrul.lookup) — предупреждение первой строкой: прочитанная дата не
    # теряется молча (волна ЗП-9, EG-R4; та же строка, что у проверки
    # контрагента — counterparty.termination_note)
    try:
        from ecodoc.parsers.counterparty import termination_note
        ended = termination_note(found)
    except Exception:
        ended = ""
    if ended:
        notes.append(f"⚠ {ended} — проверьте ИНН и реквизиты организации")
    # ЕГРИП адрес места жительства ИП не публикует: сервис ФНС его не отдаёт —
    # юридический адрес ИП берётся из договора (раздел «реквизиты сторон»)
    if len(re.sub(r"\D", "", inn)) == 12 and not found.get("address"):
        notes.append("ЕГРИП не публикует адрес индивидуального предпринимателя — "
                     "юридический адрес берётся из договора (раздел «Юридические "
                     "адреса и реквизиты сторон», сторона ЗАКАЗЧИК) или вводится вручную.")
    return {"inn": inn, "rows": rows, "egrul": found, "notes": notes,
            "diff": sum(1 for r in rows if not r["same"] and not r["empty"]),
            "empty": sum(1 for r in rows if r["empty"] and r["egrul"])}


def _norm_req(value: str) -> str:
    return re.sub(r"[\s\"'«»,.]+", " ", str(value or "")).strip().lower()


def api_object_check(params, body):
    """Проверка объекта: формат кода НВОС + ОКТМО/ОКАТО по адресу.

    Ответ: oktmo/okato/oktmo_source/oktmo_value/oktmo_confidence и
    oktmo_note «подобран по адресу, подтвердите» при уверенности ≥ порога;
    иначе oktmo_error + oktmo_candidates (выбор вручную). Если переданы org и
    site (и save не 0), код, подобранный по адресу ОБЪЕКТА БАЗЫ, записывается
    в объект без ОКТМО — только в тот, что совпал по коду НВОС или по
    нормализованному адресу запроса (чужой объект «первый с адресом без
    ОКТМО» не берётся: клиент спрашивал про один адрес, а в базу уходил и в
    ответ подменялся ОКТМО другого — ревью пачки 5, второй заход) — с
    пометкой в extra.oktmo_auto тем же autopick_oktmo, что и приём; ответ
    получает saved/saved_object/saved_oktmo (+ version файла площадки), а
    oktmo/oktmo_note ответа по адресу запроса не перезаписываются. Объекта
    нет — saved=false и save_note «сохраните объект, затем повторите». Пока
    идёт приём площадки, база не трогается (saved=false, save_note).

    Этап 8 (зона O): с org/site и save=0 — ПРОВЕРКА БЕЗ ЗАПИСИ: тот же
    подбор по адресу и документам площадки на копии объекта, результат в
    autopick (status/oktmo/value/source/confidence/candidates/note), база
    не меняется — пользователь подтверждает кандидата кнопкой «Это он»
    (api_oktmo_confirm). В обоих режимах ответ несёт object: {index, label,
    oktmo, oktmo_source, auto} — текущий код объекта в базе, откуда он и
    пометка автоподбора из extra.oktmo_auto (для «Проверки объектов»)."""
    from ecodoc.core import nvos
    from ecodoc.intake import intake as _intake
    code = (body.get("code") or "").strip()
    address = (body.get("address") or "").strip()
    out = {"code": nvos.normalize(code), "valid": nvos.is_valid(code),
           "problem": nvos.problem(code), "region": nvos.region(code),
           "category": "", "object_type": nvos.object_type(code)}
    if address:
        try:
            from ecodoc.parsers.oktmo import by_address
            hit = by_address(address)
            out["oktmo"] = hit.get("oktmo", "")
            out["okato"] = hit.get("okato", "")
            out["oktmo_source"] = hit.get("source", "")
            out["oktmo_value"] = hit.get("value", "")
            try:
                conf = float(hit.get("confidence") or 0)
            except (TypeError, ValueError):
                conf = 0.0
            out["oktmo_confidence"] = round(conf, 2)
            # пометка та же, что в приёме (intake.oktmo_auto_note): при адресе
            # без субъекта РФ — с причиной «регион определён по названию (…)»,
            # не общая «подобран по адресу» (волна B, I2; ревью O2, замечание 1)
            out["oktmo_note"] = (_intake.oktmo_auto_note(hit)
                                 if out["oktmo"] and conf >= _intake.OKTMO_AUTO_MIN else "")
            out["oktmo_region_guessed"] = bool(hit.get("region_guessed"))
            # кандидаты — все, как в приёме (intake.autopick_oktmo): у
            # района с распространённым названием без субъекта их 18 — срез до 12 прятал шесть
            # при note «в нескольких субъектах (18)» (ревью O2, замечание 2)
            out["oktmo_candidates"] = [
                {"oktmo": c.get("oktmo", ""), "value": c.get("value", ""),
                 "confidence": c.get("confidence", 0)} for c in (hit.get("candidates") or [])]
        except Exception as e:
            # до 500 знаков (было 200): у «Невский район — 9 МО, выберите (…)»
            # причина отказа сети («сеть: геокодер OSM недоступен: HTTP 429»)
            # стоит в конце и срезалась — GUI показывал только первые 160,
            # полный текст — во всплывающей подсказке
            out["oktmo_error"] = str(e)[:500]
            out["oktmo_candidates"] = [
                {"oktmo": c.get("oktmo", ""), "value": c.get("value", ""),
                 "confidence": c.get("confidence", 0)}
                for c in (getattr(e, "candidates", None) or [])]
    org, site = (body.get("org") or "").strip(), (body.get("site") or "").strip()
    dry = str(body.get("save", "1")).lower() in ("0", "false", "no")
    if org and site:
        if _intake.is_busy(org, site):
            out["saved"], out["save_note"] = False, "идёт приём площадки — попробуйте позже"
            return out
        # запись — «прочитал — изменил — записал» под коротким замком площадки
        # (ПЛ-55); проверка без записи (save=0) базу не пишет — без замка
        import contextlib

        from ecodoc.core import site_lock
        guard = contextlib.nullcontext() if dry else site_lock.update(org, site)
        try:
            with guard:
                return _object_check_site(out, body, org, site, code, address, dry)
        except site_lock.SiteBusy as e:
            out["saved"], out["save_note"] = False, str(e)
            return out
    return out


def _object_check_site(out: dict, body, org: str, site: str, code: str, address: str,
                       dry: bool) -> dict:
    """Часть api_object_check с базой площадки (см. её описание)."""
    import copy

    from ecodoc.intake import intake as _intake
    try:
        ctx = workspace.load_context(org, site)
    except Exception as e:
        out["saved"], out["save_note"] = False, f"площадка не загружена: {str(e)[:120]}"
        return out
    idx, target = _find_object(ctx, code, address, body.get("object_index"),
                               body.get("label") or "")
    out["saved"] = False
    if target is None:
        out["save_note"] = _object_not_found_note(ctx, code, address, body.get("label") or "")
        return out
    out["object"] = _object_oktmo_info(ctx, idx, target)
    if (target.oktmo or "").strip():
        out["save_note"] = f"у объекта уже есть ОКТМО {target.oktmo}"
    elif dry:
        # проверка без записи: подбор по адресу и документам площадки на
        # КОПИИ объекта; ctx не сохраняется (пометка autopick в его
        # extra остаётся только в памяти)
        probe = copy.deepcopy(target)
        recs = _intake.autopick_oktmo(ctx, objects=[probe],
                                      site_dir=workspace.site_dir(org, site))
        rec = recs[0] if recs else {}
        out["autopick"] = rec
        out["save_note"] = "проверка без записи — подтвердите кандидата кнопкой «Это он»"
    else:
        # кнопка «Определить по адресу» подбирает округ и по документам
        # площадки (кэш текстов: РНС/ООС «муниципальный округ …» рядом с
        # адресом) — тем же путём, что приём (пачка 6-H)
        recs = _intake.autopick_oktmo(ctx, objects=[target],
                                      site_dir=workspace.site_dir(org, site))
        rec = recs[0] if recs else {}
        out["autopick"] = rec
        if rec.get("status") == "picked":
            workspace.save_context(org, site, ctx)
            _ISSUES_CACHE.pop((org, site), None)
            out["saved"], out["saved_object"] = True, rec["object"]
            out["saved_oktmo"] = rec["oktmo"]
            out["version"] = _ctx_version(_ctx_path(org, site))
            out["object"] = _object_oktmo_info(ctx, idx, target)
            # ответ по адресу запроса не подменяется: объект найден по
            # коду — его адрес может отличаться от адреса в запросе;
            # пометка — из записи приёма (с причиной при адресе без субъекта)
            if not out.get("oktmo"):
                out["oktmo"] = rec["oktmo"]
                out["oktmo_note"] = rec.get("note") or _intake.OKTMO_AUTO_NOTE
        else:
            out["save_note"] = rec.get("note") or "ОКТМО по адресу объекта не определён"
    return out


def _find_object(ctx, code: str, address: str, index=None, label: str = ""):
    """Объект базы по коду НВОС, иначе по нормализованному адресу, а у
    объекта БЕЗ кода и без адреса (ИП, склад — общий случай) — по метке
    intake._object_label (имя; GUI считает её так же в objOktmoAuto и шлёт
    в label; ревью зоны O, замечание 3). Индекс строки из GUI годится,
    только если объект под ним совпал по этим же признакам (несохранённые и
    удалённые строки сдвигают индексы). → (индекс, объект) | (-1, None)."""
    from ecodoc.core import nvos
    from ecodoc.intake import intake as _intake
    norm_code = nvos.normalize(code or "")
    label = str(label or "").strip()[:80]
    objs = list(ctx.objects or [])

    def _same(o) -> bool:
        if norm_code:
            return nvos.normalize(o.code or "") == norm_code
        if address:
            return _norm_req(o.address) == _norm_req(address)
        # ни кода, ни адреса: объект опознаётся только по метке, и только
        # если у него самого нет кода/адреса (иначе метка — это код/адрес,
        # и клиент прислал бы его)
        return (bool(label) and not (o.code or "").strip() and not (o.address or "").strip()
                and _intake._object_label(o) == label)
    try:
        i = int(index)
    except (TypeError, ValueError):
        i = -1
    if 0 <= i < len(objs) and _same(objs[i]):
        return i, objs[i]
    for i, o in enumerate(objs):
        if _same(o):
            return i, o
    return -1, None


def _object_not_found_note(ctx, code: str, address: str, label: str = "") -> str:
    """Честный текст отказа: объектов в базе нет вовсе — одно; объекты есть,
    но ни по коду НВОС, ни по адресу, ни по имени не опознан — другое
    (ревью зоны O, замечание 3: раньше оба случая назывались «не найден —
    сохраните объект»)."""
    if not list(getattr(ctx, "objects", None) or []):
        return "в базе площадки нет объектов — сохраните объект, затем повторите"
    what = ", ".join(x for x in ((f"код {code.strip()}" if (code or "").strip() else ""),
                                 ("адрес" if (address or "").strip() else ""),
                                 (f"имя «{str(label).strip()[:60]}»" if str(label or "").strip() else ""))
                     if x) or "пустые код, адрес и имя"
    return (f"объект не найден в базе — не опознан ни по коду НВОС, ни по адресу, ни по имени "
            f"({what}); если строка новая или изменена, сохраните объект, затем повторите "
            "«Проверить код…»")


def _object_oktmo_info(ctx, idx: int, o) -> dict:
    """Текущее состояние ОКТМО объекта для GUI: код, источник, пометка
    автоподбора (extra.oktmo_auto по метке объекта)."""
    from ecodoc.intake import intake as _intake
    label = _intake._object_label(o)
    extra = ctx.extra if isinstance(getattr(ctx, "extra", None), dict) else {}
    auto = next((m for m in (extra.get("oktmo_auto") or [])
                 if isinstance(m, dict) and m.get("object") == label), None)
    return {"index": idx, "label": label, "oktmo": str(getattr(o, "oktmo", "") or ""),
            "oktmo_source": str(getattr(o, "oktmo_source", "") or ""), "auto": auto or {}}


OKTMO_USER_NOTE = "подтверждён пользователем"
OKTMO_MANUAL_NOTE = "введён вручную"


def api_oktmo_confirm(params, body):
    """Подтверждение/ручной ввод ОКТМО объекта (этап 8, зона O).

    body: org, site, oktmo; объект — по object_index (если под ним тот же
    код/адрес/имя), иначе по code, иначе по address, иначе (объект без кода
    и адреса) по label = intake._object_label; manual=true — «введён
    вручную», иначе «подтверждён пользователем». Формат 8 или 11 цифр —
    обязателен (иначе error); кода нет в классификаторе ОК 033-2013 или он
    из другого региона, чем адрес объекта, — предупреждение в warnings, но
    запись идёт. Пишет objects[].oktmo и oktmo_source, снимает пометку
    «подобран …, подтвердите» в extra.oktmo_auto (status=confirmed) и
    сохраняет базу площадки теми же load/save_context, что остальные api_*.
    Ответ: ok, object, object_index, oktmo, value, level, oktmo_source,
    known, warnings, version (отпечаток файла — GUI обновляет CTX_VERSION,
    чтобы следующее «Сохранить» не считалось конфликтом).

    Защиты (ревью зоны O, замечания 2 и 4): version в body сверяется с
    отпечатком файла, как в api_context_save, — площадку изменили в другом
    окне/на другом компьютере → {error, conflict: true, version}, база не
    трогается (иначе GUI обновил бы CTX_VERSION и следующее «Сохранить»
    молча затёрло бы чужие правки); label (метка строки «Проверки
    объектов») сверяется с меткой найденного объекта — строка в GUI
    устарела (объект удалён/добавлен) → отказ, код в чужой объект не
    уходит."""
    from ecodoc.intake import intake as _intake
    from ecodoc.parsers import oktmo as _oktmo
    org, site = (body.get("org") or "").strip(), (body.get("site") or "").strip()
    if not org or not site:
        return {"error": "не указаны организация и площадка"}
    if _intake.is_busy(org, site):
        return {"error": "идёт приём площадки — попробуйте позже"}
    d = _oktmo.describe(body.get("oktmo") or "")
    if not d["format_ok"]:
        return {"error": f"ОКТМО — 8 или 11 цифр, получено «{str(body.get('oktmo') or '').strip()[:40]}»"}
    # сверка версии, чтение и запись — под коротким замком площадки (ПЛ-55)
    from ecodoc.core import site_lock
    with site_lock.update(org, site):
        return _oktmo_confirm(body, org, site, d)


def _oktmo_confirm(body, org: str, site: str, d: dict) -> dict:
    """Часть api_oktmo_confirm под замком площадки (см. её описание)."""
    from ecodoc.intake import intake as _intake
    from ecodoc.parsers import oktmo as _oktmo
    p = _ctx_path(org, site)
    want, have = str(body.get("version") or ""), _ctx_version(p)
    if want and have and want != have:
        return {"error": "Данные этой площадки изменились в другом окне или на "
                         "другом компьютере после того, как вы их открыли. "
                         "Чтобы не затереть чужие правки, нажмите «Перечитать», "
                         "проверьте объекты заново и подтвердите ОКТМО ещё раз.",
                "conflict": True, "version": have}
    try:
        ctx = workspace.load_context(org, site)
    except Exception as e:
        return {"error": f"площадка не загружена: {str(e)[:120]}"}
    code, address = body.get("code") or "", body.get("address") or ""
    label = str(body.get("label") or "").strip()[:80]
    idx, target = _find_object(ctx, code, address, body.get("object_index"), label)
    if target is None:
        return {"error": _object_not_found_note(ctx, code, address, label)}
    if label and _intake._object_label(target) != label:
        return {"error": f"строка проверки устарела: под ней в базе объект "
                         f"«{_intake._object_label(target)}», а не «{label}» — "
                         "нажмите «Проверить код…» заново"}
    warnings: list[str] = []
    if not d["known"]:
        warnings.append(f"ОКТМО {d['oktmo']} нет в классификаторе ОК 033-2013 "
                        f"(data/oktmo_full.json.gz) — проверьте код")
    try:
        regions = _oktmo._region_of(str(getattr(target, "address", "") or ""))
    except Exception:
        regions = []
    if regions and _oktmo.prefix_of_oktmo(d["oktmo"]) not in regions:
        warnings.append(f"код {d['oktmo']} относится к региону "
                        f"«{d['region_name'] or _oktmo.prefix_of_oktmo(d['oktmo'])}», а адрес объекта — "
                        f"«{_oktmo.REGION_NAME_BY_PREFIX.get(regions[0], regions[0])}»")
    manual = str(body.get("manual", "")).lower() in ("1", "true", "yes")
    how = OKTMO_MANUAL_NOTE if manual else OKTMO_USER_NOTE
    target.oktmo = d["oktmo"]
    target.oktmo_source = how
    if not isinstance(ctx.extra, dict):
        ctx.extra = {}
    label = _intake._object_label(target)
    marks = [m for m in (ctx.extra.get("oktmo_auto") or []) if isinstance(m, dict)]
    rec = next((m for m in marks if m.get("object") == label), None)
    if rec is None:
        rec = {"object": label, "address": str(getattr(target, "address", "") or ""),
               "candidates": [], "source": "user"}
        marks.append(rec)
    rec.update(status="confirmed", oktmo=d["oktmo"], value=d["value"], confidence=1.0,
               note=how, source=rec.get("source") or "user")
    ctx.extra["oktmo_auto"] = marks
    workspace.save_context(org, site, ctx)
    _ISSUES_CACHE.pop((org, site), None)
    return {"ok": True, "object": label, "object_index": idx, "oktmo": d["oktmo"],
            "value": d["value"], "level": d["level"], "oktmo_source": how,
            "known": d["known"], "warnings": warnings, "version": _ctx_version(p)}


def api_forms_norms(params, body):
    """Сверка бланков с действующими НПА (+ по интернету, если online)."""
    from ecodoc.core import forms_norms
    online = str((body or {}).get("online", "")).lower() in ("1", "true", "yes")
    return forms_norms.check_all(online=online)


def api_forms_registry(params, body):
    """Бланки-образцы документов: что есть в папке «Формы», чего не хватает."""
    from ecodoc.core import forms_registry as fr
    base = fr.root()
    slots = fr.scan()
    rows = [{"code": s.code, "title": s.title, "kind": s.kind, "folder": s.folder,
             "files": s.files, "has": s.has_sample} for s in slots]
    out = {"root": str(base) if base else "", "rows": rows,
           "have": sum(1 for s in slots if s.has_sample), "total": len(slots)}
    if str((body or {}).get("search", "")).lower() in ("1", "true", "yes"):
        out["found"] = fr.find_missing(slots)
    if str((body or {}).get("check_new", "")).lower() in ("1", "true", "yes"):
        ch = fr.check_new()
        # разницу с прошлого раза могла уже «съесть» проверка при запуске —
        # доливаем её сюда, иначе кнопка покажет пустоту вместо новых бланков
        eaten = STARTUP_NOTES.get("forms_changes") or {}
        for key in ("added", "removed"):
            for title, files in (eaten.get(key) or {}).items():
                have = ch.setdefault(key, {}).setdefault(title, [])
                have += [f for f in files if f not in have]
        out["changes"] = ch
    return out


def api_fkko_check(params, body):
    """Проверка кодов отходов объекта по действующему каталогу ФККО."""
    from ecodoc.core import fkko
    src = body if (body or {}).get("org") else params
    fkko.seed_builtin()
    ctx = workspace.load_context(src["org"], src["site"])
    rows = fkko.check_context(ctx)
    return {"rows": rows, "updated": fkko.updated(),
            "partial": bool(fkko.catalog().get("partial")),
            "size": len(fkko.codes()),
            "bad": sum(1 for r in rows if not r["ok"]),
            "unverified": sum(1 for r in rows if r["ok"] and not r["verified"])}


def api_fkko_update(params, body):
    """Обновить каталог ФККО: из сети или из файла, скачанного пользователем.

    ПЛ-59 (P9-26 шаг 1): файл ФККО из «Форм» — устаревшая редакция — кнопка
    сама не применяет (fkko.from_forms_folder идёт в сеть за действующим
    каталогом); сеть не выручила — в ответе кроме ошибки вопрос
    (question, stale_file): применить файл можно только явным
    подтверждением — повтор с body.confirm = true (from_forms_folder(
    confirm=True)); в ответе применённого так файла — note с причиной."""
    from ecodoc.core import fkko
    path = (body.get("path") or "").strip()
    confirm = str(body.get("confirm") or "").strip().lower() in ("1", "true", "yes", "да")
    try:
        if path:
            n, src = fkko.load_file(path)
        elif confirm:
            # явное «да» пользователя на вопрос об устаревшем файле из «Форм»
            found = fkko.from_forms_folder(confirm=True)
            if not found:
                return {"error": "файла ФККО в папке «Формы» нет (или он не разобран) — "
                                 "нечего применять"}
            n, src = found
        else:
            # сначала папка «Формы» — там каталог обычно и лежит; открытого
            # машиночитаемого ФККО в сети нет, сеть остаётся запасным путём
            found = fkko.from_forms_folder()
            n, src = found if found else fkko.update()
        out = {"ok": True, "codes": n, "source": src,
               "partial": bool(fkko.catalog().get("partial"))}
        note = fkko.last_sync_note()
        if note:
            out["note"] = note
        return out
    except Exception as e:
        out = {"error": str(e)[:400]}
        held = fkko.find_in_forms() if not (path or confirm) else None
        why = fkko.last_sync_note()
        if held is not None and "не применён" in why:
            out.update(stale_file=str(held), note=why,
                       question=(f"Действующий каталог ФККО скачать не удалось. Применить файл "
                                 f"«{held.name}» из папки «Формы» всё равно? {why}. Каталог "
                                 f"будет заменён устаревшей редакцией — проверки кодов отходов "
                                 f"пойдут по ней с предупреждением."))
        return out


def api_candidates(params, body):
    """Найденные данные на выбор: значение, источник (файл + лист), статус."""
    from ecodoc.intake import candidates, crosscheck
    src = body if (body or {}).get("org") else params
    org, site = src["org"], src["site"]
    site_dir = workspace.site_dir(org, site)
    ctx = workspace.load_context(org, site)
    store = candidates.Store(site_dir)
    groups = crosscheck.group(store.items, ctx)
    pending = {g.key for g in groups}
    out_groups = []
    for g in groups:
        out_groups.append({
            "key": g.key, "label": g.label, "status": g.status, "hint": g.hint,
            "current": g.current,
            "values": [{"value": v["value"], "docs": v["docs"],
                        "pages": v["pages"][:3]} for v in g.values],
            "question": g.is_question})
    asks = [{"path": a.path, "label": a.label, "question": a.question,
             "forms": a.forms, "docs": a.docs}
            for a in crosscheck.asks(ctx, None, pending)]
    return {"groups": out_groups, "asks": asks,
            "lab_gaps": crosscheck.lab_gaps(ctx),
            "counts": {"total": len(store.items),
                       "questions": sum(1 for g in groups if g.is_question),
                       "asks": len(asks)}}


def api_candidate_decide(params, body):
    """Решение пользователя: взять это значение в базу или отклонить группу."""
    from ecodoc.intake import candidates, crosscheck, intake
    org, site = body["org"], body["site"]
    if intake.is_busy(org, site):
        return {"error": "Идёт загрузка документов по этой площадке — "
                         "дождитесь окончания.", "busy": True}
    from ecodoc.core import site_lock
    site_dir = workspace.site_dir(org, site)
    with site_lock.update(org, site):          # прочитал — изменил — записал (ПЛ-55)
        ctx = workspace.load_context(org, site)
        store = candidates.Store(site_dir)
        applied, failed = [], []
        org_ev: dict = {}
        for d in body.get("decisions") or []:
            key = d.get("key") or ""
            if d.get("action") == "reject":
                crosscheck.decide(ctx, store, key, "", accept=False)
                continue
            ok = crosscheck.decide(ctx, store, key, str(d.get("value", "")))
            if ok:
                applied.append(key)
                if key.startswith("organization."):
                    # ПЛ-228 (Х-87 п. 1): реквизит, принятый из «Найденных
                    # данных», — в сведения сверки (иначе вне рабочего
                    # пространства он оставался «не сверено»)
                    files = sorted({c.file for c in store.items if c.key == key and c.file
                                    and c.state == candidates.ACCEPTED})
                    how = "Найденные данные" + (f": {', '.join(files[:2])}" if files else "")
                    _merge_org_ev(org_ev, _record_org(ctx, key.split(".", 1)[1], how))
            else:
                # без причины кнопка «Взять» выглядела сломанной: молча ничего;
                # акта кандидата в базе нет — причина от сверки (Х-53б, зона B10).
                # П4-23 (а): причина — по введённому / выбранному значению
                # (value), а не по чужому кандидату поля: ручной ввод «0,5»
                # показывал «значение не число: «пищевые отходы сдаются…»»
                value = str(d.get("value", ""))
                failed.append({"key": key, "reason": crosscheck.why_not_taken(
                                   ctx, store, key, value if value.strip() else None)
                               or _why_not_written(key, value)})
        if applied:
            workspace.save_context(org, site, ctx)
    out = {"applied": applied, "failed": failed}
    _org_evidence_answer(out, org_ev)
    return out


def _record_org(ctx, attr: str, how: str) -> dict:
    """workspace.record_org_evidence для одного поля карточки; сбой — {error}
    (сверка не мешает записи значения)."""
    try:
        return workspace.record_org_evidence(ctx, [attr], how)
    except Exception as e:
        return {"error": str(e)[:200]}


def _merge_org_ev(acc: dict, res: dict) -> None:
    for k, v in (res or {}).items():
        if isinstance(v, list):
            acc.setdefault(k, []).extend(v)
        elif k == "error":
            acc["error"] = v


def _why_not_written(key: str, value: str) -> str:
    """Понятная причина, почему значение не попало в базу."""
    from ecodoc.intake import candidates
    try:
        coll, sel, attr = candidates.parse_key(key)
    except Exception:
        return f"не разобран адрес поля «{key}»"
    if attr in candidates._DEC_ATTRS or attr in candidates._INT_ATTRS:
        if candidates._number(value) is None:
            return f"«{value}» — не число, а поле «{attr}» числовое"
    if coll in ("wastes", "waste_acts") and not sel.get("fkko"):
        return "не указан код ФККО — непонятно, к какому отходу относится"
    if coll == "pollutants" and not (sel.get("code") or sel.get("name")):
        return "не указаны ни код, ни наименование вещества"
    return (f"поле «{attr}» не найдено в разделе «{coll}» — возможно, позиция "
            f"была удалена; впишите значение вручную")


def api_candidate_manual(params, body):
    """Пользователь ввёл значение сам (в документах его не нашлось)."""
    from ecodoc.intake import candidates, crosscheck, intake
    org, site = body["org"], body["site"]
    if intake.is_busy(org, site):
        return {"error": "Идёт загрузка документов — дождитесь окончания.", "busy": True}
    from ecodoc.core import site_lock
    site_dir = workspace.site_dir(org, site)
    key = body.get("key") or body.get("path") or ""
    with site_lock.update(org, site):          # прочитал — изменил — записал (ПЛ-55)
        ctx = workspace.load_context(org, site)
        store = candidates.Store(site_dir)
        if not crosscheck.manual(ctx, store, key, str(body.get("value", "")),
                                 body.get("label", "")):
            return {"error": f"Не удалось записать значение в поле {key}"}
        org_ev = {}
        if key.startswith("organization."):
            # ПЛ-228: реквизит, введённый вручную в «Найденных данных» / пробелах,
            # — в сведения сверки реквизитов
            org_ev = _record_org(ctx, key.split(".", 1)[1], "Найденные данные: введено вручную")
        workspace.save_context(org, site, ctx)
    out = {"ok": True, "key": key}
    _org_evidence_answer(out, org_ev)
    return out


def api_sources(params, body):
    """Разобранные документы площадки: что нашли и с каких листов (для ЗАГРУЗКИ)."""
    from ecodoc.intake import sources
    src = body if (body or {}).get("org") else params
    site_dir = workspace.site_dir(src["org"], src["site"])
    ctx = workspace.load_context(src["org"], src["site"])
    by_file = ctx.provenance.get("_pages") or {}
    out = []
    for sha, rec in sources.load(site_dir)["docs"].items():
        fields = by_file.get(rec.get("file"), {})
        pages = sorted({int(v["page"]) for v in fields.values()
                        if isinstance(v, dict) and v.get("page")})
        images = {int(k): v for k, v in (rec.get("images") or {}).items()}
        out.append({"doc": sha, "file": rec.get("file", ""),
                    "method": rec.get("method", ""),
                    "page_kind": rec.get("page_kind", "page"),
                    "pages_total": rec.get("pages_total", 0),
                    "found": len(fields), "fields": sorted(fields),
                    "pages": pages,
                    "image_pages": sorted(images),
                    "size": rec.get("size", 0)})
    out.sort(key=lambda r: (-r["found"], r["file"]))
    return {"docs": out, "total": len(out)}


def api_intake_url(params, body):
    """Загрузка исходника ПО ССЫЛКЕ (требование ТЗ: doc/pdf/jpg/XML/zip/папка/ссылка)."""
    import shutil
    import tempfile
    import urllib.request

    from ecodoc.intake import intake
    url = (body.get("url") or "").strip()
    if not url.lower().startswith(("http://", "https://")):
        return {"error": "Укажите ссылку, начинающуюся с http:// или https://"}
    tmpdir = Path(tempfile.mkdtemp(prefix="ecodoc_url_"))
    try:
        # в ссылках на документы часто кириллица («…/Отчёт 2025.pdf») —
        # без процентного кодирования urllib падал на любой такой ссылке
        parts = urllib.parse.urlsplit(url)
        url = urllib.parse.urlunsplit((
            parts.scheme, parts.netloc,
            urllib.parse.quote(parts.path, safe="/%"),
            urllib.parse.quote(parts.query, safe="=&%?+"),
            parts.fragment))
        req = urllib.request.Request(url, headers={"User-Agent": "EcoDoc/1.0"})
        with urllib.request.urlopen(req, timeout=120) as resp:
            head = resp.headers
            name = ""
            disp = head.get("Content-Disposition") or ""
            m = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)', disp)
            if m:
                name = urllib.parse.unquote(m.group(1)).strip()
            if not name:
                name = Path(urllib.parse.urlparse(url).path).name or "файл_по_ссылке"
            size = int(head.get("Content-Length") or 0)
            if size > 300 * 1024 * 1024:
                return {"error": f"файл больше 300 МБ ({size // 1024 // 1024} МБ)"}
            dst = tmpdir / Path(name).name
            with open(dst, "wb") as f:
                shutil.copyfileobj(resp, f, 1024 * 256)
        names, log = intake.store([str(dst)], body["org"], body["site"])
        return {**_upload_result(body, names, log), "file": dst.name}
    except Exception as e:
        return {"error": f"не удалось скачать: {str(e)[:200]}"}
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def api_ai_health(params, body):
    """Состояние всех моделей: работает / лимит / нет ключа + кто выбран.

    По умолчанию отдаём кэш (проверка всех моделей — это десятки сетевых
    запросов); `refresh: true` — прогнать проверку заново и выбрать лучшую.
    """
    from ecodoc.ai import health, registry
    src = body if (body or {}).get("refresh") is not None else params
    refresh = str((src or {}).get("refresh", "")).lower() in ("1", "true", "yes")
    if refresh:
        from ecodoc.ai import registry as _reg
        results = health.check_all(_reg.all_specs())
        cfg = health.apply_best(results)
    else:
        results = health.fresh()
        cfg = None
    checked, _ = health.load_cache()
    rows = []
    for h in sorted(results, key=lambda x: (not x.ok, x.tier, x.sec or 999)):
        spec = registry.by_id(h.id) or registry.by_id(h.provider)
        rows.append({"id": h.id, "provider": h.provider, "model": h.model,
                     "tier": h.tier, "tier_label": registry.tier_label(h.tier),
                     "ok": h.ok, "sec": h.sec, "reason": h.reason,
                     "limit": spec.limit if spec else "",
                     "score": spec.score if spec else "",
                     "label": spec.label if spec else h.id})
    working = [h.id for h in health.ranked_working(results)]
    from ecodoc.ai.config import load_config
    cfg = cfg or load_config()
    return {"checked": checked, "items": rows, "working": working,
            "current": {"provider": cfg.provider, "model": cfg.model,
                        "fallbacks": cfg.fallbacks},
            "text": health.summary(results) if results else ""}


def api_ai_task(params, body):
    """Доп. задание модели вручную по данным раздела (окно в каждом разделе)."""
    from ecodoc.ai.task import ctx_version, run_task
    task = (body.get("task") or "").strip()
    if not task:
        return {"error": "Напишите, что нужно сделать с данными раздела."}
    apply = bool(body.get("apply"))
    if apply:
        # идёт приём — отказ до запроса к модели (ПЛ-55, P9-23)
        busy = _refuse_if_busy(body["org"], body["site"])
        if busy:
            return {**busy, "applied": []}
    # отпечаток базы — ДО чтения: изменение между чтением и применением ответа
    # модели не затрётся (run_task сверяет его под замком площадки, ПЛ-41)
    version = ctx_version(body["org"], body["site"])
    ctx = workspace.load_context(body["org"], body["site"])
    try:
        return run_task(ctx, body.get("scope") or "all", task,
                        apply_changes=apply,
                        org=body["org"], site=body["site"], version=version)
    except Exception as e:
        return {"error": str(e)[:300]}


def api_ai_test(params, body):
    from ecodoc.ai import load_config
    from ecodoc.ai.providers import chat_with_fallback
    answer, model = chat_with_fallback(
        load_config(), "Отвечай кратко, по-русски.",
        body.get("prompt") or "Назови класс опасности отработанных ртутных ламп.")
    return {"model": model, "answer": answer}


def api_dispersion(params, body):
    from ecodoc.development import dispersion as dp
    known = dp.PointSource.__dataclass_fields__
    data = body.get("data") or {}
    raw = data.get("sources", []) if isinstance(data, dict) else data
    sources = [dp.PointSource(**{k: v for k, v in s.items() if k in known})
               for s in raw]
    if not sources:
        return {"error": "Нет источников."}
    pdk = data.get("pdk") if isinstance(data, dict) else None
    return {"text": dp.report(sources, pdk)}


def _map_sources(body):
    from ecodoc.development.dispersion_map import MapSource
    data = body.get("data") or {}
    raw = data.get("sources", []) if isinstance(data, dict) else data
    known = MapSource.__dataclass_fields__
    return [MapSource(**{k: v for k, v in s.items() if k in known}) for s in raw]


def api_dispersion_map(params, body):
    from ecodoc.development import dispersion_map as dm
    sources = _map_sources(body)
    if not sources:
        return {"error": "Нет источников."}
    grid = dm.compute_grid(sources, substance=body.get("substance"),
                           n=int(body.get("n", 40)), dirs=int(body.get("dirs", 16)))
    return {"svg": dm.render_svg(grid), "summary": dm.summary(grid),
            "share_max": grid.share_max, "cmax": grid.cmax}


def api_upraza_export(params, body):
    from ecodoc.development import dispersion_export as ex
    sources = _map_sources(body)
    if not sources:
        return {"error": "Нет источников."}
    org, site = body.get("org"), body.get("site")
    out_dir = workspace.results_dir(org, site) if org and site else Path("out")
    xl = ex.to_excel(sources, out_dir / "upraza_sources.xlsx")
    js = ex.to_json(sources, out_dir / "upraza_sources.json")
    return {"excel": str(xl), "json": str(js)}


def api_counterparty(params, body):
    from ecodoc.parsers import counterparty
    return {"text": counterparty.render(body["inn"])}


def api_oktmo(params, body):
    """ОКТМО по адресу: {result:{oktmo,value,source,level,confidence},
    candidates:[{oktmo,value,level,confidence}]} — один уверенный вариант
    GUI подставляет сам, несколько — даёт выбрать; ничего — error."""
    from ecodoc.parsers.oktmo import OktmoError, by_address, resolve
    address = (body.get("address") or "").strip()
    try:
        res = by_address(address)
        cands = res.get("candidates") or [{"oktmo": res["oktmo"], "value": res.get("value", ""),
                                           "level": res.get("level", ""),
                                           "confidence": res.get("confidence", 1.0)}]
        return {"result": res, "candidates": cands}
    except OktmoError as e:
        # не уверены — отдадим кандидатов на выбор (оффлайн + геокодер OSM,
        # они уже собраны в e.candidates); текст ошибки короткий
        cands = getattr(e, "candidates", None)
        try:
            r = resolve(address)
        except Exception:
            r = {}
        if cands is None:
            cands = r.get("candidates") or []
        return {"error": str(e), "candidates": cands,
                "note": r.get("note", ""), "region": r.get("region_name", "")}


# ── Сервис → «Распознавание сканов» (FineReader, П15) ──────────────────
_OCR_JOB: dict = {"running": False, "done": 0, "total": 0, "report": [], "out": "", "error": ""}
_OCR_LOCK = threading.Lock()
_OCR_EXTS = (".pdf", ".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp")


def api_ocr_status(params, body):
    """Найден ли FineReader, какой движок выбран, тайм-ауты и отказы
    (ревизия В12), состояние текущего задания (файл, прошло времени).
    body.browse = путь (или "" — диски и домашние папки) — список подпапок и
    число сканов в папке: выбор папки для распознавания в карточке Сервиса
    (браузер полного пути к папке не отдаёт)."""
    import os
    import time as _t
    from ecodoc.parsers import ocr_finereader
    body = body or {}
    st = ocr_finereader.status()
    STARTUP_NOTES["ocr"] = st
    with _OCR_LOCK:
        job = dict(_OCR_JOB)
        job["report"] = list(_OCR_JOB.get("report") or [])
    names = job.pop("files", None) or []
    started = job.get("started")
    if started:
        job["elapsed"] = round((job.get("finished") or _t.time()) - started)
    if job.get("running") and job.get("done", 0) < len(names):
        job["current"] = names[job["done"]]
    out = {**st, "job": job}
    if "browse" in body:
        raw = str(body.get("browse") or "").strip().strip('"')
        res = {"path": "", "parent": "", "dirs": [], "scans": 0, "error": ""}
        if not raw:
            roots = []
            if os.name == "nt":
                import string
                roots += [f"{d}:\\" for d in string.ascii_uppercase if os.path.isdir(f"{d}:\\")]
            home = Path.home()
            roots += [str(p) for p in (home / "Desktop", home / "Documents", home / "OneDrive", home)
                      if p.is_dir()]
            res["dirs"] = [{"name": r, "path": r} for r in dict.fromkeys(roots)]
        else:
            p = Path(raw)
            if not p.is_dir():
                res["error"] = f"нет такой папки: {p}"
                p = p.parent if p.parent.is_dir() else None
            if p is not None:
                res["path"] = str(p)
                res["parent"] = str(p.parent) if p.parent != p else ""
                try:
                    entries = sorted(p.iterdir(), key=lambda x: x.name.lower())
                except OSError as e:
                    entries = []
                    res["error"] = f"папка не читается ({e})"
                res["dirs"] = [{"name": e.name, "path": str(e)} for e in entries
                               if not e.name.startswith(("$", ".")) and e.is_dir()][:300]
                res["scans"] = sum(1 for e in entries if e.suffix.lower() in _OCR_EXTS and e.is_file())
        out["browse"] = res
    return out


def api_ocr_settings(params, body):
    """Сохранить движок OCR (auto | finereader | tesseract), путь к exe,
    тайм-ауты FineReader (timeout_base, timeout_per_page), срок отрицательного
    кэша (retry_hours) и параметры Tesseract (tesseract_dpi, tesseract_psm) —
    в ~/.ecodoc/config.json, секция ocr; clear_failures — сбросить отказы."""
    from ecodoc.parsers import ocr_finereader
    body = body or {}
    cur = ocr_finereader.load_settings()
    engine = str(body.get("engine") or cur["engine"])
    if engine not in ocr_finereader.ENGINES:
        raise ValueError(f"неизвестный движок OCR: {engine}")
    exe = str(body.get("finereader_exe") if body.get("finereader_exe") is not None
              else cur.get("finereader_exe") or "")
    fields = {"engine": engine, "finereader_exe": exe}
    for k in ("timeout_base", "timeout_per_page", "retry_hours", "tesseract_dpi", "tesseract_psm"):
        if body.get(k) not in (None, ""):
            fields[k] = body[k]
    ocr_finereader.update_settings(**fields)
    cleared = ocr_finereader.clear_failures() if body.get("clear_failures") else None
    res = api_ocr_status(params, {})
    if cleared is not None:
        res["cleared"] = cleared
    return res


def _ocr_collect(path: Path) -> list[Path]:
    if path.is_dir():
        return sorted(x for x in path.iterdir() if x.suffix.lower() in _OCR_EXTS)
    if path.is_file() and path.suffix.lower() in _OCR_EXTS:
        return [path]
    return []


def api_ocr_run(params, body):
    """Распознать папку/файл сканов в <папка>/_OCR (копии с текстовым слоем;
    исходники не меняются никогда). body: path, format (pdf|txt|docx), engine
    — движок ЭТОГО задания (auto: FineReader, если найден, его отказ →
    Tesseract; finereader; tesseract; пусто — из настроек), force —
    перезаписывать результаты с тем же именем (иначе суффикс «_2»), out —
    папка результата (папка исходников → имена «…_OCR»). Работает в фоне —
    прогресс и отчёт отдаёт ocr_status."""
    import time as _t
    from ecodoc.parsers import ocr_finereader
    from ecodoc.parsers.text_extract import _setup_tesseract
    body = body or {}
    raw = str(body.get("path") or "").strip().strip('"')
    if not raw:
        raise ValueError("укажите папку или файл со сканами")
    src = Path(raw)
    if not src.exists():
        raise ValueError(f"нет такого пути: {src}")
    fmt = str(body.get("format") or "pdf").lower()
    if fmt not in ("pdf", "txt", "docx"):
        raise ValueError(f"формат не поддерживается: {fmt}")
    st = ocr_finereader.load_settings()
    engine = str(body.get("engine") or "").lower().strip() or st["engine"]
    if engine not in ocr_finereader.ENGINES:
        raise ValueError(f"неизвестный движок OCR: {engine}")
    has_fr = ocr_finereader.find_finereader(st) is not None
    if engine == "finereader" and not has_fr:
        raise ValueError("ABBYY FineReader не найден — выберите движок «авто» или «Tesseract»")
    if engine != "finereader" and not (engine == "auto" and has_fr) and _setup_tesseract() is None:
        raise ValueError("Tesseract-OCR не установлен" + ("" if engine == "tesseract" else
                                                          ", FineReader не найден") + " — распознавать нечем")
    if engine == "tesseract" and fmt == "docx":
        raise ValueError("Tesseract не делает .docx — выберите «PDF с текстовым слоем» или «текст (.txt)»")
    files = _ocr_collect(src)
    if not files:
        raise ValueError("в указанном месте нет PDF/картинок")
    out_dir = Path(str(body.get("out") or "").strip() or ((src if src.is_dir() else src.parent) / "_OCR"))
    force = bool(body.get("force"))
    with _OCR_LOCK:
        if _OCR_JOB["running"]:
            raise ValueError("распознавание уже идёт — дождитесь окончания")
        _OCR_JOB.update(running=True, done=0, total=len(files), report=[], out=str(out_dir), error="",
                        engine=engine, format=fmt, force=force, started=_t.time(), finished=None,
                        files=[f.name for f in files])

    def _progress(item):
        with _OCR_LOCK:
            _OCR_JOB["done"] += 1
            _OCR_JOB["report"].append(item)

    def _work():
        try:
            ocr_finereader.ocr_to_folder(files, out_dir, fmt=fmt, progress=_progress,
                                         engine=engine, force=force)
        except Exception as e:                  # noqa: BLE001 — ошибка видна в статусе
            with _OCR_LOCK:
                _OCR_JOB["error"] = str(e)
        finally:
            with _OCR_LOCK:
                _OCR_JOB["running"] = False
                _OCR_JOB["finished"] = _t.time()

    threading.Thread(target=_work, daemon=True).start()
    with _OCR_LOCK:
        job = dict(_OCR_JOB)
    job.pop("files", None)
    return job


def api_rates_check(params, body):
    """Есть ли в интернете акт о ставках платы за НВОС новее вшитого."""
    from ecodoc.core import rates_update
    timeout = float((body or {}).get("timeout") or 10)
    res = rates_update.check_online(timeout=timeout)
    STARTUP_NOTES["rates"] = res
    return res


def api_rates_apply(params, body):
    """Обновить data/rates_nvos.json из документа по ссылке (PDF/HTML/JSON)."""
    from ecodoc.core import rates_update
    url = (body or {}).get("url") or ""
    if not url:
        note = STARTUP_NOTES.get("rates") or {}
        url = note.get("url") or ""
    year = (body or {}).get("year")
    # среда — только выбранная явно: строки без заголовка раздела при medium
    # «air» по умолчанию переписывали ставки выбросов строками сбросов
    # (волна ЗП-8, зона RT — rates_update.apply их не применяет)
    res = rates_update.apply(url, year=int(year) if year else None,
                             medium=(body or {}).get("medium") or None)
    if res.get("ok"):
        try:
            from ecodoc.core import refdata
            refdata._CACHE.pop("rates_nvos.json", None)
        except Exception:
            pass
    return res


def api_open(params, body):
    """Открыть папку/файл в проводнике.

    Разрешены два корня: база данных и папка результатов. Раньше проверялся
    только первый, а готовые документы кладутся во второй — поэтому кнопка
    «открыть» после генерации не срабатывала никогда."""
    target = Path(body["path"]).resolve()
    roots = [workspace.root().resolve()]
    try:
        roots.append(workspace.results_root().resolve())
    except Exception:
        pass
    if not any(_inside(target, r) for r in roots):
        return {"error": f"Путь вне рабочих папок программы: {target}"}
    if not target.exists():
        return {"error": "Не существует."}
    if not hasattr(os, "startfile"):  # не-Windows
        return {"error": f"Откройте вручную: {target}"}
    os.startfile(target if target.is_dir() else target.parent)  # noqa: S606
    return {"ok": True}


GET_ROUTES = {"meta": api_meta, "orgs": api_orgs,
              "context": api_context_get, "calendar": api_calendar,
              "org_history": api_org_history,
              "form_drafts": api_form_drafts,
              "reference": api_reference, "ai_config": api_ai_config,
              "ai_health": api_ai_health,
              "source_page": api_source_page,
              "source_meta": api_source_meta,
              "sources": api_sources, "candidates": api_candidates,
              "fkko_check": api_fkko_check,
              "forms_registry": api_forms_registry}
POST_ROUTES = {"intake_forget": api_intake_forget,
               "ai_autopick": api_ai_autopick,
               "models_refresh": api_models_refresh,
               "oos_status": api_oos_status, "feedback": api_feedback,
               "doc_preview": api_doc_preview,
               "waste_forget": api_waste_forget, "waste_restore": api_waste_restore,
               "waste_compositions": api_waste_compositions,
               "intake_unexclude": api_intake_unexclude,
               "org_add": api_org_add, "org_lookup": api_org_lookup,
               "org_repair": api_org_repair,
               "form_draft_save": api_form_draft_save,
               "site_add": api_site_add, "site_del": api_site_del,
               "org_del": api_org_del,
               "site_backups": api_site_backups, "site_restore": api_site_restore,
               "context_save": api_context_save, "intake": api_intake,
               "intake_upload": api_intake_upload, "intake_run": api_intake_run,
               "validate": api_validate, "validate_all": api_validate_all,
               "generate": api_generate,
               "watch": api_watch, "ai_setup": api_ai_setup,
               "ai_config": api_ai_config, "ai_save": api_ai_save,
               "ai_test": api_ai_test, "dispersion": api_dispersion,
               "dispersion_map": api_dispersion_map,
               "upraza_export": api_upraza_export,
               "counterparty": api_counterparty, "oktmo": api_oktmo,
               "rates_check": api_rates_check, "rates_apply": api_rates_apply,
               "ocr_status": api_ocr_status, "ocr_settings": api_ocr_settings,
               "ocr_run": api_ocr_run,
               "hazard_class": api_hazard_class,
               "soil_class": api_soil_class,
               "volume": api_volume,
               "devdoc": api_devdoc, "submit": api_submit, "open": api_open,
               "passport_settings": api_passport_settings,
               "waste_summary": api_waste_summary, "missing": api_missing,
               "waste_table": api_waste_table, "disk_usage": api_disk_usage,
               "mark_submitted": api_mark_submitted,
               "audit_data": api_audit_data, "clean_data": api_clean_data,
               "org_short_name": api_org_short_name,
               "passports_check": api_passports_check,
               "waste_crosscheck": api_waste_crosscheck,
               "fkko_fix": api_fkko_fix, "waste_periods": api_waste_periods,
               "intake_map": api_intake_map, "data_issues": api_data_issues,
               "issue_fix": api_issue_fix,
               "form_gaps": api_form_gaps,
               "settings": api_settings, "cleanup": api_cleanup,
               "storage": api_storage,
               "ai_health": api_ai_health, "ai_task": api_ai_task,
               "intake_url": api_intake_url,
               "source_page": api_source_page,
               "source_meta": api_source_meta, "sources": api_sources,
               "candidates": api_candidates,
               "candidate_decide": api_candidate_decide,
               "candidate_manual": api_candidate_manual,
               "org_verify": api_org_verify,
               "object_check": api_object_check,
               "oktmo_confirm": api_oktmo_confirm,
               "fkko_check": api_fkko_check,
               "fkko_update": api_fkko_update,
               "forms_registry": api_forms_registry,
               "forms_norms": api_forms_norms}


def _known_error(e: Exception) -> dict | None:
    """Ожидаемые отказы — ответом окну с понятным текстом, без имени класса
    исключения (Handler._route):
      SiteBusy (идёт приём по площадке, ПЛ-55) → {"error", "busy": true};
      BrokenBaseError (база площадки не читается, ПЛ-56) → {"error",
          "broken_base": {"org", "site", "backups": [{date, size}], "kind",
          "path"}} — окно показывает плашку «Восстановить копию от …»;
      занятый файл — одна точка сообщений _busy_file_text (ПЛ-73, P9-19;
          ПЛ-57, P9-24 п. 5): BusyFileError (база не записана после повторов,
          ПЛ-2) — его текст; PermissionError / OSError с winerror 5, 32, 33
          и именем файла (документ открыт в Word / Excel / просмотре PDF —
          api_generate, api_devdoc, сводные таблицы отходов, том НДВ, пакет
          подачи) — «Файл <имя> открыт в другой программе … Папка: …» →
          {"error", "busy_file": true, "file": имя}, без «Errno» и
          трассировки.
    Прочее — None (как раньше: «Класс: текст», код 500)."""
    from ecodoc.core import site_lock
    if isinstance(e, site_lock.SiteBusy):
        return {"error": str(e), "busy": True}
    if isinstance(e, workspace.BrokenBaseError):
        return {"error": str(e),
                "broken_base": {"org": e.org, "site": e.site, "backups": list(e.backups),
                                "kind": e.kind, "path": e.path}}
    text = _busy_file_text(e)
    if text:
        fn = str(getattr(e, "filename", "") or "")
        return {"error": text, "busy_file": True, "file": Path(fn).name if fn else ""}
    return None


def _json_default(o):
    """Значение ответа окну, которого нет в JSON: Decimal (массы, объёмы из
    моделей базы) — обычной записью без экспоненты (core.num.plain: «0.0000009»,
    раньше default=str давал «9E-7» — ПЛ-227), прочее — str, как было."""
    from decimal import Decimal
    if isinstance(o, Decimal):
        from ecodoc.core import num
        return num.plain(o)
    return str(o)


class Raw:
    """Не-JSON ответ (картинка листа-источника, страница просмотра)."""

    def __init__(self, data: bytes, ctype: str, max_age: int = 86400):
        self.data, self.ctype, self.max_age = data, ctype, max_age


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # тихий лог в консоль
        pass

    def _raw(self, r: "Raw"):
        self.send_response(200)
        self.send_header("Content-Type", r.ctype)
        self.send_header("Content-Length", str(len(r.data)))
        if r.max_age:
            self.send_header("Cache-Control", f"max-age={r.max_age}")
        self.end_headers()
        self.wfile.write(r.data)

    def _json(self, obj, status=200):
        data = json.dumps(obj, ensure_ascii=False, default=_json_default).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _route(self, routes, body):
        u = urllib.parse.urlparse(self.path)
        name = u.path.removeprefix("/api/")
        params = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        fn = routes.get(name)
        if not fn:
            return self._json({"error": f"нет такого API: {name}"}, 404)
        try:
            out = fn(params, body)
            return self._raw(out) if isinstance(out, Raw) else self._json(out)
        except Exception as e:  # ошибка — в интерфейс, не в консоль
            known = _known_error(e)
            if known is not None:
                return self._json(known)
            self._json({"error": f"{type(e).__name__}: {e}"}, 500)

    def do_GET(self):
        if self.path.startswith("/api/"):
            return self._route(GET_ROUTES, {})
        # отдельная страница просмотра листа-источника
        if urllib.parse.urlparse(self.path).path == "/source":
            data = SOURCE.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            return self.wfile.write(data)
        # всё остальное — одна страница (без кэша: после обновления программы
        # браузер не должен показывать старый интерфейс)
        data = render_index()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        if not self.path.startswith("/api/"):
            return self._json({"error": "POST только в /api/"}, 404)
        # защита от CSRF/DNS-rebinding: чужой сайт в браузере может слать
        # fetch на 127.0.0.1 без preflight (text/plain). Требуем настоящий
        # JSON-запрос и локальный Host.
        host = (self.headers.get("Host") or "").split(":")[0]
        if host not in ("127.0.0.1", "localhost"):
            return self._json({"error": "запрос не с localhost"}, 403)
        ctype = (self.headers.get("Content-Type") or "")
        if not ctype.startswith("application/json"):
            return self._json({"error": "нужен Content-Type: application/json"}, 415)
        length = int(self.headers.get("Content-Length") or 0)
        if length > 512 * 1024 * 1024:  # base64-пакет папки; больше — явно не то
            return self._json({"error": "запрос больше 512 МБ — загрузите частями"}, 413)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw.decode("utf-8")) if raw.strip() else {}
        except json.JSONDecodeError as e:
            return self._json({"error": f"битый JSON: {e}"}, 400)
        self._route(POST_ROUTES, body)


def _startup_ai_check():
    """Проверка моделей при запуске (требование ТЗ) — в фоне, чтобы окно
    открывалось сразу. Если прошлая проверка ещё свежа, ничего не опрашиваем."""
    try:
        from ecodoc.ai import health
        from ecodoc.ai import registry as _reg
        from ecodoc.ai.config import load_config
        # требование пользователя (08.09.2026): при КАЖДОМ запуске проверить
        # модели, выбрать оптимальную и применить — кэш свежести не срезает
        results = health.check_all(_reg.all_specs())
        working = health.ranked_working(results)
        cfg0 = load_config()
        det = cfg0.detected if isinstance(cfg0.detected, dict) else {}
        pinned = det.get("auto_pick") is False and bool(cfg0.provider)
        if pinned:
            cfg = cfg0
            text = (f"модель закреплена вручную: {cfg.provider}/{cfg.model} "
                    f"(рабочих моделей {len(working)} из {len(results)})")
        else:
            cfg = health.apply_best(results)
            text = (f"выбрана оптимальная: {cfg.provider}/{cfg.model} "
                    f"(рабочих моделей {len(working)} из {len(results)})"
                    if working else "ни одна модель не ответила — Сервис → Модели ИИ")
        STARTUP_NOTES["ai"] = _ai_note(cfg, results, text, pinned)
        print("ИИ: " + STARTUP_NOTES["ai"]["text"])
    except Exception as e:                      # проверка не должна ломать запуск
        STARTUP_NOTES["ai"] = f"проверка моделей не выполнена ({e})"
        print(f"ИИ: проверка моделей не выполнена ({e})")


def _startup_ocr_check():
    """FineReader найден/используется (П15) — только поиск exe, без запуска."""
    try:
        from ecodoc.parsers import ocr_finereader
        STARTUP_NOTES["ocr"] = ocr_finereader.status()
        print("OCR: " + STARTUP_NOTES["ocr"]["text"])
    except Exception as e:                      # noqa: BLE001
        STARTUP_NOTES["ocr"] = {"found": False, "used": False, "text": f"проверка OCR не выполнена ({e})"}


# что нашла фоновая проверка старта — GUI показывает это плашкой (api_meta)
STARTUP_NOTES: dict = {}


def _model_health(provider: str, model: str) -> dict:
    """Что известно о модели по последней проверке (кэш health)."""
    try:
        from ecodoc.ai import health
        checked, items = health.load_cache()
        for h in items:
            if h.provider == provider and h.model == model:
                return {"ok": bool(h.ok), "sec": h.sec, "reason": h.reason or h.error[:120],
                        "checked": checked}
    except Exception:
        pass
    return {}


def _ai_note(cfg, results, text: str, pinned: bool) -> dict:
    """Итог автовыбора с ПОДТВЕРЖДЕНИЕМ: перечитать настройки с диска и
    убедиться, что применена именно эта модель и что по проверке она
    работает (требование 09.09: «перепроверка, действительно ли выбрана»)."""
    from datetime import datetime
    from ecodoc.ai import health
    from ecodoc.ai.config import load_config
    saved = load_config()
    applied = (saved.provider, saved.model) == (cfg.provider, cfg.model)
    hz = next((h for h in results if h.provider == cfg.provider and h.model == cfg.model), None)
    works = bool(hz and hz.ok)
    working = health.ranked_working(results)
    verdict = ("подтверждено: настройки перечитаны, модель применена и по проверке работает"
               if applied and works else
               "⚠ применено, но проверка модели не прошла — смотрите «Сервис → Выбор ИИ»"
               if applied else "⚠ НЕ применено: в настройках другая модель — нажмите «Автовыбор»")
    return {"text": text + " — " + verdict, "provider": cfg.provider, "model": cfg.model,
            "applied": applied, "works": works, "pinned": pinned,
            "working": len(working), "total": len(results),
            "best": [f"{h.provider}/{h.model} ({h.sec} с)" for h in working[:5]],
            "at": datetime.now().strftime("%H:%M:%S")}




def _auto_correct(sources: dict) -> list[str]:
    """Автокоррекция по итогам проверки источников (требование 09.09):
    ставки — подтянуть новый акт, если он машиночитаем; формы — редакции
    выбираются по дате из реестра НПА; ФККО — из папки «Формы»."""
    out: list[str] = []
    changed = {c.get("id", ""): c for c in sources.get("changed") or []}
    if any("став" in (c.get("name") or "").lower() for c in changed.values()):
        try:
            from ecodoc.core import rates_update
            res = rates_update.check_online(timeout=10)
            STARTUP_NOTES["rates"] = res
            if res.get("newer") and res.get("url"):
                try:
                    ap = rates_update.apply(res["url"])
                    # «обновлён» — только по ответу apply (ok): раньше строка
                    # писалась при любом ответе, и отказ («таблица не
                    # распознана», «ставки не применены») выдавался за
                    # обновление справочника
                    # волна ЗП-9, М8-40: о несопоставленных строках акта —
                    # прямо в строке «обновлён» (их ставки остались прежними);
                    # при отказе совет не «нажмите «Обновить ставки»» — кнопка
                    # запускает ту же проверку и тот же разбор (по кругу)
                    link = f" ({res['url']})" if res.get("url") else ""
                    if isinstance(ap, dict) and ap.get("ok"):
                        try:
                            from ecodoc.core import refdata
                            refdata._CACHE.pop("rates_nvos.json", None)
                        except Exception:
                            pass
                        miss = [u for u in (ap.get("unmatched") or []) if str(u or "").strip()]
                        line = ("ставки платы: найден новый акт, справочник обновлён автоматически"
                                f" ({ap.get('updated')} значений)")
                        if miss:
                            many = " и более" if len(miss) >= 30 else ""   # apply отдаёт не больше 30 строк
                            line += (f", не сопоставлено {len(miss)}{many} — их ставки не изменены, "
                                     f"проверьте вручную по акту{link}: "
                                     + "; ".join(str(u) for u in miss[:5])
                                     + ("; …" if len(miss) > 5 else ""))
                        out.append(line)
                    else:
                        why = (str(ap.get("message") or "").strip() if isinstance(ap, dict) else "")
                        act = f" ({res.get('latest_act')})" if res.get("latest_act") else ""
                        out.append(f"ставки платы: новый акт найден{act}, справочник НЕ обновлён: "
                                   f"{why[:200] or 'причина не названа'} — расчёты идут по прежним "
                                   f"ставкам; откройте акт по ссылке{link} и сверьте ставки; "
                                   "справочник не изменён")
                except Exception as e:
                    link = f" ({res['url']})" if res.get("url") else ""
                    out.append(f"ставки платы: новый акт найден ({res.get('latest_act')}), "
                               f"автообновление не удалось ({str(e)[:80]}) — справочник не изменён; "
                               f"откройте акт по ссылке{link} и сверьте ставки или повторите "
                               "проверку позже")
            else:
                out.append("ставки платы: страница изменилась, но акта новее вшитого нет — "
                           "справочник актуален")
        except Exception as e:
            out.append(f"ставки платы: проверка не выполнена ({str(e)[:80]})")
    if any("фкко" in (c.get("name") or "").lower() for c in changed.values()):
        try:
            from ecodoc.core import fkko
            out.append(f"ФККО: сайт каталога изменился — программа работает по каталогу от "
                       f"{fkko.updated() or '?'} ({len(fkko.codes())} кодов); положите свежую "
                       f"выгрузку в папку «Формы» — подхватится при запуске")
        except Exception:
            pass
    forms = sorted({f for c in changed.values() for f in (c.get("forms") or [])})
    if forms:
        try:
            from ecodoc.core import forms_norms
            for code in forms:
                cur = forms_norms.current(code) if hasattr(forms_norms, "current") else None
                if cur:
                    out.append(f"форма {code}: редакция выбирается по дате автоматически — "
                               f"сейчас {cur}")
        except Exception:
            pass
    return out


def _startup_sources_check():
    """Проверка изменений форм и источников (watch) — при запуске, в фоне;
    итог структурой в STARTUP_NOTES['sources'] для плашки на экране."""
    try:
        from ecodoc.watch import watcher
        res = watcher.run_check_struct()
        res["auto"] = _auto_correct(res)
        STARTUP_NOTES["sources"] = res
        print("Источники: " + res.get("summary", ""))
    except Exception as e:
        STARTUP_NOTES["sources"] = {"error": str(e)[:200],
                                    "summary": f"проверка источников не выполнена ({e})"}


def _startup_code_check():
    """Тот ли код запущен, из папки которого стартовали.

    После переноса .venv между версиями её editable-установка указывала на
    СТАРУЮ папку релиза, и ecodoc.exe тихо запускал код v0.42/0.52 из
    папки v0.59 — пользователь тестировал не то, что выложено. Сравниваем
    папку импортированного пакета с текущей и говорим об этом плашкой."""
    try:
        import ecodoc
        code_dir = Path(ecodoc.__file__).resolve().parent.parent
        here = Path.cwd().resolve()
        if (here / "ecodoc" / "__init__.py").exists() and code_dir != here:
            STARTUP_NOTES["code"] = (f"⚠ запущен код из другой папки: {code_dir} "
                                     f"(а не {here}) — запускайте через ЭКО.DOC.bat "
                                     f"или выполните в .venv: pip install -e . --no-deps")
            print(STARTUP_NOTES["code"])
    except Exception:
        pass


def _startup_forms_check():
    """Проверка форм и справочников при запуске (требование ТЗ:
    «проверять на наличие новых форм при запуске приложения»)."""
    _startup_code_check()
    try:
        from ecodoc.core import fkko, forms_registry
        n = fkko.sync_from_forms()             # свежий ФККО из «Форм» — в базу
        # ПЛ-59 (P9-26 шаг 1): почему файл ФККО из «Форм» не применён
        # (устаревшая редакция при полном и свежем каталоге программы) или
        # что применённый файл — выборка / устаревшая редакция — в плашку
        # запуска; раньше плашка молчала, а при применённом файле писала «✓»
        why = fkko.last_sync_note()
        if n:
            STARTUP_NOTES["fkko"] = (f"⚠ каталог ФККО обновлён из «Форм» ({n} кодов): {why}" if why
                                     else f"каталог ФККО обновлён из «Форм»: {n} кодов")
            print(STARTUP_NOTES["fkko"])
        elif why:
            STARTUP_NOTES["fkko"] = (f"⚠ {why}. Применить этот файл можно только явно: ОТХОДЫ → "
                                     "«Обновить каталог ФККО» (программа спросит подтверждение)")
            print(STARTUP_NOTES["fkko"])
        else:
            # файл в «Формах» старше действующего каталога — скажем об этом:
            # пользователь думает, что его выгрузка главная, а она устарела
            try:
                from datetime import date as _date
                f = fkko.find_in_forms()
                if f is not None:
                    file_day = _date.fromtimestamp(f.stat().st_mtime).isoformat()
                    cat_day = str(fkko.catalog().get("updated", ""))
                    if cat_day and file_day < cat_day:
                        STARTUP_NOTES["fkko"] = (
                            f"файл «{f.name}» в папке форм устарел (от {file_day}) — "
                            f"работаем по каталогу программы от {cat_day} "
                            f"({len(fkko.codes())} кодов); старый файл можно удалить")
            except OSError:
                pass
        ch = forms_registry.check_new()
        # разницу «съедает» эта проверка: сохраняем её, чтобы кнопка реестра
        # бланков показала то же самое, а не пустоту
        if ch.get("added") or ch.get("removed"):
            STARTUP_NOTES["forms_changes"] = ch
        notes = []
        if not ch.get("first_run"):
            for title, files in (ch.get("added") or {}).items():
                notes.append(f"новые бланки «{title}»: {', '.join(files)}")
            for title, files in (ch.get("removed") or {}).items():
                notes.append(f"пропали бланки «{title}»: {', '.join(files)}")
        slots = forms_registry.scan()
        miss = [s.title for s in slots if not s.has_sample]
        if miss:
            notes.append("нет образцов: " + ", ".join(miss))
        if notes:
            STARTUP_NOTES["forms"] = notes
            print("Формы: " + "; ".join(notes[:3])
                  + ("…" if len(notes) > 3 else ""))
    except Exception as e:                      # проверка не должна ломать запуск
        print(f"Формы: проверка при запуске не выполнена ({e})")


def _startup_rates_check():
    """Ставки платы за НВОС: при запуске спросить интернет, нет ли акта новее
    вшитого (требование эколога «искать ставки в интернете и использовать
    всегда»). Фоновый поток, таймаут 10 с, старт GUI не ждёт; итог — в
    STARTUP_NOTES['rates'] (плашка + карточка «Ставки платы» в Сервисе)."""
    try:
        from ecodoc.core import rates_update
        res = rates_update.check_online(timeout=10)
        STARTUP_NOTES["rates"] = res
        print("Ставки НВОС: " + res.get("text", ""))
        if res.get("latest_date") and not res.get("error"):
            rates_update.mark_checked(res)
    except Exception as e:                      # проверка не должна ломать запуск
        STARTUP_NOTES["rates"] = {"error": str(e)[:200], "newer": False,
                                  "text": f"ставки платы за НВОС: проверка не выполнена ({e})"}


MAINTENANCE_EVERY = 24 * 3600     # сек: обновление списка моделей, ставок, проверка моделей


def _maintenance_once(first: bool = False) -> dict:
    """Один проход обслуживания (требование пользователя 08.09: «проверять и
    обновлять автоматом при запуске и периодически»): живой список моделей
    OpenRouter → проверка ставок платы → проверка «здоровья» моделей, если
    прошлая устарела. Каждый шаг в своём try — один сбой не гасит остальные."""
    from datetime import datetime
    out = {"at": datetime.now().strftime("%Y-%m-%d %H:%M")}
    try:
        from ecodoc.ai import detect
        res = detect.refresh_openrouter_models(timeout=10)
        STARTUP_NOTES["models"] = res
        out["models"] = res.get("text") or res.get("error")
        print("Модели OpenRouter: " + str(out["models"]))
    except Exception as e:
        STARTUP_NOTES["models"] = {"error": str(e)[:200]}
    try:
        _startup_rates_check()
        out["rates"] = (STARTUP_NOTES.get("rates") or {}).get("text")
    except Exception as e:
        out["rates"] = str(e)[:120]
    try:
        _startup_sources_check()
        out["sources"] = (STARTUP_NOTES.get("sources") or {}).get("summary")
    except Exception as e:
        out["sources"] = str(e)[:120]
    if not first:
        try:
            from ecodoc.ai import health
            if not health.fresh():
                _startup_ai_check()
                out["health"] = "проверка моделей выполнена"
        except Exception as e:
            out["health"] = str(e)[:120]
    STARTUP_NOTES["maintenance"] = out
    return out


def _maintenance_loop():
    import time
    time.sleep(3)                         # окно уже открыто — не мешаем старту
    _maintenance_once(first=True)
    while True:
        time.sleep(MAINTENANCE_EVERY)
        try:
            _maintenance_once()
        except Exception:
            pass


class _Server(ThreadingHTTPServer):
    """Сервер окна (ПЛ-58, P9-18): без SO_REUSEADDR. У HTTPServer он включён
    (allow_reuse_address = 1), а в Windows это разрешает ВТОРОЙ сервер на
    занятом порту: второй запуск ЭКО.DOC.bat молча слушал тот же 8737, запросы
    окна попадали то в один процесс, то в другой (у каждого свой признак
    «идёт приём»), фоновые проверки шли дважды. Без флага второй bind —
    «OSError [WinError 10048]»; перезапуск сразу после закрытия проходит.
    SO_EXCLUSIVEADDRUSE не ставится — он задерживает повторное занятие порта,
    пока не закрыты старые соединения браузера. Потоки — daemon, как у
    ThreadingHTTPServer."""
    allow_reuse_address = False
    daemon_threads = True


def _running_instance(port: int, timeout: float = 2.0) -> dict | None:
    """Работающее окно ЭКО.DOC на порту: GET /api/meta мимо системного прокси
    (прокси Windows может указывать на неработающий порт); JSON с ключами
    version и workspace — это наше окно → ответ /api/meta; иначе None
    (порт свободен, чужая программа, нет ответа за timeout)."""
    import urllib.request
    if not port:
        return None
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{port}/api/meta", timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
    except Exception:
        return None
    if isinstance(data, dict) and "version" in data and "workspace" in data:
        return data
    return None


def _port_taken(e: OSError) -> bool:
    """bind не прошёл, потому что порт занят (WinError 10048 / 10013,
    EADDRINUSE / EACCES)."""
    import errno
    return (getattr(e, "winerror", None) in (10048, 10013)
            or e.errno in (errno.EADDRINUSE, errno.EACCES))


def run(port: int = 8737, open_browser: bool = True):
    url = f"http://127.0.0.1:{port}"
    # второй запуск программы (ЭКО.DOC.bat дважды) не поднимает второй сервер
    # на том же порту — открывает работающее окно (ПЛ-58, P9-18).
    # Ревью ПЛ-58: работает ДРУГАЯ версия (новая папка релиза запущена, пока
    # жива прежняя) — окно прежней версии НЕ открывается (иначе пользователь
    # молча продолжает в старой), а выход — SystemExit с текстом (код 1):
    # ЭКО.DOC.bat по «if errorlevel 1 pause» оставляет консоль с сообщением
    def open_running(other: dict) -> None:
        ver = str(other.get("version") or "?")
        base = other.get("workspace") or "?"
        if ver != __version__:
            raise SystemExit(
                f"ЭКО.DOC уже запущена на {url} (база {base}), но это другая версия: "
                f"работает {ver}, запускается {__version__}.\n"
                f"Закройте прежнее окно программы и запустите заново: сохраните правки в "
                f"прежнем окне ({url}), закройте окно консоли прежней версии (заголовок "
                f"«EKO.DOC») и запустите ЭКО.DOC снова.\n"
                f"Новая версия не запущена; прежнее окно не открываю, чтобы по ошибке не "
                f"работать в старой версии.")
        print(f"ЭКО.DOC уже запущена (версия {ver}, база {base}) — "
              f"открываю работающее окно: {url}")
        if open_browser:
            webbrowser.open(url)

    other = _running_instance(port)
    if other is not None:
        open_running(other)
        return
    try:
        srv = _Server(("127.0.0.1", port), Handler)
    except OSError as e:
        if _port_taken(e):
            # работающее окно могло не ответить за 2 с (идёт тяжёлый приём) —
            # спросить ещё раз подольше, прежде чем винить чужую программу
            other = _running_instance(port, timeout=6.0)
            if other is not None:
                open_running(other)
                return
            raise SystemExit(f"Порт {port} занят другой программой — запустите: "
                             f"ecodoc gui --port {port + 1}") from None
        raise
    print(f"ЭКО.DOC GUI: {url}  (Ctrl+C — остановить)")
    if open_browser:
        threading.Timer(0.4, webbrowser.open, args=(url,)).start()
    threading.Thread(target=_startup_ai_check, daemon=True).start()
    threading.Thread(target=_startup_forms_check, daemon=True).start()
    _startup_ocr_check()
    # список моделей + ставки при старте и раз в сутки (ставки — внутри цикла)
    threading.Thread(target=_maintenance_loop, daemon=True).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nОстановлено.")
