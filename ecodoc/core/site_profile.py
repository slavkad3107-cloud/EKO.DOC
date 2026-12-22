"""Единый выбор объекта площадки и её адреса для всей выдачи (ПЛ-69; пункты
сверки планов P1-4, P6-17, P6-24 — волна ЗП-2, зона SP, 15.11.2026).

Зачем. Каждый генератор выбирал объект и адрес площадки сам: паспорта,
инвентаризация отходов, ПНООЛР и запрос ТУ — объект с кодом НВОС, а заявка
НВОС, программа ПЭК, инвентаризация выбросов, НДВ, НМУ, ООС, ПЛАРН и формы
отчётности — ``ctx.objects[0]``. На базе «офис без кода первым + стройплощадка
с кодом» половина выдачи печатала адрес офиса, на базе «у объекта нет адреса,
адрес площадки введён вручную» часть документов — «[требуется: адрес]», а
без объектов паспорта и заявка молча ставили юридический адрес (пробник
PLAN_SPEC\\S12\\probe_p1_4b.py, ревизия планов 13.11.2026).

Здесь одно правило на всю программу:

* ``site_object(ctx)`` — объект площадки: объект с кодом НВОС (проверка —
  ``core.nvos.is_valid`` без strict: NN-NNNN-<5–7 цифр>-<буква П/Т/О/Л/Б>,
  латиница приводится к кириллице; формат ТЗ NN-NNNN-NNNNNN-Б — 6 цифр, но
  5 и 7 цифр старых свидетельств тоже принимаются; правило не меняется до
  ответа пользователя о коде НВОС не по форме; как waste_inventory.main_object,
  tu_waste, pnoolr, nvos_application; среди них первый со своим адресом,
  иначе первый) → объект без кода с адресом и РНС / статусом «подлежит
  постановке на учёт» (стройплощадка до постановки на учёт) → любой объект
  с адресом → None. Несколько разных кодов — пробел «в базе несколько
  объектов НВОС — документ составлен по <код>», а не молчаливый выбор.
* ``address_donor(ctx)`` — у объекта с кодом НВОС нет своего адреса (выписка
  без адреса), а рядом есть объект без кода с адресом (РНС той же
  стройплощадки): адрес площадки берётся у него — как в прежнем правиле
  паспортов, — но с пробелом «адрес взят у объекта «…» без кода НВОС», а не
  молча. Офис, несколько неоднозначных РНС или другой кадастровый номер
  не подтверждают местоположение. В этом случае адрес нужно уточнить.
* ``site_profile(ctx)`` — словарь площадки: объект, наименование, код,
  категория, адрес и его источник, кадастровый номер, ОКТМО и его источник,
  признак подстановки юридического адреса и пробелы.
* ``address_line(profile, cadastral, style)`` — две принятые формы строки
  адреса: «title» — титулы и разделы («…, кадастровый номер: 78:00:0000000:1»,
  СР-ЗАЯВ И3, waste_inventory.object_address) и «passport» — паспорта и справки
  о составе («строительная площадка «…», …, кадастровый номер …», СР-ПАСП № 7,
  waste_refdata.construction_site_address).

``waste_refdata.site_address_for`` / ``site_address_source`` — тонкие обёртки
над этим модулем. На всех снимках приёмочной проверки (30 баз трёх объектов на 15.11.2026) строка адреса
паспортов прежняя (tests/test_waste_refdata.py::test_site_address_priority,
tests/test_txs_oktyabrskaya.py::test_site_address_without_house_number,
test_site_profile_matrix::test_txs_snapshots_passport_address_unchanged).
На синтетических базах она меняется только там, где меняет выбор объекта
само правило задания ПЛ-69 (пробник равенства зоны SP, классы расхождений —
в прогрессе зоны): (1) код НВОС из 5 или 7 цифр (старые свидетельства) или
латинская буква кода — теперь это объект НВОС, как в остальной выдаче
(прежнее правило паспортов признавало только 6 цифр и брало объект без кода);
(2) стройплощадка без кода главнее «любого объекта с адресом», в том числе
как донор адреса; (3) Х-213 (волна ЗП-3): ручной адрес площадки при объекте
площадки без своего адреса печатается с кадастровым номером объекта, как в
титульной форме (e5ba85b дописывала номер только при РНС с адресом рядом).
Ограничение на заимствование адреса не изменяет исходные записи в базе.

Порядок адреса (умолчание ``ADDRESS_ORDER = "manual"`` — прежнее правило
паспортов): ручной адрес площадки (extra.site_address, если это адрес, а не
имя площадки «Промышленная») главнее адреса объекта; у стройплощадки (РНС /
«подлежит постановке») ручной адрес БЕЗ номера дома/участка («…Заводская
набережная (строительная площадка)») уступает адресу объекта из РНС →
адрес объекта → юридический адрес организации только как подстановка
(``substituted=True`` и пробел «подставлен юридический адрес»). Порядок
«адрес объекта главнее ручного» (так он записан в задании ПЛ-69) —
``ADDRESS_ORDER = "object"`` или ``site_profile(ctx, order="object")``:
он меняет паспорта у действующего предприятия с ручным адресом площадки,
поэтому без решения пользователя не включён (вопрос — в прогрессе зоны SP).
На объектах А и Б (ручной адрес без номера дома) оба порядка дают адрес
объекта из РНС / выписки НВОС; на объекте В ручной адрес с номером («Город,
Садовая ул., 1») — паспорта и справки о составе печатают его, остальные
документы — адрес РНС («…Садовая улица, участок 1»): выбрать один из двух
без пользователя нельзя. При "object" все документы объекта В совпадают с
профилем, кроме паспортов: в их карточках (extra.waste_details) записан
прежний адрес с номером дома, и waste_passport его не обновляет
(тест-матрица, снимок объекта В).

ОКТМО площадки: ОКТМО объекта → extra.site_oktmo → ОКТМО организации только
как подстановка (пробел), как в декларации о плате (``_obj_oktmo``).

Проверка выбора на документах и снимках — tests/test_site_profile_matrix.py.
"""
from __future__ import annotations

