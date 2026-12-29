"""Редакции формы декларации о плате за НВОС и коды строк итоговой части.

Зачем отдельный модуль: форма меняется по отчётному году, а печать должна
строго повторять коды строк конкретного бланка — иначе суммы попадают в чужие
строки (так было, когда итоговая часть печаталась по бланку 2021 г.).

Две редакции:

* ``"241"`` — Приказ Минприроды России от 10.12.2020 № 1043 в ред. Приказа
  от 29.04.2025 № 241 (действует с 01.09.2025; по ней сдаётся декларация за
  2025 год). Восемь видов платы (строки 021–028), итоговая часть 130–215.
* ``"182"`` — Приказ Минприроды России от 01.04.2026 № 182 (Минюст 02.06.2026
  № 86836; действует с 01.09.2026 по 01.09.2031, т.е. начиная с декларации
  за 2026 год). Добавлен девятый вид платы — искусственные грунты, признанные
  отходами (строка 029, Раздел 10); в итоговой части из-за этого сдвинулись
  строки по породам (139/140/141 вместо 140/141/142) и животноводству
  (142/143/144 вместо 143/144/145); в Разделе 4 исчезла графа Кп.

Источник кодов — текст Приложения 2 к каждому приказу (consultant.ru,
cons_doc_LAW_373329 и cons_doc_LAW_535822), таблица «Расчет суммы платы,
подлежащей внесению в бюджет» и лист «Номер Решения о зачете…».
"""
from __future__ import annotations

from dataclasses import dataclass, field



KIND_SECTIONS = {
    "air": ("Р1",), "png": ("Р2", "Р3"), "water": ("Р4",), "waste": ("Р5",),
    "tko": ("Р6",), "byprod": ("Р7",), "rock": ("Р8",), "livestock": ("Р9",),
    "soil": ("Р10",),
}



KIND_RU = {
    "air": "плата за выбросы",
    "png": "плата за выбросы ПНГ",
    "water": "плата за сбросы",
    "waste": "плата за размещение отходов производства",
    "tko": "плата за размещение ТКО",
    "byprod": "плата за размещение, в том числе складирование побочных "
              "продуктов производства, признанных отходами",
    "rock": "плата за размещение вскрышных и вмещающих горных пород, "
            "признанных отходами",
    "livestock": "плата за размещение побочных продуктов животноводства, "
                 "признанных отходами",
    "soil": "плата за размещение, в том числе складирование искусственных "
            "грунтов, признанных отходами",
}




KBK = {
    "air": "04811201010016000120",
    "png": "04811201070016000120",
    "water": "04811201030016000120",
    "waste": "04811201041016000120",
    "tko": "04811201042016000120",



    "byprod": "", "rock": "", "livestock": "", "soil": "",
}


@dataclass(frozen=True)
class Edition:
    key: str
    npa: str
    header: str
    kinds: tuple


    blocks: dict = field(default_factory=dict)


    five: tuple = ("air", "png", "water", "waste", "tko")
    section4_has_kp: bool = True
    section5_kpo_name: str = "Кпо"
    has_section10: bool = False
    title_has_msp: bool = False

    def kind_index(self, kind: str) -> int:
        """Порядковый номер вида платы (1..N) — последняя цифра кодов
        151–159, 161–169, 171–179, 201–209."""
        return self.kinds.index(kind) + 1








_SUB_BYPROD = (
    ("norm", "плата за размещение побочных продуктов производства, признанных "
             "отходами, в срок, не превышающий 11 месяцев с даты образования "
             "таких продуктов"),
    ("over", "плата за размещение побочных продуктов производства, признанных "
             "отходами, в срок, превышающий 11 месяцев с даты образования "
             "таких продуктов"),
)
_SUB_ROCK = (
    ("norm", "плата за размещение в пределах установленного лимита на их "
             "размещение"),
    ("over", "плата за размещение сверх установленного лимита на их размещение"),
)
_SUB_SOIL = (
    ("norm", "плата за размещение искусственных грунтов, признанных отходами, "
             "в срок, не превышающий 11 месяцев (или иной срок) с даты "
             "образования таких грунтов, в пределах установленных лимитов"),
    ("over", "плата за размещение искусственных грунтов, признанных отходами, "
             "в срок, не превышающий 11 месяцев (или иной срок) с даты "
             "образования таких грунтов, в отсутствие установленных лимитов"),
)

