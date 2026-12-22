"""ЭкоДок — командная строка.

    python -m ecodoc list
    python -m ecodoc analyze <файлы...> [-o context.json]
    python -m ecodoc generate <форма> -i context.json [-o out_dir]
    python -m ecodoc validate <форма> -i context.json

Типовой сценарий (гибрид):
    1) analyze  — распознать реквизиты из приложенных doc/pdf/jpg в context.json
    2) (вручную) — открыть context.json, проверить и дозаполнить массы/объёмы
    3) generate — получить XML (для ЛКПП) и .xlsx (печатная форма)
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from ecodoc import __version__
from ecodoc.core import registry, serialize, workspace


def _cmd_list(args):
    registry.load_all()
    print(f"ЭКО.DOC {__version__} (продукт «ЭКО Проект») — модули и формы:\n")
    reports = registry.all_reports()
    print("КОНТУР «ОТЧЁТНОСТЬ» (формы для генерации):")
    for code, cls in reports.items():
        if getattr(cls, "domain", "reporting") != "reporting":
            continue
        mark = "✓" if getattr(cls, "implemented", True) else "○ каркас"
        print(f"  {code:<20} {mark:<10} {cls.title}")
    print("\nКОНТУР «РАЗРАБОТКА» (документы):")
    print(f"  {'waste-passport':<20} {'✓':<10} Паспорта отходов I–IV класса  (команда: passport)")
    print(f"  {'volume:ndv|nds|szz':<20} {'○ каркас':<10} Тома НДВ/НДС/СЗЗ  (команда: volume)")
    print(f"  {'dispersion':<20} {'✓ эксп.':<10} Расчёт рассеивания МРР-2017  (команда: dispersion)")
    for code, cls in reports.items():
        if getattr(cls, "domain", "") != "development":
            continue
        mark = "✓" if getattr(cls, "implemented", True) else "○ каркас"
        print(f"  {code:<20} {mark:<10} {cls.title}")
    print("\nМОДУЛИ: calendar (календарь) · intake (приём документов) · "
          "ai (ИИ-анализ) · watch (сторож форм) · org/site (организации) · "
          "pdf (экспорт PDF)")


def _cmd_analyze(args):
    from ecodoc.parsers.extractor import parse_files, summary

    ctx = parse_files(args.files, ocr=not args.no_ocr)
    print(summary(ctx))
    out = Path(args.output)
    serialize.to_json(ctx, out)
    print(f"\nКонтекст сохранён: {out}")
    print("→ Проверьте и дозаполните его, затем: python -m ecodoc generate <форма> -i", out)


def _load_report(code: str, args):
    registry.load_all()
    try:
        cls = registry.get(code)
    except KeyError:
        sys.exit(f"Неизвестная форма: {code}. Список: python -m ecodoc list")
    return cls(workspace.resolve(args))


def _print_issues(issues) -> bool:
    if not issues:
        print("Валидация: замечаний нет.")
        return True
    errors = [i for i in issues if i.level == "error"]
    for i in issues:
        print(" ", i)
    return not errors


def _cmd_validate(args):
    report = _load_report(args.form, args)
    ok = _print_issues(report.validate())
    sys.exit(0 if ok else 1)


def _cmd_generate(args):
    report = _load_report(args.form, args)
    if not getattr(report, "implemented", True):
        sys.exit(f"Форма «{report.title}» — каркас, генерация пока недоступна.")
    issues = report.validate()
    ok = _print_issues(issues)
    if not ok and not args.force:
        sys.exit("\nЕсть ошибки. Исправьте context.json или запустите с --force.")
    # Х-94 п. 2: как в окне (server.api_generate) — прежняя версия файлов
    # откладывается в «…_до-<время>» (а не перезаписывается молча), форма,
    # которая объекту не нужна, получает штамп и префикс НЕ_ТРЕБУЕТСЯ_ на все
    # файлы (общие помощники server._keep_previous / _mark_form_not_required)
    from ecodoc.core import applicability
    from ecodoc.gui import server as _srv
    app = applicability.check(report.ctx, args.form)
    warn = applicability.warning_for(report.ctx, args.form)
    if warn:
        print(f"⚠ Применимость: {warn}")
    out_dir = Path(workspace.out_dir(args))
    stem = f"{args.form}_{report.ctx.period.year or 'XXXX'}"
    out: dict = {}
    _srv._keep_previous(out_dir, stem, out)
    if out.get("busy"):
        # ПЛ-73: прежний файл открыт в другой программе — ничего не отложено и
        # не сформировано (раньше рендер падал сырым PermissionError)
        sys.exit(f"⚠ {out['busy']}")
    if getattr(report, "has_xml", True):
        out["xml"] = str(report.render_xml(out_dir / f"{stem}.xml"))
    print_path = None
    try:
        print_path = report.render_print(out_dir / f"{stem}.xlsx")
        out["print"] = str(print_path)
    except NotImplementedError:
        pass
    # В-049: предупреждения самого рендера (журнал учёта отходов: бланк,
    # состав, не напечатанный в графу 7 прил. 1) — как в окне
    # (server.api_generate → out['issues']); код выхода прежний. Общий
    # помощник окна снимает повторы (код, записанный в базе двумя записями,
    # давал одну строку дважды; волна ЗП-9, GEN7-5)
    from ecodoc.core.models import Issue
    render = [Issue(i["level"], i["field"], i["message"]) for i in _srv.render_issues_unique(report)]
    if render:
        print("Замечания при формировании печатной формы:")
        _print_issues(render)
    if app["applicable"] is False:
        _srv._mark_form_not_required(out, warn)
        if print_path is not None:
            print_path = Path(out["print"])
    if out.get("xml"):
        print(f"XML:    {out['xml']}")
    elif not getattr(report, "has_xml", True):
        print("XML:    (форма не выгружается в ЛКПП — только печатная форма)")
    if print_path is not None:
        print(f"Печать: {print_path}")
        if args.pdf:
            from ecodoc.render.pdf import to_pdf
            try:
                print(f"PDF:    {to_pdf(print_path)}")
            except RuntimeError as e:
                print(f"PDF:    не удалось ({e})")
    else:
        print("Печать: (для этой формы не реализована)")
    if out.get("kept"):
        print("Прежняя версия сохранена: " + ", ".join(out["kept"]))
    for w in out.get("warnings") or []:
        print(f"⚠ {w}")
    if app["applicable"] is False:
        print("⛔ Форма объекту не нужна — файлы помечены НЕ_ТРЕБУЕТСЯ_; не подавайте.")


def _cmd_ai_health(args):
    """Проверить все модели ИИ и выбрать лучшую по ранжированию ТЗ."""
    from ecodoc.ai import health
    results = health.fresh() if getattr(args, "cached", False) else health.check_all()
    print(health.summary(results))
    if not getattr(args, "cached", False):
        cfg = health.apply_best(results)
        if cfg.provider:
            print(f"\nКонфиг обновлён: {cfg.provider}/{cfg.model}")


def _cmd_waste_summary(args):
    """Сводная таблица по отходам из справок-актов («Справки-2025»)."""
    from ecodoc.core.waste_summary import build_xlsx
    ctx = workspace.resolve(args)
    if not ctx.waste_acts:
        sys.exit("Справок-актов нет — заполните waste_acts (Данные → Справки-акты).")
    out_dir = workspace.out_dir(args)
    year = ctx.period.year or ""
    path = build_xlsx(ctx, Path(out_dir) / f"сводная_отходы_{year or 'все_годы'}.xlsx")
    print(f"Сводная по отходам ({len(ctx.waste_acts)} актов): {path}")


def _cmd_submit(args):
    """Собрать пакет к подаче: XML + печать + МЧД + чек-лист. Итоговая строка —
    по адресату формы (res["destination"]): «загружать XML в ЛКПП» только там,
    где в пакете конверт Модуля (2-ТП отходы), ПЭК/декларация — заполнить в
    ЛКПП по печатной форме, кадастр/Росстат — не ЛКПП (ЗП-1, зона SUB)."""
    # Х-94 п. 1: применимость формы — как в окне (общий помощник
    # server.submit_form): форма объекту не нужна — без --force пакет не
    # собирается; с --force файлы получают НЕ_ТРЕБУЕТСЯ_ и штамп, в ЧЕКЛИСТ —
    # «не подавайте». Раньше CLI собирал такой пакет без пометок.
    from ecodoc.gui.server import submit_form
    from ecodoc.submit.package import ready_message
    report = _load_report(args.form, args)
    if not getattr(report, "implemented", True):
        sys.exit(f"Форма «{report.title}» — каркас, подача недоступна.")
    force = bool(getattr(args, "force", False))
    res = submit_form(report, report.ctx, args.form, lambda: workspace.out_dir(args), force=force)
    if res.get("error"):
        sys.exit(res["error"])
    if not res.get("dir"):
        if res.get("applicability"):
            print(f"⚠ Применимость: {res['applicability']}")
        sys.exit(f"Пакет не собран: форма объекту не нужна — {res.get('applicability_reason', '')} "
                 f"({res.get('applicability_norm', '')}). Если это не так — исправьте данные "
                 f"объекта; собрать всё равно — с --force: файлы получат префикс НЕ_ТРЕБУЕТСЯ_ "
                 f"и штамп «не требуется».")
    print(f"Пакет:   {res['dir']}")
    for kind, p in res["files"].items():
        print(f"  {kind:7} {Path(p).name}")
    print(f"  чеклист {Path(res['checklist']).name}")
    if res.get("applicability"):
        print(f"⚠ Применимость: {res['applicability']}")
    for w in res.get("warnings") or []:
        print(f"⚠ {w}")
    if res.get("note"):
        print(f"⚠ {res['note']}")
    errs = [i for i in res.get("issues") or [] if i.get("level") == "error"]
    if errs:
        print(f"\n⚠ {len(errs)} ошибок preflight — исправьте перед подачей "
              f"(подробности в ЧЕКЛИСТ.md):")
        for i in errs:
            print(f"   ✖ [{i['field']}] {i['message']}")
    # П4-16 (волна ЗП-5): пакет из ЧЕРНОВИК_-файлов — «⛔ пакет — ЧЕРНОВИК: не
    # подавайте…» (ready_message по destination.draft), а не «✅ … подпишите»;
    # при ошибках preflight — тоже, после их списка
    dest = dict(res.get("destination") or {})
    if res.get("draft") and not dest.get("draft"):
        dest.update({"draft": True, "draft_reasons": res.get("draft_reasons") or [], "next": ""})
    if not errs or dest.get("draft"):
        print("\n" + ready_message(dest))
    if res.get("applicable") is False:
        # последней строкой — она главнее строки preflight (как в окне, doSubmit)
        print("⛔ Форма объекту не нужна — пакет собран принудительно (--force), файлы "
              "помечены НЕ_ТРЕБУЕТСЯ_; не подавайте.")


def _cmd_calendar(args):
    from ecodoc.calendar import engine

    ctx = workspace.resolve(args)
    year = args.year or (ctx.period.year + 1 if ctx.period.year else 0)
    if not year:
        sys.exit("Укажите --year или заполните period.year в context.json")
    print(engine.render_console(ctx, year))
    if args.xlsx:
        path = engine.export_xlsx(ctx, year, Path(args.xlsx))
        print(f"\nExcel: {path}")


def _cmd_passport(args):
    """Паспорта как в GUI (api_devdoc «waste-passport»): готовые и черновики
    раздельно (черновики — в подпапке «черновики», не в счёт «сформировано»),
    причина каждого черновика и «чего не хватает» — те же пробелы, что в
    программе, включая молчаливые умолчания оформления (редакция формы по
    сегодняшней дате, слово грифа; ЗА-65). Сведения паспортов считаются в
    памяти — файл контекста CLI не перезаписывает."""
    from ecodoc.core import fkko as _fkko
    from ecodoc.development import waste_passport

    ctx = workspace.resolve(args)
    paths = waste_passport.generate(ctx, args.outdir)
    if not paths:
        if waste_passport.passport_targets(ctx):
            print("Паспорта не выпущены: отходы I–IV класса только другой стадии (без протокола "
                  "состава).")
        else:
            print("Отходов I–IV класса в контексте нет — паспорта не требуются.")
        return
    ready, drafts = waste_passport.drafts(paths)
    index = waste_passport.passport_index(ctx)
    print(f"Паспорта: сформировано {len(ready)}, черновиков {len(drafts)}")
    for p in ready:
        print("  ", p)
    if drafts:
        print("Черновики (не для утверждения):")
        for p in drafts:
            code = "".join(ch for ch in p.stem.split("Паспорт_", 1)[-1] if ch.isdigit())
            _w, d = index.get(code, (None, {}))
            why = waste_passport.draft_reason(d) if d else ""
            print("  ", p)
            if why:
                print(f"      {_fkko.fmt(code) or 'без кода'}: {why}")
    try:
        waste_passport.remember_details(ctx)       # «чем выбраны» редакция и гриф — для gaps
        gaps = waste_passport.gaps(ctx)
    except Exception as e:
        print(f"⚠ сведения паспортов не обработаны ({type(e).__name__}: {e})")
        gaps = waste_passport.gaps(ctx)
        gaps += [g for g in waste_passport.settings_gaps(ctx.extra) if g not in gaps]
    if gaps:
        print(f"\nЧего не хватает ({len(gaps)}):")
        for g in gaps:
            print("   •", g)


def _cmd_volume(args):
    """Том НДВ/НДС/СЗЗ. Выгрузки «Эколога» читаются как в окне
    (ingest_ecolog_workbook: многолистовая книга раскладывается по листам —
    результаты, расчётные точки, вклады). ПЛ-70 (P3-19 шаг 2, P4-37 ч. 2):
    выгрузка результатов тома НДВ при работе с площадкой (--org/--site, не
    -i) сохраняется в базу (extra.ndv.uprza — программа ПЭК п. 9.1.2 и
    следующая сборка без файла), во время приёма — нет; --no-save — не
    сохранять. Вместо прежнего «Каркас тома…» — статус тома (чистовик /
    черновик с причинами)."""
    import hashlib

    from ecodoc.development import ndv_project
    from ecodoc.development import volume_builder as vb

    ctx = workspace.resolve(args)
    src = vb.VolumeSources()
    res_files: list[str] = []
    res_sha1 = ""
    for f, attr in ((args.sources_xlsx, "sources"), (args.dispersion_xlsx, "dispersion")):
        if not f:
            continue
        had = (len(src.dispersion_table), len(src.points_table), len(src.contrib_table))
        notes = vb.ingest_ecolog_workbook(f, src, default=attr)
        print(f"{Path(f).name}: " + "; ".join(notes))
        if (len(src.dispersion_table), len(src.points_table), len(src.contrib_table)) != had:
            res_files.append(Path(f).name)
            if len(src.dispersion_table) != had[0] or not res_sha1:
                res_sha1 = hashlib.sha1(Path(f).read_bytes()).hexdigest()
    if args.appendix:
        src.appendices = vb.collect_appendices(args.appendix)
    out = Path(args.outdir) / f"том_{args.type}.docx"
    path = vb.build(args.type, ctx, src, out)
    print(f"Том собран: {path}")
    reasons = vb.draft_reasons(args.type, ctx, src)
    if vb.is_draft(path):
        print("Статус: черновик: " + "; ".join(reasons or ["выпущен черновиком"]))
    else:
        print("Статус: чистовик")
    if args.type == "ndv":
        inputs = vb._ndv_inputs(src)
        if src.dispersion_table:
            site_args = bool(getattr(args, "org", None) and getattr(args, "site", None)
                             and not getattr(args, "input", None))
            if getattr(args, "no_save", False):
                print("Результаты рассеивания в базу не записаны: --no-save.")
            elif not site_args:
                print("Результаты рассеивания в базу не записаны: работа с файлом -i, а не с "
                      "площадкой (--org/--site).")
            else:
                from ecodoc.gui import server
                st = server.store_volume_results(args.org, args.site, src, res_files, res_sha1)
                print(st.get("note") or "")
                if st.get("busy") and st.get("reason"):
                    print(f"   {st['reason']}")
        else:
            note = ndv_project.upraza_note(ctx, inputs)
            if note:
                print(note[:1].upper() + note[1:] + ".")
        if not ndv_project.has_dispersion(ctx, inputs):
            print("⚠ Результатов рассеивания нет — выполните расчёт в УПРЗА и загрузите выгрузку "
                  "(--dispersion-xlsx).")
    gaps = vb.gaps(args.type, ctx, src)
    if gaps:
        print(f"Чего не хватает ({len(gaps)}):")
        for g in gaps:
            print("   •", g)


def _cmd_org(args):
    if args.action == "add":
        req = {k: getattr(args, k) or "" for k in ("inn", "kpp", "ogrn", "oktmo", "address")}
        name = args.name
        if not name and req["inn"]:
            # только ИНН — реквизиты из ЕГРЮЛ (открытый сервис ФНС)
            from ecodoc.parsers.egrul import lookup
            found = lookup(req["inn"])
            name = found.get("short_name") or found.get("name", "")
            for k in req:
                req[k] = req[k] or found.get(k, "")
            print(f"ЕГРЮЛ: {found.get('name', '')} (ОГРН {found.get('ogrn', '—')})")
            # прекращение деятельности / недействительная регистрация — как в
            # окне сверки (server.api_org_verify; волна ЗП-9, EG-R4)
            from ecodoc.parsers.counterparty import termination_note
            ended = termination_note(found)
            if ended:
                print(f"⚠ {ended} — проверьте ИНН и реквизиты организации")
        if not name:
            sys.exit("Укажите наименование или --inn: "
                     "python -m ecodoc org add \"ООО Ромашка\" | org add --inn 780...")
        path = workspace.add_org(name, **req)
        print(f"Организация создана: {path}")
        print(f"→ добавьте площадку: python -m ecodoc site add \"{name}\" \"<площадка>\"")
    else:  # list
        tree = workspace.list_tree()
        if not tree:
            print(f"Рабочее пространство пусто ({workspace.root()}). "
                  f"Создайте: python -m ecodoc org add \"ООО Ромашка\" --inn ...")
        for org, sites in tree.items():
            print(f"● {org}")
            for s in sites:
                print(f"    └ {s}")


def _iso_date(text: str) -> str:
    """«13.11.2026» или «2026-11-13» → «2026-11-13»; пусто — пусто; иначе
    SystemExit с понятным текстом."""
    import re
    s = str(text or "").strip()
    if not s:
        return ""
    m = re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", s)
    if m:
        return f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return s
    sys.exit(f"Дата копии «{s}» не распознана — укажите ДД.ММ.ГГГГ или ГГГГ-ММ-ДД.")


def _cmd_site_backups(args):
    """ecodoc site backups ОРГ ПЛОЩАДКА — дежурные копии базы (ПЛ-56, P9-20)."""
    from ecodoc.core import base_backup
    rows = base_backup.list_backups(args.org, args.name)
    if not rows:
        print(f"Копий базы площадки «{args.name}» нет ({base_backup.backup_root(args.org, args.name)}).")
        print("Копия делается раз в день при первом сохранении базы. Прежнюю версию можно "
              "поискать в корзине базы (.корзина) и в истории версий OneDrive "
              "(правый щелчок по context.json → «Журнал версий»).")
        return
    print(f"Копии базы площадки «{args.name}» (состояние на начало дня), свежие первыми:")
    for r in rows:
        print(f"  {base_backup.ru_date(r['date'])}  context.json {r['size_text']}  "
              f"[{', '.join(r['files'])}]")
    print(f"→ восстановить: python -m ecodoc site restore \"{args.org}\" \"{args.name}\" "
          f"--date {base_backup.ru_date(rows[0]['date'])}")


def _cmd_site_restore(args):
    """ecodoc site restore ОРГ ПЛОЩАДКА [--date ДД.ММ.ГГГГ] [--yes] — по решению
    пользователя: правки после даты копии теряются; повреждённый context.json
    остаётся рядом (context.json.битый-<время>)."""
    from ecodoc.core import base_backup, site_lock
    rows = base_backup.list_backups(args.org, args.name)
    want = _iso_date(getattr(args, "date", "") or "")
    pick = next((r for r in rows if r["date"] == want), None) if want else (rows[0] if rows else None)
    if pick is not None and not getattr(args, "yes", False):
        when = base_backup.ru_date(pick["date"])
        print(f"Будет восстановлена база площадки «{args.name}» из копии от {when} "
              f"(состояние на начало дня). Изменения после {when} будут потеряны; нынешний "
              f"context.json сохранится рядом.")
        if not sys.stdin or not sys.stdin.isatty():
            sys.exit("Подтвердите восстановление: добавьте --yes.")
        if input("Восстановить? [y/N] ").strip().lower() not in ("y", "yes", "д", "да"):
            print("Отменено — база не тронута.")
            return
    try:
        res = base_backup.restore(args.org, args.name, want or None)
    except (FileNotFoundError, ValueError, site_lock.SiteBusy) as e:
        sys.exit(str(e))
    print(res["message"])


def _cmd_site(args):
    if args.action == "backups":
        return _cmd_site_backups(args)
    if args.action == "restore":
        return _cmd_site_restore(args)
    path = workspace.add_site(args.org, args.name,
                              address=args.address or args.name)
    print(f"Площадка создана: {path.parent}")
    print(f"→ принесите документы: python -m ecodoc intake <файлы> "
          f"--org \"{args.org}\" --site \"{args.name}\"")


def _cmd_intake(args):
    from ecodoc.intake import intake

    ctx = None
    if args.input:
        ctx = serialize.from_json(args.input)
    print(intake.run(args.files, org=args.org or "", site=args.site or "",
                     ctx=ctx, use_ai=args.ai, forms=args.form,
                     ocr=not args.no_ocr))
    if args.input and ctx is not None:
        serialize.to_json(ctx, args.input)
        print(f"Контекст обновлён: {args.input}")


def _cmd_ai(args):
    from ecodoc.ai import detect, load_config

    if args.action == "setup":
        cfg = detect.setup(prefer=args.provider or "")
        print("── Настройка ИИ ──")
        print(detect.describe(cfg))
        if not cfg.provider:
            print("\nЛокальных ИИ не найдено и ключей внешних API нет.\n"
                  "Варианты: установите Ollama (https://ollama.com) и модель\n"
                  "  `ollama pull qwen2.5:7b`, либо задайте ключ, например\n"
                  "  ANTHROPIC_API_KEY / OPENAI_API_KEY / OPENROUTER_API_KEY,\n"
                  "  затем повторите `ecodoc ai setup`.")
    elif args.action == "status":
        print(detect.describe(load_config()))
    else:  # test
        from ecodoc.ai.providers import chat_with_fallback
        cfg = load_config()
        answer, model = chat_with_fallback(
            cfg, "Отвечай кратко, по-русски.",
            args.prompt or "Назови класс опасности отработанных ртутных ламп.")
        print(f"[{model}] {answer}")


def _cmd_watch(args):
    from ecodoc.watch import watcher

    print(watcher.run_check(xsd_dir=args.xsd))


def _cmd_revise(args):
    """Ревизор форм, ставок и НПА: все проверки → отчёт + state.json.

    Для планировщика: код выхода всегда 0 — сбой одной проверки попадает
    в отчёт, а не роняет задачу."""
    from ecodoc.core import revisor
    timeouts = {}
    if getattr(args, "timeout", None):
        timeouts = {name: args.timeout for name, _, _ in revisor.STEPS}
    res = revisor.run(offline=args.offline, out_dir=args.out, timeouts=timeouts)
    print(f"Ревизор ЭкоДок: {res['summary']} ({res['seconds']} с)")
    for s in res["steps"]:
        mark = {"ok": "=", "changed": "⚠", "error": "✖", "skipped": "○"}.get(s["status"], "?")
        print(f"  {mark} {s['title']}: {s['status']}")
        for e in s["errors"]:
            print(f"      {e}")
    print(f"Отчёт: {res['report']}\nСостояние: {res['state']}")


def _cmd_pdf(args):
    from ecodoc.render.pdf import to_pdf

    for f in args.files:
        print(f"PDF: {to_pdf(f)}")


def _cmd_dispersion(args):
    import json as _json

    from ecodoc.development import dispersion as dp

    # utf-8-sig: Блокнот и пр. сохраняют JSON с BOM
    data = _json.loads(Path(args.sources).read_text(encoding="utf-8-sig"))
    raw = (data if isinstance(data, list)
           else data.get("sources", []) if isinstance(data, dict) else [])
    known = dp.PointSource.__dataclass_fields__
    sources = [dp.PointSource(**{k: v for k, v in s.items() if k in known})
               for s in raw]
    if not sources:
        sys.exit("В файле нет источников. Формат: {\"sources\": [{\"name\":..., "
                 "\"H\":10, \"D\":0.5, \"w0\":5, \"Tg\":120, \"Tv\":25, \"M\":1.0}]}")
    pdk = data.get("pdk") if isinstance(data, dict) else None
    print(dp.report(sources, pdk))


def _load_sources_json(path):
    import json as _json
    from ecodoc.development.dispersion_map import MapSource

    data = _json.loads(Path(path).read_text(encoding="utf-8-sig"))
    raw = data if isinstance(data, list) else data.get("sources", [])
    known = MapSource.__dataclass_fields__
    return [MapSource(**{k: v for k, v in s.items() if k in known}) for s in raw]


def _cmd_dispersion_map(args):
    from ecodoc.development import dispersion_map as dm

    sources = _load_sources_json(args.sources)
    if not sources:
        sys.exit("В файле нет источников.")
    grid = dm.compute_grid(sources, substance=args.substance)
    print(dm.summary(grid))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(dm.render_svg(grid), encoding="utf-8")
    print(f"Карта: {out}")


def _cmd_upraza_export(args):
    from ecodoc.development import dispersion_export as ex

    sources = _load_sources_json(args.sources)
    if not sources:
        sys.exit("В файле нет источников.")
    outdir = Path(args.outdir)
    xl = ex.to_excel(sources, outdir / "upraza_sources.xlsx")
    js = ex.to_json(sources, outdir / "upraza_sources.json")
    print(f"Для УПРЗА (Excel): {xl}")
    print(f"Машиночитаемо (JSON): {js}")
    print("→ В «Экологе»: Импорт из Excel; сопоставьте колонки листов "
          "«Источники»/«Выбросы» (см. лист «Инструкция»).")


def _cmd_devdoc(args):
    ctx = workspace.resolve(args)
    out_dir = workspace.out_dir(args)
    if args.kind == "nmu":
        from ecodoc.development import nmu
        path = nmu.generate(ctx, out_dir / "план_НМУ.docx")
    elif args.kind == "nvos-application":
        from ecodoc.development import nvos_application
        path = nvos_application.generate(ctx, out_dir / "заявка_НВОС.docx")
    elif args.kind == "ww-declaration":
        # декларация о составе и свойствах сточных вод (Правила № 644, прил. № 1(1))
        from ecodoc.development import ww_declaration
        path = ww_declaration.generate(ctx, out_dir / f"декларация_сточные_воды_{ww_declaration.decl_year(ctx)}.docx")
        for g in ww_declaration.gaps(ctx):
            print(f"  пробел: {g}")
    else:
        from ecodoc.development import pek_program
        path = pek_program.generate(ctx, out_dir / "программа_ПЭК.docx")
    print(f"Документ: {path}")


def _cmd_doctor(args):
    """Показать, какие компоненты установлены (для диагностики)."""
    import shutil
    from importlib.util import find_spec

    print(f"ЭКО.DOC {__version__} — проверка окружения\n")
    # python-пакеты
    for mod, label in (("fitz", "PyMuPDF (PDF)"), ("docx", "python-docx (.docx)"),
                       ("openpyxl", "openpyxl (.xlsx)"), ("xlrd", "xlrd (.xls)"),
                       ("striprtf", "striprtf (.rtf)"), ("lxml", "lxml (XML)"),
                       ("pytesseract", "pytesseract (OCR-обёртка)")):
        ok = find_spec(mod) is not None
        print(f"  [{'✓' if ok else '✖'}] {label}")
    # внешние программы
    from ecodoc.parsers.text_extract import _setup_tesseract
    tl = _setup_tesseract()
    from ecodoc.parsers import ocr_finereader
    frs = ocr_finereader.status()
    print(f"  [{'✓' if tl else '✖'}] Tesseract-OCR (сканы/фото)"
          + (f" — язык: {tl}, {frs['tesseract_dpi']} dpi, psm {frs['tesseract_psm']}" if tl
             else " — не найден"))
    print(f"  [{'✓' if frs['used'] else ('○' if frs['found'] else '○')}] {frs['text']}")
    # ревизия В12: тайм-ауты и отрицательный кэш — из ~/.ecodoc/config.json (ocr.*)
    print(f"      {frs['timeouts_text']}")
    if frs.get("failures"):
        print(f"      отказов FineReader в кэше: {frs['failures']} (повтор позже; сброс — "
              f"ecodoc ocr --clear-failures)")

    def _found(*paths):
        return any(shutil.which(p) or Path(p).exists() for p in paths)

    soffice = _found("soffice", "soffice.exe",
                     r"C:\Program Files\LibreOffice\program\soffice.exe",
                     r"C:\Program Files (x86)\LibreOffice\program\soffice.exe")
    print(f"  [{'✓' if soffice else '✖'}] LibreOffice (запасное чтение .doc)")
    from ecodoc.intake.intake import _seven_zip
    print(f"  [{'✓' if _seven_zip() else '○'}] 7-Zip (rar/7z-архивы)")
    print(f"  [{'✓' if shutil.which('ollama') else '○'}] Ollama (локальный ИИ)")
    print("\n✓ — установлено, ✖ — нужно для полной работы, ○ — по желанию")


def _cmd_ocr(args):
    """Распознать сканы в папку (копии; исходники не меняются никогда:
    --out = папка исходников → имена «…_OCR»; совпадение с существующим
    файлом — перезапись только с --force, иначе суффикс «_2» и пояснение)."""
    from ecodoc.parsers import ocr_finereader
    if args.engine:
        st = ocr_finereader.load_settings()
        ocr_finereader.save_settings(args.engine, st.get("finereader_exe", ""), st.get("langs"))
        print(f"движок OCR: {args.engine}")
    nums = {k: getattr(args, k) for k in ("timeout_base", "timeout_per_page", "retry_hours")
            if getattr(args, k, None) is not None}
    if nums:
        ocr_finereader.update_settings(**nums)
        print("сохранено: " + ocr_finereader.timeouts_text())
    if getattr(args, "clear_failures", False):
        print(f"сброшено отказов FineReader: {ocr_finereader.clear_failures()}")
    if args.status or not args.paths:
        st = ocr_finereader.status()
        print(st["text"])
        print("  " + st["timeouts_text"])
        for f in st.get("failures_list") or []:
            print(f"  ⚠ {f.get('file')}: " + ocr_finereader.outcome_text(
                {"status": "skipped", "kind": f.get("kind"), "timeout": f.get("timeout"),
                 "at": f.get("at"), "retry_at": f.get("retry_at"), "reason": f.get("reason")}))
        if not args.paths:
            return
    files = []
    for raw in args.paths:
        p = Path(raw)
        if p.is_dir():
            files += sorted(x for x in p.iterdir()
                            if x.suffix.lower() in (".pdf", ".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp"))
        elif p.is_file():
            files.append(p)
        else:
            print(f"  ✖ нет такого файла: {p}")
    out_dir = Path(args.out) if args.out else (files[0].parent / "_OCR" if files else Path("_OCR"))
    rep = ocr_finereader.ocr_to_folder(
        files, out_dir, fmt=args.format, engine=getattr(args, "use", None),
        force=bool(getattr(args, "force", False)),
        progress=lambda it: print(
            f"  {'✓' if it['ok'] else '✖'} {Path(it['file']).name}"
            + (f" → {it['out']} [{it.get('engine') or '—'}, {it.get('seconds', 0):.0f} с]" if it['ok'] else "")
            + (f" — {it['note']}" if it.get('note') else "")))
    print(f"готово: {sum(1 for r in rep if r['ok'])} из {len(rep)} → {out_dir}")


def _cmd_gui(args):
    from ecodoc.gui import server

    server.run(port=args.port, open_browser=not args.no_browser)


def _target_args(sub):
    """Общие аргументы выбора цели: -i контекст ИЛИ --org/--site."""
    sub.add_argument("-i", "--input", help="context.json (или используйте --org/--site)")
    sub.add_argument("--org", help="организация из рабочего пространства")
    sub.add_argument("--site", help="площадка организации")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="ecodoc", description="ЭкоДок — экологическая отчётность")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list", help="список форм").set_defaults(func=_cmd_list)

    a = sub.add_parser("analyze", help="разобрать приложенные документы в context.json")
    a.add_argument("files", nargs="+", help="doc/pdf/jpg/png/docx")
    a.add_argument("-o", "--output", default="context.json")
    a.add_argument("--no-ocr", action="store_true", help="не запускать OCR для сканов")
    a.set_defaults(func=_cmd_analyze)

    v = sub.add_parser("validate", help="проверить контекст под форму")
    v.add_argument("form")
    _target_args(v)
    v.set_defaults(func=_cmd_validate)

    g = sub.add_parser("generate", help="сгенерировать XML + печатную форму [+PDF]")
    g.add_argument("form")
    _target_args(g)
    g.add_argument("-o", "--outdir", default="out")
    g.add_argument("--force", action="store_true", help="генерировать несмотря на ошибки")
    g.add_argument("--pdf", action="store_true", help="также сконвертировать печать в PDF")
    g.set_defaults(func=_cmd_generate)

    sm = sub.add_parser("submit", help="собрать пакет к подаче в ЛКПП (XML + МЧД + чек-лист)")
    sm.add_argument("form")
    _target_args(sm)
    sm.add_argument("-o", "--outdir", default="out")
    sm.add_argument("--force", action="store_true",
                    help="собрать несмотря на ошибки preflight и на то, что форма объекту не "
                         "нужна (файлы получат НЕ_ТРЕБУЕТСЯ_ и штамп)")
    sm.set_defaults(func=_cmd_submit)

    aih = sub.add_parser("ai-health",
                         help="проверить все модели ИИ (работа/лимит) и выбрать лучшую")
    aih.add_argument("--cached", action="store_true",
                     help="показать прошлую проверку, не опрашивая модели")
    aih.set_defaults(func=_cmd_ai_health)

    wsm = sub.add_parser("waste-summary",
                         help="сводная по отходам из справок-актов (мес/кв/год, .xlsx)")
    _target_args(wsm)
    wsm.add_argument("-o", "--outdir", default="out")
    wsm.set_defaults(func=_cmd_waste_summary)

    c = sub.add_parser("calendar", help="календарь подачи + чек-лист документов по категории")
    _target_args(c)
    c.add_argument("--year", type=int, help="календарный год (по умолч. period.year+1)")
    c.add_argument("--xlsx", help="экспортировать в Excel по этому пути")
    c.set_defaults(func=_cmd_calendar)

    pa = sub.add_parser("passport", help="паспорта отходов I–IV класса (.docx)")
    _target_args(pa)
    pa.add_argument("-o", "--outdir", default="out/passports")
    pa.set_defaults(func=_cmd_passport)

    vo = sub.add_parser("volume", help="том НДВ/НДС/СЗЗ (.docx) с импортом из «Эколога»")
    vo.add_argument("type", choices=["ndv", "nds", "szz"])
    _target_args(vo)
    vo.add_argument("-o", "--outdir", default="out")
    vo.add_argument("--sources-xlsx", help="выгрузка таблицы источников из «Эколога»")
    vo.add_argument("--dispersion-xlsx", help="выгрузка результатов рассеивания из «Эколога» "
                                              "(книга: концентрации, расчётные точки, вклады)")
    vo.add_argument("--appendix", nargs="*", help="файлы-исходники в приложения (КХА и т.п.)")
    vo.add_argument("--no-save", action="store_true",
                    help="не сохранять результаты рассеивания тома НДВ в базу площадки")
    vo.set_defaults(func=_cmd_volume)

    # ── рабочее пространство: организации и площадки ──
    og = sub.add_parser("org", help="организации рабочего пространства")
    og.add_argument("action", choices=["add", "list"])
    og.add_argument("name", nargs="?", help="наименование организации (для add)")
    for req in ("inn", "kpp", "ogrn", "oktmo", "address"):
        og.add_argument(f"--{req}")
    og.set_defaults(func=_cmd_org)

    st = sub.add_parser("site", help="площадки организации: add — создать; backups — "
                                     "дежурные копии базы; restore — восстановить базу из копии")
    st.add_argument("action", choices=["add", "backups", "restore"])
    st.add_argument("org", help="организация")
    st.add_argument("name", help="название/полный адрес площадки")
    st.add_argument("--address", help="полный адрес площадки (если name — короткое имя)")
    st.add_argument("--date", help="restore: дата копии (ДД.ММ.ГГГГ или ГГГГ-ММ-ДД; "
                                   "по умолчанию — последняя)")
    st.add_argument("--yes", action="store_true",
                    help="restore: без вопроса (правки после даты копии теряются)")
    st.set_defaults(func=_cmd_site)

    # ── приём документов ──
    ik = sub.add_parser("intake", help="принять документы: что распознано, чего не хватает")
    ik.add_argument("files", nargs="+", help="doc/pdf/jpg/xml/xlsx — справки, акты, протоколы")
    _target_args(ik)
    ik.add_argument("--ai", action="store_true", help="дополнительно ИИ-анализ (см. ai setup)")
    ik.add_argument("--form", action="append", help="проверять полноту только этих форм")
    ik.add_argument("--no-ocr", action="store_true")
    ik.set_defaults(func=_cmd_intake)

    # ── ИИ ──
    ai = sub.add_parser("ai", help="настройка и проверка ИИ-анализа")
    ai.add_argument("action", choices=["setup", "status", "test"])
    ai.add_argument("prompt", nargs="?", help="вопрос для action=test")
    ai.add_argument("--provider", help="принудительный провайдер (ollama, anthropic, ...)")
    ai.set_defaults(func=_cmd_ai)

    # ── сторож форм ──
    w = sub.add_parser("watch", help="проверить изменения форм/ставок/схем загрузки")
    w.add_argument("action", choices=["check"])
    w.add_argument("--xsd", help="папка с локальными XSD ЛКПП для слежения")
    w.set_defaults(func=_cmd_watch)

    rv = sub.add_parser("revise", help="ревизор форм, ставок и НПА: отчёт в OneDrive\\II\\ЭКОДОК\\РЕВИЗОР")
    rv.add_argument("--offline", action="store_true",
                    help="без сети: только реестр бланков и проверка бланков по НПА")
    rv.add_argument("--out", help="папка отчётов (по умолчанию OneDrive\\II\\ЭКОДОК\\РЕВИЗОР)")
    rv.add_argument("--timeout", type=int, help="предел на каждый шаг, секунд")
    rv.set_defaults(func=_cmd_revise)

    # ── PDF и рассеивание ──
    pf = sub.add_parser("pdf", help="сконвертировать .xlsx/.docx в PDF")
    pf.add_argument("files", nargs="+")
    pf.set_defaults(func=_cmd_pdf)

    dpp = sub.add_parser("dispersion", help="экспресс-расчёт рассеивания (МРР-2017)")
    dpp.add_argument("sources", help="JSON с источниками (см. samples/dispersion_sources.json)")
    dpp.set_defaults(func=_cmd_dispersion)

    dm = sub.add_parser("dispersion-map",
                        help="карта рассеивания (суммация источников, SVG)")
    dm.add_argument("sources", help="JSON с источниками (x,y,substance,pdk)")
    dm.add_argument("-o", "--out", default="out/map.svg")
    dm.add_argument("--substance", help="вещество (если в файле несколько)")
    dm.set_defaults(func=_cmd_dispersion_map)

    ue = sub.add_parser("upraza-export",
                        help="выгрузить источники для загрузки в УПРЗА (Excel+JSON)")
    ue.add_argument("sources", help="JSON с источниками")
    ue.add_argument("-o", "--outdir", default="out")
    ue.set_defaults(func=_cmd_upraza_export)

    dd = sub.add_parser("devdoc", help="документ (.docx): НМУ, программа ПЭК, заявка НВОС, декларация о "
                                       "составе и свойствах сточных вод")
    dd.add_argument("kind", choices=["nmu", "pek-program", "nvos-application", "ww-declaration"])
    _target_args(dd)
    dd.add_argument("-o", "--outdir", default="out")
    dd.set_defaults(func=_cmd_devdoc)

    oc = sub.add_parser("ocr", help="распознать сканы (FineReader / Tesseract; копии в папку _OCR)")
    oc.add_argument("paths", nargs="*", help="файлы или папка со сканами")
    oc.add_argument("--out", help="папка результата (по умолчанию <папка>/_OCR; папка исходников — "
                                  "имена «…_OCR», исходники не затираются)")
    oc.add_argument("--format", default="pdf", choices=["pdf", "txt", "docx"],
                    help="формат результата (pdf = PDF с текстовым слоем)")
    oc.add_argument("--use", choices=["auto", "finereader", "tesseract"],
                    help="движок ЭТОГО распознавания (по умолчанию — из настроек)")
    oc.add_argument("--force", action="store_true",
                    help="перезаписывать результаты с тем же именем (исходники — никогда)")
    oc.add_argument("--engine", choices=["auto", "finereader", "tesseract"],
                    help="сохранить движок OCR для приёма документов")
    oc.add_argument("--timeout-base", type=int, dest="timeout_base",
                    help="сохранить тайм-аут FineReader на файл, с (по умолчанию 60)")
    oc.add_argument("--timeout-per-page", type=int, dest="timeout_per_page",
                    help="сохранить добавку тайм-аута на лист, с (по умолчанию 20)")
    oc.add_argument("--retry-hours", type=int, dest="retry_hours",
                    help="сохранить срок отрицательного кэша: повтор FineReader после отказа "
                         "не раньше чем через N ч (0 — сразу)")
    oc.add_argument("--clear-failures", action="store_true", dest="clear_failures",
                    help="сбросить отказы FineReader (отрицательный кэш)")
    oc.add_argument("--status", action="store_true", help="показать, найден ли FineReader, "
                                                          "тайм-ауты и отказы")
    oc.set_defaults(func=_cmd_ocr)

    doc = sub.add_parser("doctor", help="проверить установленные компоненты")
    doc.set_defaults(func=_cmd_doctor)

    gu = sub.add_parser("gui", help="графический интерфейс (локально, в браузере)")
    gu.add_argument("--port", type=int, default=8737)
    gu.add_argument("--no-browser", action="store_true")
    gu.set_defaults(func=_cmd_gui)
    return p


def main(argv=None):
    # консоль Windows по умолчанию cp1251/cp866 — не печатает ✓/⚠
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = build_parser()
    if not (argv if argv is not None else sys.argv[1:]):
        # запуск без команды — показать справку, а не ошибку
        print(f"ЭКО.DOC {__version__} (продукт «ЭКО Проект») — "
              f"генератор экологических документов\n")
        parser.print_help()
        print("\nТиповой сценарий:\n"
              "  ecodoc org add \"ООО Ромашка\" --inn 780...   (один раз)\n"
              "  ecodoc site add \"ООО Ромашка\" \"Площадка 1\"\n"
              "  ecodoc intake справка.pdf --org \"ООО Ромашка\" --site \"Площадка 1\" --ai\n"
              "  ecodoc generate declaration-nvos --org \"ООО Ромашка\" --site \"Площадка 1\" --pdf\n"
              "\nВсе формы и модули:  ecodoc list")
        return
    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