from types import SimpleNamespace

from ecodoc.core import nvos
from ecodoc.core.waste_refdata import (_has_number, _looks_like_address,
                                       construction_site_address,
                                       is_construction_site)

# Порядок адреса площадки: "manual" — ручной адрес главнее адреса объекта
# (прежнее правило паспортов, умолчание); "object" — адрес объекта главнее.
ADDRESS_ORDER = "manual"
ADDRESS_ORDERS = ("manual", "object")

SOURCE_OBJECT = "object"     # адрес / ОКТМО объекта НВОС
SOURCE_SITE = "site"         # extra.site_address / extra.site_oktmo — введено вручную
SOURCE_ORG = "org"           # юридический адрес / ОКТМО организации — подстановка

# пробелы профиля: тексты стабильны — их ищут проверки выдачи
GAP_SEVERAL_OBJECTS = "в базе несколько объектов НВОС — документ составлен по {code}"
GAP_ADDRESS_SUBSTITUTED = ("адрес площадки не найден (нет адреса у объекта НВОС и во вкладке ОБЪЕКТ) — "
                           "подставлен юридический адрес организации; укажите адрес площадки "
                           "(вкладка ОБЪЕКТ / адрес площадки)")
GAP_ADDRESS_MISSING = ("не указан адрес площадки: нет адреса у объекта НВОС, во вкладке ОБЪЕКТ "
                       "и юридического адреса организации")
GAP_ADDRESS_REJECTED = ("У объекта нет подтверждённого адреса. Адрес другой записи "
                        "без кода НВОС не использован. Заполните адрес в карточке объекта.")
GAP_MIXED_OBJECTS = ("В базе есть объект на учёте и отдельная площадка без подтверждённого кода. "
                     "Сверьте принадлежность показателей до выпуска документа по одному объекту.")
GAP_ADDRESS_BORROWED = ("у объекта НВОС {code} нет адреса — адрес площадки взят у объекта «{name}» "
                        "без кода НВОС; проверьте адрес площадки (вкладка ОБЪЕКТ / адрес площадки)")
GAP_OKTMO_SUBSTITUTED = ("ОКТМО площадки не найден (нет у объекта НВОС и во вкладке ОБЪЕКТ) — "
                         "подставлен ОКТМО организации")