EDITIONS = {
    "241": Edition(
        key="241",
        npa="Приказ Минприроды России от 10.12.2020 № 1043 (в ред. Приказа "
            "от 29.04.2025 № 241)",
        header="Приложение 2 к приказу Минприроды России от 10.12.2020 № 1043 "
               "(в ред. Приказа Минприроды России от 29.04.2025 № 241)",
        kinds=("air", "png", "water", "waste", "tko", "byprod", "rock",
               "livestock"),
        blocks={
            "byprod": ("130", "131", "132", (("133", _SUB_BYPROD[0]),
                                             ("134", _SUB_BYPROD[1]))),
            "rock": ("136", "137", "140", (("141", _SUB_ROCK[0]),
                                           ("142", _SUB_ROCK[1]))),
            "livestock": ("143", "144", "145", ()),
        },
    ),
    "182": Edition(
        key="182",
        npa="Приказ Минприроды России от 01.04.2026 № 182",
        header="Приложение № 2 к приказу Минприроды России от 01.04.2026 № 182",
        kinds=("air", "png", "water", "waste", "tko", "byprod", "rock",
               "livestock", "soil"),
        blocks={
            "byprod": ("130", "131", "132", (("133", _SUB_BYPROD[0]),
                                             ("134", _SUB_BYPROD[1]))),
            "rock": ("136", "137", "139", (("140", _SUB_ROCK[0]),
                                           ("141", _SUB_ROCK[1]))),
            "livestock": ("142", "143", "144", ()),
            "soil": ("145", "146", "147", (("148", _SUB_SOIL[0]),
                                           ("149", _SUB_SOIL[1]))),
        },
        section4_has_kp=False,
        section5_kpo_name="Кло",
        has_section10=True,
        title_has_msp=True,
    ),
}


def edition_for_year(year) -> Edition:
    """Редакция формы по отчётному году.

    Декларация подаётся до 10 марта следующего года, поэтому за 2025 год она
    сдаётся по ред. № 241 (действует с 01.09.2025), а за 2026 и далее — по
    № 182 (с 01.09.2026). Без года печатаем действующую на сегодня форму
    № 182 — она же останется верной для всех будущих периодов."""
    try:
        y = int(year or 0)
    except (TypeError, ValueError):
        y = 0
    if 0 < y <= 2025:
        return EDITIONS["241"]
    return EDITIONS["182"]








_ROSPR_CACHE: dict = {"mtime": None, "by_subject": {}, "bodies": []}


def rospr_bodies() -> list[dict]:
    """Список ТО РПН из data/rospr_bodies.json (перечитывается по mtime)."""
    from ecodoc.core.refdata import DATA_DIR
    import json as _json
    path = DATA_DIR / "rospr_bodies.json"
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return []
    if _ROSPR_CACHE["mtime"] != mtime:
        try:
            with path.open(encoding="utf-8") as f:
                bodies = _json.load(f).get("bodies") or []
        except (OSError, ValueError):
            return _ROSPR_CACHE["bodies"]
        _ROSPR_CACHE["bodies"] = bodies
        _ROSPR_CACHE["by_subject"] = {str(s).zfill(2): b for b in bodies
                                      for s in (b.get("subjects") or [])}
        _ROSPR_CACHE["mtime"] = mtime
    return _ROSPR_CACHE["bodies"]


def rospr_body(subject_code: str) -> dict:
    """Запись ТО РПН по коду субъекта РФ («78») или {}."""
    rospr_bodies()
    s = str(subject_code or "").strip()
    return _ROSPR_CACHE["by_subject"].get(s.zfill(2)[:2] if s.isdigit() else s, {})


def _subject_from(region_code: str = "", oktmo: str = "", nvos_code: str = "",
                  address: str = "") -> str:
    """Код субъекта РФ по любому из признаков: код объекта НВОС («40-0178-…» —
    первые цифры = префикс ОКТМО), ОКТМО (префикс с учётом 118/718/719),
    код региона (субъект или префикс — по таблице переводов), адрес."""
    from ecodoc.parsers import oktmo as _okt
    code = str(nvos_code or "").strip()
    if "-" in code:
        pref = code.split("-")[0].strip()
        if pref.isdigit():
            subj = _okt.subject_of_prefix(pref.zfill(2))
            if subj:
                return subj
    okt = str(oktmo or "").strip()
    if okt.isdigit() and len(okt) >= 8:
        subj = _okt.subject_of_prefix(_okt.prefix_of_oktmo(okt))
        if subj:
            return subj
    rc = str(region_code or "").strip()
    if rc and "-" in rc:
        return _subject_from(nvos_code=rc, address=address)
    if rc.isdigit():


        rc = rc.zfill(2)[:2]



        if rc in _okt.OKTMO_PREFIX_TO_SUBJECT and rc not in ("78", "47", "50", "77"):
            return _okt.OKTMO_PREFIX_TO_SUBJECT[rc]
        return rc
    if address:
        try:
            res = _okt.resolve(address)
        except Exception:
            res = {}
        if res.get("subject"):
            return res["subject"]
    return ""


def rosprirodnadzor_for(region_code: str = "", oktmo: str = "", nvos_code: str = "",
                        address: str = "", full: bool = True) -> str:
    """Наименование ТО РПН для титула декларации по любому признаку региона:
    коду субъекта / префиксу ОКТМО, ОКТМО, коду объекта НВОС или адресу.
    full=True — «… Федеральной службы по надзору в сфере природопользования»."""
    subj = _subject_from(region_code, oktmo, nvos_code, address)
    body = rospr_body(subj) if subj else {}
    if not body:
        return ""
    return str(body.get("full" if full else "name") or body.get("name") or "")



ROSPRIRODNADZOR = {s: rosprirodnadzor_for(s) for s in ("78", "47", "77", "50")}