GAP_OKTMO_MISSING = "не указан ОКТМО площадки (объекта НВОС)"


def _s(v) -> str:
    return str(v or "").strip()


def _extra(ctx) -> dict:
    extra = getattr(ctx, "extra", None)
    return extra if isinstance(extra, dict) else {}


def _code_ok(o) -> bool:
    return nvos.is_valid(_s(getattr(o, "code", "")))


def _own_address(o) -> str:
    """Адрес объекта, если это адрес (а не имя площадки); иначе пусто."""
    addr = _s(getattr(o, "address", "")) if o is not None else ""
    return addr if _looks_like_address(addr) else ""


def manual_address(ctx) -> str:
    """Адрес площадки, введённый вручную (extra.site_address), если это адрес,
    а не имя площадки («Промышленная»); иначе пусто."""
    site = _s(_extra(ctx).get("site_address"))
    return site if _looks_like_address(site) else ""


def coded_objects(ctx) -> list:
    """Объекты базы с кодом НВОС — в порядке базы. Код проверяется
    core.nvos.is_valid без strict (третья группа — 5–7 цифр, не только
    6 цифр формата ТЗ NN-NNNN-NNNNNN-Б)."""
    return [o for o in list(getattr(ctx, "objects", None) or []) if _code_ok(o)]


def distinct_codes(ctx) -> list[str]:
    """Разные коды НВОС базы (nvos.normalize) в порядке базы: одна и та же
    выписка, заведённая дважды, — один объект НВОС, а не «несколько»."""
    out: list[str] = []
    for o in coded_objects(ctx):
        c = nvos.normalize(getattr(o, "code", ""))
        if c not in out:
            out.append(c)
    return out


def site_object(ctx):
    """Объект площадки — одно правило на все документы: объект с кодом НВОС
    (core.nvos.is_valid) → объект без кода с адресом и РНС / статусом
    «подлежит постановке на учёт» (стройплощадка до постановки на учёт) →
    любой объект с адресом → None (объектов нет или ни у одного нет ни кода,
    ни адреса).

    Среди объектов с кодом — первый со своим адресом, иначе первый (код
    главнее адреса: объект НВОС без адреса всё равно объект площадки, адрес
    тогда — ручной или у стройплощадки без кода, address_donor). Так у
    дубля выписки (тот же код, у одной записи адреса нет) и у завода, где у
    первого объекта адрес не распознан, код и адрес в документе — одного
    объекта, а не код одного и адрес другого. Несколько разных кодов —
    пробел «в базе несколько объектов НВОС — документ составлен по <код>»
    (site_profile), а не молчаливый выбор."""
    objs = list(getattr(ctx, "objects", None) or [])
    coded = [o for o in objs if _code_ok(o)]
    for o in coded:
        if _own_address(o):
            return o
    if coded:
        return coded[0]
    for o in objs:
        if _own_address(o) and is_construction_site(o):
            return o
    for o in objs:
        if _own_address(o):
            return o
    return None


def _other_addresses(ctx, obj):
    return [o for o in (getattr(ctx, "objects", None) or [])
            if o is not obj and not _code_ok(o) and _own_address(o)]


def address_donor(ctx, obj=None):
    """Адрес из РНС допускается при однозначном выборе стройплощадки.
    Участки с разными номерами, офисы и конкурирующие РНС исключаются.
    При нескольких зарегистрированных объектах нужно совпадение участка.

    Объект с другим кодом НВОС донором не бывает: это другой объект НВОС, его
    адрес — не адрес площадки (пробел «несколько объектов НВОС» даёт
    site_profile). «Адрес», который не адрес («В водоохранной зоне реки Невы»
    — ИИ-пересказ ООС на снимке объекта А), не берётся. obj=None —
    объект площадки по site_object."""
    if obj is None:
        obj = site_object(ctx)
    if obj is None or _own_address(obj):
        return None
    cad = _s(getattr(obj, "cadastral", ""))
    permit = _s(getattr(obj, "permit_number", ""))
    candidates = [o for o in _other_addresses(ctx, obj)
                  if is_construction_site(o) and not _s(getattr(o, "code", ""))
                  and not (permit and _s(getattr(o, "permit_number", ""))
                           and permit != _s(o.permit_number))]
    matches = [o for o in candidates if cad and _s(getattr(o, "cadastral", "")) == cad]
    if matches:
        return matches[0] if len(matches) == 1 else None
    if len(distinct_codes(ctx)) > 1:
        return None
    possible = [o for o in candidates if not cad or not _s(getattr(o, "cadastral", ""))]
    return possible[0] if len(possible) == 1 else None


def _address(ctx, obj, order: str) -> tuple[str, str, object]:
    """(адрес, источник, объект адреса) площадки без подстановки организации.
    Объект адреса — объект площадки или донор адреса (address_donor), когда у
    объекта площадки своего адреса нет; по нему строится паспортная строка
    (address_line, «строительная площадка «…», …, кадастровый номер …»)."""
    manual = manual_address(ctx)
    own = _own_address(obj)
    donor = None if own else address_donor(ctx, obj)
    if order == "object":
        if own:
            return own, SOURCE_OBJECT, obj
        if manual:
            return manual, SOURCE_SITE, obj
        if donor is not None:
            return _own_address(donor), SOURCE_OBJECT, donor
        return "", "", obj
    # "manual" — прежнее правило паспортов (waste_refdata.site_address_for
    # e5ba85b): объект адреса — объект площадки, у которого есть адрес, иначе
    # донор (как прежний _site_object: «с кодом и адресом, иначе любой с адресом»)
    base = obj if own else donor
    base_own = own or _own_address(donor)
    if base_own and is_construction_site(base):
        # стройплощадка: ручной адрес с номером дома/участка главнее, без
        # номера — дополняется адресом объекта из РНС (construction_site_address)
        if manual and _has_number(manual):
            return manual, SOURCE_SITE, base
        return base_own, SOURCE_OBJECT, base
    if manual:
        return manual, SOURCE_SITE, obj
    if base_own:
        return base_own, SOURCE_OBJECT, base
    return "", "", obj


def _oktmo(ctx, obj) -> tuple[str, str]:
    """(ОКТМО, источник) площадки: объект → extra.site_oktmo → организация."""
    own = _s(getattr(obj, "oktmo", "")) if obj is not None else ""
    if own:
        return own, SOURCE_OBJECT
    site = _s(_extra(ctx).get("site_oktmo"))
    if site:
        return site, SOURCE_SITE
    org = _s(getattr(getattr(ctx, "organization", None), "oktmo", ""))
    if org:
        return org, SOURCE_ORG
    return "", ""


def site_profile(ctx, order: str | None = None) -> dict:
    """Площадка базы — одним словарём на все документы:

    object — объект площадки (site_object) или None; name, oks_name, code
    (код НВОС, если его принимает core.nvos.is_valid без strict — третья
    группа 5–7 цифр, не только 6 цифр формата ТЗ NN-NNNN-NNNNNN-Б; иначе ""),
    category;
    address — адрес площадки без хвостов (строку для документа даёт
    address_line); address_source — "object" | "site" (extra.site_address)
    | "org" (юридический адрес — подстановка) | ""; manual — ручной адрес
    площадки (если это адрес); construction — объект — стройплощадка (РНС /
    «подлежит постановке на учёт»); address_object — объект, по которому
    построен адрес (объект площадки или донор адреса address_donor, когда у
    объекта с кодом НВОС своего адреса нет), address_construction — он
    стройплощадка, borrowed — адрес взят у донора (пробел
    GAP_ADDRESS_BORROWED); cadastral — объекта площадки, у донора — если у
    объекта площадки его нет; oktmo, oktmo_source ("object"
    | "site" — extra.site_oktmo | "org" | ""), oktmo_note — как подобран ОКТМО
    объекта (поле объекта oktmo_source); substituted — True, если адрес
    площадки подставлен из юридического адреса организации;
    oktmo_substituted — то же для ОКТМО; gaps — пробелы (несколько объектов
    НВОС, адрес взят у другого объекта, подстановка, нет адреса / ОКТМО).

    order — порядок адреса ("manual" | "object", по умолчанию ADDRESS_ORDER;
    см. описание модуля)."""
    preferred = _extra(ctx).get("site_address_order")
    if order not in ADDRESS_ORDERS:
        order = preferred if preferred in ADDRESS_ORDERS else ADDRESS_ORDER
    obj = site_object(ctx)
    gaps: list[str] = []
    if obj is not None and _code_ok(obj) and len(distinct_codes(ctx)) > 1:
        gaps.append(GAP_SEVERAL_OBJECTS.format(code=_s(obj.code)))
    address, source, addr_obj = _address(ctx, obj, order)
    borrowed = addr_obj is not None and addr_obj is not obj
    if borrowed:
        gaps.append(GAP_ADDRESS_BORROWED.format(code=_s(getattr(obj, "code", "")),
                                                name=_s(getattr(addr_obj, "name", ""))))
    cadastral = _s(getattr(obj, "cadastral", "")) if obj is not None else ""
    if borrowed and not cadastral:
        cadastral = _s(getattr(addr_obj, "cadastral", ""))
    substituted = False
    if not address and obj is not None and _code_ok(obj) and _other_addresses(ctx, obj):
        # Не заменяем отвергнутый адрес тем же офисом из реквизитов предприятия.
        gaps.append(GAP_ADDRESS_REJECTED)
    elif not address:
        org_addr = _s(getattr(getattr(ctx, "organization", None), "address", ""))
        if _looks_like_address(org_addr):
            address, source, substituted = org_addr, SOURCE_ORG, True
            gaps.append(GAP_ADDRESS_SUBSTITUTED)
        else:
            gaps.append(GAP_ADDRESS_MISSING)
    oktmo, oktmo_source = _oktmo(ctx, obj)
    if oktmo_source == SOURCE_ORG:
        gaps.append(GAP_OKTMO_SUBSTITUTED)
    elif not oktmo:
        gaps.append(GAP_OKTMO_MISSING)
    return {
        "object": obj,
        "name": _s(getattr(obj, "name", "")) if obj is not None else "",
        "oks_name": _s(getattr(obj, "oks_name", "")) if obj is not None else "",
        "code": _s(getattr(obj, "code", "")) if obj is not None and _code_ok(obj) else "",
        "category": _s(getattr(obj, "category", "")) if obj is not None else "",
        "address": address,
        "address_source": source,
        "manual": manual_address(ctx),
        "construction": bool(obj is not None and is_construction_site(obj)),
        "address_object": addr_obj,
        "address_construction": bool(addr_obj is not None and is_construction_site(addr_obj)),
        "borrowed": borrowed,
        "cadastral": cadastral,
        "oktmo": oktmo,
        "oktmo_source": oktmo_source,
        "oktmo_note": _s(getattr(obj, "oktmo_source", "")) if oktmo_source == SOURCE_OBJECT else "",
        "substituted": substituted,
        "oktmo_substituted": oktmo_source == SOURCE_ORG,
        "order": order,
        "gaps": gaps,
    }


def document_site(ctx) -> tuple:
    """Объект, адрес и замечания для документа на одну площадку, без подмены базы."""
    profile = site_profile(ctx)
    objs = getattr(ctx, "objects", None) or []
    obj = profile["object"]
    if obj is None and len(objs) == 1:
        obj = objs[0]
    own = _s(getattr(obj, "address", ""))
    address = profile["address"]
    issues = [g for g in profile["gaps"] if g not in
              (GAP_OKTMO_SUBSTITUTED, GAP_OKTMO_MISSING, GAP_ADDRESS_MISSING)]
    if own and (profile["substituted"] or not address):
        # Нераспознанный формат введённого адреса не разрешает заменить
        # его юридическим адресом. В черновике сохраняем текст для сверки.
        address = own
        issues = [g for g in issues if g != GAP_ADDRESS_SUBSTITUTED]
        issues.append("Проверьте адрес объекта — формат не распознан.")
    partial_site = (profile["construction"] and profile["address_source"] == SOURCE_OBJECT
                    and not profile["borrowed"] and not _has_number(profile["manual"]))
    if (own and profile["manual"] and own.casefold() != profile["manual"].casefold()
            and not partial_site and _extra(ctx).get("site_address_order") not in ADDRESS_ORDERS):
        issues.append("Адрес объекта отличается от введённого вручную. "
                      "Уточните источник адреса в карточке площадки.")
    preferred = _extra(ctx).get("site_address_order")
    if preferred == "manual" and profile["address_source"] != SOURCE_SITE:
        issues.append("Выбран ручной адрес, но он не использован. Проверьте адрес "
                      "площадки и номер дома или участка.")
    if preferred == "object" and (profile["address_source"] != SOURCE_OBJECT or profile["borrowed"]):
        issues.append("Выбран адрес объекта, но у него нет подтверждённого адреса. "
                      "Проверьте адрес в карточке объекта.")
    if has_mixed_objects(ctx):
        issues.append(GAP_MIXED_OBJECTS)
    return obj, address, issues


def document_objects(ctx) -> list:
    """Записи для перечня площадок, без переноса их атрибутов друг на друга.

    Совпадение номера разрешения связывает РНС с выпиской. Разные разрешения
    даже на одном участке могут относиться к самостоятельным стройкам.
    """
    primary = site_object(ctx)
    if primary is None and len(ctx.objects or []) == 1:
        primary = ctx.objects[0]
    ordered = ([primary] if primary is not None else []) + [
        o for o in (ctx.objects or []) if o is not primary]
    registered = coded_objects(ctx)
    if not registered:
        return ordered
    donor = address_donor(ctx, primary)
    result = []
    for o in ordered:
        if o is primary or _code_ok(o):
            result.append(o)
            continue
        permit, cad = _s(o.permit_number), _s(o.cadastral)
        if any(permit and permit == _s(r.permit_number)
               and not (cad and _s(r.cadastral) and cad != _s(r.cadastral)) for r in registered):
            continue
        if any(cad and cad == _s(r.cadastral)
               and not (permit and _s(r.permit_number) and permit != _s(r.permit_number))
               for r in registered):
            continue
        if o is donor and not (permit and _s(primary.permit_number) and permit != _s(primary.permit_number)):
            continue
        if (_s(o.category) or cad or permit or _s(o.code)
                or (_own_address(o) and (is_construction_site(o) or _s(o.oktmo)))):
            result.append(o)
    return result


def has_mixed_objects(ctx) -> bool:
    """Единственный код НВОС ещё не гарантирует, что в базе всего одна площадка."""
    return bool(coded_objects(ctx)) and any(not _code_ok(o) for o in document_objects(ctx))


def document_preview(ctx) -> dict:
    """Что сохранённая карточка предлагает документу на одну площадку."""
    p = site_profile(ctx)
    obj, address, issues = document_site(ctx)
    own = _s(getattr(obj, "address", ""))
    manual = _s(_extra(ctx).get("site_address"))
    source = p["address_source"]
    if address and address != p["address"]:
        source = "unverified"
    elif p["borrowed"] and source == SOURCE_OBJECT:
        source = "borrowed"
    if not address:
        issues.append("Заполните фактический адрес площадки.")
    if manual and not p["manual"] and manual != address:
        issues.append("Введённый текст не распознан как адрес площадки.")
    if (manual and own and manual.casefold() != own.casefold() and not issues
            and _extra(ctx).get("site_address_order") not in ADDRESS_ORDERS):
        issues.append("Проверьте адрес из разрешения. В ручной записи нет номера дома или участка.")
    return {"address": address, "source": source, "manual": manual,
            "object_address": own, "name": _s(getattr(obj, "name", "")),
            "code": p["code"], "codes": distinct_codes(ctx),
            "issues": list(dict.fromkeys(issues))}


def address_line(profile: dict, cadastral: bool = True, style: str = "title") -> str:
    """Строка адреса площадки для документа — одна из двух принятых форм:

    style="title" (титулы, разделы «Общие сведения»): «<адрес>, кадастровый
    номер: <номер>» (СР-ЗАЯВ И3; waste_inventory.object_address);
    style="passport" (паспорта, справки о составе): у стройплощадки —
    «строительная площадка «<наименование>», <адрес>, кадастровый номер
    <номер>» (СР-ПАСП № 7; waste_refdata.construction_site_address: ручной
    адрес с номером дома — без «строительная площадка …»); ручной адрес
    площадки (address_source "site") при объекте площадки без своего адреса —
    «<ручной адрес>, кадастровый номер <номер объекта>» (Х-213, волна ЗП-3:
    как construction_site_address для ручного адреса с номером дома и как
    паспорта e5ba85b при РНС с адресом рядом; титул той же базы печатает тот
    же номер); иначе адрес как есть — у действующего объекта со своим адресом
    ручной адрес площадки печатается без кадастрового номера, как в e5ba85b
    (номер участка объекта к другому, введённому вручную адресу не приписывается).

    cadastral=False — без кадастрового номера. Подставленный юридический адрес
    (profile["substituted"]) печатается как есть: кадастровый номер объекта к
    адресу организации не приписывается. Пусто — адреса нет.

    Строка — адрес ПЛОЩАДКИ (номер в ней — объекта площадки / объекта адреса),
    а не адрес произвольного объекта базы: документ о другом объекте (объект
    заявки НВОС без кода, objects[0] декларации) берёт object_address_line —
    там номер другого объекта не приписывается (ревью Х-213, волна ЗП-3)."""
    address = _s(profile.get("address"))
    if not address:
        return ""
    source = profile.get("address_source")
    # объект адреса: объект площадки или донор адреса (address_donor)
    obj = profile.get("address_object") or profile.get("object")
    construction = profile.get("address_construction", profile.get("construction"))
    cad = _s(profile.get("cadastral")) if cadastral else ""
    if style == "passport":
        own = _own_address(obj)
        if source in (SOURCE_OBJECT, SOURCE_SITE) and own and construction:
            target = obj if cadastral else SimpleNamespace(
                name=getattr(obj, "name", ""), oks_name=getattr(obj, "oks_name", ""),
                address=getattr(obj, "address", ""), cadastral="")
            # ручной адрес с номером дома — основа строки (без «строительная
            # площадка …»); адрес объекта — с наименованием стройплощадки
            full = construction_site_address(target, address if source == SOURCE_SITE else "")
            if full:
                return full
        if source == SOURCE_SITE and cad and not own and cad not in address:
            # Х-213: у объекта площадки своего адреса нет — ручной адрес площадки
            # и есть его адрес, кадастровый номер объекта к нему дописывается
            return f"{address}, кадастровый номер {cad}"
        return address
    if source in (SOURCE_OBJECT, SOURCE_SITE) and cad and cad not in address:
        return f"{address}, кадастровый номер: {cad}"
    return address


def object_address_line(ctx, ob=None, style: str = "passport", cadastral: bool = True) -> str:
    """Адрес места нахождения объекта ob для документа ОБ ЭТОМ объекте
    (декларация НВОС «Адрес объекта», заявка НВОС п. 1): свой адрес объекта
    (поле address) — как есть; иначе строка адреса площадки address_line(
    site_profile(ctx), style=style).

    Строка адреса площадки — адрес ПЛОЩАДКИ: кадастровый номер в ней — номер
    объекта площадки (Х-213) или объекта адреса (стройплощадка, в том числе
    донор адреса). Объекту ob он приписывается, только если это его номер: у
    ob есть кадастровый номер и в строке именно он; у ob номера нет — только
    если ob и есть объект площадки или объект адреса (номер площадки, как в
    паспорте). Иначе (ob — другой объект базы: объект заявки без кода рядом с
    объектом НВОС, objects[0] декларации без кода; у ob свой, другой номер) —
    строка без номера: номер участка другого объекта к адресу ob не
    приписывается (ревью Х-213, волна ЗП-3). cadastral=False — без номера
    всегда (п. 1 заявки печатает номер участка отдельной частью). ob=None —
    строка площадки как есть. Пусто — адреса нет."""
    own = getattr(ob, "address", "") if ob is not None else ""
    if own:
        return str(own)
    p = site_profile(ctx)
    line = address_line(p, cadastral=cadastral, style=style)
    if not cadastral or ob is None:
        return line
    bare = address_line(p, cadastral=False, style=style)
    if line == bare:
        return line
    ob_cad = _s(getattr(ob, "cadastral", ""))
    if ob_cad:
        return line if ob_cad in line and ob_cad not in bare else bare
    return line if (ob is p.get("object") or ob is p.get("address_object")) else bare
