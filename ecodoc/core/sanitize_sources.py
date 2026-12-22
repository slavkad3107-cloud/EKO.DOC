"""Санитар источников выбросов (extra.emission_sources).

На реальной базе (заказчик «Альфа») в перечне ИЗАВ набралось 352 записи из
93 файлов при ~10 настоящих источниках: двери эвакуационных выходов из тома
пожарной безопасности, источники шума «ИШ-11» из акустического расчёта,
вентсистемы из ИОС, вещества, записанные как источники, и дубли одного
номера («6501» / «№6501»). ИИ читает любую таблицу с колонками «№» и
«наименование» как перечень источников — здесь отсев и слияние дублей.

Как и у веществ/отходов: отклонённое не пропадает, а уходит в отчёт приёма
и в отчёт очистки с понятной причиной.

Проверка на объектах (19.09.2026, объект В — школа): 89 «источников» при четырёх
настоящих — 74 источника ШУМА из книги 2 ООС («Точечный ИШ», техника 001–039
без веществ) и 11 источников эксплуатации школы вперемешку со стройкой; г/с
из сводной таблицы ООС легли в массу т/год (плата 23,51 руб.). Отсюда:
  * источник без единого вещества в перечень ИЗАВ не идёт;
  * том «Защита от шума» / акустический расчёт отсекается целиком;
  * у источника хранится стадия (строительство / эксплуатация), отчётность
    стройплощадки берёт строительство — стадии не смешиваются;
  * коды веществ источника приводятся к четырём знакам, имена — по перечню,
    дубли внутри источника сливаются;
  * масса вещества (т/год) в ctx.pollutants = Σ т/год по источникам отчётной
    стадии; сводное значение сверяется с суммой (> 5 % — сомнение с обоими
    числами), а похожее на г/с в массу не пишется (rebuild_air_masses).
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from ecodoc.core.sanitize import (Verdict, check_substance, codes_for_name,
                                  norm_code, norm_name)

STAGE_BUILD = "строительство"
STAGE_OPER = "эксплуатация"
STAGE_ALL = "*"

# слова, по которым строка — точно не источник выброса в атмосферу
_NOT_SOURCE_WORDS = (
    "дверь", "эвакуац", "шум", "иш-", "иш1", "иш2", "иш3", "источник шума",
    "лифт", "подпор", "дымоудален", "противодымн", "пожар",
    "светильник", "розетк", "кабель", "освещение",
    "регистратор", "лестница", "время выхода",
    "точка отбора", "контрольная точка", "расчётная точка", "расчетная точка",
)
# «мягкие» признаки: строки тома ПБ («Этаж 1», «Секция 2») и физические
# факторы из раздела ООС (объект Б — школа: № 2 «Инфразвук», № 3
# «ЭМИ», № 4 «Вибрация» — с веществами NaOH/HCl/Cl₂!). Но «Окрасочная
# секция» с 2752 г/с и «Вибрационный грохот» с 2908 г/с (карьеры, ДСУ, АБЗ)
# — настоящие ИЗАВ (ревью Opus, В4): такие слова отбрасывают запись только
# без номера ИЗАВ 0001–9999 или без веществ с г/с
_SOFT_NOT_SOURCE_WORDS = ("этаж", "секция", "инфразвук", "электромагнит",
                          "ионизир", "радиац")
# «ЭМИ» целым словом (подстрокой ловит «эмиссию» и «химию»)
_PHYS_WORD = re.compile(r"(?<![а-яa-z0-9])эми(?![а-яa-z])")
# «вибрация» целым словом: «Вибрационный грохот» / «вибросито» — оборудование
_VIBRATION_WORD = re.compile(r"(?<![а-яa-z0-9])вибрац(ия|ии|ию|ией|иях)?(?![а-яa-z])")

# латинские двойники кириллицы: OCR и копипаст из PDF мешают алфавиты
# («ИЗAВ» с латинской A, «источникa»), из-за чего словесные правила и
# префиксы номеров не срабатывали — приводим к кириллице перед сравнением
_HOMOGLYPHS = str.maketrans({
    "A": "А", "B": "В", "C": "С", "E": "Е", "H": "Н", "K": "К", "M": "М",
    "O": "О", "P": "Р", "T": "Т", "X": "Х", "Y": "У",
    "a": "а", "c": "с", "e": "е", "o": "о", "p": "р", "x": "х", "y": "у",
})


def _cyr(text: str) -> str:
    """Латинские двойники → кириллица (для словесных проверок и префиксов)."""
    return str(text or "").translate(_HOMOGLYPHS)


# «ИШ» целым словом: «Точечный ИШ», «ИШ 5», «ИШ-21», «ИШ1» — источник шума.
# Подстрокой искать нельзя («пишущая», «камыш»), поэтому границы слова.
_NOISE_WORD = re.compile(r"(?<![а-яa-z0-9])иш(?![а-яa-z])")
# Признаки тома, в котором источников выбросов нет вовсе: книга «Защита от
# шума» раздела ООС, акустический расчёт. В ИМЕНИ файла ищем фразу («книга 2
# Защита от шума.pdf»); ТИП документа от модели проверяем целиком: ответ
# «Раздел ООС (атмосфера, шумовое воздействие, отходы)» — это раздел ООС, и
# подстрока «шумов» в нём отбрасывала ВСЕ источники (ревью Opus, В3).
_NOISE_NAME_RX = re.compile(
    r"защит\w+ от шума|акустическ|расчет\w* (уровн\w+ )?шума|уровн\w+ шума")
_NOISE_TYPE_RX = re.compile(
    r"^(?:(?:том|книга|раздел|часть|подраздел)\s*[\d.]*\s*)*[«\"']?\s*"
    r"(?:мероприяти\w+ по )?(?:защит\w+ от шума|акустическ\w+ расчет|"
    r"расчет\w* (?:уровн\w+ )?шума|оценк\w+ шумов\w+ воздействи\w*|"
    r"шумов\w+ воздействи\w*|уровн\w+ шума)")
_OOS_TYPE_RX = re.compile(r"(?<![а-я])(пм)?оос(?![а-я])|охран\w+ окружающ|атмосфер|"
                          r"выброс|отход")


def is_noise_document(docname="", doc_type="") -> bool:
    """Том «Защита от шума» / акустический расчёт — ИЗАВ из него не берём.

    docname — имя файла (фраза ищется в имени), doc_type — тип документа,
    который вернула модель: он должен быть «защитой от шума» / «акустическим
    расчётом» ЦЕЛИКОМ, а не упоминать шум среди прочего."""
    name = _cyr(str(docname or "")).lower().replace("ё", "е")
    if name and _NOISE_NAME_RX.search(name):
        return True
    kind = _cyr(str(doc_type or "")).lower().replace("ё", "е").strip()
    if kind and _NOISE_TYPE_RX.search(kind) and not _OOS_TYPE_RX.search(kind):
        return True
    return False


def _real_pollutants(pollutants) -> list:
    """Вещества источника, у которых есть хоть что-то: код или наименование."""
    return [p for p in (pollutants or []) if isinstance(p, dict)
            and (str(p.get("code") or "").strip() or str(p.get("name") or "").strip())]


def _has_g_s(pollutants) -> bool:
    """Есть ли у источника хоть одно вещество с мощностью выброса г/с > 0."""
    for p in _real_pollutants(pollutants):
        g = _dec(p.get("g_s"))
        if g is not None and g > 0:
            return True
    return False


def number_kind(number) -> str:
    """Тип ИЗАВ по номеру: 0001–5999 — организованные, 6001–9999 —
    неорганизованные (нумерация по Порядку инвентаризации, приказ № 871).
    Пусто — номер не четырёхзначный или вне диапазонов."""
    s = str(number or "").strip()
    if not (s.isdigit() and len(s) == 4):
        return ""
    n = int(s)
    if 1 <= n <= 5999:
        return "организованный"
    if 6001 <= n <= 9999:
        return "неорганизованный"
    return ""


def number_problem(number, kind="") -> str:
    """Что не так с номером ИЗАВ (пусто — всё в порядке)."""
    s = str(number or "").strip()
    if not s or not s.isdigit():
        return ""          # «В3», «П1» — обозначения вентсистем, не спорим
    if len(s) != 4:
        return (f"номер ИЗАВ «{s}» не четырёхзначный: организованные источники "
                f"нумеруются 0001–5999, неорганизованные — 6001–9999")
    by_num = number_kind(s)
    if not by_num:
        return (f"номер ИЗАВ «{s}» вне диапазонов 0001–5999 (организованные) "
                f"и 6001–9999 (неорганизованные)")
    k = str(kind or "").lower()
    given = ("неорганизованный" if "неорг" in k
             else "организованный" if "орг" in k else "")
    if given and given != by_num:
        return (f"источник №{s} записан как «{given}», а по номеру он "
                f"{by_num} (0001–5999 — организованные, 6001–9999 — "
                f"неорганизованные)")
    return ""
_PERIOD_WORDS = {
    "январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август",
    "сентябрь", "октябрь", "ноябрь", "декабрь", "итого", "всего", "год",
    "i квартал", "ii квартал", "iii квартал", "iv квартал",
}


def split_source_number(value) -> tuple[str, str]:
    """(номер ИЗАВ, подномер) из графы номера.

    «6001 (движение техники)», «6001 — сварочные работы» — это не отдельный
    ИЗАВ, а источник выделения ВНУТРИ № 6001 (объект Б: раздел ООС
    расписывает площадку 6001 по видам работ): номер «6001», подномер
    «движение техники». У обычного номера подномер пуст.

    «Участок №1», «Система П4/В3 от бассейна» в графе номера — не номер, а
    фраза (ИИ положил в графу название участка расчёта): цифры из фразы не
    выдираются, номер пустой — иначе «Участок №1» становился ИЗАВ № 1."""
    s = _cyr(str(value or "").strip())
    if s.endswith(".0"):
        s = s[:-2]
    # «№ 6501», «#6501», «ИЗА 6503», «ИЗАВ-6503», «ист. 6505», «источник 6505»,
    # «№ ИЗАВ 1» — префиксы бывают ВЛОЖЕННЫМИ, поэтому (…)+ а не одно
    # срезание; длинное «источник(а)» — раньше короткого «ист», иначе
    # альтернация откусывает «ист» от «источника» и оставляет «очника»
    s = re.sub(r"^(?:(?:№|#|n|источника?|изав?|ист\.?|source)[\s.\-№]*)+", "",
               s, flags=re.I).strip()
    # «001.01.6501» — площадка.цех.источник из «Эколога»: номер — последний блок
    m = re.fullmatch(r"\d{1,3}\.\d{1,3}\.(\d{1,6})", s)
    if m:
        s = m.group(1)
    # слово вместо номера («источника», «ИЗА») — номера нет
    if s and not re.search(r"\d", s):
        return "", ""
    # «6001 (движение техники)», «6001 — сварочные работы»: номер + подномер;
    # пометка типа («0001 (организованный)», «6001 (неорг.)») — не подномер
    m = re.fullmatch(r"(\d{1,6})\s*(?:[\(\[]\s*([^\)\]]+?)\s*[\)\]]"
                     r"|[-–—:;,]\s*(\S.*))", s)
    if m:
        note = (m.group(2) or m.group(3) or "").strip()
        # стадия в скобках («6001 (строительство)», «6001 (период
        # эксплуатации)») — не подномер, а стадия записи: см. stage_in_number
        if re.search(r"[а-яa-z]{3,}", note, flags=re.I) and \
                not re.search(r"орг|точечн|площадн|линейн|вариант|изав|источник",
                              note, flags=re.I) and not _STAGE_NOTE_RX.search(note):
            return m.group(1), note
        if m.group(2) is not None:          # «0001 (организованный)» → 0001
            return m.group(1), ""
    # фраза в графе номера («Участок №1», «Система П4/В3 от бассейна»): слово
    # из трёх и более букв — это не номер; короткие «В3», «П1», «ДП3.1»
    # (обозначения вентсистем) и «ИШ-21» (его отсеет check_source) остаются
    if re.search(r"[а-яa-z]{3,}", s, flags=re.I):
        return "", ""
    return s, ""


# пометка стадии в графе номера: «6001 (строительство)», «6001 (период
# эксплуатации)», «6001 — демонтаж», «6001 (реконструкция)»
_STAGE_NOTE_RX = re.compile(r"строит|эксплуат|период|демонт|реконстр", re.I)


def stage_in_number(value) -> str:
    """Стадия из пометки в графе номера («6001 (строительство)» →
    «строительство»); пусто — пометки нет или она не о стадии."""
    s = _cyr(str(value or "").strip())
    m = re.search(r"\d\s*(?:[\(\[]\s*([^\)\]]+?)\s*[\)\]]|[-–—:;,]\s*(\S.*))$", s)
    if not m:
        return ""
    note = (m.group(1) or m.group(2) or "").strip()
    return norm_stage(note) if _STAGE_NOTE_RX.search(note) else ""


def norm_source_number(value) -> str:
    """Номер ИЗАВ к единому виду: «№6501», «6501.0» → «6501»; «0001» остаётся.

    Ведущие нули — часть номера организованного источника, их не трогаем;
    убираем только «№», «#», пробелы и хвост «.0» от чисел из Excel.
    Подномер («6001 (движение техники)») отбрасывается — см.
    split_source_number; фраза вместо номера даёт пустой номер."""
    return split_source_number(value)[0]


def has_digits(number) -> bool:
    """Есть ли в номере хоть одна цифра (ИЗАВ без цифрового номера в
    инвентаризацию не идёт: каждый источник нумеруется 0001…, 6001…)."""
    return bool(re.search(r"\d", str(number or "")))


def number_is_phrase(value) -> bool:
    """В графе номера — фраза с цифрами («Участок №1»), а не номер."""
    raw = str(value or "").strip()
    return bool(raw) and has_digits(raw) and not norm_source_number(raw)


# Строительная техника и автомобили — ИСТОЧНИКИ ВЫДЕЛЕНИЯ внутри
# неорганизованного ИЗАВ площадки (6001 «Строительная площадка», 6501
# «Строительная техника»), а не ИЗАВ. Раздел ООС расписывает их в таблицах
# «источники выделения» с номерами 0001–0017 (объект Б: «Бульдозер
# Komatsu D39-22», «Автокран КС-65719-1К», «Виброплита»…) и «Автомобиль №1»
# (объект А) — ИИ принимал их за организованные ИЗАВ. Правило действует,
# когда наименование НАЧИНАЕТСЯ с марки техники и номер не из диапазона
# неорганизованных 6001–9999: «6501 Строительная техника», «Работа
# автотехники», «0003 Бокс ремонта экскаваторов» (цех) — ИЗАВ, остаются.
# «бетоносмесител(ь|и)» — машина, «бетоносмесительн(ый узел)» — установка
# завода ЖБИ (организованный ИЗАВ), её не трогаем. Каждая основа закрыта
# границей слова (ревью пачки 4): «Тракторный цех», «Экскаваторный участок»,
# «Грейдерная», «Самосвальная эстакада», «Бульдозерная стоянка», «Кран-балка»,
# «Катки прокатного стана» — цеха и оборудование заводов/АТП, не техника.
# Пачка 6 (G): марка с уточнением впереди («Мини-экскаватор Kubota»,
# «Самоходный виброкаток ДУ-85»), составная через дефис («Экскаватор-
# погрузчик John Deere»), автовышка, поливомоечная машина — тоже техника
# (таблицы техники ПОС/ООС объектов А, Б, В). Дефис
# после основы допускается: «Кран-балка» отсекает _SHOP_CRANE_RX раньше.
_ENDINGS = r"(?:ы|а|ов|ом|ами|и|я|ей|ем)?(?![а-я])"
_MACHINE_PREFIX = r"(?:(?:мини|самоходн\w*|гусеничн\w*|колесн\w*)[\s\-]+)?"
_MACHINE_RX = re.compile(
    r"^(?:\d+[\s.)\-]*)?" + _MACHINE_PREFIX + r"(?:"
    r"(?:бульдозер|экскаватор|автокран|кран|(?:авто)?бетононасос|погрузчик|"
    r"(?:авто)?самосвал|асфальтоукладчик|трактор|(?:авто)?грейдер|автовышк|"
    r"автогидроподъемник)" + _ENDINGS + r"|"
    r"виброкат(?:ок|ки|ка|ком|ками)(?![а-я])|"
    r"поливомоечн\w*\s+машин\w*|"
    r"(?:авто)?бетоносмесител(?:ь|и|я|ей|ем)(?![а-я])|"
    r"виброплит(?:а|ы|ой|ами)(?![а-я])|"
    r"бурильн(?:о-крановая|ая|ые|ый|ой)(?![а-я])|"
    # каток/катки — только дорожный: «Каток ДУ-47», «Каток дорожный»,
    # «Каток Bomag»; «Катки прокатного стана» — валки стана
    r"кат(?:ок|ки)(?![а-я])(?=\s*$|\s+(?:дорожн|вибрац|асфальт|грунтов|пневм|"
    r"гладк|статич|комбинир|тандем|двухвальц|самоходн|[a-z]|ду[\s\-]?\d|[а-я]{1,3}[\s\-]?\d))|"
    r"щ[её]тк(?:а|и|ой|ами)(?![а-я])|"
    r"автомобил[ьия]?\s*(?:№|n|#)?\s*\d"
    r")")
# цеховые краны — не техника площадки (кран-балка, мостовой, козловой)
_SHOP_CRANE_RX = re.compile(r"^(?:\d+[\s.)\-]*)?кран[\s\-]*(?:балк|мостов|козлов|электр|подвесн)")
# «Автомобиль №1» — источник выделения из приложения к ООС (объект А)
_CAR_N_RX = re.compile(r"^(?:\d+[\s.)\-]*)?автомобил[ьия]?\s*(?:№|n|#)?\s*\d")


def machine_name(name) -> str:
    """Марка техники, с которой начинается наименование (пусто — не техника)."""
    low = norm_name(_cyr(str(name or "")))
    if _SHOP_CRANE_RX.search(low):
        return ""
    m = _MACHINE_RX.search(low)
    return m.group(0).strip() if m else ""


def _is_substance_code(num: str) -> bool:
    """Похож ли «номер источника» на код вещества из перечня (0301, 2732…).

    Номера организованных ИЗАВ 0001–0999 с кодами веществ не пересекаются
    (коды веществ начинаются с 01xx и выше), 6xxx — неорганизованные, тоже
    не коды; поэтому совпадение с перечнем — надёжный признак."""
    from ecodoc.core.refdata import official_air
    code = norm_code(num)
    if not code or code.startswith("00") or code.startswith("6"):
        return False
    return code in official_air()


def effective_number(number, name) -> str:
    """Номер записи с учётом «имени-как-номера».

    «Автокран КС-55713» в графе номера при том же наименовании — это не
    номер, а продублированное имя: номера у записи нет. Используется и
    проверкой, и слиянием дублей — иначе они расходились."""
    num = norm_source_number(number)
    nm = str(name or "").strip()
    if num and nm and norm_name(_cyr(num)) == norm_name(_cyr(nm)):
        return ""
    return num


def check_source(number, name, pollutants=None, kind="", doc_has_table: bool = False) -> Verdict:
    """Пускать ли запись в перечень источников выбросов.

    doc_has_table — запись от ИИ, а перечень ИЗАВ её документа уже известен
    из таблицы УПРЗА (parsers/oos_air_tables): техника тогда не ИЗАВ при
    ЛЮБОМ номере, включая 6001–9999 (пачка 6, зона G: объект Б — ИИ
    дал автокранам и экскаваторам номера 6002–6010, и исключение пачки 4
    для неорганизованных их пропускало). Для text-записей и документов без
    таблиц (инвентаризация карьера/АТП, ПЭК) правило пачки 4 не меняется."""
    num = effective_number(number, name)
    nm = str(name or "").strip()
    v = Verdict(code=num)
    if not num and not nm:
        return Verdict(ok=False, reason="пустая запись: нет ни номера, ни наименования")
    low = norm_name(_cyr(nm))
    # слова-признаки ищем и в номере: акустика пишет «ИШ-21», ПБ — «Этаж 1,
    # Зона эвакуации 7», а ИИ кладёт это в графу номера
    raw_num = norm_name(_cyr(str(number or "")))
    hit = next((w for w in _NOT_SOURCE_WORDS if w in low or w in raw_num), "")
    if not hit and (_NOISE_WORD.search(low) or _NOISE_WORD.search(raw_num)):
        hit = "ИШ"                       # «Точечный ИШ» — источник шума
    if hit:
        return Verdict(ok=False, code=num,
                       reason=f"это не источник выбросов («{hit}» в записи) — "
                              f"строка из тома ПБ/ИОС/акустики попала в перечень ИЗАВ")
    # «мягкие» признаки (этаж, секция, физические факторы): настоящий ИЗАВ с
    # номером 0001–9999 и веществами с г/с остаётся («Вибрационный грохот»,
    # «Окрасочная секция»); без номера или без г/с — это не источник
    soft = next((w for w in _SOFT_NOT_SOURCE_WORDS if w in low or w in raw_num), "")
    if not soft and (_PHYS_WORD.search(low) or _PHYS_WORD.search(raw_num)):
        soft = "ЭМИ"                     # электромагнитное излучение — не ИЗАВ
    if not soft and (_VIBRATION_WORD.search(low) or _VIBRATION_WORD.search(raw_num)):
        soft = "вибрация"
    if soft and not (number_kind(num) and _has_g_s(pollutants)):
        return Verdict(ok=False, code=num,
                       reason=f"это не источник выбросов («{soft}» в записи, "
                              f"{'нет номера ИЗАВ 0001–9999' if not number_kind(num) else 'нет веществ с г/с'}) — "
                              f"строка тома ПБ или физический фактор из ООС попала в перечень ИЗАВ")
    # техника и автомобили с номером ОРГАНИЗОВАННОГО источника (0001–5999:
    # объект Б, таблица «источники выделения» 0001–0017) или
    # «Автомобиль №N» (объект А, приложение 3) — источники выделения
    # внутри неорганизованного ИЗАВ площадки, а не ИЗАВ. Короткий или пустой
    # номер у техники не повод для отказа (ревью пачки 4): у карьера
    # «1 Экскаватор ЭКГ-5 (добыча)», «2 Автосамосвалы» — настоящие
    # неорганизованные ИЗАВ с пользовательской нумерацией — остаются с
    # сомнением, решение за экологом
    machine = machine_name(nm)
    machine_kind = number_kind(num)
    if machine and doc_has_table:
        return Verdict(ok=False, code=num,
                       reason=f"техника — источник выделения, не ИЗАВ: «{nm[:40]}»"
                              + (f" с номером «{num}»" if num else " без номера")
                              + " — перечень ИЗАВ документа взят из таблицы УПРЗА "
                                "«Параметры источников выбросов», техники в нём нет; "
                                "её выбросы учтены в ИЗАВ площадки (6001–9999)")
    if machine and (machine_kind == "организованный" or _CAR_N_RX.search(low)):
        return Verdict(ok=False, code=num,
                       reason=f"техника — источник выделения, не ИЗАВ (входит в "
                              f"неорганизованный источник площадки): «{nm[:40]}»"
                              + (f" с номером «{num}»" if num else " без номера")
                              + " — выбросы техники учитываются в ИЗАВ 6001–9999 "
                                "(«Строительная площадка», «Строительная техника»)")
    machine_suspect = ""
    if machine and machine_kind != "неорганизованный":
        machine_suspect = (f"«{nm[:40]}» — техника"
                           + (f" с номером «{num}»" if num else " без номера")
                           + ": если это источник выделения внутри площадки "
                             "(стройка) — удалите запись, выбросы техники учтены в "
                             "ИЗАВ 6001–9999; если это ИЗАВ карьера/АТП — "
                             "пронумеруйте его 6001…")
    # наименование — это вещество: таблицу веществ прочитали как источники
    # (у такой «записи» либо нет веществ, либо одно — оно само)
    if nm and len(pollutants or []) <= 1 and codes_for_name(nm):
        return Verdict(ok=False, code=num,
                       reason=f"«{nm[:40]}» — загрязняющее вещество, а не источник; "
                              f"таблица веществ принята за перечень источников")
    # номер — код вещества из официального перечня (0301, 0337, 2732…), а
    # «веществ» одно: это строка таблицы веществ объекта, не ИЗАВ
    if num and len(pollutants or []) <= 1 and _is_substance_code(num):
        return Verdict(ok=False, code=num,
                       reason=f"номер «{num}» — код загрязняющего вещества, а не "
                              f"источника; таблица веществ принята за перечень ИЗАВ")
    # месяц/квартал/год вместо источника — помесячная таблица выбросов из ООС
    if low in _PERIOD_WORDS or re.fullmatch(r"(\d\s*кв(артал)?\.?|20\d\d(\s*г\.?)?)", low):
        return Verdict(ok=False, code=num,
                       reason=f"«{nm[:30]}» — период, а не источник: помесячная "
                              f"таблица выбросов прочитана как перечень ИЗАВ")
    if not num and not (pollutants or []):
        # ни номера, ни веществ — одно название из какой-то таблицы тома;
        # источником это не станет, данных не добавит
        return Verdict(ok=False, code="",
                       reason="нет ни номера ИЗАВ, ни веществ — строка из "
                              "текста тома, а не источник выбросов")
    if not _real_pollutants(pollutants):
        if number_kind(num):
            # настоящий номер ИЗАВ (6503 «Сварочный пост»), а вещества — в
            # соседней таблице ООС (объект А, топ-15 № 7): запись остаётся,
            # вещества доливаются через pollutants_air[].source_number
            return Verdict(ok=True, code=num, suspect=True,
                           reason=f"у ИЗАВ №{num} не указаны вещества — "
                                  "дозаполните по таблице «источник — вещество — "
                                  "г/с — т» раздела ООС/инвентаризации")
        # номер есть, веществ нет: техника из акустического расчёта и ПОС
        # («002 Бульдозер», «001 Fundex 2800»), строки таблиц вентиляции.
        # ИЗАВ без выбросов не бывает — запись остаётся в отчёте приёма
        return Verdict(ok=False, code=num,
                       reason="у записи нет ни одного загрязняющего вещества — "
                              "это техника/оборудование из таблицы тома (шум, "
                              "ПОС, вентиляция), а не источник выбросов")
    if machine_suspect:
        return Verdict(ok=True, code=num, suspect=True, reason=machine_suspect)
    if not num:
        if number_is_phrase(number):
            return Verdict(ok=True, code="", suspect=True,
                           reason=f"в графе номера — «{str(number).strip()[:40]}», это "
                                  "не номер ИЗАВ: номер оставлен пустым, в "
                                  "инвентаризацию источник не идёт, пока не "
                                  "пронумерован (0001…, 6001…)")
        return Verdict(ok=True, code="", suspect=True,
                       reason="у источника нет номера — в НДВ/инвентаризации "
                              "каждый ИЗАВ нумеруется (0001…, 6001…); без номера "
                              "источник в перечень инвентаризации не идёт")
    bad_num = number_problem(num, kind)
    if bad_num:
        return Verdict(ok=True, code=num, suspect=True, reason=bad_num)
    return v


def _pkey(p: dict) -> str:
    return norm_code(p.get("code")) or norm_name(p.get("name"))


def _dec(value) -> Decimal | None:
    if value in (None, ""):
        return None
    text = str(value).replace(",", ".").replace(" ", "").replace("\u00a0", "")
    try:
        d = Decimal(text)
    except (InvalidOperation, ValueError):
        return None
    return d if d.is_finite() else None


def _official_name(code: str) -> str:
    if not code:
        return ""
    try:
        from ecodoc.core.refdata import official_air
        return str(official_air().get(code) or "")
    except Exception:                       # справочник необязателен
        return ""


_UNIT_KEYS = ("g_s", "t_year")


def normalize_pollutants(pollutants) -> tuple[list, list]:
    """Вещества одного источника к единому виду. Возвращает (перечень, заметки).

    «301» → «0301» (иначе в инвентаризации одно вещество двоится строками
    «301» и «0301»), наименование — по официальному перечню, если код в нём
    есть; группы суммации и названия работ отсеиваются тем же санитаром, что
    и перечень веществ; дубль кода внутри источника сливается в одну строку
    (недостающие г/с и т/год доливаются)."""
    out: list = []
    notes: list = []
    by: dict = {}
    for p in pollutants or []:
        if not isinstance(p, dict):
            continue
        raw = str(p.get("code") or "").strip()
        nm = str(p.get("name") or "").strip()
        if not raw and not nm:
            continue
        v = check_substance(raw, nm, "air")
        if not v.ok:
            notes.append(f"{raw} {nm}".strip() + f": {v.reason}")
            continue
        code = v.code or ""
        q = dict(p)
        q["code"] = code
        q["name"] = _official_name(code) or nm
        key = code or norm_name(nm)
        first = by.get(key)
        if first is not None:
            for k in _UNIT_KEYS:
                if first.get(k) in (None, "") and q.get(k) not in (None, ""):
                    first[k] = q[k]
            notes.append(f"{code or nm}: дубль вещества внутри источника слит")
            continue
        by[key] = q
        out.append(q)
    # устаревший код группы «0401 Углеводороды предельные» с теми же г/с и
    # т/год, что у керосина 2732 (или другого вещества) — та же строка расчёта,
    # прочитанная дважды (объект А: 0401 = 2732 = 0,0390383 / 0,228367)
    for q in [x for x in out if x.get("code") in LEGACY_GROUP_CODES]:
        twin = next((x for x in out if x is not q and x.get("code") not in LEGACY_GROUP_CODES
                     and same_values(x, q)), None)
        if twin is not None:
            out.remove(q)
            notes.append(f"{q['code']}: дубль {twin['code']} {twin.get('name', '')} с теми "
                         f"же г/с и т/год — устаревший код группы снят")
    return out, notes


# коды групп из старых томов ПДВ, которые дублируют конкретное вещество
LEGACY_GROUP_CODES = frozenset({"0401"})


def same_values(a: dict, b: dict) -> bool:
    """У двух строк совпадают непустые г/с и т/год (хотя бы одна единица есть)."""
    got = False
    for k in _UNIT_KEYS:
        x, y = _dec(a.get(k)), _dec(b.get(k))
        if x is None and y is None:
            continue
        if x is None or y is None or x != y:
            return False
        got = True
    return got


def legacy_twin(ctx, row: dict, stage: str = "") -> str:
    """Для строки с устаревшим кодом группы (0401 «Углеводороды») — вещество с
    теми же г/с и т/год у источника совместимой стадии или в сводной строке
    той же стадии: та же строка расчёта, прочитанная дважды (объект А: ИИ
    вернул из распечатки АТП-Эколог, лист 156, «0401 … 0,018761», а это
    керосин 2732 ИЗАВ 6502 таблицы УПРЗА; правило Opus «0401 ≡ 2732»).
    Возвращает описание двойника («2732 Керосин … у ИЗАВ №6502 «…» (…)»)
    или "" — двойника нет / код не из группы."""
    if norm_code(row.get("code")) not in LEGACY_GROUP_CODES:
        return ""
    st = norm_stage(stage or row.get("stage"))
    e = _extra(ctx)
    for s in e.get("emission_sources") or []:
        if not isinstance(s, dict) or not _stage_compatible(s, st):
            continue
        for p in s.get("pollutants") or []:
            code = norm_code(p.get("code")) if isinstance(p, dict) else ""
            if code and code not in LEGACY_GROUP_CODES and same_values(p, row):
                return (f"{code} {str(p.get('name') or '')[:40]} у ИЗАВ №{s.get('number') or '—'} "
                        f"«{str(s.get('name') or '')[:40]}» ({s.get('_src') or '—'})")
    for r in e.get("air_substances") or []:
        if not isinstance(r, dict) or not _stage_compatible(r, st):
            continue
        code = norm_code(r.get("code"))
        if code and code not in LEGACY_GROUP_CODES and same_values(r, row):
            return f"{code} {str(r.get('name') or '')[:40]} (сводная строка, {r.get('_src') or '—'})"
    return ""


# составляющие устаревшей группы 0401 «Углеводороды» в перечнях УПРЗА: бензин,
# керосин, алканы C12–C19 (объект В, лист 88: «0401 Углеводороды** 0,349368;
# в том числе 2704 Бензин 0,007004; 2732 Керосин 0,342365») — группа и её
# составляющие в одном перечне не суммируются
LEGACY_GROUP_PARTS = {"0401": ("2704", "2732", "2754")}


def _unit_pair(a: dict, b: dict, unit: str):
    x, y = _dec(a.get(unit)), _dec(b.get(unit))
    return (x, y) if x is not None and y is not None and x > 0 and y > 0 else None


def same_line_other_code(a: dict, b: dict) -> str:
    """Та же строка расчёта, прочитанная под другим кодом: г/с равны (не меньше
    трёх значащих цифр), а т/год равны либо расходятся не больше чем на 5 %
    (сводная таблица и распечатка одного расчёта: объект Б «0033 Сера
    диоксид 0,0030360 / 0,727101» против 0330 ИЗАВ 6001 «0,003036 /
    0,753427»); без г/с с одной из сторон — т/год равны точно. Возвращает, что
    совпало («г/с 0,003036, т/год 0,727101 против 0,753427 (в пределах 5 %)»)
    или "" — не та же строка."""
    g = _unit_pair(a, b, "g_s")
    t = _unit_pair(a, b, "t_year")
    if g is not None and min(_sig_digits(g[0]), _sig_digits(g[1])) >= 3 and _close(*g):
        if t is None:
            return f"г/с {g[1]}"
        if _close(*t):
            return f"г/с {g[1]}, т/год {t[1]}"
        if _close(t[0], t[1], "0.05"):
            return f"г/с {g[1]}, т/год {t[1]} против {t[0]} (в пределах 5 %)"
        return ""
    if g is None and t is not None and min(_sig_digits(t[0]), _sig_digits(t[1])) >= 3 \
            and _close(*t):
        return f"т/год {t[1]}"
    return ""


def wrong_code_twin(ctx, row: dict, stage: str = "") -> str:
    """Сводная строка, у которой под ДРУГИМ кодом те же числа, что у вещества
    источника совместимой стадии (same_line_other_code), — код строки искажён
    (OCR/ИИ: объект Б «0033 Сера диоксид», «0034 Фториды», «0290 Пыль»
    = 0330/0344/2908 ИЗАВ 6001). Возвращает описание двойника («0344 Фториды
    … у ИЗАВ №6001 «…» (лист): г/с …, т/год …») или "" (волна ЗА-1, ЗА-24)."""
    key = norm_code(row.get("code"))
    st = norm_stage(stage or row.get("stage"))
    for s in _extra(ctx).get("emission_sources") or []:
        if not isinstance(s, dict) or not _stage_compatible(s, st):
            continue
        for p in s.get("pollutants") or []:
            code = norm_code(p.get("code")) if isinstance(p, dict) else ""
            if not code or code == key or code in LEGACY_GROUP_CODES:
                continue
            how = same_line_other_code(p, row)
            if how:
                return (f"{code} {str(p.get('name') or '')[:40]} у ИЗАВ №{s.get('number') or '—'} "
                        f"«{str(s.get('name') or '')[:40]}» ({s.get('_src') or '—'}): {how}")
    return ""


def source_line_twin(ctx, row: dict, stage: str = "") -> tuple | None:
    """Источник базы, чья строка «код — г/с — т/год» и есть эта строка ИИ:
    тот же код, совместимая стадия, т/год (или г/с, если т/год нет с одной
    из сторон) равны с точностью до округления при трёх и более значащих
    цифрах. Распечатка АТП-Эколог ИЗАВ 6501 объекта А (листы 143–150):
    «0301 … 0,871241» = 0301 ИЗАВ 6501 таблицы УПРЗА (лист 165); «2704 …
    0,003645» листа 88 = 0001 «0,0036454». Такая строка — не сводная таблица
    раздела: в сводку стадии не идёт и со сводной строкой того же кода не
    конфликтует (волна ЗА-1, ЗА-28; remember_source_line). Приём
    (analyzer._merge_pollutants) применяет правило только к чанку из
    приложения с расчётами (твёрдая стадия листа: «Приложение N» / «ВИД:»):
    сводная таблица текстовой части по веществу единственного ИЗАВ (35–39:
    0123/0143/2908 = 6503) совпадает с его строкой, но остаётся сводной.
    Возвращает (источник, его вещество, замечание о несовпадении другой
    единицы) или None."""
    key = norm_code(row.get("code"))
    if not key:
        return None
    st = norm_stage(stage or row.get("stage"))
    for s in _extra(ctx).get("emission_sources") or []:
        if not isinstance(s, dict) or not _stage_compatible(s, st):
            continue
        for p in s.get("pollutants") or []:
            if not isinstance(p, dict) or norm_code(p.get("code")) != key:
                continue
            t = _unit_pair(p, row, "t_year")
            g = _unit_pair(p, row, "g_s")
            pair = t if t is not None else g
            if pair is None or min(_sig_digits(pair[0]), _sig_digits(pair[1])) < 3 \
                    or not _rounded_equal(*pair):
                continue
            note = ""
            if t is not None and g is not None and not _rounded_equal(*g):
                note = (f"г/с строки ({g[1]}) не совпадает с г/с вещества у ИЗАВ "
                        f"№{s.get('number') or '—'} в базе ({g[0]}) — оставлено значение базы")
            return s, p, note
    return None


def remember_source_line(ctx, code, name, stage, g_s, t_year, src, number,
                         source: str = "") -> dict:
    """Запомнить строку печати одного ИЗАВ (не сводную) отдельной записью
    extra.air_substances с пометкой _line_of = № ИЗАВ: стадия строки видна,
    как у сводных, но в сводку стадии (rebuild_air_masses), в сверку
    «сводное ↔ Σ по источникам» и в дубли remember_substance она не идёт и с
    настоящей сводной строкой того же кода не конфликтует (ЗА-28). Повтор той
    же строки (код, стадия, № ИЗАВ, чанк) не дублируется."""
    store = _extra(ctx).setdefault("air_substances", [])
    code = norm_code(code) or ""
    stage = norm_stage(stage)
    num = norm_source_number(number)
    rec = next((r for r in store if isinstance(r, dict) and r.get("_line_of") == num
                and (r.get("code") or norm_name(r.get("name"))) == (code or norm_name(name))
                and norm_stage(r.get("stage")) == stage and r.get("_src") == src), None)
    if rec is None:
        g, t = _dec(g_s), _dec(t_year)
        rec = {"code": code, "name": _official_name(code) or str(name or ""),
               "stage": stage, "g_s": _t_plain(g) if g is not None and g > 0 else "",
               "t_year": _t_plain(t) if t is not None and t > 0 else "", "t_alt": [],
               "_src": src, "source": str(source or ""),
               "_stage_from": STAGE_FROM_DOC if stage else "", "_line_of": num}
        store.append(rec)
    return rec


def is_source_line(row) -> bool:
    """Запись extra.air_substances — строка печати одного ИЗАВ, а не сводная
    (remember_source_line)."""
    return isinstance(row, dict) and bool(row.get("_line_of"))


STUB_NOTE = "заведён по строке таблицы «источник — вещество» (перечень ИЗАВ ещё не прочитан)"


def _stub_origin(store: list) -> str:
    """Метка происхождения для записи-заготовки: как у остальных источников
    базы (все из ООС → «ООС»); если источники из разных документов или их
    нет — «проект»: строка «№ ИЗАВ — вещество — г/с — т» бывает только в
    расчётных приложениях проектной документации, и считать такую заготовку
    учётным источником (инвентаризация/ПЭК) нельзя — иначе has_fact_sources
    менял бы стадию площадки."""
    labels = {str(s.get("source") or "") for s in store
              if isinstance(s, dict) and is_project_mass(s.get("source"))}
    return labels.pop() if len(labels) == 1 else "проект"


def attach_to_source(ctx, number, stage, pollutant: dict,
                     origin: str | None = None, src: str = "",
                     dropped: list | None = None, doc_type: str = "") -> dict | None:
    """Долить вещество источнику по № ИЗАВ (pollutants_air[].source_number):
    вещества сварки/асфальта из отдельной таблицы ООС возвращаются к 6503/6504.

    Источника с таким номером ещё нет — запись-заготовка заводится по самой
    строке (номер, стадия, вещество) с пометкой _sub_note = STUB_NOTE и
    возвращается: чанки документа сливаются по порядку, и таблица «[6503]
    Сварочный пост — 0123/0143/2908» (объект А, лист 166) читалась РАНЬШЕ
    перечня источников (листы 167–175) — вещество 0123 оставалось только в
    сводке, у ИЗАВ его не было (пачка 5). Когда перечень придёт, find_duplicate
    сольёт его в заготовку по (номер, стадия), а merge_into по _sub_note
    отдаст ей имя ИЗАВ; если не придёт — ИЗАВ остаётся с номером, стадией и
    веществами из таблицы (это и есть его расчёт). Заготовка не заводится,
    когда номер не похож на № ИЗАВ (не 0001–5999 / 6001–9999, код вещества,
    фраза) или вещество не прошло санитара. Возвращает None только тогда.

    origin/src — происхождение (source_label: «ООС»/«НДВ»/«проект», "" —
    учёт) и лист документа, из которого пришла строка: заготовка получает
    метку СВОЕГО документа, а не соседей по базе — таблица из отчёта об
    инвентаризации/ПЭК, прочитанная раньше перечня ИЗАВ, иначе оставалась
    «проектной» (has_fact_sources False, project_air_only True; ревью пачки
    5, второй заход). Без origin (старые вызовы) — как у остальных
    источников базы (_stub_origin).

    dropped — необязательный список: в него кладутся вещества, которые не
    взяты, потому что источник — запись таблицы УПРЗА, а строка пришла от
    ИИ (src задан) того же или другого, не явно учётного документа с
    веществом, которого у источника в таблице нет (merge_into, Х-304).
    Источник при этом всё равно возвращается — вызывающий по dropped пишет
    сомнение вместо «принято». doc_type — тип документа от ИИ: учётный ли
    документ, если по имени файла не понять (is_ledger_doc)."""
    num = norm_source_number(number)
    if not num:
        return None
    st = norm_stage(stage)
    store = _extra(ctx).get("emission_sources") or []
    for s in store:
        if not isinstance(s, dict) or norm_source_number(s.get("number")) != num:
            continue
        own = norm_stage(s.get("stage"))
        if st and own and own != st:
            continue
        polls, _ = normalize_pollutants([pollutant])
        if polls:
            # _src — чтобы в text-запись ИИ-строка новых веществ не добавляла
            # (таблица УПРЗА главнее, см. merge_into)
            lost = merge_into(s, {"pollutants": polls, "stage": st, "_src": str(src or ""),
                                  "source": str(origin or ""), "_doc_type": str(doc_type or "")})
            if dropped is not None:
                dropped.extend(lost)
        if st and not own:
            s["stage"] = st
        return s
    kind = number_kind(num)
    if not kind or _is_substance_code(num):
        return None
    if src and text_records_of(store, src):
        # перечень ИЗАВ документа известен из таблицы УПРЗА, а такого номера
        # (в этой стадии) в нём нет — заготовку по ИИ-строке не заводим
        # (пачка 6, зона G: объект В — заготовки 6502–6504 «эксплуатация»
        # рядом с табличными 6502–6504 стройки)
        return None
    polls, _ = normalize_pollutants([pollutant])
    if not polls:
        return None
    stub = {"number": num, "name": "", "kind": kind, "stage": st,
            "source": _stub_origin(store) if origin is None else str(origin or ""),
            "pollutants": polls, "_src": str(src or ""),
            "_stage_from": STAGE_FROM_DOC if st else "", "_sub_note": STUB_NOTE}
    _extra(ctx).setdefault("emission_sources", []).append(stub)
    return stub


def merge_into(keep: dict, other: dict) -> list:
    """Долить в keep вещества из other, которых там ещё нет; у совпавших —
    недостающие г/с и т/год (в одном документе есть г/с, в другом — т/год).

    Вещество с пометкой _partial пришло от ПОДНОМЕРА («6001 (движение
    техники)» — часть ИЗАВ 6001): значения самого ИЗАВ, когда он появится,
    его перекрывают, а не наоборот.

    Запись из таблицы УПРЗА (_method == "text", parsers/oos_air_tables)
    главнее ИИ-записи: её г/с и т/год перекрывают значения ИИ-записи того же
    вещества (пачка 5, зона D); в обратную сторону ИИ-значения табличные не
    трогают (как и прежде — только недостающее). ИИ-запись (is_ai_record:
    не таблица УПРЗА и не ручная) новых веществ в табличную запись не
    добавляет — ни того же документа (ревью пачки 5: иначе итог зависел от
    порядка приёма «текст → ИИ» / «ИИ → текст»), ни другого документа, кроме
    явно УЧЁТНОГО (Х-304, волна ЗП-5: объект В — ИИ-запись техспецификации
    вентустановок «ООС.2.pdf» № 0001 долила 0301 в «Бассейн 25х11м» таблицы
    УПРЗА «ООС .pdf», лист 192, где только 0316 / 0349; табл. 10.1.2 ООС
    10,95 вместо 10,42; ревью ЗП-5: «Спецификация вентиляции.pdf», «Том
    8.2.pdf», «scan0001.pdf» — вид по имени не определить, а вещество
    доливалось так же): таблица УПРЗА перечисляет состав источника целиком,
    а лишнее у ИИ — чужая строка или ошибка чтения. ИИ-запись явно учётного
    документа (инвентаризация, отчёт / программа ПЭК — по виду файла, имени
    или типу документа от ИИ, other._doc_type; _ai_from_ledger_doc) вещества
    доливает, как прежде: учёт главнее проекта, и фактическое вещество
    источника не теряется (ревью пачки 5, tests/test_txs_batch5_d).
    Недостающие г/с и т/год у совпавших веществ ИИ-запись доливает, как
    прежде. Ручная запись (без _src) и запись таблицы УПРЗА другого
    документа вещества доливают, как прежде; вещество, долитое в табличную
    запись из ДРУГОГО документа (или вручную), помечается _from_doc — при
    повторном чтении той же таблицы оно законно и не снимается
    (table_foreign_extras). Возвращает вещества other, которые из-за этого
    не взяты (сомнение пишет вызывающий)."""
    have = {_pkey(p): p for p in (keep.get("pollutants") or []) if isinstance(p, dict)}
    text_wins = is_text_record(other) and not is_text_record(keep)
    other_doc = doc_of(other.get("_src"))
    foreign = is_text_record(keep) and other_doc != doc_of(keep.get("_src"))
    ai_into_table = is_text_record(keep) and is_ai_record(other) and (
        not foreign or not _ai_from_ledger_doc(other))
    dropped: list = []
    for p in other.get("pollutants") or []:
        if not isinstance(p, dict):
            continue
        k = _pkey(p)
        if not k:
            continue
        if k not in have:
            if ai_into_table:
                dropped.append(p)
                continue
            if foreign:
                p = dict(p, _from_doc=other_doc or USER_MASS_SRC)
            keep.setdefault("pollutants", []).append(p)
            have[k] = p
            continue
        whole = bool(have[k].get("_partial")) and not p.get("_partial")
        for u in _UNIT_KEYS:
            if p.get(u) in (None, ""):
                continue
            if have[k].get(u) in (None, "") or whole or text_wins:
                have[k][u] = p[u]
        if whole:
            have[k].pop("_partial", None)
    if not keep.get("stage") and other.get("stage"):
        keep["stage"] = other["stage"]
    # запись, заведённая по подномеру, получает имя самого ИЗАВ
    if keep.get("_sub_note") and not other.get("_sub_note") and other.get("name"):
        keep["name"] = other["name"]
        keep.pop("_sub_note", None)
    return dropped


_LEDGER_KINDS = ("inventory_air", "pek_report", "inventory_waste")
_LEDGER_NAME_RX = re.compile(r"инвентаризац|(?<![а-я])пэк(?![а-я])")
# В имени проектного тома ООС / проекта НДВ учёт выдаёт не голое «ПЭК»
# («Раздел 8 ООС ПЭК», «ООС. Программа ПЭК на период строительства» — раздел
# самого проекта), а отчёт: «Отчёт по инвентаризации выбросов для проекта
# НДВ», «Отчёт ПЭК … ООС» (то же правило отчёта ПЭК, что у intake.classify).
# «Отчёт» — только существительное (М6-21): «Программа ПЭК на отчётный
# период», «ПЭК. Отчётные формы», «Отчётность по ПЭК» — разделы проекта
_LEDGER_REPORT_NOUN = r"(?<![а-я])отчет(?:а|у|ом|е|ы|ов|ам|ами|ах)?(?![а-я])"
_LEDGER_REPORT_RX = re.compile(
    r"инвентаризац|" + _LEDGER_REPORT_NOUN + r".{0,20}(?<![а-я])пэк(?![а-я])"
    r"|(?<![а-я])пэк(?![а-я]).{0,20}" + _LEDGER_REPORT_NOUN)


def _ledger_kind_name(kind: str, project: bool, low: str) -> bool:
    """Учёт по виду файла и имени (low — norm_name, «ё» → «е»); одно правило
    для source_label и is_ledger_doc, чтобы метка записи и признак учёта не
    расходились. Порядок: (1) вид учётный — инвентаризация, отчёт ПЭК,
    программа ПЭК; (2) проектный том ООС / проект НДВ — учёт только по слову
    отчёта (инвентаризация, «отчёт … ПЭК»), голое «ПЭК» в имени — раздел
    проекта, не учёт: «Раздел 8 ООС ПЭК.pdf» и «Раздел 8 ООС. Программа
    производственного экологического контроля.pdf» — один и тот же проектный
    том (SRC-3); (3) иначе — по имени («ПЭК», «инвентаризац»), как прежде."""
    k = str(kind or "").lower()
    if k in _LEDGER_KINDS or k == "pek_program":
        return True
    if k in ("oos", "ndv") and project:
        return bool(_LEDGER_REPORT_RX.search(low))
    return bool(_LEDGER_NAME_RX.search(low))


def is_ledger_doc(src, doc_type: str = "") -> bool:
    """Документ явно УЧЁТНЫЙ — отчёт по инвентаризации (выбросов / отходов),
    отчёт или программа ПЭК: по виду файла (intake.classify) и имени —
    то же правило, что у source_label (метка «» — учёт, _ledger_kind_name);
    проектный том ООС / проект НДВ с голым «ПЭК» в имени — не учёт. doc_type
    — тип документа от ИИ («Отчёт по инвентаризации выбросов…»), если имя
    файла ничего не говорит («scan0001.pdf»; проектный по имени файл —
    «ООС.2.pdf» — типом от ИИ учётным не становится). Вид не определить —
    False (Х-304, ревью ЗП-5: не учётный — не доказано, что факт)."""
    doc = doc_of(src)
    low = norm_name(_cyr(doc)).replace("ё", "е")
    if doc:
        try:
            from ecodoc.ai.analyzer import _doc_kind
            kind, project = _doc_kind(doc)
        except Exception:
            kind, project = "other", False
        if _ledger_kind_name(kind, project, low):
            return True
        if source_label(kind, project, doc):
            return False                    # проектный по виду / имени файла
    dt = norm_name(_cyr(str(doc_type or ""))).replace("ё", "е")
    return bool(dt) and bool(_LEDGER_NAME_RX.search(dt))


def _ai_from_ledger_doc(item: dict) -> bool:
    """ИИ-запись источника — из явно УЧЁТНОГО документа (is_ledger_doc по
    _src и типу документа от ИИ _doc_type), и метки проекта у неё нет
    (has_project_mark: «ООС» / «НДВ» / «проект» — не учёт). Такие вещества в
    запись таблицы УПРЗА доливаются, как прежде (учёт главнее проекта, ревью
    пачки 5); остальные — проектные и документы, чей вид не определить, —
    нет (Х-304, ревью ЗП-5)."""
    if not isinstance(item, dict) or has_project_mark(item.get("source")):
        return False
    return is_ledger_doc(item.get("_src"), str(item.get("_doc_type") or ""))


def table_replaces_ai(dup: dict, src: str = "") -> bool:
    """Запись базы dup — ИИ-запись, которую строка таблицы УПРЗА документа
    src заменяет целиком (номер, имя, параметры, вещества; лишние вещества
    ИИ — в сомнения): того же документа (как прежде) или другого, кроме
    явно учётного (Х-304, ревью ЗП-5: порядок «ИИ-запись другого проектного
    документа уже в базе → потом таблица» давал тот же 0301 у «Бассейн
    25х11м», что и порядок «таблица → ИИ» до правки; теперь итог один).
    Ручная запись, табличная и учётная (инвентаризация, ПЭК) — нет: в них
    таблица доливает недостающее, как прежде."""
    if not is_ai_record(dup):
        return False
    if src and doc_of(dup.get("_src")) == doc_of(src):
        return True
    return not _ai_from_ledger_doc(dup)


def table_foreign_extras(dup: dict, polls: list, store: list | None = None) -> tuple[list, list]:
    """Повторное чтение той же таблицы УПРЗА (dup — её запись в базе, polls —
    вещества строки таблицы): вещества dup, которых в строке таблицы нет.
    → (снять, оставить с сомнением).

    Вещество с пометкой _from_doc (долито из другого документа или вручную
    по правилам merge_into) и вещество с пометкой пользователя (by / _by =
    «user») — законны, не возвращаются. Вещество без пометки — наследство
    старых баз (Х-304, ревью ЗП-5: объект В, снимок 10 — 0301 ИИ «ООС.2.pdf» лежит
    прямо в табличных 0001–0003, ни пересчёт, ни повторный приём его не
    снимали): снимается, если в базе нет записей явно учётных документов
    (инвентаризация, ПЭК — оттуда вещество могло прийти законно); иначе
    остаётся, но с сомнением."""
    have = {_pkey(p) for p in polls or [] if isinstance(p, dict) and _pkey(p)}
    extras = []
    for p in dup.get("pollutants") or []:
        if not isinstance(p, dict):
            continue
        k = _pkey(p)
        if not k or k in have or p.get("_from_doc"):
            continue
        if str(p.get("by") or p.get("_by") or "").strip().lower() == "user":
            continue
        extras.append(p)
    if not extras:
        return [], []
    ledger = any(isinstance(s, dict) and s is not dup and str(s.get("_src") or "").strip()
                 and is_ledger_doc(s.get("_src")) for s in store or [])
    if ledger:
        return [], extras
    for p in extras:
        _remove(dup["pollutants"], p)
    return extras, []


def doc_of(src) -> str:
    """Имя документа без метки листов: «ООС.pdf (листы 88–93)» → «ООС.pdf»."""
    return re.sub(r"\s*\(лист[^)]*\)\s*$", "", str(src or "")).strip()


def is_text_record(item) -> bool:
    """Запись взята детерминированным разбором текста (таблица УПРЗА
    «Параметры источников выбросов» из ООС, parsers/oos_air_tables), а не
    ИИ: при слиянии дублей такая запись остаётся главной."""
    return isinstance(item, dict) and item.get("_method") == "text"


def text_records_of(items: list, doc: str, stage: str = "") -> list:
    """Записи таблицы УПРЗА (text) документа doc со стадией, совместимой со
    stage (пустая стадия совместима с любой). Если такие есть — таблица
    документа прочитана, и ИИ-записи этого документа без номера ИЗАВ
    («Участок №3») в перечень не идут (ревью пачки 5)."""
    doc = doc_of(doc)
    if not doc:
        return []
    st = norm_stage(stage)
    out = []
    for it in items:
        if not is_text_record(it) or doc_of(it.get("_src")) != doc:
            continue
        its = norm_stage(it.get("stage"))
        if not st or not its or st == its:
            out.append(it)
    return out


def is_user_record(item) -> bool:
    """Запись заведена или правлена пользователем: без _src (ручной ввод в
    карточке источников) либо с пометкой by/_by = «user» / _method = «user».
    Такую запись таблица УПРЗА не вытесняет — решение за экологом."""
    if not isinstance(item, dict):
        return False
    if str(item.get("by") or item.get("_by") or "").strip().lower() == "user":
        return True
    if str(item.get("_method") or "").strip().lower() in ("user", "manual", "ручной"):
        return True
    return not str(item.get("_src") or "").strip()


def is_ai_record(item) -> bool:
    """Запись от ИИ по документу (не таблица УПРЗА и не пользовательская)."""
    return isinstance(item, dict) and not is_text_record(item) and not is_user_record(item)


def text_docs(items) -> set:
    """Документы, перечень ИЗАВ которых прочитан из таблиц УПРЗА (text)."""
    return {doc_of(it.get("_src")) for it in items or []
            if is_text_record(it) and doc_of(it.get("_src"))}


def _stage_compatible(item: dict, stage: str) -> bool:
    its = norm_stage(item.get("stage"))
    return not stage or not its or stage == its


def text_twin(table: list, number, name, stage="") -> dict | None:
    """Text-запись (таблица УПРЗА документа), подтверждающая ИИ-запись:
    по номеру ИЗАВ и совместимой стадии (пустая стадия совместима с любой);
    у записи без настоящего четырёхзначного номера («604», «1», «Участок
    №3», пусто) — по имени: единственная text-запись совместимой стадии, чьё
    имя совпадает с именем ИИ-записи или входит в него («604 Строительная
    площадка» → «6001 Строительная площадка», объект Б). Настоящий
    номер, которого в таблице нет (0007 «Автовышка» при 6501–6504), по имени
    не ищется — такой источник таблицей не подтверждён. None — не
    подтверждена (пачка 6, зона G)."""
    st = norm_stage(stage)
    num = norm_source_number(number)
    if num:
        for it in table:
            if norm_source_number(it.get("number")) == num and _stage_compatible(it, st):
                return it
        if number_kind(num):
            return None
    nm = norm_name(_cyr(str(name or "")))
    if not nm:
        return None
    hits = [it for it in table if _stage_compatible(it, st)
            and _name_within(it.get("name"), nm)]
    return hits[0] if len(hits) == 1 else None


def table_pages(table: list) -> str:
    """«листы 165–166» по меткам _src text-записей (пусто — листов нет)."""
    nums: list[int] = []
    for it in table:
        for a, b in re.findall(r"лист\w*\s*(\d+)(?:\s*[–\-]\s*(\d+))?",
                               str(it.get("_src") or ""), flags=re.I):
            nums.append(int(a))
            if b:
                nums.append(int(b))
    if not nums:
        return ""
    lo, hi = min(nums), max(nums)
    return f"лист {lo}" if lo == hi else f"листы {lo}–{hi}"


def unconfirmed_reason(doc: str, table: list, number, name, stage="") -> str:
    """Причина для doubts: ИИ-запись документа не подтверждена его таблицей
    УПРЗА (ни по номеру со стадией, ни по имени)."""
    num = norm_source_number(number)
    raw = str(number or "").strip()
    what = f"№{num}" if num else (f"«{raw[:30]}»" if raw else "без номера")
    st = norm_stage(stage)
    pages = table_pages(table)
    return (f"источник от ИИ не подтверждён таблицей УПРЗА документа — проверьте: "
            f"таблица УПРЗА документа «{doc}»" + (f" ({pages})" if pages else "")
            + f" прочитана, ИЗАВ {what}" + (f" стадии «{st}»" if st else "")
            + f" в ней нет; запись «{str(name or '')[:40] or '—'}» не взята "
              "(техника и участки расчёта — источники выделения внутри ИЗАВ таблицы; "
              "отдельный ИЗАВ, которого в таблице нет, заведите вручную с номером)")


def ai_orphans(items: list, doc: str) -> list:
    """ИИ-записи документа doc, перечень ИЗАВ которого прочитан из таблицы
    УПРЗА: [(запись, text-двойник | None)] — двойник есть (по номеру со
    стадией или по имени, см. text_twin) → запись сливается в него; нет →
    запись не подтверждена и из базы уходит в сомнения. Пользовательские
    записи (без _src, by=user) не трогаются. Пусто — у документа нет
    text-записей (инвентаризация, ПЭК, ручной ввод — ИИ-источники как
    раньше)."""
    doc = doc_of(doc)
    table = text_records_of(items, doc)
    if not table:
        return []
    out = []
    for it in items:
        if not is_ai_record(it) or doc_of(it.get("_src")) != doc:
            continue
        num = effective_number(it.get("number"), it.get("name"))
        out.append((it, text_twin(table, num, it.get("name"), it.get("stage"))))
    return out


def absorb_ai_orphans(items: list, doc: str) -> list[dict]:
    """Убрать из items ИИ-«сирот» документа doc (см. ai_orphans): с
    двойником — слить в него (лишние вещества ИИ не берутся — таблица
    главнее), без — удалить. Возвращает записи отчёта {label, reason, src,
    codes, merged}: codes — коды веществ, ушедших из базы вместе с записью
    (у снятой — все её коды, у слитой — те, которых в таблице у двойника
    нет; для drop_orphan_auto_masses), merged — True, если слита в
    двойника. Порядок приёма «ИИ → таблица» даёт тот же итог, что «таблица →
    ИИ» (пачка 6, зона G; ревью: авто-масса 0703 слитой «604» оставалась)."""
    out: list[dict] = []
    table = text_records_of(items, doc)
    for it, twin in ai_orphans(items, doc):
        raw = str(it.get("number") or "").strip()
        label = f"№{raw or '—'} {str(it.get('name') or '')[:50]}"
        codes = [norm_code(p.get("code")) for p in it.get("pollutants") or []
                 if isinstance(p, dict) and norm_code(p.get("code"))]
        if twin is not None:
            dropped = merge_into(twin, dict(it, stage=""))
            codes = [norm_code(p.get("code")) for p in dropped
                     if isinstance(p, dict) and norm_code(p.get("code"))]
            reason = (f"«{raw or '—'} {str(it.get('name') or '')[:40]}» от ИИ — это ИЗАВ "
                      f"№{twin.get('number') or '—'} «{str(twin.get('name') or '')[:40]}» "
                      f"таблицы УПРЗА ({twin.get('_src') or '—'}): запись слита с ним")
            if dropped:
                reason += (", вещества " + ", ".join(str(p.get("code") or p.get("name") or "")
                                                    for p in dropped[:6])
                           + " в таблице у него нет — не взяты (таблица главнее)")
        else:
            reason = unconfirmed_reason(doc_of(doc), table, it.get("number"), it.get("name"),
                                        it.get("stage"))
        _remove(items, it)
        out.append({"label": label, "reason": reason, "src": str(it.get("_src") or ""),
                    "codes": codes, "merged": twin is not None})
    return out


def drop_orphan_auto_masses(ctx, codes) -> list:
    """Убрать из ctx.pollutants вещества codes, чья масса была заведена
    пересчётом (air_mass_auto) по записи, которую таблица УПРЗА только что
    заменила, и которых теперь нет ни у одного источника и ни в одной
    сводной строке (ревью пачки 5: ИИ-вещество 0703 оставалось в массах
    после замены ИИ-записи табличной). Массу, введённую или правленную
    руками (не равна auto), не трогаем. Возвращает [(код, масса)]."""
    from ecodoc.core.models import Medium
    e = _extra(ctx)
    auto = e.get("air_mass_auto") or {}
    want = {norm_code(c) for c in codes or [] if norm_code(c)}
    if not want:
        return []
    present: set = set()
    for s in e.get("emission_sources") or []:
        if isinstance(s, dict):
            for p in s.get("pollutants") or []:
                if isinstance(p, dict):
                    present.add(norm_code(p.get("code")))
    for r in e.get("air_substances") or []:
        if isinstance(r, dict) and not is_source_line(r):
            present.add(norm_code(r.get("code")))
    out = []
    for p in list(ctx.pollutants):
        code = norm_code(p.code)
        if p.medium != Medium.AIR or code not in want or code in present:
            continue
        cur = _dec(p.mass_norm)
        # равна записи пересчёта — по числу (ПЛ-226: запись старой базы «4.12E-8»)
        if code not in auto or not (_auto_is(cur, auto.get(code))
                                    or (not auto.get(code) and not cur)):
            continue
        ctx.pollutants.remove(p)
        auto.pop(code, None)
        out.append((code, _dec(p.mass_norm)))
    return out


def adopt_origin(dup: dict, origin: str) -> bool:
    """Дать записи-дублю метку происхождения origin («ООС»/«НДВ»/«проект»)
    из документа, который её долил, — только если своей метки у записи нет
    и не было: запись с явной пустой меткой (source == "") из документа
    (_src) — УЧЁТНАЯ (инвентаризация, отчёт ПЭК), и чужая проектная метка
    делала её «проектной», так что учётный источник выпадал из масс
    (mass_sources пропускает проектные при наличии учётных; ревью пачки 5,
    критично: объект В — инвентаризация 6501–6511 + ООС 6501–6504).
    Возвращает True, если метка поставлена."""
    if not isinstance(dup, dict) or not origin or dup.get("source"):
        return False
    if "source" in dup and str(dup.get("_src") or "").strip():
        return False                        # явная метка учёта из документа
    dup["source"] = origin
    return True


def _twin_names(a, b) -> bool:
    """Имена — «близнецы по номеру» («Котёл №1» / «Котёл №2»): разные
    одинаковые агрегаты, а не одна запись дважды."""
    na, nb = norm_name(_cyr(str(a or ""))), norm_name(_cyr(str(b or "")))
    if not na or not nb or na == nb:
        return False
    sa, sb = re.sub(r"\d+", "#", na), re.sub(r"\d+", "#", nb)
    return sa == sb


def emission_match(a: dict, b: dict) -> int:
    """Сколько общих веществ с НЕТРИВИАЛЬНЫМИ числами совпало (0 — записи
    не совпадают). Одни и те же вещества с теми же г/с и т/год (допуск на
    округление, см. _rounded_equal): расчёт того же источника, напечатанный
    ещё раз (сводная таблица ООС и приложение с расчётом). Нужно не меньше
    трёх общих веществ с числами, перечень одной записи — внутри перечня
    другой. Грубо округлённые числа (одна значащая цифра: 0,1; 0,2; 0,03 —
    отчёт ПЭК) совпадением не считаются (ревью пачки 4: «Котёл №1» и
    «Сушилка» с такими числами — разные источники)."""
    pa = {_pkey(p): p for p in (a.get("pollutants") or []) if isinstance(p, dict) and _pkey(p)}
    pb = {_pkey(p): p for p in (b.get("pollutants") or []) if isinstance(p, dict) and _pkey(p)}
    if not pa or not pb:
        return 0
    common = set(pa) & set(pb)
    if len(common) < 3 or not (set(pa) <= set(pb) or set(pb) <= set(pa)):
        return 0
    compared = 0
    for k in common:
        got = False
        for u in _UNIT_KEYS:
            x, y = _dec(pa[k].get(u)), _dec(pb[k].get(u))
            if x is None or y is None:
                continue
            if x == 0 and y == 0:
                continue
            if not _rounded_equal(x, y):
                return 0
            if min(_sig_digits(x), _sig_digits(y)) >= 2:
                got = True
        compared += got
    return compared if compared >= 3 else 0


def same_emissions(a: dict, b: dict) -> bool:
    """Те же вещества и значения (см. emission_match)."""
    return emission_match(a, b) > 0


def _sig_digits(d: Decimal) -> int:
    return len(d.normalize().as_tuple().digits)


def _rounded_equal(x: Decimal, y: Decimal) -> bool:
    """Равны с точностью до округления более короткого числа: в приложении
    напечатано 0,000014, в сводной таблице — 0,0000137 (0,0519838 и 0,051984).

    Допуск округления — только когда у более короткого числа не меньше двух
    значащих цифр (погрешность ≤ 5 %); с одной значащей цифрой 0,1 «равнялось»
     0,14 (40 %) — тогда остаётся строгое сравнение (0,5 %)."""
    if _close(x, y):
        return True
    n = min(_sig_digits(x), _sig_digits(y))
    if n < 2:
        return False

    def rnd(d: Decimal) -> Decimal:
        if d == 0:
            return d
        exp = d.adjusted() - n + 1
        return d.quantize(Decimal(1).scaleb(exp))
    return rnd(x) == rnd(y)


def _name_within(a, b) -> bool:
    """Имя одной записи совпадает с именем другой или входит в него
    («Внутренний проезд» ⊂ «Внутренний проезд автотранспорта»)."""
    na, nb = norm_name(_cyr(str(a or ""))), norm_name(_cyr(str(b or "")))
    if not na or not nb:
        return False
    return na == nb or f" {na} " in f" {nb} " or f" {nb} " in f" {na} "


def values_twin(cand: dict, items: list) -> dict | None:
    """Запись ДРУГОГО фрагмента того же документа с теми же веществами и
    значениями — тот же источник, напечатанный в приложении с расчётом
    (объект А: «0001 Труба вентиляции» из приложения 3 = «6001
    Въезд/выезд» сводной таблицы). Одинаковые агрегаты в одной таблице
    (два котла в одном фрагменте, «Котёл №1»/«№2») не трогаются.

    Второй признак, кроме чисел: у записи нет номера (участок расчёта) — и
    тогда её имя совпадает с именем двойника или входит в него
    (объект Б: «Участок №1 Внутренний проезд» = «6001 Внутренний
    проезд автотранспорта») либо совпало не меньше пяти веществ с
    нетривиальными числами («Участок №2 Контейнерная площадка» = «6002
    Неорганизованный источник №6002», 6 веществ); или её номер в этом
    документе уже занят записью стадии двойника из другого фрагмента
    (приложение нумерует источники заново: «0001» при «0001 Автостоянка»
    сводной таблицы). Иначе одинаковый расчёт — например, сварочный пост с
    теми же числами в обеих стадиях — остаётся двумя источниками."""
    src = str(cand.get("_src") or "")
    doc = doc_of(src)
    if not doc:
        return None
    num = norm_source_number(cand.get("number"))
    for it in items:
        if it is cand or not isinstance(it, dict):
            continue
        other = str(it.get("_src") or "")
        if other == src or doc_of(other) != doc:
            continue
        if _twin_names(it.get("name"), cand.get("name")):
            continue
        matched = emission_match(it, cand)
        if not matched:
            continue
        if not num:
            if matched < 5 and not _name_within(it.get("name"), cand.get("name")):
                continue
        elif num not in _numbers_in_stage(
                [x for x in items if x is not cand], doc, norm_stage(it.get("stage")), src):
            continue
        return it
    return None


def short_number_twin(num: str, name, stage: str, items: list) -> dict | None:
    """Запись с четырёхзначным номером, которой «1 Строительная площадка»
    (УПРЗА «Эколог» печатает № 1 без нулей) соответствует по номеру
    (0001 или 6001), имени и стадии (объект Б)."""
    if not num or not num.isdigit() or len(num) == 4:
        return None
    n = int(num)
    nm = norm_name(_cyr(str(name or "")))
    if not nm:
        return None
    for it in items:
        if not isinstance(it, dict):
            continue
        other = norm_source_number(it.get("number"))
        if not (other.isdigit() and len(other) == 4) or int(other) not in (n, 6000 + n):
            continue
        if norm_name(_cyr(str(it.get("name") or ""))) != nm:
            continue
        st = norm_stage(it.get("stage"))
        if st and stage and st != stage:
            continue
        return it
    return None


def find_duplicate(items: list, num: str, name, stage: str) -> tuple:
    """(дубль среди items, номер записи): по номеру и совместимой стадии;
    без номера — по имени; короткий номер («1») — по 4-значному двойнику с
    тем же именем. Запись без стадии сливается с любой того же номера."""
    stage = norm_stage(stage)
    nm = norm_name(_cyr(str(name or "")))
    for it in items:
        if not isinstance(it, dict):
            continue
        if num:
            if norm_source_number(it.get("number")) != num:
                continue
        elif norm_name(_cyr(str(it.get("name") or ""))) != nm:
            continue
        st = norm_stage(it.get("stage"))
        if not st or not stage or st == stage:
            return it, num
    twin = short_number_twin(num, name, stage, items)
    if twin is not None:
        return twin, norm_source_number(twin.get("number"))
    return None, num


def _numbers_in_stage(items: list, doc: str, stage: str, skip_src) -> set:
    """Номера ИЗАВ, занятые в документе doc записями стадии stage (кроме
    фрагмента skip_src)."""
    out = set()
    for x in items:
        if not isinstance(x, dict) or str(x.get("_src") or "") == str(skip_src or ""):
            continue
        if doc_of(x.get("_src")) == doc and norm_stage(x.get("stage")) == stage:
            n = norm_source_number(x.get("number"))
            if n:
                out.add(n)
    return out


def restage_chunk(items: list, src, wrong: str, right: str, trigger_num="") -> list:
    """Стадия фрагмента документа опровергнута дублем: запись фрагмента src
    (номер trigger_num) со стадией wrong оказалась тем же источником, что
    запись стадии right из другого фрагмента (объект А: приложение 3 с
    расчётом АТП-Эколог, ИИ назвал его «строительством»).

    Чтобы не переставить стадию целому фрагменту из-за одного совпадения
    (проектировщик мог взять тот же расчёт сварочного поста для обеих
    стадий), нужны ДВА признака: и у записи-двойника, и у соседа номер уже
    занят в документе записью стадии right («0001 Труба вентиляции» при
    «0001 Автостоянка» эксплуатации; «6001 Загрузка» при «6001 Въезд/выезд»).
    Соседям по фрагменту с той же (ошибочной) явной стадией ставится right.
    Возвращает изменённые записи."""
    out = []
    if not src or not wrong or not right or wrong == right:
        return out
    taken = _numbers_in_stage(items, doc_of(src), right, src)
    if norm_source_number(trigger_num) not in taken:
        return out
    for it in items:
        if not isinstance(it, dict) or str(it.get("_src") or "") != str(src):
            continue
        if norm_stage(it.get("stage")) != wrong or not stage_is_explicit(it):
            continue
        if norm_source_number(it.get("number")) not in taken:
            continue
        it["stage"], it["_stage_from"] = right, STAGE_FROM_TWIN
        it["_stage_note"] = (f"стадия «{wrong}» из этого фрагмента документа "
                             f"опровергнута дублем (№{trigger_num}), а номер уже "
                             f"занят в стадии «{right}» — поставлена «{right}»")
        out.append(it)
    return out


def absorb_restaged(items: list, changed: list) -> list:
    """Переставленная по стадии запись, у которой в новой стадии уже есть
    запись с тем же номером, вливается в неё. Возвращает [(запись, куда)]."""
    out = []
    for it in changed:
        if not _contains(items, it):
            continue
        others = [x for x in items if x is not it]
        dup, _ = find_duplicate(others, effective_number(it.get("number"), it.get("name")),
                                it.get("name"), norm_stage(it.get("stage")))
        if dup is None:
            continue
        merge_into(dup, dict(it, stage=""))
        _remove(items, it)
        out.append((it, dup))
    return out


def _contains(items: list, obj) -> bool:
    """Есть ли ОБЪЕКТ в списке (по тождеству, а не по равенству словарей:
    две одинаковые записи — разные объекты)."""
    return any(x is obj for x in items)


def _index(items: list, obj) -> int:
    for i, x in enumerate(items):
        if x is obj:
            return i
    return -1


def _remove(items: list, obj) -> None:
    i = _index(items, obj)
    if i >= 0:
        del items[i]


# ── стадия: строительство / эксплуатация ────────────────────────────────
# Раздел ООС описывает обе стадии. Подрядчику стройки нужны только выбросы
# строительства; бассейны и мастерские будущей школы — не его источники.
# Слова — только однозначные и только для источников из ПРОЕКТНЫХ документов
# (ревью Opus, К1): «асфальт», «компрессор», «грунт», «дорожн» делали стройку
# из АБЗ и карьера, а «мойк», «ДГУ», «контейнерн», «котельн» выбрасывали из
# отчёта стройки мойку колёс, ДГУ и контейнерную площадку самой стройки.
# Неизвестная стадия из перечня не прячется, поэтому лучше не угадать, чем
# угадать неверно.
_BUILD_WORDS = ("строит", "смр", "земляны", "котлован", "свай", "сваебо",
                "демонтаж", "снос", "бетононасос")
_OPER_WORDS = ("бассейн", "столов", "пищеблок", "кухн", "мастерск", "паркинг",
               "автостоянк", "гостев", "парковк", "эксплуатац", "кабинет")
# откуда у записи стадия: из документа / по названию / по соседям /
# по дублю (стадия фрагмента опровергнута записью-двойником из другого
# фрагмента того же документа — restage_chunk)
STAGE_FROM_DOC, STAGE_FROM_NAME, STAGE_FROM_NEAR = "документ", "название", "соседи"
STAGE_FROM_TWIN = "дубль"
# по разделу листа-источника с нетвёрдым признаком (нумерованный заголовок
# текстовой части ООС; analyzer._resolve_stage): стадия своя, но не явная
STAGE_FROM_SHEET = "раздел"


def norm_stage(value) -> str:
    """Стадия к одному из двух слов; пусто — не определить."""
    v = str(value or "").lower()
    if not v:
        return ""
    if any(w in v for w in ("строит", "демонт", "снос", "смр", "реконструкц")):
        return STAGE_BUILD
    if "эксплуат" in v or "функционир" in v:
        return STAGE_OPER
    return ""


def infer_stage(name) -> str:
    """Стадия по наименованию источника — только когда признак однозначен."""
    low = norm_name(_cyr(str(name or "")))
    build = any(w in low for w in _BUILD_WORDS)
    oper = any(w in low for w in _OPER_WORDS)
    if build and not oper:
        return STAGE_BUILD
    if oper and not build:
        return STAGE_OPER
    return ""


def stage_is_explicit(item: dict) -> bool:
    """Стадия записи названа в документе (не угадана по названию/соседям).
    Записи без пометки (старые базы) считаются явными."""
    return bool(norm_stage(item.get("stage"))) and \
        item.get("_stage_from", STAGE_FROM_DOC) == STAGE_FROM_DOC


def assign_stages(items: list) -> None:
    """Проставить источникам стадию: своя (из документа) → по наименованию
    (только источникам из проектных документов) → по соседям из того же
    фрагмента документа («Транспортный проезд» рядом с «Земляными работами»
    и «СМР» — строительство). Неоднозначное остаётся пустым. Угаданная раньше
    стадия (пометка _stage_from) пересчитывается заново — правила могли
    измениться."""
    for it in items:
        if not isinstance(it, dict):
            continue
        frm = it.get("_stage_from")
        own = (norm_stage(it.get("stage"))
               if frm in (None, "", STAGE_FROM_DOC, STAGE_FROM_TWIN, STAGE_FROM_SHEET) else "")
        if own:
            it["stage"] = own
            it["_stage_from"] = (STAGE_FROM_TWIN if frm == STAGE_FROM_TWIN
                                 else STAGE_FROM_SHEET if frm == STAGE_FROM_SHEET
                                 else STAGE_FROM_DOC)
            continue
        guess = infer_stage(it.get("name")) if is_project_mass(it.get("source")) else ""
        it["stage"], it["_stage_from"] = guess, (STAGE_FROM_NAME if guess else "")
    groups: dict = {}
    for it in items:
        if isinstance(it, dict) and it.get("_src"):
            groups.setdefault(str(it["_src"]), []).append(it)
    for group in groups.values():
        known = {it["stage"] for it in group if it.get("stage")}
        if len(known) == 1:
            st = next(iter(known))
            for it in group:
                if not it.get("stage"):
                    it["stage"], it["_stage_from"] = st, STAGE_FROM_NEAR


def _extra(ctx) -> dict:
    if not isinstance(getattr(ctx, "extra", None), dict):
        ctx.extra = {}
    return ctx.extra


def has_registered_object(ctx) -> bool:
    """Есть объект с кодом НВОС — действующее предприятие на учёте."""
    from ecodoc.core import nvos
    return any(nvos.is_valid(nvos.normalize(getattr(o, "code", "") or ""))
               for o in (getattr(ctx, "objects", None) or []))


def _permit_or_pending(o) -> bool:
    status = str(getattr(o, "status", "") or "").lower()
    return "подлежит постановке" in status or bool(getattr(o, "permit_number", "") or "")


def _category(o) -> str:
    try:
        from ecodoc.calendar.engine import norm_category
        return norm_category(getattr(o, "category", "") or "")
    except Exception:
        return str(getattr(o, "category", "") or "").strip().upper()


def _fact_sources(ctx) -> list:
    return [s for s in _extra(ctx).get("emission_sources") or []
            if isinstance(s, dict) and _real_pollutants(s.get("pollutants"))
            and not is_project_mass(s.get("source"))]


def _ambiguity_reason(ctx, o) -> str:
    """Почему объект с кодом НВОС и РНС не признан стройкой автоматически
    (пусто — признан)."""
    if _category(o) in ("I", "II"):
        return f"объект {_category(o)} категории — действующее предприятие"
    fact = _fact_sources(ctx)
    if not fact:
        return ""
    oper = [s for s in fact if norm_stage(s.get("stage")) == STAGE_OPER
            or infer_stage(s.get("name")) == STAGE_OPER]
    if oper:
        return (f"в учётных источниках есть эксплуатация («{str(oper[0].get('name') or '')[:30]}»)")
    build = [s for s in fact if norm_stage(s.get("stage")) == STAGE_BUILD
             or infer_stage(s.get("name")) == STAGE_BUILD]
    if build:
        return ""
    return "учётные источники (инвентаризация/ПЭК) без признаков стройки"


def construction_object(ctx):
    """Объект-стройплощадка по явным признакам: «подлежит постановке на
    учёт» или есть разрешение на строительство (РНС).

    Без кода НВОС — стройка. С кодом НВОС стройкой считается только когда
    ничто не говорит о действующем предприятии (ревью пачки 4, РЕВЬЮ_OPUS
    §4/К1: завод с ООС реконструкции цеха тоже имеет РНС): объект не I–II
    категории, а учётных источников либо нет, либо среди них есть источники
    стройки («Работа строительной техники») и нет источников эксплуатации
    (объект А: код НВОС получен при строительстве, учётные
    01–04 — техника, проезды, сварка). Иначе стадия не угадывается — вопрос
    пользователю (ambiguous_construction). Стройка у объекта с кодом — это
    умолчание, а не факт: пересчёт масс (rebuild_air_masses) и stage_reason
    просят уточнить стадию площадки (extra.site_stage; волна A, М10)."""
    for o in getattr(ctx, "objects", None) or []:
        if not _permit_or_pending(o):
            continue
        if not (getattr(o, "code", "") or "") or not _ambiguity_reason(ctx, o):
            return o
    return None


def ambiguous_construction(ctx):
    """Объект с кодом НВОС и РНС/статусом, который стройкой автоматически
    не признан (реконструкция действующего предприятия?) — нужен ответ
    пользователя (extra.site_stage)."""
    if construction_object(ctx) is not None:
        return None
    for o in getattr(ctx, "objects", None) or []:
        if _permit_or_pending(o) and (getattr(o, "code", "") or "") \
                and _ambiguity_reason(ctx, o):
            return o
    return None


def has_fact_sources(ctx) -> bool:
    """Есть учётные (не проектные) источники с веществами — инвентаризация,
    отчёт ПЭК, ручной ввод."""
    for s in _extra(ctx).get("emission_sources") or []:
        if isinstance(s, dict) and _real_pollutants(s.get("pollutants")) \
                and not is_project_mass(s.get("source")):
            return True
    return False


_STAGE_ALL_WORDS = ("все", "всё", "all", "*", "обе")


def user_stage(ctx) -> str:
    """Стадия площадки, заданная пользователем (extra.site_stage), в одном
    написании: «строительство» / «эксплуатация» / «*» («все», «обе» — без
    фильтра). Пусто — настройки нет или её значение не распознано
    («стройка», «ремонт»): такое значение решением пользователя не считается,
    стадия выводится по данным базы, а значение — сомнение
    (stage_value_doubt; Х-24)."""
    raw = str(_extra(ctx).get("site_stage") or "").strip().lower()
    if not raw:
        return ""
    if raw in _STAGE_ALL_WORDS:
        return STAGE_ALL
    return norm_stage(raw)


def unknown_stage_value(ctx) -> str:
    """Значение extra.site_stage, которое программа не распознаёт («стройка»,
    «ремонт»), как записано в базе; пусто — настройки нет или она распознана."""
    raw = str(_extra(ctx).get("site_stage") or "").strip()
    return raw if raw and not user_stage(ctx) else ""


# место ввода стадии площадки в окне — словами, а не ключом базы (независимая
# проверка ЗП-7, H-R6: пользователь видел «(extra.site_stage)»)
SITE_STAGE_FIELD = "поле «Стадия площадки»: Разработка → Отходы → Настройки паспортов площадки"
# независимая проверка ЗП-9 (М9-9, T9-10-OB): во ВСЕХ текстах для пользователя —
# место ввода и значения словами окна, а не «extra.site_stage = «все»». Значения
# — подписи списка «Стадия площадки» (gui/server.PASSPORT_SETTING_OPTIONS);
# настройки без поля в окне — раздел ручной правки данных площадки с образцом
# записи (тот же вид, что core/places.json_place; перевод на core.places — зона
# ZT: places здесь не импортируется, его заводит параллельная зона)
STAGE_WINDOW_WORDS = {"строительство": "строительство", "эксплуатация": "эксплуатация",
                      "все": "все стадии (без фильтра)"}
JSON_PLACE = "вкладка ОБЪЕКТ → «Расширенно: все поля в формате JSON»"
# стадия строки вещества (ключ extra.air_substances[].stage) — поля в окне нет
AIR_ROW_STAGE_PLACE = (f"стадия строки вещества — в данных площадки ({JSON_PLACE}), запись вида "
                       '"air_substances": [{"code": "0301", "stage": "строительство"}]')


def stage_pick(verb: str = "укажите", *values: str) -> str:
    """Просьба выбрать стадию площадки словами окна: «укажите стадию площадки
    (поле «Стадия площадки»: …)», со значениями — «укажите стадию площадки
    «строительство» / «эксплуатация» (поле …)»; значения — подписи списка
    окна (STAGE_WINDOW_WORDS)."""
    vals = " / ".join(f"«{STAGE_WINDOW_WORDS.get(v, v)}»" for v in values)
    return f"{verb} стадию площадки {vals} ({SITE_STAGE_FIELD})" if vals \
        else f"{verb} стадию площадки ({SITE_STAGE_FIELD})"


def stage_value_doubt(ctx) -> str:
    """Сомнение о нераспознанном значении extra.site_stage (Х-24): стадия
    определена так, как будто настройки нет (site_stage — по данным базы), —
    одинаково во всех документах; пусто — значение распознано или не задано.
    Раньше паспорта, инвентаризация и запрос ТУ брали такое значение как есть
    (фильтр «стройка» не совпадал ни с одной строкой ООС), а ядро — как
    отсутствие настройки, и молча."""
    raw = unknown_stage_value(ctx)
    if not raw:
        return ""
    st = site_stage(ctx)
    now = ("«все стадии»" if st == STAGE_ALL else f"«{st}»" if st
           else "не определена — фильтра стадий нет")
    return (f"стадия площадки записана в базе как «{raw}» — значение не распознано "
            f"(ожидается значение списка окна: «строительство», «эксплуатация» или "
            f"«{STAGE_WINDOW_WORDS['все']}»): настройка не "
            f"применена, стадия определена по данным базы — {now}; выберите стадию "
            f"площадки из списка ({SITE_STAGE_FIELD})")


def default_construction_reason(ctx) -> str:
    """Почему объект С КОДОМ НВОС и РНС/статусом принят за стройплощадку по
    умолчанию (пусто — стадия не умолчание: объект без кода, стадия задана
    пользователем или стройка не признана). Нераспознанное значение
    extra.site_stage решением не считается (user_stage)."""
    if user_stage(ctx):
        return ""
    o = construction_object(ctx)
    if o is None or not (getattr(o, "code", "") or ""):
        return ""
    fact = _fact_sources(ctx)
    if not fact:
        return "учётных источников (инвентаризация/ПЭК) в базе нет"
    return "учётные источники — только стройки, эксплуатации среди них нет"


def stage_reason(ctx) -> str:
    """Почему площадка отчитывается по этой стадии (для подсказок).
    Нераспознанное значение extra.site_stage — сомнение (stage_value_doubt)
    и причина, по которой стадия выведена из данных базы (Х-24)."""
    if user_stage(ctx):
        return "стадия задана пользователем (поле «Стадия площадки»)"
    why = _auto_stage_reason(ctx)
    bad = unknown_stage_value(ctx)
    if bad:
        return (f"значение поля «Стадия площадки» «{bad}» не распознано — стадия определена "
                f"по данным базы" + (f": {why}" if why else ""))
    return why


def _auto_stage_reason(ctx) -> str:
    """Причина стадии, выведенной по данным базы (без решения пользователя)."""
    o = construction_object(ctx)
    if o is not None:
        why = default_construction_reason(ctx)
        return (f"объект «{o.name or '—'}» "
                + ("с кодом НВОС " if (getattr(o, "code", "") or "") else "без кода НВОС ")
                + ("с разрешением на строительство" if o.permit_number
                   else "«подлежит постановке на учёт»") + " — стройплощадка"
                + (f" (по умолчанию: {why}; {stage_pick('уточните')})" if why else ""))
    a = ambiguous_construction(ctx)
    if a is not None:
        return (f"объект «{a.name or '—'}» с кодом НВОС и "
                + ("разрешением на строительство" if a.permit_number
                   else "статусом «подлежит постановке на учёт»")
                + f", но {_ambiguity_reason(ctx, a)} — стройка на учёте или "
                  "реконструкция действующего объекта? фильтр стадий не применяется, "
                  + stage_pick("укажите"))
    if has_registered_object(ctx):
        return "объект стоит на учёте (есть код НВОС) — фильтр стадий не применяется"
    if has_fact_sources(ctx):
        return "в базе учётные источники (инвентаризация/ПЭК) — фильтр стадий не применяется"
    conflict = stage_conflict_question(ctx)
    if conflict:
        # непустая причина при пустой стадии — «без фильтра осознанно»:
        # запасная «стройка по ООС» (analyzer.oos_other_stage) не выводится
        return conflict
    basis = _project_build_basis(ctx)
    if basis == "источники":
        # ни объекта, ни учёта: стройка выведена по явным строкам/источникам
        # строительства проектного документа (объекты проверки) — раньше причина была
        # пустой и сомнения печатали «по стадии «строительство» ()» (ЗА-25)
        return ("стадия «строительство» выведена по явным строкам и источникам "
                "строительства проектного документа — объекта на учёте и учётных "
                "источников в базе нет; " + stage_pick("уточните"))
    if basis == "отходы":
        # то же по таблицам отходов ООС (Х-24: прежнее правило паспортов и
        # инвентаризации отходов, теперь общее для всех документов)
        return ("стадия «строительство» выведена по явным строкам таблиц отходов "
                "проектного документа (ООС: отходы стадии «строительство») — объекта "
                "на учёте и учётных источников в базе нет; " + stage_pick("уточните"))
    return ""


def default_stage_note(ctx) -> str:
    """Пометка к причинам удаления и сомнениям, когда отчётная стадия — не
    факт, а умолчание (объект с кодом НВОС и РНС, М10; волна ЗА-1, ЗА-31):
    «стадия … принята по умолчанию, не подтверждена (…) — уточните
    extra.site_stage»; пусто — стадия задана пользователем или выведена по
    явным признакам. При нераспознанном значении extra.site_stage пометка
    говорит и о нём (Х-24: «сменить: extra.site_stage» в причине удаления
    иначе читалось как «настройка применена»)."""
    parts = []
    bad = unknown_stage_value(ctx)
    if bad:
        parts.append(f"значение поля «Стадия площадки» «{bad}» не распознано, стадия площадки "
                     f"определена по данным базы")
    why = default_construction_reason(ctx)
    if why:
        parts.append(f"стадия площадки «{STAGE_BUILD}» принята по умолчанию, не подтверждена "
                     f"({why}) — {stage_pick('уточните')}")
    return "; ".join(parts)


def reset_stage_question(ctx) -> None:
    """Вопросы-просьбы пересчёта (rebuild_air_masses) задаются один раз за
    загрузку базы — пометки на самом объекте ctx (в context.json не
    пишутся): «уточните стадию площадки» (стройка по умолчанию у объекта с
    кодом НВОС и РНС, М10; _air_stage_asked, ЗА-31) и сомнения по веществам,
    которые остаются в перечне до действия пользователя — чужая стадия,
    масса из проекта при учётных источниках, введённое руками при снятой
    сводной строке (_air_doubts_asked — мимо extra.air_mass_checks, ЗА-25,
    второй заход). Действие пользователя (ОЧИСТКА — clean_context) снимает
    пометки: вопросы задаются снова, пока extra.site_stage не задан или
    вещество не убрано (волна ЗА-1)."""
    for attr in ("_air_stage_asked", "_air_doubts_asked"):
        if hasattr(ctx, attr):
            try:
                delattr(ctx, attr)
            except Exception:
                pass


def _asked_marks(ctx) -> set:
    """Пометки сомнений-просьб этой загрузки базы (см. reset_stage_question):
    множество на самом объекте ctx — в context.json не пишется, после
    перечитывания базы пусто."""
    marks = getattr(ctx, "_air_doubts_asked", None)
    if not isinstance(marks, set):
        marks = set()
        try:
            setattr(ctx, "_air_doubts_asked", marks)
        except Exception:
            pass
    return marks


def site_stage(ctx) -> str:
    """Стадия, по которой площадка отчитывается.

    extra['site_stage'] («строительство» | «эксплуатация» | «все») — решение
    пользователя. Без него стадия «строительство» выводится только по явным
    признакам стройки (ревью Opus, К1):
      * объект «подлежит постановке на учёт» или с РНС без кода НВОС; с
        кодом НВОС — только если ничто не указывает на действующее
        предприятие (не I–II категория, учётные источники — стройки или их
        нет; см. construction_object): стройка, поставленная на учёт во
        время работ, остаётся стройкой (объект А, код НВОС
        получен при строительстве), а завод с РНС на реконструкцию цеха —
        вопрос пользователю (ambiguous_construction);
      * нет объекта на учёте и нет учётных источников, а проектный документ
        (ООС) прямо называет источники/вещества строительства (объекты проверки: раздел
        ООС стройки, стадии в таблицах) или отходы стадии «строительство» в
        таблицах отходов ООС (extra.oos_wastes) — _project_build_basis.
    Объект с кодом НВОС без РНС/статуса (завод, котельная, АБЗ) или учётные
    источники (инвентаризация, отчёт ПЭК) — действующее предприятие: фильтра
    стадий нет (""), стадию площадки предлагают вопросом. Раньше стройкой
    становился любой АБЗ («асфальт» в названии установки) и завод с ООС
    реконструкции цеха.

    Правило ОДНО для всех документов (Х-24): ПНООЛР, программа и отчёт ПЭК,
    инвентаризации, паспорта отходов (waste_passport.site_stage — обёртка:
    «все» → без фильтра), запрос ТУ. Раньше «ООС стройки без объекта на учёте»
    по отходам знали только паспорта и инвентаризация отходов — ПНООЛР брал у
    отхода двух стадий норматив эксплуатации, инвентаризация — стройки.
    Нераспознанное значение extra.site_stage («стройка») — как «не задано»
    (стадия по данным базы) плюс сомнение stage_value_doubt; раньше паспорта
    брали его как есть.

    Стадия не угадывается («», вопрос пользователю; ревью Х-24, второй
    заход): у «реконструкции?» (ambiguous_construction) и тогда, когда код
    НВОС не прошёл проверку (has_registered_object — False), — прежнее
    правило паспортов; и когда стройку называют только таблицы отходов ООС, а
    источники выбросов / вещества явно — эксплуатация
    (stage_conflict_question): иначе выбросы эксплуатации молча выпадали из
    отчётности."""
    st = user_stage(ctx)
    if st:
        return st
    if construction_object(ctx) is not None:
        return STAGE_BUILD
    # «реконструкция?» — вопрос пользователю и без фильтра, даже когда код
    # НВОС не прошёл проверку (нет «-П», ошибка распознавания: has_registered_object
    # даёт False) — иначе строки стройки ООС молча делали стройплощадкой завод
    # II категории с РНС, а stage_reason писал «фильтр стадий не применяется»
    # (прежнее правило паспортов; ревью Х-24, второй заход)
    if has_registered_object(ctx) or has_fact_sources(ctx) \
            or ambiguous_construction(ctx) is not None:
        return ""
    basis = _project_build_basis(ctx)
    if basis == "отходы" and _explicit_oper_air(ctx):
        # стройка только по таблицам отходов ООС, а источники выбросов /
        # вещества явно — эксплуатация: признаки противоречат, стадия не
        # угадывается (фильтра нет, все выбросы в отчётности) — вопрос
        # пользователю (stage_conflict_question; ревью Х-24, второй заход)
        return ""
    return STAGE_BUILD if basis else ""


def _explicit_oper_air(ctx) -> list:
    """Источники выбросов и строки веществ (extra.emission_sources,
    extra.air_substances) с явной стадией «эксплуатация» — названной в
    документе, не угаданной по названию/соседям (stage_is_explicit)."""
    e = _extra(ctx)
    return [it for key in ("emission_sources", "air_substances") for it in e.get(key) or []
            if isinstance(it, dict) and stage_is_explicit(it)
            and norm_stage(it.get("stage")) == STAGE_OPER]


def _oper_air_label(items: list) -> str:
    """«ИЗАВ №0001, №0002, вещества 0301…» — для вопроса о стадии."""
    nums, codes = [], []
    for it in items:
        num = str(it.get("number") or "").strip()
        if num:
            if f"№{num}" not in nums:
                nums.append(f"№{num}")
        else:
            code = str(it.get("code") or "").strip()
            if code and code not in codes:
                codes.append(code)
    parts = []
    if nums:
        parts.append("ИЗАВ " + ", ".join(nums[:5]) + ("…" if len(nums) > 5 else ""))
    if codes:
        parts.append("вещества " + ", ".join(codes[:5]) + ("…" if len(codes) > 5 else ""))
    return "; ".join(parts) or f"{len(items)} записей"


def stage_conflict_question(ctx) -> str:
    """Вопрос о стадии площадки, когда её признаки противоречат друг другу
    (ревью Х-24, второй заход): объекта на учёте и учётных источников нет,
    таблицы отходов ООС называют отходы стадии «строительство»
    (_project_build_basis — «отходы»), а источники выбросов / вещества — явно
    эксплуатация, и ни одного явно строительного. Стадия тогда не
    угадывается: site_stage — «» (фильтра нет, все выбросы и отходы в
    отчётности), а пользователь выбирает стадию. Раньше (Х-24, первый заход)
    стройка по отходам молча отрезала все выбросы эксплуатации — пересчёт
    давал пустой перечень веществ без единого сомнения. Пусто — противоречия
    нет или стадия задана пользователем."""
    if user_stage(ctx) or construction_object(ctx) is not None:
        return ""
    if has_registered_object(ctx) or has_fact_sources(ctx) \
            or ambiguous_construction(ctx) is not None:
        return ""
    if _project_build_basis(ctx) != "отходы":
        return ""
    oper = _explicit_oper_air(ctx)
    if not oper:
        return ""
    return ("признаки стадии площадки противоречат друг другу: таблицы отходов "
            "проектного документа (ООС) называют отходы стадии «строительство», а "
            f"источники выбросов / вещества — только эксплуатацию ({_oper_air_label(oper)}), "
            "явно строительных среди них нет; объекта на учёте и учётных источников "
            "в базе нет — фильтр стадий не применяется, все источники и отходы идут "
            "в отчётность; " + stage_pick("укажите", "строительство", "эксплуатация", "все"))


def other_stage_air_question(ctx) -> str:
    """Вопрос о стадии площадки, когда стадию «строительство» программа
    вывела сама по явным строкам / источникам строительства проектного
    документа (объекта на учёте, объекта-стройки и учётных источников нет —
    _project_build_basis), а документ так же явно называет и ИЗАВ / строки
    веществ ЭКСПЛУАТАЦИИ (stage_is_explicit; угаданная по названию/соседям
    стадия — не улика): выбросы эксплуатации в массы и в документы воздуха
    не идут, и раньше — молча, пока их веществ нет в перечне (Х-92 п. 1;
    пробник ревьюера B14 ЗБ-1, случай D; ЗА-25). Сомнение-просьба держится,
    пока пользователь не задаст extra.site_stage. Пусто — стадия задана
    пользователем, площадка — объект-стройка (с РНС — факт; с кодом НВОС —
    у умолчания свой вопрос, default_construction_reason), фильтра стадий нет
    или явной эксплуатации в базе нет."""
    if user_stage(ctx) or site_stage(ctx) != STAGE_BUILD:
        return ""
    if construction_object(ctx) is not None:
        return ""
    oper = [it for it in _explicit_oper_air(ctx)
            if _real_pollutants(it.get("pollutants")) or norm_code(it.get("code"))]
    if not oper:
        return ""
    foreign = other_stage_codes(ctx)
    codes: list = []
    total = Decimal(0)
    for it in oper:
        rows = it.get("pollutants") if "pollutants" in it else [it]
        for p in rows or []:
            if not isinstance(p, dict):
                continue
            code = norm_code(p.get("code"))
            if code and code in foreign and code not in codes:
                codes.append(code)
            if "pollutants" in it:
                t = _dec(p.get("t_year"))
                if t is not None and t > 0:
                    total += t
    what = _oper_air_label(oper)
    if codes:
        what += ("; только у эксплуатации, в массы стройки не идут: " + ", ".join(codes[:6])
                 + ("…" if len(codes) > 6 else ""))
    if total > 0:
        what += f"; Σ {_t_plain(total)} т/год по этим ИЗАВ"
    return ("стадия площадки «строительство» выведена программой по явным строкам и "
            "источникам строительства проектного документа (объекта на учёте и учётных "
            "источников в базе нет), но документ так же явно называет и эксплуатацию "
            f"({what}): выбросы эксплуатации в массы и в документы воздуха не идут — если "
            "площадка отчитывается и по эксплуатации (действующий объект, реконструкция), "
            + stage_pick("укажите", "все", "эксплуатация") + "; если это стройплощадка — "
            "подтвердите, выбрав в том же поле «строительство»")


def stage_gaps(ctx) -> list:
    """Открытые вопросы о стадии площадки одним списком — для пробелов
    документов (одинаково во всех: воздух — инвентаризация, НДВ, программа и
    отчёт ПЭК, 2-ТП, декларация о плате; отходы — ПНООЛР, инвентаризация,
    паспорта, ТУ): нераспознанное значение extra.site_stage
    (stage_value_doubt), противоречие признаков стадии
    (stage_conflict_question), явная эксплуатация, не идущая в отчётность при
    стадии, выведенной программой (other_stage_air_question, Х-92 п. 1).
    Пусто — вопросов нет."""
    out = []
    for f in (stage_value_doubt, stage_conflict_question, other_stage_air_question):
        try:
            text = f(ctx)
        except Exception:
            text = ""
        if text and text not in out:
            out.append(text)
    return out


def _project_build_basis(ctx) -> str:
    """По чему проектный документ называет стройку площадки без объекта на
    учёте и без учётных источников: «источники» — источник/вещество с явной
    стадией «строительство» (не угаданной по названию/соседям); «отходы» —
    строка таблицы отходов ООС стадии «строительство» (extra.oos_wastes —
    стадия из заголовка таблицы ООС: «…при строительстве…», табл. 7.5
    объекта А); пусто — ни того ни другого. Объект и учёт здесь не
    проверяются — это делает site_stage до вызова."""
    e = _extra(ctx)
    for key in ("emission_sources", "air_substances"):
        for it in e.get(key) or []:
            if isinstance(it, dict) and stage_is_explicit(it) \
                    and norm_stage(it.get("stage")) == STAGE_BUILD:
                return "источники"
    if any(isinstance(x, dict) and norm_stage(x.get("stage")) == STAGE_BUILD
           for x in e.get("oos_wastes") or []):
        return "отходы"
    return ""


def stages_present(ctx) -> set:
    """Стадии, названные у источников/сводок площадки."""
    e = _extra(ctx)
    out = set()
    for key in ("emission_sources", "air_substances"):
        for it in e.get(key) or []:
            if isinstance(it, dict) and norm_stage(it.get("stage")):
                out.add(norm_stage(it.get("stage")))
    return out


def _in_stage(item: dict, stage: str) -> bool:
    if stage in ("", STAGE_ALL):
        return True
    st = norm_stage(item.get("stage"))
    return st == stage or not st        # неизвестную стадию не прячем


def _numbered(s: dict) -> bool:
    return has_digits(effective_number(s.get("number"), s.get("name")))


def report_sources(ctx) -> list:
    """Источники отчётной стадии (неизвестная стадия остаётся в перечне).

    Запись без цифрового номера («Участок №1» в графе номера → номер пуст)
    в перечень не идёт, когда в стадии есть пронумерованные источники: в
    инвентаризации каждый ИЗАВ нумеруется, а участок расчёта рядом с «6001
    Строительная площадка» — его часть; она остаётся в базе с сомнением,
    пока эколог не проставит номер (unnumbered_sources). Если номеров нет ни
    у одного источника (ИП, котельная: ИИ номеров не нашёл), перечень
    составляется из безномерных — пустая инвентаризация при посчитанных
    массах хуже (ревью пачки 4)."""
    stage = site_stage(ctx)
    mine = [s for s in (_extra(ctx).get("emission_sources") or [])
            if isinstance(s, dict) and _in_stage(s, stage)]
    if not any(_numbered(s) for s in mine):
        return mine
    return [s for s in mine if _numbered(s)]


def unnumbered_sources(ctx) -> list:
    """Источники без цифрового номера — ждут номера (в перечень отчётной
    стадии не идут, пока рядом есть пронумерованные)."""
    return [s for s in (_extra(ctx).get("emission_sources") or [])
            if isinstance(s, dict) and not _numbered(s)]


def masses_outside_report(ctx, stage: str | None = None) -> list:
    """Источники, чьи т/год идут в массу (mass_sources), но которых нет в
    перечне инвентаризации (report_sources): безномерные рядом с
    пронумерованными. Масса не теряется — о расхождении сообщается."""
    stage = site_stage(ctx) if stage is None else stage
    listed = {id(s) for s in report_sources(ctx)}
    return [s for s in mass_sources(ctx, stage)[0]
            if id(s) not in listed and _real_pollutants(s.get("pollutants"))]


def other_stage_sources(ctx) -> list:
    """Источники другой стадии — в отчётность площадки не идут."""
    stage = site_stage(ctx)
    return [s for s in (_extra(ctx).get("emission_sources") or [])
            if isinstance(s, dict) and not _in_stage(s, stage)]


# ── происхождение масс: проект (ООС/НДВ) или учёт ──────────────────────
# Раздел ООС даёт ПРОЕКТНЫЕ выбросы; в декларацию о плате и 2-ТП (воздух)
# они идут только вместо отсутствующего учёта и с предупреждением — иначе
# плата с проектных масс считается молча (объект Б, топ-10 № 2).
PROJECT_SOURCES = ("ООС", "НДВ", "проект")


def source_label(kind: str, project: bool, docname: str = "") -> str:
    """Метка происхождения по типу документа (intake.classify.kind):
    «ООС» — раздел ООС/ПМООС, «НДВ» — проект НДВ/ПДВ, «проект» — прочая
    проектная документация, пусто — учёт (инвентаризация, отчёт ПЭК)."""
    k = str(kind or "").lower()
    low = norm_name(_cyr(str(docname or "")))
    # инвентаризация и отчёт ПЭК — УЧЁТ, хотя классификатор относит их к
    # «проектным» (реквизиты в них — не наши); иначе инвентаризация завода
    # получала метку «проект» и не считалась фактом. Проектный том ООС / НДВ
    # с голым «ПЭК» в имени — не учёт (то же правило, что у is_ledger_doc)
    if _ledger_kind_name(k, project, low):
        return ""
    if k == "oos" or re.search(r"(?<![а-я])(пм)?оос(?![а-я])", low):
        return "ООС"
    if k == "ndv" or re.search(r"(?<![а-я])(ндв|пдв)(?![а-я])", low):
        return "НДВ"
    return "проект" if project else ""


# «Проект НДВ…», «проект ПДВ…», «Проект нормативов НДВ / ПДВ / допустимых
# выбросов…», «Проект ВСВ…», «Проектная документация НДВ…», «Проект
# разрешения на временные выбросы» — метка вида «НДВ», а не общей «проект»:
# у S2 «НДВ» по умолчанию не признак проекта лимита (_LIMIT_PROJECT_MARKS), и
# ручная метка проекта нормативов или разрешения не должна стать признаком из-за
# слова «проект» в начале (П4-24, общий случай; законный ВСВ действующего
# завода иначе получал «Снять лимит» — Х-296)
# Независимая проверка ЗП-6 (DOCS6-1): не перечень начал, а разбор — после
# «проект…» разделители, скобки и кавычки («Проект: НДВ», «Проект (НДВ)»,
# «Проект «НДВ»», «Проект - НДВ»), слова-связки «документация / значения /
# том», затем вид документа: НДВ/ПДВ/ВСВ, «(предельно) допустимых выбросов»,
# «временно согласованных (разрешённых) выбросов», «нормативов выбросов»,
# «разрешения» — кроме разрешения на строительство, ввод, размещение,
# использование, сброс. «Проект нормативов образования отходов», «Проект
# нормативов допустимых сбросов», «Проектные выбросы (раздел ООС)», «Проект ООС
# (НДВ не разрабатывался)» — общая метка «проект». Независимая проверка ЗП-7
# (М7-12): НДВ/ПДВ/ВСВ с отрицанием за ним («Проект (НДВ не разрабатывался)»,
# «Проект: НДВ не требуется», «Проект: ПДВ — нет», «…НДВ отсутствует») — тоже
# «проект»: проекта нормативов нет. Независимая проверка ЗП-9 (М9-8): отрицание —
# только отрицание САМОГО документа: «не» + разрабатывался/требуется/
# составлялся/предусмотрен/устанавливались/выполнялся/оформлялся/представлен,
# «нет» / «отсутствует» в конце метки или перед закрывающей скобкой. «Проект НДВ
# (не утверждён)», «…, не согласован», «(не включая залповые)», «— не
# стационарные источники», «, нет печати», «(отсутствует подпись)» — метка «НДВ»
# (было: любое «не/нет/отсутств…» после НДВ снимало метку).
# Ревью ЗП-10: отрицание самого документа — и «не имеется / не нужен / не
# применяется / не был разработан», и «нет / отсутствует / не имеется» перед
# концом метки, «)», «,», «;», «.», «:» или тире («Проект НДВ отсутствует,
# разработка запланирована», «Проект НДВ – нет;»). Существование («имеется»,
# «нет», «отсутствует») — отрицание документа, только когда за ним не идёт
# предмет оговорки («, не имеется подписи», «нет печати», «отсутствует подпись»
# — метка «НДВ»)
_NDV_DOC_NEG = (
    r"не\s+(?:был\w*\s+)?(?:разраб|требу|нуж|составл|предусм|устанавл|установл|выполн|оформл|"
    r"представл|предоставл|примен)"
    r"|(?:нет|отсутств\w*|не\s+(?:име|существ)\w*|не\s+было)(?![а-яa-z])[\s»\"”]*(?:[),;.:\-–—]|$)")
_NDV_PROJECT_MARK_RX = re.compile(
    r"^проект\w*[\s:«\"“„(\-–—.,]+"
    r"(?:(?:документаци\w*|значени\w*|том\w*)[\s:«\"“„(\-–—.,]+)*(?:нормативов\s+)?"
    r"(?:(?:ндв|пдв|всв)(?![а-яa-z])"
    r"(?![\s()«»\"“”„.,:;\-–—]*(?:" + _NDV_DOC_NEG + r"))"
    r"|(?:предельно[\s-]+)?допустим\w*\s+выброс"
    r"|временно[\s-]+(?:согласованн|разрешенн)\w*\s+выброс"
    r"|(?<=нормативов\s)выброс"
    r"|разрешени\w*(?![а-яa-z])(?!\s+на\s+(?:строительств|ввод|размещени|использовани|сброс)))")
# «Нормативов …» — только нормативы выбросов: «Проект нормативов образования
# отходов», «Проект нормативов ООС» — общая метка «проект», как до ЗП-6.
# Метка «проект» — СЛОВО в начале source, а не начало строки: существительное
# «проект / проекта / проектом…» (любой падеж и число) и прилагательное
# «проектн…» целиком — «проектная / проектной / проектно-сметная
# документация», «Проектн. документация», «Проектные выбросы (раздел ООС)»,
# «Проектный расчёт», «Проектные массы стройки» (иначе плата Р1 декларации
# по проектной массе стройки без учёта — П4-24). Не метка — только названные
# характеристики объекта «проектная мощность / производительность» и слова с
# другим продолжением корня: «проектирование не велось…», «проектировщик…»
# (масса с такой ручной пометкой — учётная, иначе Р1 0,00 вместо массы учёта)
_PROJECT_WORD_RX = re.compile(
    r"^(?:проект(?:а|у|ом|е|ы|ов|ам|ами|ах)?(?![а-яa-z])"
    r"|проектн\w*(?![а-яa-z])(?!\s+(?:мощност|производительн)))")


def _mark_text(source) -> str:
    """source для сравнения с метками: без пробелов и кавычек в начале,
    casefold, «ё» → «е» (П4-24 / П4-R6: «Проект ООС», «оос», «ПРОЕКТ»)."""
    s = str(source or "").strip().lstrip("«\"'“„ ").strip()
    return s.casefold().replace("ё", "е")


def project_mark(source) -> str:
    """Метка проектного документа в начале source: «ООС» / «НДВ» / «проект»
    (PROJECT_SOURCES; без учёта регистра и «ё»); пусто — метки нет (учёт,
    разрешение, ручной ввод без метки). «Проект» — словом (_PROJECT_WORD_RX:
    «проект…» и «проектн…» в любой форме — метка; «Проектная мощность /
    производительность…», «проектирование…» — не метка). «Проект НДВ / ПДВ /
    ВСВ / нормативов выбросов (допустимых, НДВ…) / разрешения …», «Проектная
    документация НДВ» — «НДВ»."""
    s = _mark_text(source)
    if not s:
        return ""
    for mark in PROJECT_SOURCES:
        if mark == "проект":
            if not _PROJECT_WORD_RX.match(s):
                continue
            return "НДВ" if _NDV_PROJECT_MARK_RX.match(s) else mark
        if s.startswith(mark.casefold().replace("ё", "е")):
            return mark
    return ""


def has_project_mark(source, marks=PROJECT_SOURCES) -> bool:
    """source начинается с метки проектного документа из marks (по умолчанию
    все метки проекта — PROJECT_SOURCES; S2 передаёт метки проекта лимита) —
    без учёта регистра и с «ё» = «е» (П4-24 / П4-R6: ручная «Проект ООС» или
    «оос» — тоже метка проекта; иначе декларация начисляла плату по проектной
    массе стройки без учёта, а S2 не предлагал снять проектный лимит)."""
    mark = project_mark(source)
    return bool(mark) and mark in tuple(marks or ())


def is_project_mass(source) -> bool:
    """Масса взята из проектной документации, а не из учёта (метка проекта в
    начале source — has_project_mark, без учёта регистра)."""
    return has_project_mark(source)


def project_air_only(ctx) -> bool:
    """Все массы выбросов в базе — проектные (ООС/НДВ), учёта за год нет.

    Пользователь подтверждает, что проектные массы принимаются как факт,
    флагом extra['air_fact_confirmed'] = true (после этого предупреждения
    декларации/2-ТП о проектных массах снимаются)."""
    from ecodoc.core.models import Medium
    if _extra(ctx).get("air_fact_confirmed"):
        return False
    with_mass = [p for p in ctx.pollutants if p.medium == Medium.AIR
                 and any((_dec(getattr(p, k, None)) or 0) > 0
                         for k in ("mass_norm", "mass_limit", "mass_over"))]
    return bool(with_mass) and all(is_project_mass(p.source) for p in with_mass)


def _parse_date(value):
    """«25.06.2026» / «2026-06-25» → date, иначе None."""
    from datetime import date, datetime
    s = str(value or "").strip()
    for fmt in ("%d.%m.%Y", "%Y-%m-%d", "%d/%m/%Y", "%d.%m.%y"):
        try:
            return datetime.strptime(s[:10], fmt).date()
        except ValueError:
            continue
    m = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", s)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            return None
    return None


def construction_months(ctx) -> int | None:
    """Срок строительства в месяцах: extra.construction_months, иначе по РНС
    объекта-стройплощадки (permit_valid_until − permit_date). None — неизвестен:
    проектную массу «за период» к году тогда не приводят (ревью Opus, В5)."""
    e = _extra(ctx)
    raw = e.get("construction_months")
    d = _dec(raw)
    if d is not None and d > 0:
        return int(d)
    for o in getattr(ctx, "objects", None) or []:
        start = _parse_date(getattr(o, "permit_date", ""))
        end = _parse_date(getattr(o, "permit_valid_until", ""))
        if start and end and end > start:
            months = (end.year - start.year) * 12 + end.month - start.month
            if end.day < start.day:
                months -= 1
            return max(1, months)
    return None


def project_mass_unit(ctx) -> str:
    """Единица проектной массы выбросов для текста форм: у стройки раздел ООС
    даёт массу «за период строительства», а не за год."""
    if project_air_only(ctx) and site_stage(ctx) == STAGE_BUILD:
        return "т за период (проект)"
    return "т/год"


def annualized(ctx, value) -> Decimal | None:
    """Проектная масса «за период» в пересчёте на год — только если известен
    срок строительства; иначе None (к году не приводится)."""
    d = _dec(value)
    months = construction_months(ctx)
    if d is None or not months:
        return None
    return (d * Decimal(12) / Decimal(months)).quantize(Decimal("0.000001"))


def other_stage_codes(ctx) -> set:
    """Коды веществ, которые есть ТОЛЬКО у источников/сводок другой стадии."""
    stage = site_stage(ctx)
    if stage in ("", STAGE_ALL):
        return set()
    mine, other = set(), set()
    e = _extra(ctx)
    for s in e.get("emission_sources") or []:
        if not isinstance(s, dict):
            continue
        bucket = mine if _in_stage(s, stage) else other
        for p in s.get("pollutants") or []:
            if isinstance(p, dict) and norm_code(p.get("code")):
                bucket.add(norm_code(p.get("code")))
    for r in e.get("air_substances") or []:
        if isinstance(r, dict) and norm_code(r.get("code")):
            (mine if _in_stage(r, stage) else other).add(norm_code(r.get("code")))
    return other - mine


# ── масса вещества: только т/год, от источников ─────────────────────────
def remember_substance(ctx, code, name, stage="", g_s=None, t_year=None,
                       src="", source="") -> tuple | None:
    """Запомнить строку сводной таблицы веществ (из ООС/НДВ) со стадией и
    ОБЕИМИ единицами. В массу ctx.pollutants её превращает только
    rebuild_air_masses() — после сверки с источниками.

    Возвращает (было, стало), если для того же вещества той же стадии уже
    записано ДРУГОЕ значение т/год (конфликт документов), иначе None."""
    store = _extra(ctx).setdefault("air_substances", [])
    code = norm_code(code) or ""
    stage = norm_stage(stage)
    key = code or norm_name(name)
    # строки печати одного ИЗАВ (_line_of) — не сводные: в них не сливаемся
    rec = next((r for r in store if isinstance(r, dict) and not is_source_line(r)
                and (r.get("code") or norm_name(r.get("name"))) == key
                and norm_stage(r.get("stage")) == stage), None)
    if rec is None:
        rec = {"code": code, "name": _official_name(code) or str(name or ""),
               "stage": stage, "g_s": "", "t_year": "", "t_alt": [], "_src": src,
               "source": str(source or ""),
               "_stage_from": STAGE_FROM_DOC if stage else ""}
        store.append(rec)
    if source and not rec.get("source"):
        rec["source"] = str(source)
    g, t = _dec(g_s), _dec(t_year)
    # масса — обычной десятичной записью (ПЛ-226: str(Decimal) давал «9E-7»);
    # повтор альтернативы ищется по числу — в старых базах она «9E-7»
    if g is not None and g > 0 and not rec.get("g_s"):
        rec["g_s"] = _t_plain(g)
    if t is not None and t > 0:
        if not rec.get("t_year"):
            rec["t_year"] = _t_plain(t)
        elif _dec(rec["t_year"]) != t:
            if not any(_dec(x) == t for x in rec.get("t_alt") or []):
                rec.setdefault("t_alt", []).append(_t_plain(t))
                return (_t_plain(rec["t_year"]), _t_plain(t))
    return None


def _close(a: Decimal, b: Decimal, rel: str = "0.005") -> bool:
    if a == b:
        return True
    top = max(abs(a), abs(b))
    return top > 0 and abs(a - b) <= top * Decimal(rel)


def looks_like_g_s(value, own_g=None, info: dict | None = None) -> str:
    """Причина, по которой «масса т/год» похожа на г/с (пусто — не похожа).

    info — свод по источникам: {'t': Σ т/год, 'g': Σ г/с, 'g_each': [...]}."""
    v = _dec(value)
    if v is None or v <= 0:
        return ""
    g = _dec(own_g)
    # числа в тексте причины — без экспоненты (ПЛ-226): «9E-7» читалось как 9
    tv = _t_plain(v)
    if g is not None and g > 0 and v == g:
        return f"значение {tv} совпадает с г/с той же строки — взято из колонки «г/с»"
    if not info:
        return ""
    t_sum = info.get("t") or Decimal(0)
    if t_sum and _close(v, t_sum):
        return ""
    g_sum = info.get("g") or Decimal(0)
    if g_sum and _close(v, g_sum, "0.001"):
        return (f"значение {tv} совпадает с суммой г/с по источникам ({_t_plain(g_sum)}) — "
                f"это максимальный разовый выброс, а не т/год")
    if any(v == x for x in info.get("g_each") or []):
        return f"значение {tv} совпадает с г/с одного из источников — это не т/год"
    if v < Decimal("0.01") and t_sum and t_sum >= v * 100:
        return (f"значение {tv} на два порядка меньше суммы т/год по источникам "
                f"({_t_plain(t_sum)}) — похоже на г/с")
    return ""


def mass_sources(ctx, stage: str | None = None) -> tuple[list, list]:
    """(источники, чьи т/год идут в массу; проектные источники, которые при
    наличии учётных не суммируются).

    Учёт главнее проекта (dex В3): у действующего предприятия с инвентаризацией
    ООС реконструкции цеха не прибавляет свой «Демонтаж» к массам завода —
    такие источники остаются в перечне, но в массу не идут (сомнение)."""
    stage = site_stage(ctx) if stage is None else stage
    mine = [s for s in (_extra(ctx).get("emission_sources") or [])
            if isinstance(s, dict) and _in_stage(s, stage)]
    fact = [s for s in mine if not is_project_mass(s.get("source"))
            and _real_pollutants(s.get("pollutants"))]
    if not fact:
        return mine, []
    project = [s for s in mine if is_project_mass(s.get("source"))]
    skip = {id(s) for s in project}
    return [s for s in mine if id(s) not in skip], project


def source_totals(ctx, stage: str | None = None) -> dict:
    """Код → {'t', 'g', 'g_each', 't_each', 'name', 'origins', 't_zero'} по
    источникам стадии (при наличии учётных источников — только по учётным,
    см. mass_sources). 't_zero' — строки ИЗАВ ПРОЕКТА (таблица УПРЗА —
    is_text_record, или запись с меткой проекта — is_project_mass), где т/год
    напечатан нулём при г/с > 0 (таблица УПРЗА печатает т/год с 6 знаками:
    «0,000000» у 0143 ИЗАВ 6504 объекта В, лист 148 — ЗП3-Б3): [{'number',
    'g', 'table' — строка таблицы УПРЗА, 'codes' — коды прочих веществ того
    же ИЗАВ}]. Учётные строки (инвентаризация, ПЭК) сюда не идут: т/год 0 при
    г/с > 0 там законен — резервный источник не работал (ревью ЗП-5)."""
    stage = site_stage(ctx) if stage is None else stage
    out: dict = {}
    for s in mass_sources(ctx, stage)[0]:
        if not isinstance(s, dict):
            continue
        for p in s.get("pollutants") or []:
            if not isinstance(p, dict):
                continue
            code = norm_code(p.get("code"))
            if not code:
                continue
            a = out.setdefault(code, {"t": Decimal(0), "g": Decimal(0), "g_each": [],
                                      "t_each": [], "name": str(p.get("name") or ""),
                                      "origins": set(), "t_zero": []})
            g = _dec(p.get("g_s"))
            t = _dec(p.get("t_year"))
            if g is not None and g > 0:
                a["g"] += g
                a["g_each"].append(g)
            if t is not None and t > 0:
                a["t"] += t
                a["t_each"].append(t)
                a["origins"].add(str(s.get("source") or ""))
            elif t is not None and t == 0 and g is not None and g > 0 and (
                    is_text_record(s) or is_project_mass(s.get("source"))):
                a["t_zero"].append({
                    "number": str(s.get("number") or "").strip(), "g": g,
                    "table": is_text_record(s),
                    "codes": [c for c in (norm_code(q.get("code")) for q in s.get("pollutants") or []
                                          if isinstance(q, dict)) if c and c != code]})
    return out


def _summary_t(rec: dict | None, info: dict | None) -> Decimal | None:
    """т/год сводной строки так же, как берёт его пересчёт масс: первое
    положительное из t_year / t_alt, не похожее на г/с; None — нет. Без
    сомнений (для подсказки о соседних веществах ИЗАВ, ЗП3-Б3)."""
    rec = rec or {}
    for cand in [rec.get("t_year")] + list(rec.get("t_alt") or []):
        d = _dec(cand)
        if d is None or d <= 0 or looks_like_g_s(d, rec.get("g_s"), info):
            continue
        return d
    return None


# т/год с 6 знаками: «0,000000» — значение меньше 0,0000005 т
_T_ROUND_HALF = Decimal("0.0000005")
# г/с → т за час работы (3600 с / 10⁶ г) и за год без перерыва (8760 ч)
_G_TO_T_HOUR = Decimal("0.0036")
_G_TO_T_YEAR = Decimal("31.536")


def _round_hours_text(g) -> str:
    """Сколько часов в год источник с выбросом g г/с может работать, чтобы
    т/год при печати с 6 знаками дал «0,000000» (t < 0,0000005): «0,45 ч» /
    «4 с». Факт арифметики, а не догадка (ревью ЗП-5: при г/с 0,12 т/год до 0
    не округляется — так источник работает меньше 4 с в год)."""
    g = _dec(g)
    if g is None or g <= 0:
        return ""
    h = _T_ROUND_HALF / (g * _G_TO_T_HOUR)
    if h >= 1:
        return f"{_t_plain(h.quantize(Decimal('0.1')))} ч"
    if h * 60 >= 1:
        return f"{_t_plain((h * 60).quantize(Decimal('1')))} мин"
    return f"{_t_plain((h * 3600).quantize(Decimal('1')) or Decimal(1))} с"


def _rounded_zero_note(code: str, info: dict | None, totals: dict, summ: dict,
                       t_sum, taken: bool = True, cur=None) -> str:
    """ЗП3-Б3: Σ т/год вещества по ИЗАВ ПРОЕКТА отчётной стадии = 0, а Σ г/с >
    0 (объект В, 0143 ИЗАВ 6504 таблицы УПРЗА: г/с 0,0003064, т/год
    «0,000000», лист 148; source_totals 't_zero' — только строки таблицы
    УПРЗА / проекта, учётный т/год 0 законен). Сомнение-факт без догадки об
    округлении: названо, сколько часов в год источник должен работать, чтобы
    т/год при печати с 6 знаками стал нулём (_round_hours_text). (а) есть
    сводное значение — в базу взято оно (taken) или нет, потому что масса
    введена вручную (cur); если сводное округлением строк источников до 0 не
    объясняется (≥ 0,0000005 т на строку) или у соседнего вещества того же
    ИЗАВ сводное и Σ разошлись — «таблицы проекта противоречат друг другу»;
    (б) сводного нет — масса за период по проекту не определена (0 — не
    рассчитанное значение). Пусто — признака нет: т/год у источников есть,
    г/с тоже 0, строки учётные или даже работа круглый год даёт меньше
    0,0000005 т (ноль — верное значение)."""
    if not info or info.get("t", 0) > 0 or not info.get("t_zero") or not info.get("g"):
        return ""
    rows = info["t_zero"]
    g_max = max((r["g"] for r in rows), default=Decimal(0))
    if g_max * _G_TO_T_YEAR < _T_ROUND_HALF:
        return ""
    nums = sorted({r["number"] or "—" for r in rows})
    izav = "ИЗАВ " + ", ".join(nums[:5]) + ("…" if len(nums) > 5 else "")
    where = "таблица УПРЗА" if all(r.get("table") for r in rows) else "проектный документ"
    g = _t_plain(info["g"])
    hours = (f"т/год с 6 знаками даёт 0, только если источник работает меньше "
             f"{_round_hours_text(g_max)} в год")
    if t_sum is None:
        return (f"{code}: у {izav} ({where}) т/год = 0 при г/с {g} ({hours}) — масса за период "
                f"по проекту не определена (0 — не рассчитанное значение), сверьте со сводной "
                f"таблицей / расчётом")
    why = (f"у {izav} ({where}) т/год вещества {code} = 0 при г/с {g} ({hours}), а сводное — "
           f"{_t_plain(t_sum)} т/год — "
           + ("в базу взято сводное" if taken else
              f"в базу не взято: масса {_t_plain(cur)} т/год введена вручную")
           + "; сверьте таблицы документа")
    clash = []
    if t_sum >= _T_ROUND_HALF * len(rows):
        clash.append(f"{code}: сводная {_t_plain(t_sum)}, у источников 0 — округлением не "
                     f"объясняется")
    for c in sorted({c for r in rows for c in r.get("codes") or []}):
        t_src = (totals.get(c) or {}).get("t") or Decimal(0)
        t_s = _summary_t(summ.get(c), totals.get(c))
        if t_src > 0 and t_s is not None and abs(t_src - t_s) > Decimal("0.05") * max(t_src, t_s):
            clash.append(f"{c}: сводная {_t_plain(t_s)}, источник {_t_plain(t_src)}")
    if clash:
        why += "; таблицы проекта противоречат друг другу (" + "; ".join(clash[:3]) + ")"
    return why


def _origin(info: dict | None, rec: dict, stage: str, from_sources: bool) -> str:
    """Pollutant.source: откуда масса и проектная ли она («ООС (строительство):
    Σ по источникам»). По префиксу «ООС»/«НДВ»/«проект» декларация и 2-ТП
    узнают, что перед ними проектные, а не учётные массы."""
    tail = f" ({stage})" if stage not in ("", STAGE_ALL) else ""
    if from_sources:
        origins = {o for o in (info or {}).get("origins", set()) if o}
        how = "Σ по источникам"
        # все источники с т/год — из проекта одного вида → метка проекта
        if origins and len(origins) == 1 and is_project_mass(next(iter(origins))) \
                and not ((info or {}).get("origins", set()) - origins):
            return f"{next(iter(origins))}{tail}: {how}"
        return f"источники выбросов{tail}"
    label = str(rec.get("source") or "")
    if is_project_mass(label):
        return f"{label}{tail}: сводная таблица"
    return f"сводная таблица{tail}"


def _near_stage(ctx) -> None:
    """Сводной строке без стадии — стадия источников из того же фрагмента
    документа (таблица веществ и таблица источников одного раздела ООС)."""
    e = _extra(ctx)
    near: dict = {}
    for s in e.get("emission_sources") or []:
        if isinstance(s, dict) and s.get("_src") and norm_stage(s.get("stage")):
            near.setdefault(str(s["_src"]), set()).add(norm_stage(s.get("stage")))
    for r in e.get("air_substances") or []:
        if isinstance(r, dict) and not norm_stage(r.get("stage")):
            st = near.get(str(r.get("_src") or ""), set())
            if len(st) == 1:
                r["stage"], r["_stage_from"] = next(iter(st)), STAGE_FROM_NEAR


def _mass_context(ctx) -> tuple[str, dict, list, bool]:
    """(стадия площадки, Σ по источникам, пропущенные проектные источники,
    учёт главнее проекта) — общая часть пересчёта масс и ОЧИСТКИ источников."""
    stage = site_stage(ctx)
    totals = source_totals(ctx, stage)
    _mine, skipped = mass_sources(ctx, stage)
    fact_only = bool(skipped) or (stage in ("", STAGE_ALL) and has_fact_sources(ctx))
    return stage, totals, skipped, fact_only


def _stage_summary(ctx, stage: str, fact_only: bool, totals: dict, doubt) -> tuple[dict, dict]:
    """Сводные строки отчётной стадии, идущие в сводку: (код → строка,
    excluded: код → (вид, подробность)). Строки печати одного ИЗАВ
    (remember_source_line, _line_of) — не сводные и сюда не попадают. У
    площадки с отчётной стадией (стройка по РНС/статусу или extra.site_stage;
    К5) в сводку не идут — каждая с сомнением через doubt(code, value,
    reason, field=None):
      * «legacy» — строка с кодом группы 0401, у которой те же г/с и т/год,
        что у вещества источника/сводной строки (керосин 2732 ИЗАВ 6502 —
        правило Opus «0401 ≡ 2732»);
      * «no_stage» — строка без стадии, когда в базе есть обе стадии;
      * «legacy_group» — ПРОЕКТНАЯ строка с кодом группы 0401, когда у
        источников / в таблице УПРЗА / в сводных строках стадии уже есть
        составляющие группы (2704/2732/2754): группа с составляющими не
        суммируется — и без таблицы УПРЗА (волна ЗА-1, ЗА-27: скан ООС);
      * ПРОЕКТНАЯ строка (ООС/НДВ) с веществом, которого нет ни у одного ИЗАВ
        стадии по таблице УПРЗА документа (по кодам text-записей стадии, не
        по Σ учётных источников), — только при улике, что строка не этой
        стадии: «other_stage» — вещество есть у ИЗАВ другой стадии (2704 с
        листов эксплуатации, лист 88), «wrong_code» — под другим кодом те же
        числа у вещества ИЗАВ этой стадии (объект Б «0033 Сера
        диоксид» = 0330 ИЗАВ 6001). Без улики строка ОСТАЁТСЯ в сводке с
        сомнением «вся ли таблица прочитана»: полнота разбора таблицы не
        гарантирована — нечитаемый лист 166 объекта А (ИЗАВ 6503/6504)
        выбрасывал законные 0123/0143/2754/2908 стройки (волна ЗА-1, ЗА-24).
    Учётные строки (ПЭК, инвентаризация) под правила не подводятся — учёт
    главнее проекта (ревью G2: у стройки с учётом строка ПЭК 0337 выпадала
    из массы с ложной причиной). Общий случай (стадия площадки пуста —
    завод, котельная, ИП; одна стадия в базе) не трогается."""
    e = _extra(ctx)
    filtered = stage not in ("", STAGE_ALL)
    other_present = filtered and bool(stages_present(ctx) - {stage})
    table_recs = [s for s in e.get("emission_sources") or []
                  if isinstance(s, dict) and is_text_record(s)
                  and norm_stage(s.get("stage")) == stage
                  and _real_pollutants(s.get("pollutants"))] if filtered else []
    table_codes = {norm_code(p.get("code")) for s in table_recs
                   for p in s.get("pollutants") or []
                   if isinstance(p, dict) and norm_code(p.get("code"))}
    table_label = table_pages(table_recs) if table_recs else ""
    summ: dict = {}
    pending: dict = {}                  # код → (строка, вид) — ждёт решения
    excluded: dict = {}                 # код → (вид, подробность): в массу не идёт
    for r in e.get("air_substances") or []:
        if not isinstance(r, dict) or is_source_line(r) or not _in_stage(r, stage):
            continue
        if fact_only and is_project_mass(r.get("source")):
            continue                    # сводка проекта при наличии учёта
        key = norm_code(r.get("code")) or ""
        if not key:
            continue
        r_stage = norm_stage(r.get("stage"))
        project = is_project_mass(r.get("source"))
        if filtered and key in LEGACY_GROUP_CODES:
            twin = legacy_twin(ctx, r, r_stage or stage)
            if twin:
                doubt(key, r.get("t_year") or "",
                      f"дубль {twin} с теми же г/с и т/год — устаревший код группы "
                      f"(строка {r.get('_src') or '—'}) в массу не берётся")
                excluded.setdefault(key, ("legacy", twin))
                continue
        if other_present and not r_stage:
            pending.setdefault(key, (r, "no_stage"))
            continue
        if filtered and project and key in LEGACY_GROUP_CODES:
            pending.setdefault(key, (r, "legacy_group"))
            continue
        if table_codes and project and key not in table_codes:
            pending.setdefault(key, (r, "not_in_table"))
            continue
        if key not in summ or (not norm_stage(summ[key].get("stage")) and r_stage):
            summ[key] = r
    # группа 0401 решается последней: её составляющие могут остаться в сводке
    # только что (строка 2732 без таблицы)
    order = sorted(pending.items(), key=lambda kv: kv[1][1] == "legacy_group")
    for key, (r, why) in order:
        if key in summ or key in totals:
            continue                    # код есть по другой строке/источнику
        src = r.get("_src") or "—"
        value = r.get("t_year") or ""
        where = f" ({table_label})" if table_label else ""
        if why == "no_stage":
            doubt(key, value,
                  f"сводная строка без стадии ({src}), а в базе есть "
                  f"источники/строки обеих стадий — отчётность ведётся по стадии «{stage}», "
                  f"в массу (т/год) строка не взята: укажите стадию строки ({AIR_ROW_STAGE_PLACE}) "
                  f"или стадию площадки «{STAGE_WINDOW_WORDS['все']}» ({SITE_STAGE_FIELD})",
                  field=f"вещество (воздух) {key}.stage")
            excluded.setdefault(key, (why, ""))
            continue
        if why == "legacy_group":
            # объект В: «0401 Углеводороды 0,349368» с листов расчёта
            # стройки — группа, а таблица УПРЗА считает её составляющие
            # (2704/2732); это не чужая стадия, а устаревший код. Без
            # таблицы (скан) составляющие ищутся у источников и в сводных
            # строках стадии (объект А: 2732 стройки с листов 35–39)
            comps = [c for c in LEGACY_GROUP_PARTS.get(key, ())
                     if c in table_codes or c in totals or c in summ]
            if not comps:
                summ[key] = r           # составляющих нет — как в общем случае
                continue
            if table_codes and key not in table_codes:
                doubt(key, value,
                      f"устаревший код группы {key} в сводной строке стадии «{stage}» ({src}): "
                      f"в таблице УПРЗА стадии{where} его нет — там составляющие группы "
                      f"{', '.join(comps)}; в массу (т/год) не взят, составляющие считаются "
                      f"по источникам")
            else:
                doubt(key, value,
                      f"устаревший код группы {key} в сводной строке стадии «{stage}» ({src}): "
                      f"у источников / в сводных строках стадии уже есть составляющие группы "
                      f"{', '.join(comps)} — группа с составляющими не суммируется; в массу "
                      f"(т/год) не взят")
            excluded.setdefault(key, (why, ", ".join(comps)))
            continue
        # not_in_table: нужна улика, что строка не этой стадии
        other = [s.get("number") for s in e.get("emission_sources") or []
                 if isinstance(s, dict) and not _in_stage(s, stage)
                 and any(isinstance(p, dict) and norm_code(p.get("code")) == key
                         for p in s.get("pollutants") or [])]
        if other:
            nums = ", ".join(str(n) for n in other[:4])
            doubt(key, value,
                  f"вещество есть в сводной строке стадии «{stage}» ({src}), но ни у одного "
                  f"ИЗАВ этой стадии по таблице УПРЗА{where} его нет — оно у ИЗАВ другой "
                  f"стадии №{nums}; в массу (т/год) не взято — строка, видимо, с листа другой "
                  f"стадии; проверьте документ (сменить стадию площадки: {SITE_STAGE_FIELD})")
            excluded.setdefault(key, ("other_stage", nums))
            continue
        twin = wrong_code_twin(ctx, r, r_stage or stage)
        if twin:
            doubt(key, value,
                  f"код {key} в сводной строке стадии «{stage}» ({src}) искажён: те же числа у "
                  f"вещества {twin} — та же строка под другим кодом; в массу (т/год) не взято, "
                  f"вещество считается по источнику")
            excluded.setdefault(key, ("wrong_code", twin))
            continue
        doubt(key, value,
              f"вещество есть в сводной строке стадии «{stage}» ({src}), но ни у одного ИЗАВ "
              f"этой стадии по таблице УПРЗА{where} его нет; в массу (т/год) взято по сводной "
              f"строке — проверьте, вся ли таблица УПРЗА прочитана (листы приложения с ИЗАВ), "
              f"и документ")
        summ[key] = r
    return summ, excluded


# ── кто записал массу вещества: по источнику значения (ПЛ-49, P8-55 шаг 3) ──
# Запись источника — ctx.provenance[«pollutants[air;code=…].mass_norm»]; её
# пишет приём (intake.crosscheck.note_source в auto_apply / decide / manual,
# backfill_provenance для старых баз; договор с зоной B10):
#   {"src": файл, "page": лист, "quote": цитата, "by": "ai" | "regex" |
#    "user-accepted" | "user", "via": "candidate" | "manual"}.
# Раньше «введено вручную» было всё, что не равно записи пересчёта
# (extra.air_mass_auto), — масса, записанная автоприёмом кандидата ИИ
# (объект Б, снимок 6: 1061 и 0322 с листа 380 ООС эксплуатации), была
# неотличима от ручной и оставалась в перечне стройплощадки.
MASS_BY_USER = ("user", "user-accepted")
MASS_BY_AUTO = ("ai", "regex")
MASS_ORIGIN_AUTO, MASS_ORIGIN_CANDIDATE, MASS_ORIGIN_USER = "auto", "candidate", "user"
# масса не равна значению принятого кандидата, на который указывает запись
# источника (backfill_provenance: принятый кандидат ИИ есть, ручного нет, а
# в базе другое число — пометка "mismatch"; ревью ЗП-1 B14 № 3,
# объект Б, снимок 6: 0322 = 9 при кандидате 0,0000009 листа 380): кто записал
# число — неизвестно, ни ручной, ни автоприёмом её не считаем — вопрос
MASS_ORIGIN_MISMATCH = "mismatch"
MASS_ATTRS = ("mass_norm", "mass_limit", "mass_over")
USER_MASS_SRC = "введено вручную"
_AIR_MASS_KEY = re.compile(r"^pollutants\[air;code=([^\]]*)\]\.(mass_norm|mass_limit|mass_over)$")
# кандидат приёма без кода вещества пишет ключ по наименованию
# («pollutants[air;name=Азота диоксид (Двуокись азота; пероксид азота)].mass_norm»,
# объект Б, снимок 6, лист 132 ООС) — Х-126
_AIR_MASS_NAME_KEY = re.compile(r"^pollutants\[air;name=(.*)\]\.(mass_norm|mass_limit|mass_over)$")


def air_mass_key(code, attr: str = "mass_norm") -> str:
    """Ключ записи источника массы вещества воздуха — как у кандидата приёма
    («pollutants[air;code=0301].mass_norm»)."""
    return f"pollutants[air;code={norm_code(code) or str(code or '').strip()}].{attr}"


def air_mass_name_key(name, attr: str = "mass_norm") -> str:
    """Ключ записи источника массы вещества воздуха БЕЗ кода — по наименованию
    («pollutants[air;name=<norm_name>].mass_norm»; тот же вид, что у
    кандидата приёма без кода — Х-126; читают mass_provenance,
    _name_mass_keys, _user_attrs, снимает drop_mass_provenance). П4-20."""
    from ecodoc.core.sanitize import norm_name
    return f"pollutants[air;name={norm_name(name)}].{attr}"


def _nocode_hand(rec) -> bool:
    """Запись источника массы — ручная правка вещества воздуха БЕЗ кода
    (note_user_mass_edits, П4-20: by user, пометка nocode). Принадлежит
    только веществу без кода: вещество С кодом того же наименования её не
    читает и не снимает (ревью ЗП-5: правка «Взвешенные вещества» без кода
    делала 2902 «введённым вручную», пересчёт его больше не обновлял)."""
    return isinstance(rec, dict) and bool(rec.get("nocode")) and \
        str(rec.get("by") or "") in MASS_BY_USER


def _name_mass_keys(prov: dict, name, attr: str | None = None,
                    hand: bool | None = None) -> list:
    """Ключи записей источника массы по наименованию вещества
    («pollutants[air;name=…]», Х-126): наименование сравнивается после
    sanitize.norm_name («Азота диоксид (Двуокись азота)» ≡ «Азота диоксид»);
    attr None — все три массы. hand: None — все записи; False — без ручных
    записей вещества без кода (_nocode_hand; для вещества С кодом); True —
    только они."""
    from ecodoc.core.sanitize import norm_name
    want = norm_name(name)
    if not want or not isinstance(prov, dict):
        return []
    out = []
    for k in prov:
        m = _AIR_MASS_NAME_KEY.match(str(k))
        if m and (attr is None or m.group(2) == attr) and norm_name(m.group(1)) == want:
            if hand is not None and _nocode_hand(prov.get(k)) != hand:
                continue
            out.append(str(k))
    return out


def mass_provenance(ctx, code, attr: str = "mass_norm", name=None) -> tuple[str, dict | None]:
    """(ключ, запись источника) массы вещества воздуха code из ctx.provenance;
    код в ключе сравнивается после norm_code («301» ≡ «0301»). Записи по
    коду нет, а наименование name задано — запись кандидата по наименованию
    («pollutants[air;name=…]», norm_name; Х-126: объект Б, снимок 6, Азота
    диоксид / Углерод / Керосин листа 132 by ai — без этого вещество с одной
    такой записью считалось «введённым вручную»). Ручная запись вещества БЕЗ
    кода (_nocode_hand, П4-20) — только его: у вещества с кодом того же
    наименования не читается, у вещества без кода (code пуст) — первой.
    Запись — dict, None — записи нет (строка-имя файла, как у полей
    организации, массам не пишется и записью не считается)."""
    prov = getattr(ctx, "provenance", None)
    key = air_mass_key(code, attr)
    if not isinstance(prov, dict):
        return key, None
    rec = prov.get(key)
    if isinstance(rec, dict):
        return key, rec
    want = norm_code(code)
    if want:
        for k, v in prov.items():
            m = _AIR_MASS_KEY.match(str(k))
            if m and m.group(2) == attr and norm_code(m.group(1)) == want and isinstance(v, dict):
                return str(k), v
    keys = (_name_mass_keys(prov, name, attr, hand=False) if want
            else _name_mass_keys(prov, name, attr, hand=True)
            + _name_mass_keys(prov, name, attr, hand=False))
    for k in keys:
        if isinstance(prov.get(k), dict):
            return k, prov[k]
    return key, None


def mass_origin(ctx, code, cur, auto: dict, name=None) -> tuple[str, dict | None]:
    """Кто записал массу (т/год) вещества воздуха code — (вид, запись источника):
      * MASS_ORIGIN_USER — источник говорит «пользователь» (by user /
        user-accepted: ввод вручную, «Взять» в найденных данных, правка во
        вкладке ВЫБРОСЫ — note_user_mass_edits), либо источника нет вовсе и
        масса не равна записи пересчёта extra.air_mass_auto (старые базы без
        кандидатов — как раньше);
      * MASS_ORIGIN_AUTO — масса равна записи пересчёта (её завёл сам
        rebuild_air_masses);
      * MASS_ORIGIN_CANDIDATE — автоприём кандидата: источник via candidate,
        by ai | regex (не ручная; убрать её пересчёт вправе только при условиях
        candidate_mass_hold — проектный документ и стадия не по умолчанию);
      * MASS_ORIGIN_MISMATCH — масса в базе не равна значению принятого
        кандидата: записи источника нет, а пометка расхождения есть
        (note_mass_mismatches — её зовёт crosscheck.backfill_provenance:
        принятый кандидат ИИ есть, ручного нет, число в базе другое), либо
        у записи кандидата "mismatch"/"value" ≠ массе: кто записал число,
        неизвестно — сомнение-просьба с обоими числами, не удаление и не
        «введено вручную» (ревью ЗП-1 B14 № 3).
    cur — текущая масса (Decimal, пусто — 0), auto — extra.air_mass_auto;
    name — наименование вещества: запись кандидата по наименованию (Х-126)."""
    _key, rec = mass_provenance(ctx, code, name=name)
    by = str((rec or {}).get("by") or "")
    if by in MASS_BY_USER:
        return MASS_ORIGIN_USER, rec
    code = norm_code(code)
    cur = _dec(cur) or Decimal(0)
    if code in auto and (_auto_is(cur, auto.get(code))
                         or (not auto.get(code) and not cur)):
        return MASS_ORIGIN_AUTO, rec
    if rec is not None and rec.get("via") == "candidate" and by in MASS_BY_AUTO:
        if record_value_mismatch(rec, cur):
            return MASS_ORIGIN_MISMATCH, rec
        return MASS_ORIGIN_CANDIDATE, rec
    if rec is None:
        mark = mass_mismatch_mark(ctx, code)
        if mark is not None and record_value_mismatch(mark, cur):
            return MASS_ORIGIN_MISMATCH, mark
    return MASS_ORIGIN_USER, rec


# пометки расхождения «масса в базе ≠ принятый кандидат» — отдельно от
# записей источника (ctx.provenance[ключ] не заводится: авторство числа не
# приписывается ни кандидату, ни пользователю), в ctx.provenance[MISMATCH_NS]
# = {ключ массы: {"src", "page", "quote", "by": ai|regex, "via": "candidate",
# "mismatch": значение кандидата в т}}
MISMATCH_NS = "_air_mass_mismatch"


def mass_mismatch_mark(ctx, code, attr: str = "mass_norm") -> dict | None:
    """Пометка расхождения массы вещества воздуха code (note_mass_mismatches)
    или None; код сравнивается после norm_code."""
    prov = getattr(ctx, "provenance", None)
    marks = prov.get(MISMATCH_NS) if isinstance(prov, dict) else None
    if not isinstance(marks, dict):
        return None
    want = norm_code(code)
    for k, v in marks.items():
        m = _AIR_MASS_KEY.match(str(k))
        if m and m.group(2) == attr and norm_code(m.group(1)) == want and isinstance(v, dict):
            return v
    return None


def note_mass_mismatches(ctx, store) -> int:
    """Пометки расхождения масс веществ воздуха (ревью ЗП-1 B14 № 3) по
    хранилищу кандидатов store: у массы (mass_norm / mass_limit / mass_over)
    в базе нет записи источника, принятый кандидат ИИ / разбора текста по
    этому ключу есть (с файлом), ручного кандидата нет, а число в базе не
    равно ни одному принятому значению (в тоннах) — пометка
    ctx.provenance[MISMATCH_NS][ключ]. Объект Б, снимок 6: 0322 = 9 при
    кандидате 0,0000009 листа 380 (старая ошибка записи малых чисел) — без
    пометки пересчёт считал её «введённой вручную». Пометки пересобираются
    при каждом вызове (кандидат удалён, масса исправлена или получила
    источник — пометки нет). Зовётся из crosscheck.backfill_provenance (приём,
    перед ОЧИСТКОЙ). → число пометок."""
    from ecodoc.core.models import Medium
    if ctx is None or store is None:
        return 0
    try:
        from ecodoc.intake.candidates import ACCEPTED, MANUAL
        from ecodoc.intake.crosscheck import to_tonnes
    except Exception:
        return 0
    if not isinstance(getattr(ctx, "provenance", None), dict):
        ctx.provenance = {}
    prov = ctx.provenance
    air = {}
    for p in ctx.pollutants:
        c = norm_code(getattr(p, "code", ""))
        if getattr(p, "medium", None) == Medium.AIR and c and c not in air:
            air[c] = p
    by_key: dict = {}
    for c in getattr(store, "items", None) or []:
        m = _AIR_MASS_KEY.match(str(getattr(c, "key", "") or ""))
        if m and getattr(c, "state", "") == ACCEPTED:
            by_key.setdefault((norm_code(m.group(1)), m.group(2)), []).append(c)
    marks: dict = {}
    for (code, attr), cands in by_key.items():
        p = air.get(code)
        cur = _dec(getattr(p, attr, None)) if p is not None else None
        if not cur:
            continue
        key, rec = mass_provenance(ctx, code, attr, name=getattr(p, "name", None))
        if rec is not None or any(getattr(c, "method", "") == MANUAL for c in cands):
            continue
        vals = [(_dec(to_tonnes(c.value, c.unit)), c) for c in cands]
        vals = [(v, c) for v, c in vals if v is not None]
        if not vals or any(v == cur for v, _c in vals):
            continue
        with_file = [(v, c) for v, c in vals if getattr(c, "file", "")]
        if not with_file:
            continue
        v, c = next(((v, c) for v, c in with_file if str(getattr(c, "quote", "") or "").strip()),
                    with_file[0])
        marks[air_mass_key(code, attr)] = {"src": c.file, "page": int(getattr(c, "page", 0) or 0),
                      "quote": str(getattr(c, "quote", "") or "")[:200],
                      "by": "regex" if getattr(c, "method", "") == "regex" else "ai",
                      "via": "candidate", "mismatch": _t_plain(v)}
    if marks:
        prov[MISMATCH_NS] = marks
    else:
        prov.pop(MISMATCH_NS, None)
    return len(marks)


def record_value_mismatch(rec, cur) -> str:
    """Значение кандидата (т/год, без экспоненты), на которое указывает
    запись источника массы, когда оно НЕ равно массе в базе cur: пометка
    "mismatch" (crosscheck.backfill_provenance — принятый кандидат ИИ есть,
    ручного нет, число в базе другое) или "value" записи. Пусто — записи
    значения нет или число совпадает (масса — значение кандидата)."""
    if not isinstance(rec, dict):
        return ""
    now = _dec(cur) or Decimal(0)
    for k in ("mismatch", "value"):
        raw = rec.get(k)
        if raw is None or str(raw).strip() == "":
            continue
        v = _dec(raw)
        if v is None:
            return str(raw).strip()
        return "" if v == now else _t_plain(v)
    return ""


def candidate_is_project(rec) -> bool:
    """Кандидат записи источника взят из ПРОЕКТНОГО документа (ООС, НДВ, ПОС
    и прочий проект — метка source_label не пуста; вид по имени файла,
    analyzer.source_kind), а не из учётного (отчёт ПЭК, инвентаризация, 2-ТП,
    декларация, журнал). Файла нет или вид не определить — не проектный
    (масса факта защищена: ничего не убираем по догадке)."""
    src = str((rec or {}).get("src") or "").strip()
    if not src or src == USER_MASS_SRC:
        return False
    try:
        from ecodoc.ai.analyzer import source_kind
        kind, project, _lab = source_kind(src)
    except Exception:
        return False
    return bool(source_label(kind, project, src))


def candidate_mass_hold(ctx, rec) -> str:
    """Почему массу автоприёма кандидата (MASS_ORIGIN_CANDIDATE) пересчёт и
    ОЧИСТКА НЕ убирают у вещества, которое по правилам стадии в сводку не
    идёт; пусто — убрать можно. Убирается только проектная масса (кандидат
    из ООС / НДВ / проекта — правило стадии проектных таблиц о ней) при
    стадии площадки, которая не умолчание (default_stage_note пуст: задана
    пользователем или выведена по явным признакам). Масса учётного документа
    (отчёт ПЭК, 2-ТП, декларация — факт) и любая масса при стадии по
    умолчанию (объект с кодом НВОС и РНС, М10; нераспознанный
    extra.site_stage) остаются с сомнением: у завода с ООС реконструкции
    иначе снималась фактическая масса эксплуатации по неподтверждённой
    стадии (ревью ЗП-1 B14 № 1)."""
    why = []
    if not candidate_is_project(rec):
        why.append("документ учётный, не проектный (не ООС / НДВ / проект) — это масса "
                   "факта, правило стадии проектных таблиц её не снимает")
    if default_stage_note(ctx):
        why.append("стадия площадки не подтверждена (принята по умолчанию) — по ней массу "
                   "автоприёма не убираем")
    return "; ".join(why)


def _t_plain(d) -> str:
    """Масса без экспоненты: Decimal('9E-7') → «0.0000009» (в отчёте приёма
    «9E-7 т/год» читается как девять тонн) — общий формат core.num.plain
    (ПЛ-226): так же масса пишется в базу (air_substances, air_mass_auto)."""
    from ecodoc.core import num
    v = _dec(d)
    return num.plain(v) if v is not None else str(d or "")


_EXP_NUM = re.compile(r"\s*[-+]?\d+(?:[.,]\d+)?[eE][-+]?\d{1,3}\s*")


def _plain_if_exp(value):
    """Строка-число с экспонентой («9E-7», «4.12E-8», «7.7e-07») → обычная
    запись того же числа («0.0000009»); остальное — как есть."""
    if isinstance(value, str) and _EXP_NUM.fullmatch(value):
        d = _dec(value)
        if d is not None:
            return _t_plain(d)
    return value


def plain_mass_strings(ctx) -> int:
    """Массы, которые база хранит строками, — к обычной десятичной записи,
    если записаны с экспонентой (ПЛ-226: до правки str(Decimal) давал «9E-7»
    в extra.air_mass_auto, extra.air_substances[].g_s / t_year / t_alt; так
    же бывает в extra.emission_sources[].pollutants[].g_s / t_year). Число не
    меняется — только запись. Ответ — сколько значений переписано."""
    e = _extra(ctx)
    n = 0
    auto = e.get("air_mass_auto")
    if isinstance(auto, dict):
        for k, v in list(auto.items()):
            nv = _plain_if_exp(v)
            if nv is not v:
                auto[k] = nv
                n += 1
    rows = [r for r in e.get("air_substances") or [] if isinstance(r, dict)]
    for s in e.get("emission_sources") or []:
        if isinstance(s, dict):
            rows += [p for p in s.get("pollutants") or [] if isinstance(p, dict)]
    for r in rows:
        for k in _UNIT_KEYS:
            nv = _plain_if_exp(r.get(k))
            if nv is not r.get(k):
                r[k] = nv
                n += 1
        alts = r.get("t_alt")
        if isinstance(alts, list):
            new = [_plain_if_exp(x) for x in alts]
            if any(a is not b for a, b in zip(alts, new)):
                n += sum(1 for a, b in zip(alts, new) if a is not b)
                r["t_alt"] = new
    return n


def _auto_is(cur, stored) -> bool:
    """Масса cur равна записи пересчёта stored (extra.air_mass_auto) — по
    ЧИСЛУ, а не по строке: запись бывает и старой («4.12E-8», до ПЛ-226), и
    новой («0.0000000412»); пустая запись — не равна ничему."""
    if stored in (None, ""):
        return False
    s, c = _dec(stored), _dec(cur)
    return s is not None and c is not None and s == c


def _cand_where(rec: dict | None) -> str:
    """«Раздел ПД №8_ООС.pdf, лист 380» — файл и лист записи источника."""
    rec = rec or {}
    src = str(rec.get("src") or "").strip() or "файл не записан"
    try:
        page = int(rec.get("page") or 0)
    except (TypeError, ValueError):
        page = 0
    return f"{src}, лист {page}" if page > 0 else src


def _cand_how(rec: dict | None) -> str:
    """«записана автоприёмом кандидата ИИ (файл, лист N)»."""
    who = "кандидата разбора текста" if (rec or {}).get("by") == "regex" else "кандидата ИИ"
    return f"записана автоприёмом {who} ({_cand_where(rec)})"


def _hand_mass_text(cur, rec: dict | None) -> str:
    """Почему масса считается ручной — для сомнения «введённое руками не
    трогаем». «Введена или правлена вручную» — только когда так говорит
    запись источника (by user); записи нет — честно: источник не записан,
    считаем ручной (ревью ЗП-1 B14 № 3: 0322 = 9 объекта Б, снимок 6 — запись
    старой ошибки малых чисел, а не ввод пользователя)."""
    by = str((rec or {}).get("by") or "")
    cur = _t_plain(cur)
    if by == "user-accepted":
        return f"масса {cur} т/год выбрана пользователем в найденных данных ({_cand_where(rec)})"
    if by == "user":
        return f"масса {cur} т/год введена или правлена вручную"
    return (f"масса {cur} т/год: источник значения не записан, с записью пересчёта не "
            f"совпадает — считаем введённой вручную")


def _mismatch_text(cur, rec: dict | None) -> str:
    """Сомнение-просьба о массе MASS_ORIGIN_MISMATCH: что в базе, что у
    принятого кандидата и где он (файл, лист)."""
    who = "кандидат разбора текста" if (rec or {}).get("by") == "regex" else "кандидат ИИ"
    return (f"в базе {_t_plain(cur)} т/год, а принятый {who} — {record_value_mismatch(rec, cur)} "
            f"т/год ({_cand_where(rec)}): число в базе с найденным не совпадает, а кто его "
            f"записал, неизвестно (нет ни записи ручного ввода, ни автоприёма этого числа) — "
            f"сверьте массу с листом документа")


def drop_mass_provenance(ctx, code, name=None) -> list:
    """Убрать записи источника масс (mass_norm / mass_limit / mass_over)
    вещества воздуха code — вещество убрано из перечня; с наименованием name
    — и записи кандидата по наименованию («pollutants[air;name=…]», Х-126);
    ручную запись вещества БЕЗ кода (_nocode_hand) снимает только вызов без
    кода — убрано вещество без кода, а не его двойник с кодом (П4-20, ревью
    ЗП-5). → удалённые ключи."""
    prov = getattr(ctx, "provenance", None)
    want = norm_code(code)
    if not isinstance(prov, dict) or not (want or name):
        return []
    gone = []
    for k in list(prov.keys()):
        m = _AIR_MASS_KEY.match(str(k))
        if want and m and norm_code(m.group(1)) == want:
            prov.pop(k, None)
            gone.append(str(k))
    for k in _name_mass_keys(prov, name, hand=False if want else None):
        prov.pop(k, None)
        gone.append(k)
    marks = prov.get(MISMATCH_NS)
    if isinstance(marks, dict):
        # пометки расхождения (note_mass_mismatches) у убранного вещества — тоже
        for k in list(marks.keys()):
            m = _AIR_MASS_KEY.match(str(k))
            if want and m and norm_code(m.group(1)) == want:
                marks.pop(k, None)
        if not marks:
            prov.pop(MISMATCH_NS, None)
    return gone


def note_user_mass_edits(prev, ctx, src: str = USER_MASS_SRC) -> list:
    """Массы веществ воздуха (mass_norm / mass_limit / mass_over), изменённые
    вручную во вкладке ВЫБРОСЫ (ctx против prev — базы на диске до
    сохранения, gui/server.api_context_save), получают запись источника
    {"src": «введено вручную», "page": 0, "quote": "", "by": "user", "via":
    "manual"} — как crosscheck.manual. Иначе масса, записанная автоприёмом
    кандидата ИИ и поправленная руками, по прежней записи «by ai» считалась
    бы не ручной, и пересчёт масс убрал бы вещество, которое по правилам
    стадии в сводку не идёт (ПЛ-49: ручной ввод не трогаем). Очищенное поле
    и удалённое вещество запись теряют. Вещества с кодом сопоставляются по
    коду (norm_code), запись — по коду; вещества БЕЗ кода — по наименованию
    (norm_name), запись — под ключом по наименованию (air_mass_name_key,
    П4-20: правка 320 → 0,32 у вещества без кода не защищалась, и признак S1
    «вещество без кода с массой автоприёма» после «Проверить заново» снова
    предлагал удалить запись). prev None (площадки на диске ещё нет) —
    автоприёма не было, ничего не помечается.
    → список ключей, получивших запись «user»."""
    from ecodoc.core.models import Medium
    from ecodoc.core.sanitize import norm_name
    if prev is None or ctx is None:
        return []
    if not isinstance(getattr(ctx, "provenance", None), dict):
        ctx.provenance = {}
    prov = ctx.provenance

    def _air(c) -> dict:
        out: dict = {}
        for p in getattr(c, "pollutants", None) or []:
            code = norm_code(getattr(p, "code", ""))
            if getattr(p, "medium", None) == Medium.AIR and code and code not in out:
                out[code] = p
        return out

    def _air_no_code(c) -> dict:
        out: dict = {}
        for p in getattr(c, "pollutants", None) or []:
            if getattr(p, "medium", None) != Medium.AIR or norm_code(getattr(p, "code", "")):
                continue
            nm = norm_name(getattr(p, "name", ""))
            if nm and nm not in out:
                out[nm] = p
        return out

    before, now = _air(prev), _air(ctx)
    nc_before, nc_now = _air_no_code(prev), _air_no_code(ctx)
    noted: list = []

    # вещества с кодом: ручные записи веществ БЕЗ кода (_nocode_hand, П4-20)
    # им не принадлежат — ни правка, ни удаление вещества с кодом их не снимают
    for code in set(before) - set(now):
        drop_mass_provenance(ctx, code, getattr(before[code], "name", None))
    for code, p in now.items():
        old = before.get(code)
        for attr in MASS_ATTRS:
            new_v = _dec(getattr(p, attr, None))
            old_v = _dec(getattr(old, attr, None)) if old is not None else None
            if (new_v or Decimal(0)) == (old_v or Decimal(0)):
                continue
            key, rec = mass_provenance(ctx, code, attr, name=getattr(p, "name", None))
            if _AIR_MASS_NAME_KEY.match(key):
                # запись кандидата по наименованию (Х-126) о новом числе больше
                # не говорит — снимается; ручная запись — по коду
                prov.pop(key, None)
                key = air_mass_key(code, attr)
            if not new_v:
                if rec is not None:
                    prov.pop(key, None)
                continue
            prov[key] = {"src": src, "page": 0, "quote": "", "by": "user", "via": "manual"}
            noted.append(key)
    # вещества без кода — по наименованию (П4-20), запись с пометкой nocode
    # (_nocode_hand): читает её только вещество без кода
    coded_names = {norm_name(getattr(p, "name", "")) for p in now.values()}
    for nm in set(nc_before) - set(nc_now):
        name = getattr(nc_before[nm], "name", None)
        # ручные записи ушедшего вещества без кода — всегда; записи кандидата
        # по наименованию — если имя не у живого вещества с кодом (его записи)
        for k in _name_mass_keys(prov, name, hand=None if nm not in coded_names else True):
            prov.pop(k, None)
    for nm, p in nc_now.items():
        old = nc_before.get(nm)
        for attr in MASS_ATTRS:
            new_v = _dec(getattr(p, attr, None))
            old_v = _dec(getattr(old, attr, None)) if old is not None else None
            if (new_v or Decimal(0)) == (old_v or Decimal(0)):
                continue
            # прежняя запись по наименованию о новом числе больше не говорит —
            # снимается (запись кандидата, Х-126, — только если у имени нет
            # двойника с кодом: тогда она его); очищенное поле записи не имеет
            for k in _name_mass_keys(prov, getattr(p, "name", None), attr,
                                     hand=None if nm not in coded_names else True):
                prov.pop(k, None)
            if not new_v:
                continue
            key = air_mass_name_key(getattr(p, "name", None), attr)
            prov[key] = {"src": src, "page": 0, "quote": "", "by": "user", "via": "manual",
                         "nocode": True}
            noted.append(key)
    return noted


def _drop_excluded(ctx, stage: str, summ: dict, excluded: dict, totals: dict,
                   auto: dict, doubt) -> list:
    """Вещество, которое по правилам стадии в сводку не идёт (сводная строка
    в excluded) и у которого не осталось ни источника, ни строки отчётной
    стадии, из ctx.pollutants убирается (в документы стройплощадки не
    попадает, К5) — [(вещество — масса, причина)], если массу завёл сам
    пересчёт (равна extra.air_mass_auto) или автоприём кандидата ИИ / разбора
    текста (источник via candidate, by ai | regex — ПЛ-49, P8-55 шаг 3:
    «масса … записана автоприёмом кандидата ИИ (файл, лист N) … — из перечня
    убрано», запись источника удаляется) — масса автоприёма только
    проектного документа (ООС / НДВ / проект) и только при стадии площадки не
    по умолчанию (candidate_mass_hold; ревью ЗП-1 B14 № 1: масса отчёта ПЭК
    завода с ООС реконструкции при стадии по умолчанию — факт, остаётся с
    сомнением, где названы файл и лист). Масса, не равная значению принятого
    кандидата (MASS_ORIGIN_MISMATCH, ревью № 3), — тоже сомнение-просьба с
    обоими числами, без удаления. Введённое руками не трогаем
    (mass_origin): источник «пользователь» (by user / user-accepted) или
    источника нет и масса не равна записи пересчёта, заполненный лимит (ВСВ,
    mass_limit — его ставит пользователь или приём из НДВ/разрешения,
    пересчёт о нём не знает) или масса сверх лимита — вещество остаётся с
    сомнением, в котором названы эти значения (волна ЗА-1, ЗА-26). Если
    стадия площадки — умолчание (объект с кодом НВОС и РНС), причина и
    сомнение говорят об этом (ЗА-31)."""
    from ecodoc.core.models import Medium
    removed: list = []
    note = default_stage_note(ctx)
    tail = f"; {note}" if note else ""
    for p in list(ctx.pollutants):
        code = norm_code(p.code)
        if p.medium != Medium.AIR or code not in excluded or code in totals or code in summ:
            continue
        cur = _dec(p.mass_norm) or Decimal(0)
        kind, detail = (excluded[code] if isinstance(excluded[code], tuple)
                        else (excluded[code], ""))
        why = {"legacy": "дубль вещества с кодом группы (0401 ≡ 2732)"
                         + (f": {detail}" if detail else ""),
               "legacy_group": f"устаревший код группы {code}: в перечне стадии «{stage}» "
                               f"уже есть составляющие группы ({detail or '2704/2732/2754'}) — "
                               f"группа с составляющими не суммируется",
               "no_stage": "сводная строка без стадии при обеих стадиях в базе",
               "other_stage": f"вещества нет ни у одного ИЗАВ стадии «{stage}» по таблице "
                              f"УПРЗА — оно у ИЗАВ другой стадии №{detail or '—'}",
               "wrong_code": f"код строки искажён — те же числа у вещества {detail}",
               "not_in_table": f"вещества нет ни у одного ИЗАВ стадии «{stage}» по таблице УПРЗА"
               }.get(kind, kind)
        hand: list = []          # защищает ручной ввод: масса, лимит, сверх лимита
        hold: list = []          # масса не ручная, но убирать её пересчёт не вправе
        origin, rec = mass_origin(ctx, code, cur, auto, name=p.name)
        if origin == MASS_ORIGIN_USER:
            hand.append(_hand_mass_text(cur, rec))
        elif origin == MASS_ORIGIN_MISMATCH:
            hold.append(_mismatch_text(cur, rec))
        elif origin == MASS_ORIGIN_CANDIDATE:
            # убирается только проектная масса при стадии не по умолчанию
            # (ревью ЗП-1 B14 № 1: завод с ООС реконструкции, масса отчёта ПЭК)
            why_hold = candidate_mass_hold(ctx, rec)
            if why_hold:
                hold.append(f"масса {_t_plain(cur)} т/год {_cand_how(rec)}: {why_hold}")
        limit = _dec(p.mass_limit) or Decimal(0)
        over = _dec(p.mass_over) or Decimal(0)
        if limit > 0:
            hand.append(f"задан лимит (ВСВ) mass_limit = {_t_plain(limit)} т/год")
        if over > 0:
            hand.append(f"задана масса сверх лимита mass_over = {_t_plain(over)} т/год")
        if not hand and not hold:
            ctx.pollutants.remove(p)
            auto.pop(code, None)
            # запись источника убранной массы не нужна (ПЛ-49): иначе она
            # «приписала» бы источник веществу, заведённому потом заново
            drop_mass_provenance(ctx, code, p.name)
            if origin == MASS_ORIGIN_CANDIDATE:
                reason = (f"масса {_t_plain(cur)} т/год {_cand_how(rec)}, а по документам "
                          f"вещество в сводку стадии «{stage}» не идёт ({why}) — из перечня "
                          f"убрано")
            else:
                reason = (f"масса была заведена пересчётом по сводной строке, которая "
                          f"в сводку стадии «{stage}» не идёт ({why}); вещества нет ни "
                          f"у одного источника отчётной стадии — из перечня убрано")
            removed.append((f"{code} {p.name} — {_t_plain(cur)} т/год".strip(), reason + tail))
        else:
            if origin == MASS_ORIGIN_CANDIDATE and not hold:
                # лимит / масса сверх лимита защищают вещество; откуда сама масса — сказать
                hand.insert(0, f"масса {_t_plain(cur)} т/год {_cand_how(rec)}")
            if hand:
                keep = ("масса оставлена, введённое руками не трогаем; уберите кнопкой "
                        "ОЧИСТКА или " + stage_pick("смените"))
            else:
                # не ручная, но и не убирается (факт / стадия по умолчанию /
                # число не совпадает с кандидатом): ОЧИСТКА её тоже не снимет
                keep = ("масса оставлена (пересчёт и ОЧИСТКА её не убирают): проверьте "
                        "вещество во вкладке ВЫБРОСЫ (не нужно — удалите там) или "
                        + stage_pick("задайте"))
            doubt(code, cur,
                  f"{'; '.join(hold + hand)}, а по документам вещество в сводку стадии "
                  f"«{stage}» не идёт ({why}) — {keep}" + tail,
                  field=f"вещество (воздух) {code} {p.name}".strip())
    return removed


def rebuild_air_masses(ctx) -> dict:
    """Пересчитать массы выбросов (т/год) в ctx.pollutants от источников.

    Правила:
      * масса вещества = Σ т/год по источникам отчётной стадии; если по
        источникам т/год нет — сводное значение той же стадии;
      * сводное и сумма расходятся > 5 % — сомнение с обоими числами
        (в базу идёт сумма по источникам);
      * значение, похожее на г/с, в массу не пишется (и вычищается, если уже
        лежит в базе: совпало с г/с источника, с Σ г/с, на два порядка меньше
        Σ т/год);
      * руками введённую массу не трогаем — только конфликт;
      * строки печати одного ИЗАВ (extra.air_substances с _line_of,
        remember_source_line) — не сводные: в сводку и в сверку не идут;
      * у площадки с отчётной стадией (стройка по РНС/статусу или
        extra.site_stage) в сводку не идут (волна A, зона G2, К5;
        _stage_summary): сводная строка без стадии, когда в базе есть
        источники/строки обеих стадий (объект А: распечатки АТП-Эколог
        листов 143–158 без стадии); строка с кодом группы 0401, у которой те
        же г/с и т/год, что у вещества источника (керосин 2732 ИЗАВ 6502 —
        правило Opus), или рядом с составляющими группы 2704/2732/2754 (и без
        таблицы УПРЗА, ЗА-27); проектная строка с веществом, которого нет ни
        у одного ИЗАВ отчётной стадии по таблице УПРЗА, — только при улике:
        вещество есть у ИЗАВ другой стадии (2704 с листов эксплуатации) или
        под другим кодом те же числа у ИЗАВ этой стадии (искажённый код); без
        улики строка остаётся в сводке с сомнением «вся ли таблица прочитана»
        (ЗА-24). Каждая — сомнение с причиной;
      * вещество, заведённое самим пересчётом по такой строке (масса равна
        записанной в extra.air_mass_auto) или автоприёмом кандидата ИИ /
        разбора текста (источник значения ctx.provenance — via candidate, by
        ai | regex; ПЛ-49, P8-55 шаг 3) — только из проектного документа и
        при стадии площадки не по умолчанию (candidate_mass_hold; масса
        учётного документа или при стадии по умолчанию — сомнение), из
        ctx.pollutants убирается — rep['removed'] с файлом и листом
        кандидата; массу, введённую или правленную руками (источник
        «пользователь» либо источника нет и масса не равна записи пересчёта —
        mass_origin), вещество с заполненным лимитом (mass_limit) / массой
        сверх лимита не трогаем (сомнение с этими значениями: «уберите кнопкой
        ОЧИСТКА», ЗА-26); масса, не равная принятому кандидату
        (MASS_ORIGIN_MISMATCH), — сомнение-просьба с обоими числами;
      * массу, которую по источнику ввёл или выбрал пользователь (by user /
        user-accepted), пересчёт не заменяет — только конфликт (ПЛ-49);
      * вещество, которое есть только у источников/строк ДРУГОЙ стадии
        (other_stage_codes), не удаляется никогда (ревью Opus, К1: у завода с
        ООС реконструкции так пропадали 0301 и 0330). У площадки с отчётной
        стадией (стройка по РНС/статусу, extra.site_stage или явные строки
        стройки) по каждому такому веществу — сомнение «вещество есть только
        у источников другой стадии … уберите кнопкой ОЧИСТКА» (для массы,
        заведённой самим пересчётом до того, как стадия стала известна, —
        с пометкой, откуда масса); у действующего предприятия (стадия
        площадки пуста — объект на учёте, учётные источники, «реконструкция?»)
        все стадии идут в отчётность, сомнений по веществам нет — только
        общее «стадия площадки», когда стадии в базе смешаны (ЗА-30);
      * сомнения-просьбы — вещество остаётся в перечне, пока пользователь не
        уберёт его ОЧИСТКОЙ или не сменит extra.site_stage (чужая стадия;
        масса из проекта при учётных источниках; введённое руками / лимит при
        снятой сводной строке, ЗА-26) — в extra.air_mass_checks не пишутся:
        один раз за загрузку базы (пометка на самом ctx — reset_stage_question),
        снова после ОЧИСТКИ и в каждом приёме (сервер грузит базу на каждый
        запрос), пока вещество в перечне (ЗА-25, второй заход: раньше метка в
        air_mass_checks прятала сомнение по 2704 навсегда). Остальные сомнения
        пересчёта (г/с вместо массы, расхождение сводного с суммой, снятая
        сводная строка) — один раз за всё время базы (метка в air_mass_checks);
      * стройка у объекта с кодом НВОС и РНС — умолчание: спрашивается
        «уточните стадию площадки» один раз за загрузку базы (пометка на
        самом ctx, в базу не пишется) — пока extra.site_stage не задан,
        вопрос возвращается в каждом приёме и каждой ОЧИСТКЕ (волна A, М10;
        ЗА-31), а причины удаления помечены «стадия принята по умолчанию».
    Возвращает {'accepted', 'doubts', 'conflicts', 'removed'} — списки
    кортежей для отчёта приёма: accepted (поле, значение), doubts (поле,
    значение, причина), conflicts (поле, было, стало), removed (вещество —
    масса, причина); функция идемпотентна в пределах одной загрузки базы."""
    from ecodoc.core.models import Medium, Pollutant
    e = _extra(ctx)
    _near_stage(ctx)
    # массы старой базы, записанные с экспонентой («9E-7», ПЛ-226), — к
    # обычной записи (число то же)
    plain_mass_strings(ctx)
    stage, totals, skipped, fact_only = _mass_context(ctx)
    auto = e.setdefault("air_mass_auto", {})
    seen_checks = e.setdefault("air_mass_checks", [])
    asked = _asked_marks(ctx)
    rep = {"accepted": [], "doubts": [], "conflicts": [], "removed": []}
    label = f" ({stage})" if stage not in ("", STAGE_ALL) else ""

    def doubt(code, value, reason, field=None):
        # сомнение-факт: один раз за всё время базы (метка в air_mass_checks)
        mark = f"{code}|{value}|{reason}"
        if mark not in seen_checks:
            seen_checks.append(mark)
            rep["doubts"].append((field or f"вещество (воздух) {code}.mass_norm",
                                  _t_plain(value), reason))

    def ask(code, value, reason, field=None):
        # сомнение-просьба: вещество остаётся в перечне, пока пользователь не
        # уберёт его ОЧИСТКОЙ или не сменит extra.site_stage, — поэтому мимо
        # air_mass_checks (в базу не пишется): один раз за загрузку базы
        # (пометка на самом ctx), снова после ОЧИСТКИ (reset_stage_question)
        # и в каждом приёме — ЗА-25, второй заход: раньше метка в
        # air_mass_checks показывала сомнение по 2704 один раз и прятала его
        # после перечитывания базы, хотя 2704 оставался в перечне стройки
        mark = f"{code}|{value}|{reason}"
        if mark not in asked:
            asked.add(mark)
            rep["doubts"].append((field or f"вещество (воздух) {code}.mass_norm",
                                  _t_plain(value), reason))

    # сводные строки отчётной стадии (К5): у площадки с отчётной стадией
    # строка без стадии при обеих стадиях в базе, дубль группы 0401 и
    # проектная строка с веществом, которого нет ни у одного ИЗАВ стадии по
    # таблице УПРЗА, в сводку не идут — сомнение с причиной (_stage_summary);
    # excluded — коды, у которых после этого не осталось ни источника, ни
    # сводной строки
    summ, excluded = _stage_summary(ctx, stage, fact_only, totals, doubt)

    # подсказки о стадии: решение за экологом, программа не угадывает
    present = stages_present(ctx)
    srcs_all = [s for s in e.get("emission_sources") or [] if isinstance(s, dict)]
    mixed = STAGE_BUILD in present and any(
        norm_stage(s.get("stage")) != STAGE_BUILD for s in srcs_all)
    # нераспознанное значение extra.site_stage — не решение пользователя:
    # стадия выведена по данным базы, вопросы о стадии задаются, как без
    # настройки, и само значение — сомнение-просьба до исправления (Х-24)
    bad_stage = stage_value_doubt(ctx)
    if bad_stage:
        ask("site_stage", unknown_stage_value(ctx), bad_stage, field="стадия площадки")
    # стройку называют только таблицы отходов ООС, а ИЗАВ / вещества явно —
    # эксплуатация: стадия не угадана (фильтра нет), выбросы эксплуатации в
    # массах — вопрос-просьба до ответа: раз за загрузку базы, снова после
    # ОЧИСТКИ (ревью Х-24, второй заход; общий вопрос о смешанных стадиях
    # тогда не нужен — причина та же)
    conflict = stage_conflict_question(ctx) if stage == "" else ""
    if conflict:
        ask("site_stage", "", conflict, field="стадия площадки")
    # стройку программа вывела сама по явным строкам проекта, а ИЗАВ / строки
    # явно эксплуатации в массы не идут — вопрос-просьба до ответа (раз за
    # загрузку, снова после ОЧИСТКИ; Х-92 п. 1, случай D: раньше молча, пока
    # веществ эксплуатации нет в перечне)
    left_out = other_stage_air_question(ctx)
    if left_out:
        ask("site_stage", "", left_out, field="стадия площадки")
    if stage == "" and mixed and not user_stage(ctx) and not conflict:
        doubt("site_stage", "", "в базе есть источники стадии «строительство» и "
              "источники эксплуатации / без стадии, а "
              + (stage_reason(ctx) or "стадия площадки не задана")
              + " — все источники идут в отчётность; если отчётность ведётся по одной "
              "стадии, " + stage_pick("укажите", "строительство", "эксплуатация"),
              field="стадия площадки")
    ambiguous = ambiguous_construction(ctx)
    if stage == "" and ambiguous is not None and not user_stage(ctx):
        doubt("site_stage", "", f"объект «{ambiguous.name or '—'}» с кодом НВОС и "
              + ("разрешением на строительство" if ambiguous.permit_number
                 else "статусом «подлежит постановке на учёт»")
              + f" — {_ambiguity_reason(ctx, ambiguous)}: это стройка, поставленная "
                "на учёт, или реконструкция действующего объекта? Все источники "
                "идут в отчётность; " + stage_pick("укажите", "строительство", "эксплуатация"),
              field="стадия площадки")
    # стройка у объекта с кодом НВОС и РНС — умолчание, не факт (К1 Opus,
    # оговорка; волна A, М10): спросить, а не решить молча
    why_default = default_construction_reason(ctx) if stage == STAGE_BUILD else ""
    if why_default and not getattr(ctx, "_air_stage_asked", False):
        # вопрос держится до ответа: пометка не в extra (в базу не пишется),
        # а на самом объекте ctx — один раз за загрузку базы, снова после
        # перечитывания (ЗА-31: раньше метка в air_mass_checks прятала вопрос
        # навсегда, хотя extra.site_stage так и не задан)
        try:
            setattr(ctx, "_air_stage_asked", True)
        except Exception:
            pass
        co = construction_object(ctx)
        rep["doubts"].append(("стадия площадки", "",
                              f"объект «{getattr(co, 'name', '') or '—'}» с кодом НВОС и "
                              + ("разрешением на строительство" if getattr(co, "permit_number", "")
                                 else "статусом «подлежит постановке на учёт»")
                              + f" принят за стройплощадку по умолчанию ({why_default}): источники и "
                                "вещества эксплуатации в отчётность не идут — "
                                + stage_pick("уточните", "строительство", "эксплуатация", "все")
                                + ": «строительство» — подтвердить, «эксплуатация» или «все стадии» — "
                                "реконструкция действующего объекта; вопрос повторяется при каждом "
                                "приёме и ОЧИСТКЕ, пока стадия не задана"))
    outside = masses_outside_report(ctx, stage)
    if outside:
        nums = ", ".join(f"«{str(s.get('name') or '')[:30]}»" for s in outside[:5]) \
            + ("…" if len(outside) > 5 else "")
        doubt("unnumbered_sources", str(len(outside)),
              f"т/год источников без номера ИЗАВ ({nums}) входят в массы выбросов, "
              f"а в перечне инвентаризации этих источников нет (без номера не "
              f"идут): проставьте номер (0001…, 6001…) или удалите запись, если "
              f"это участок расчёта внутри пронумерованного ИЗАВ",
              field="источники выбросов (без номера)")
    if skipped:
        nums = ", ".join(f"№{s.get('number') or '—'} {str(s.get('name') or '')[:30]}"
                         for s in skipped[:5]) + ("…" if len(skipped) > 5 else "")
        doubt("project_sources", str(len(skipped)),
              f"в базе есть учётные источники (инвентаризация/ПЭК), поэтому "
              f"проектные источники ({skipped[0].get('source')}: {nums}) в массу "
              f"выбросов не суммируются — проект не факт; если это действующие "
              f"источники, внесите их в учёт", field="источники выбросов (проект)")

    for code in sorted(set(totals) | set(summ)):
        info = totals.get(code)
        rec = summ.get(code) or {}
        t_src = info["t"] if info and info["t"] > 0 else None
        t_sum = None
        for cand in [rec.get("t_year")] + list(rec.get("t_alt") or []):
            d = _dec(cand)
            if d is None or d <= 0:
                continue
            why = looks_like_g_s(d, rec.get("g_s"), info)
            if why:
                doubt(code, d, why + " — в массу (т/год) не записано")
                continue
            t_sum = d
            break
        value = t_src if t_src is not None else t_sum
        if t_src is not None and t_sum is not None and \
                abs(t_src - t_sum) > Decimal("0.05") * max(t_src, t_sum):
            doubt(code, t_sum,
                  f"сводное значение {_t_plain(t_sum)} т/год расходится с суммой по "
                  f"источникам {_t_plain(t_src)} т/год больше чем на 5 % — в базу взята "
                  f"сумма по источникам, сверьте таблицы документа")
        # ЗП3-Б3: т/год ИЗАВ проекта = 0 при г/с > 0 — сводное берётся не молча
        # (а, ниже — когда ясно, взято ли оно или масса ручная); без сводного 0
        # не выдаётся за рассчитанное (б — когда масса в базе пуста)
        zero_note = _rounded_zero_note(code, info, totals, summ, t_sum) if t_src is None else ""

        def zero_taken(taken: bool = True, cur=None):
            if zero_note and t_sum is not None:
                doubt(code, t_sum, _rounded_zero_note(code, info, totals, summ, t_sum,
                                                      taken=taken, cur=cur))
        p = next((x for x in ctx.pollutants if x.medium == Medium.AIR
                  and norm_code(x.code) == code), None)
        if p is None:
            name = _official_name(code) or rec.get("name") or (info or {}).get("name") or ""
            p = Pollutant(name=name, code=code, medium=Medium.AIR)
            p.source = _origin(info, rec, stage, t_src is not None)
            ctx.pollutants.append(p)
            auto[code] = ""
            rep["accepted"].append((f"вещество (воздух){label}", f"{code} {name}".strip()))
        cur = _dec(p.mass_norm) or Decimal(0)
        if value is None:
            # т/год нет ни по источникам, ни в сводке; если в базе уже лежит
            # г/с под видом массы — убрать, плата с него считаться не должна
            why = looks_like_g_s(cur, None, info) if cur else ""
            if why:
                doubt(code, cur, why + "; т/год по веществу в документах нет — "
                                       "масса обнулена, заполните вручную")
                p.mass_norm = Decimal(0)
                auto[code] = ""
            if zero_note and not (_dec(p.mass_norm) or 0):
                doubt(code, Decimal(0), zero_note)
            continue
        if cur == value:
            zero_taken()
            continue
        # масса, которую по источнику значения ввёл или выбрал пользователь
        # (by user / user-accepted), пересчётом не заменяется — только
        # конфликт (ПЛ-49; раньше «вещество заведено пересчётом без массы»,
        # air_mass_auto = "", делало заменяемой и её)
        _pkey, prec = mass_provenance(ctx, code, name=p.name)
        by_user = str((prec or {}).get("by") or "") in MASS_BY_USER
        # «равна записи пересчёта» — по числу (_auto_is): запись старой базы
        # «4.12E-8», новой — «0.0000000412» (ПЛ-226)
        stale = (not cur or (not by_user and (
            _auto_is(cur, auto.get(code))
            or (code in auto and auto.get(code) == "")
            or bool(looks_like_g_s(cur, None, info))
            or bool(info and len(info["t_each"]) > 1 and cur in info["t_each"]))))
        if stale:
            if cur and not _auto_is(cur, auto.get(code)):
                doubt(code, cur,
                      (looks_like_g_s(cur, None, info)
                       or f"в базе лежало {_t_plain(cur)} — т/год только одного источника")
                      + f"; заменено на {_t_plain(value)} т/год (Σ по источникам)")
            if prec is not None:
                # масса теперь от пересчёта — запись источника о ней больше не
                # говорит (ПЛ-49), и запись «user» у пустой / нулевой массы
                # тоже (Х-125: иначе следующая Σ считалась вводом пользователя
                # и больше не применялась); запись кандидата по наименованию
                # снимается так же (Х-126)
                ctx.provenance.pop(_pkey, None)
            p.mass_norm = value
            p.source = _origin(info, rec, stage, t_src is not None)
            auto[code] = _t_plain(value)
            rep["accepted"].append((f"вещество (воздух) {code}.mass_norm, т/год",
                                    _t_plain(value)))
            zero_taken()
        else:
            zero_taken(False, cur)
            mark = f"{code}|conflict|{cur}|{value}"
            if mark not in seen_checks:
                seen_checks.append(mark)
                rep["conflicts"].append((f"вещество (воздух) {code}.mass_norm",
                                         _t_plain(cur), _t_plain(value)))
    # вещество, заведённое пересчётом из проекта до появления учёта, у которого
    # в учётных источниках нет, — не удаляется, но помечается
    if fact_only:
        for p in ctx.pollutants:
            code = norm_code(p.code)
            if p.medium != Medium.AIR or code not in auto or code in totals \
                    or code in summ or not is_project_mass(p.source):
                continue
            ask(code, _dec(p.mass_norm) or 0,
                f"масса взята из проекта ({p.source}), а в базе теперь есть "
                f"учётные источники, у которых этого вещества нет — проверьте: "
                f"внесите вещество в учёт или уберите кнопкой ОЧИСТКА")
    # вещества другой стадии, заведённые пересчётом раньше (когда стадия
    # площадки ещё не была известна), — НЕ удаляются (ревью Opus, К1: у завода
    # с ООС реконструкции так пропали 0301 и 0330), а уходят в сомнения;
    # убирает их только пользователь (кнопка ОЧИСТКА или extra.site_stage)
    if stage not in ("", STAGE_ALL):
        foreign = other_stage_codes(ctx)
        other_name = STAGE_OPER if stage == STAGE_BUILD else STAGE_BUILD
        why_stage = stage_reason(ctx) or "стадия площадки не задана"
        for p in list(ctx.pollutants):
            code = norm_code(p.code)
            if p.medium != Medium.AIR or code not in foreign:
                continue
            cur = _dec(p.mass_norm) or Decimal(0)
            # кто записал массу — по источнику значения (ПЛ-49): пересчёт,
            # автоприём кандидата или пользователь; вещество чужой стадии
            # пересчёт не удаляет ни в одном случае (К1), меняется только
            # объяснение, откуда масса
            origin, rec = mass_origin(ctx, code, cur, auto, name=p.name)
            if origin == MASS_ORIGIN_AUTO:
                # масса заведена самим пересчётом по строкам другой стадии,
                # когда стадия площадки ещё не была известна (ЗА-25: 2704
                # эксплуатации с листов 30–34 объекта А при чанках по порядку)
                how = (f"вещество есть только у источников/строк другой стадии: масса {_t_plain(cur)} т/год "
                       f"заведена пересчётом по сводным строкам/источникам стадии «{other_name}», "
                       f"когда отчётная стадия площадки ещё не была известна; теперь отчётность "
                       f"ведётся по стадии «{stage}» ({why_stage}), а у источников/строк этой "
                       f"стадии вещества нет")
            elif origin == MASS_ORIGIN_CANDIDATE:
                how = (f"вещество есть только у источников/строк другой стадии: масса "
                       f"{_t_plain(cur)} т/год "
                       f"{_cand_how(rec)}, а отчётность площадки ведётся по стадии «{stage}» "
                       f"({why_stage}) и у источников/строк этой стадии вещества нет")
            elif origin == MASS_ORIGIN_MISMATCH:
                how = (f"вещество есть только у источников/строк другой стадии: "
                       f"{_mismatch_text(cur, rec)}; отчётность площадки ведётся по стадии "
                       f"«{stage}» ({why_stage})")
            else:
                how = (f"вещество есть только у источников другой стадии, а отчётность "
                       f"площадки ведётся по стадии «{stage}» ({why_stage})")
            ask(code, cur,
                how + " — масса оставлена в базе (пересчёт чужую стадию не удаляет); "
                "уберите вещество кнопкой ОЧИСТКА или " + stage_pick("смените"),
                field=f"вещество (воздух) {code} {p.name}".strip())
    # вещество, заведённое самим пересчётом (или автоприёмом кандидата ИИ —
    # ПЛ-49) по сводной строке, которая теперь в сводку не идёт (без стадии /
    # дубль 0401 / нет у ИЗАВ стадии), и у которого не осталось ни источника,
    # ни строки отчётной стадии, — из перечня убирается (в документы
    # стройплощадки не попадает, К5); масса, введённая или правленная руками
    # (по источнику значения — mass_origin), остаётся с сомнением-просьбой
    # (_drop_excluded, ask: повторяется в каждом приёме и ОЧИСТКЕ, пока
    # вещество в перечне; то же делает ОЧИСТКА источников — clean_sources,
    # с причиной в отчёте)
    rep["removed"].extend(_drop_excluded(ctx, stage, summ, excluded, totals, auto, ask))
    return rep


# ── признак уже испорченных веществ по самим данным базы (ЗП3-5) ────────
# Приём до ЗП-1 / ЗП3-1 писал в перечень веществ то, что массой выброса или
# сброса не является: фон и доли ПДК таблиц ООС (мкг/м³) — веществами без
# кода (объект Б, снимок 7: «Взвешенные вещества» 320 т; объект В, снимок 7: 476 т),
# т/год проекта — в лимит ВСВ (объект А, снимок 15: все 10 веществ, кандидаты
# раздела ООС л. 159; объект Б, снимок 7: 0301 0,88), дождевой / талый сток стройплощадки
# и коды атмосферного воздуха — во вкладку СБРОСЫ. Источника значения
# (ctx.provenance) у этих веществ нет, поэтому признак строится по самим
# полям базы и — если задана папка площадки — по кандидатам приёма
# (candidates.json, только чтение). База здесь НЕ меняется (rebuild_air_masses,
# ОЧИСТКА и clean_context о признаке не знают): убирает пользователь кнопкой
# («Проверка данных», окно ВЫБРОСЫ), а декларация такие записи в плату не
# берёт и называет в предупреждениях.
SUSPECT_DROP, SUSPECT_CLEAR = "drop", "clear"
_SUSPECT_EPS = Decimal("0.000001")
# «… (дождевой сток)», «талый сток», «ливневый сток», «поверхностный сток»
_RUNOFF_RX = re.compile(r"(?<![а-яa-z])(дождев|тал|ливнев|поверхностн)\w*\s+сток")
# ключ кандидата приёма / записи источника значения вещества
_SUBST_MASS_KEY = re.compile(
    r"^pollutants\[(air|water);(code|name)=(.*)\]\.(mass_norm|mass_limit|mass_over)$")
_LIMIT_WORDS = {"mass_limit": "лимит ВСВ", "mass_over": "масса сверх лимита"}


def _medium_value(p) -> str:
    m = getattr(p, "medium", "")
    return str(getattr(m, "value", m) or "").strip().lower()


def _same_mass(a, b) -> bool:
    """Одно и то же число массы (|Δ| ≤ 1e-6)."""
    return a is not None and b is not None and abs(a - b) <= _SUSPECT_EPS


def _exact_name(value) -> str:
    """Наименование для сверки с кандидатом: регистр, ё, пробелы; уточнения в
    скобках остаются («(дождевой сток)» ≠ «(талый сток)»)."""
    return re.sub(r"\s+", " ", str(value or "").lower().replace("ё", "е")).strip()


def _sum_text(d) -> str:
    """Σ сводки (из float air_inventory) — без шума float и хвостовых нулей."""
    from ecodoc.core import num
    v = _dec(d)
    if v is None:
        return str(d or "")
    return num.plain_decimal(v.quantize(Decimal("0.000000001")))


def _site_candidates(site_dir) -> list[dict]:
    """Кандидаты приёма по веществам площадки — ТОЛЬКО чтением: candidates.json
    рядом с context.json (рабочее пространство, intake.candidates.path_for),
    иначе <site_dir>\\_база\\candidates.json (снимок площадки проверки).
    Файла нет или он не читается — кандидатов нет ([]). Элемент: {medium, by
    (code|name), sel, attr, value (Decimal), file, page, state}; значения не
    числом (текст «пищевые отходы сдаются…») не берутся."""
    if not site_dir:
        return []
    import json
    from pathlib import Path
    try:
        base = Path(site_dir)
        path = next((p for p in (base / "candidates.json", base / "_база" / "candidates.json")
                     if p.is_file()), None)
        if path is None:
            return []
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, TypeError):
        return []
    items = data.get("items") if isinstance(data, dict) else data
    out = []
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict):
            continue
        m = _SUBST_MASS_KEY.match(str(it.get("key") or ""))
        v = _dec(it.get("value")) if m else None
        if v is None:
            continue
        out.append({"medium": m.group(1), "by": m.group(2), "sel": m.group(3).strip(),
                    "attr": m.group(4), "value": v, "file": str(it.get("file") or ""),
                    "page": it.get("page") or 0, "state": str(it.get("state") or "")})
    return out


# Метки проектного документа, которые S2 считает признаком проекта у лимита
# ВСВ / массы сверх лимита. «НДВ» по умолчанию НЕ признак (ревью ЗП-3 B14 № 3):
# у действующего предприятия ВСВ в проекте НДВ законно равен т/год источника
# в текущем состоянии — так ВСВ и устанавливается; переключатель —
# ai_pollutant_suspects(..., ndv_is_project=True).
_LIMIT_PROJECT_MARKS = ("ООС", "проект")


def _limit_marks(ndv_is_project: bool) -> tuple:
    return _LIMIT_PROJECT_MARKS + (("НДВ",) if ndv_is_project else ())


def _water_rates() -> tuple[dict, set]:
    """Позиции ставок платы за сбросы (rates_nvos: water каждого года и общий
    раздел water): (код → множество norm_name позиций с этим кодом, norm_name
    всех позиций, в т. ч. «имя:…» без кода). Справочник не читается — пусто
    (тогда признак (в) ставится только по перечню воздуха)."""
    codes: dict = {}
    names: set = set()
    try:
        from ecodoc.core.refdata import rates_nvos
        r = rates_nvos() or {}
    except Exception:
        return codes, names
    tables = [((t or {}).get("water") or {}) for t in (r.get("rates_by_year") or {}).values()]
    tables.append(r.get("water") or {})
    for table in tables:
        if not isinstance(table, dict):
            continue
        for k, row in table.items():
            if not isinstance(row, dict):
                continue                                # служебные ключи «_note»
            nm = norm_name(row.get("name"))
            if nm:
                names.add(nm)
            key = str(k).strip()
            if key.isdigit():
                full = re.sub(r"\s+", " ", str(row.get("name") or "")).strip()
                codes.setdefault(norm_code(key) or key, {})[nm] = full
    return codes, names


def _water_rate_name(nm: str, names) -> bool:
    """norm_name записи — позиция ставок за сбросы: совпадает с ней или
    начинается с неё целым словом («марганец и его соединения» — «марганец»)."""
    return bool(nm) and any(nm == w or nm.startswith(w + " ") for w in names if w)


def _air_code_in_water(data, code: str, name) -> str:
    """S3 (в): код записи сбросов — из перечня атмосферного воздуха, а вещество
    — не вещество сбросов. Не признак: код есть среди кодов ставок платы за
    сбросы и наименование — позиция под этим кодом (0143 «Аммоний-ион», 1502
    «Взвешенные вещества»…), либо наименование — любая позиция ставок за
    сбросы (вещество сбросов с чужим кодом: ставка находится по наименованию —
    declaration_nvos.calc._find_rate). Перечень воздуха не читается — признака нет."""
    try:
        from ecodoc.core.refdata import official_air
        air_codes = official_air() or {}
    except Exception:
        return ""
    if code not in air_codes:
        return ""
    w_codes, w_names = data.water_rates()
    nm = norm_name(name)
    here = w_codes.get(code) or {}
    if _water_rate_name(nm, here) or _water_rate_name(nm, w_names):
        return ""
    official = _short_name(air_codes.get(code) or "")
    label = _short_name(name)
    named = f"наименование «{label}» не позиция" if label else "наименования нет — это не позиция"
    if here:
        water = "», «".join(sorted(v for v in here.values() if v))
        return (f"код {code} в перечне веществ атмосферного воздуха — «{official}», в ставках "
                f"платы за сбросы под этим кодом — «{water}»; {named} ставок за сбросы — код и "
                f"вещество не сходятся, вероятно, вещество выбросов попало во вкладку СБРОСЫ")
    return (f"код {code} — из перечня веществ атмосферного воздуха («{official}»), а запись во "
            f"вкладке СБРОСЫ: среди кодов ставок платы за сбросы его нет, {named} ставок за "
            f"сбросы — вероятно, вещество выбросов не в той среде")


class _SuspectData:
    """Общие данные одной проверки признаков — считаются по требованию и один
    раз: кандидаты площадки, Σ сводки по источникам, т/год строк ИЗАВ,
    позиции ставок за сбросы."""

    def __init__(self, ctx, site_dir=None, ndv_is_project: bool = False):
        self.ctx = ctx
        self.cands = _site_candidates(site_dir)
        self.limit_marks = _limit_marks(ndv_is_project)
        self._totals: dict | None = None
        self._rows: dict | None = None
        self._project: dict = {}
        self._water: tuple | None = None

    def water_rates(self) -> tuple[dict, set]:
        if self._water is None:
            self._water = _water_rates()
        return self._water

    def totals(self) -> dict:
        """Код → Σ т/год сводки air_inventory.substance_totals (та же сводка,
        что у инвентаризации, НДВ, 2-ТП и декларации); сбой — {}."""
        if self._totals is None:
            out: dict = {}
            try:
                from ecodoc.development.air_inventory import substance_totals
                for r in substance_totals(self.ctx) or []:
                    code = norm_code(r.get("code"))
                    t = r.get("t_year")
                    if code and t:
                        out[code] = out.get(code, Decimal(0)) + Decimal(repr(round(float(t), 9)))
            except Exception:
                out = {}
            self._totals = out
        return self._totals

    def total_all(self) -> Decimal:
        return sum(self.totals().values(), Decimal(0))

    def izav_rows(self, code) -> list:
        """[(№ ИЗАВ, т/год)] строк вещества code у всех источников базы."""
        if self._rows is None:
            rows: dict = {}
            e = self.ctx.extra if isinstance(getattr(self.ctx, "extra", None), dict) else {}
            for s in e.get("emission_sources") or []:
                if not isinstance(s, dict):
                    continue
                for q in s.get("pollutants") or []:
                    if not isinstance(q, dict):
                        continue
                    c, t = norm_code(q.get("code")), _dec(q.get("t_year"))
                    if c and t is not None and t > 0:
                        rows.setdefault(c, []).append((str(s.get("number") or "").strip(), t))
            self._rows = rows
        return self._rows.get(norm_code(code), [])

    def project_label(self, file: str) -> str:
        """Метка проектного документа файла кандидата («ООС» / «НДВ» / «проект»,
        source_label по виду файла — как у candidate_is_project); пусто —
        учётный документ или вид не определить."""
        if file not in self._project:
            label = ""
            if candidate_is_project({"src": file}):
                try:
                    from ecodoc.ai.analyzer import source_kind
                    kind, project, _lab = source_kind(file)
                    label = source_label(kind, project, file)
                except Exception:
                    label = ""
            self._project[file] = label
        return self._project[file]

    def candidate(self, medium: str, p, attr: str, value, marks: tuple | None = None) -> dict | None:
        """Кандидат приёма из ПРОЕКТНОГО документа (candidate_is_project) с тем
        же ключом вещества (код или наименование) и тем же значением; None — нет.
        marks — только документы с этими метками (S2: без «НДВ» по умолчанию)."""
        if not self.cands:
            return None
        code = norm_code(getattr(p, "code", ""))
        name = _exact_name(getattr(p, "name", ""))
        for c in self.cands:
            if c["medium"] != medium or c["attr"] != attr or not _same_mass(c["value"], value):
                continue
            if c["by"] == "code":
                if not code or norm_code(c["sel"]) != code:
                    continue
            elif not name or _exact_name(c["sel"]) != name:
                continue
            label = self.project_label(c["file"])
            if label and (marks is None or label in marks):
                return c
        return None


def _short_name(value, limit: int = 60) -> str:
    """Официальное наименование для текста причины: длинное — по слову с «…»."""
    s = re.sub(r"\s+", " ", str(value or "")).strip()
    if len(s) <= limit:
        return s
    cut = s[:limit].rsplit(" ", 1)[0] if " " in s[:limit] else s[:limit]
    return cut.rstrip(" ,;:(/-") + "…"


def _cand_place(c: dict) -> str:
    page = c.get("page") or 0
    return f"«{c.get('file') or '—'}»" + (f", лист {page}" if page else "")


def _user_attrs(ctx, p, medium: str) -> set:
    """Массы записи, которые ввёл или выбрал пользователь (источник значения by
    user / user-accepted — ввод вручную, «Взять», правка во вкладке): такие
    признак не помечает — ручной ввод не трогается."""
    prov = getattr(ctx, "provenance", None)
    if not isinstance(prov, dict) or not prov:
        return set()
    code, nn = norm_code(getattr(p, "code", "")), norm_name(getattr(p, "name", ""))
    out = set()
    for k, rec in prov.items():
        if not isinstance(rec, dict) or str(rec.get("by") or "") not in MASS_BY_USER:
            continue
        m = _SUBST_MASS_KEY.match(str(k))
        if not m or m.group(1) != medium:
            continue
        sel = m.group(3).strip()
        # ручная запись вещества БЕЗ кода (П4-20) — не запись его двойника с
        # кодом того же наименования (ревью ЗП-5)
        if (m.group(2) == "code" and code and norm_code(sel) == code) or \
                (m.group(2) == "name" and nn and norm_name(sel) == nn
                 and not (code and _nocode_hand(rec))):
            out.add(m.group(4))
    return out


def _from_fact_document(ctx, code, attr: str, name) -> bool:
    """Источник значения массы — учётный документ (отчёт ПЭК, инвентаризация,
    разрешение, 2-ТП: файл есть, но не проектный) — масса факта, признак её
    не помечает."""
    _k, rec = mass_provenance(ctx, code, attr, name=name)
    return bool(rec) and bool(str(rec.get("src") or "").strip()) and not candidate_is_project(rec)


def _water_mass_records(ctx, p) -> list[dict]:
    """Записи источника значения масс записи сбросов p — аналог mass_provenance
    для воды: ключи «pollutants[water;code=…].<масса>» (код — norm_code) и
    «pollutants[water;name=…].<масса>» (наименование — norm_name), все три массы."""
    prov = getattr(ctx, "provenance", None)
    if not isinstance(prov, dict) or not prov:
        return []
    code, nn = norm_code(getattr(p, "code", "")), norm_name(getattr(p, "name", ""))
    out = []
    for k, rec in prov.items():
        m = _SUBST_MASS_KEY.match(str(k))
        if not m or m.group(1) != "water" or not isinstance(rec, dict):
            continue
        sel = m.group(3).strip()
        if (m.group(2) == "code" and code and norm_code(sel) == code) or \
                (m.group(2) == "name" and nn and norm_name(sel) == nn):
            out.append(rec)
    return out


def _water_fact_origin(ctx, p) -> str:
    """Масса записи сбросов — из учёта, а не из проекта: source записи не пуст
    и не метка проектного документа (is_project_mass) или источник значения
    массы указывает на учётный документ (файл есть, candidate_is_project
    ложно: отчёт ПЭК, 2-ТП (водхоз), протокол КХА…). Пусто — признака учёта нет
    (source пуст / проектный и учётного источника значения нет)."""
    src = str(getattr(p, "source", "") or "").strip()
    if src and not is_project_mass(src):
        return src
    for rec in _water_mass_records(ctx, p):
        file = str(rec.get("src") or "").strip()
        if file and not candidate_is_project(rec):
            return file
    return ""


def _rate_name_without_code(name) -> bool:
    """Наименование — позиция ставок воздуха БЕЗ кода (ключ «имя:…»: фосген,
    пыль каменного угля…): такое вещество законно записано без кода (плата по
    наименованию — declaration_nvos.calc._find_rate)."""
    nm = norm_name(name)
    if not nm:
        return False
    try:
        from ecodoc.core.refdata import rates_nvos
        by_year = rates_nvos().get("rates_by_year") or {}
    except Exception:
        return False
    for table in by_year.values():
        for k, row in ((table or {}).get("air") or {}).items():
            if isinstance(row, dict) and not str(k).isdigit() and norm_name(row.get("name")) == nm:
                return True
    return False


def _air_record_suspect(ctx, data: _SuspectData, p) -> str:
    """S1: вещество воздуха без кода с массой автоприёма (код пуст, mass_norm > 0,
    source пуст) — фон / доля ПДК таблицы документа, а не т/год."""
    norm = _dec(getattr(p, "mass_norm", None)) or Decimal(0)
    if norm_code(getattr(p, "code", "")) or norm <= 0 or str(getattr(p, "source", "") or "").strip():
        return ""
    if _rate_name_without_code(p.name) or _from_fact_document(ctx, "", "mass_norm", p.name):
        return ""
    parts = ["вещество без кода с массой автоприёма: вероятно, фоновая концентрация или "
             "доля ПДК из таблицы документа (мкг/м³), а не масса т/год; масса не входит "
             "в сводку по источникам"]
    guess = codes_for_name(p.name)
    g = guess[0] if len(guess) == 1 else ""
    if g:
        official = _official_name(g)
        have = any(_medium_value(x) == "air" and norm_code(x.code) == g
                   for x in getattr(ctx, "pollutants", None) or [])
        parts.append(f"по наименованию это вещество с кодом {g}"
                     + (f" «{_short_name(official)}»" if official else "")
                     + (" — оно уже есть в перечне с кодом" if have else ""))
    totals = data.totals()
    if g and g in totals:
        if norm > totals[g]:
            parts.append(f"масса {_t_plain(norm)} т больше Σ сводки по {g} "
                         f"({_sum_text(totals[g])} т)")
    else:
        whole = data.total_all()
        if whole > 0 and norm > whole:
            parts.append(f"масса {_t_plain(norm)} т больше всей сводки выбросов по "
                         f"источникам ({_sum_text(whole)} т)")
    c = data.candidate("air", p, "mass_norm", norm)
    if c:
        parts.append(f"значение — из {_cand_place(c)}")
    return "; ".join(parts)


# Метки пересчёта масс СТРОЙКИ (rebuild_air_masses → _origin при стадии
# площадки «строительство», у источников нет одной метки проекта):
# «источники выбросов (строительство)», «сводная таблица (строительство)».
# Выбросы стройки — только проектные (ПОС / ООС; объект А: «сводная
# таблица (строительство)» — таблица ООС без метки), учётного лимита у них
# нет — для S2 это как пустой source: признак проекта решает кандидат. Голые
# «источники выбросов» / «сводная таблица» (стадия не задана) и «…
# (эксплуатация)» — массы действующего предприятия по учётным источникам
# (инвентаризация, source пуст): это учётное происхождение, как требует
# Х-296 (ревью ЗП-4: иначе законный ВСВ = т/год ИЗАВ завода без
# разрешения в source снова получал «Снять лимит» по кандидату ООС
# реконструкции).
_BUILD_RECOUNT_LABEL_RX = re.compile(
    rf"^(источники выбросов|сводная таблица) \({re.escape(STAGE_BUILD)}\)$")


def _limit_fact_origin(data: _SuspectData, src: str) -> bool:
    """S2 (Х-296): source записи — учётное происхождение лимита, как у воды
    (_water_fact_origin): не пуст, не метка проекта лимита (data.limit_marks:
    «ООС» / «проект»; «НДВ» — только при ndv_is_project — по умолчанию ВСВ в
    проекте НДВ действующего предприятия законен) и не метка пересчёта масс
    стройки (_BUILD_RECOUNT_LABEL_RX). Это разрешение на выброс, решение о
    ВСВ, НДВ / ПДВ, декларация, ручной ввод, а также метки пересчёта масс
    действующего предприятия «источники выбросов» / «сводная таблица» (без
    стадии или «(эксплуатация)»): автоприём пишет в source только метки
    проекта («ООС» / «НДВ» / «проект», intake.crosscheck._pollutant_origin),
    учёт — пусто. Такой лимит по кандидату проектного документа с тем же
    числом не помечается: у действующего завода ВСВ законно совпадает с
    проектным числом (т/год ИЗАВ в ООС реконструкции), а «Снять лимит»
    перенёс бы массу лимита в сверхлимит декларации НВОС и 2-ТП (воздух)."""
    if not src or has_project_mark(src, data.limit_marks):
        return False
    return not _BUILD_RECOUNT_LABEL_RX.match(src)


def _limit_from_legal_ndv(ctx, data: _SuspectData, code, attr: str, name) -> bool:
    """S2 (Х-296, ревью ЗП-4): источник значения лимита / массы сверх лимита
    (mass_provenance) — проект НДВ / ПДВ (метка документа «НДВ»,
    data.project_label), а «НДВ» не признак проекта лимита (ndv_is_project
    выключен — умолчание): ВСВ в проекте НДВ действующего предприятия
    законен, и признак из источника значения значит то же, что метка source
    «НДВ…». Переключатель ndv_is_project включён — решают метка source и
    кандидат, как раньше."""
    if "НДВ" in data.limit_marks:
        return False
    _k, rec = mass_provenance(ctx, code, attr, name=name)
    file = str((rec or {}).get("src") or "").strip()
    return bool(file) and data.project_label(file) == "НДВ"


def _limit_suspect(ctx, data: _SuspectData, p, attr: str, users: set) -> str:
    """S2: лимит ВСВ / масса сверх лимита из проектного документа — только при
    признаке проекта (метка source записи или кандидат проекта с тем же
    значением): у действующего предприятия ВСВ законно равен т/год источника.
    Признак проекта — метки «ООС» / «проект» (строительные и проектные
    таблицы); «НДВ» — только при ndv_is_project (data.limit_marks): ВСВ в
    проекте НДВ действующего предприятия законно равен т/год источника.
    Кандидат проектного документа — признак только при пустом source или
    метке пересчёта масс стройки: source учётного происхождения
    (_limit_fact_origin: разрешение, НДВ, декларация, ручной ввод, пересчёт
    масс действующего предприятия) кандидатом не перебивается (Х-296).
    Источник значения лимита — учётный документ (_from_fact_document) или
    проект НДВ при выключенном ndv_is_project (_limit_from_legal_ndv) —
    признака нет."""
    code = norm_code(getattr(p, "code", ""))
    v = _dec(getattr(p, attr, None))
    if not code or v is None or v <= 0 or attr in users:
        return ""
    if _from_fact_document(ctx, code, attr, p.name):
        return ""
    if _limit_from_legal_ndv(ctx, data, code, attr, p.name):
        return ""
    src = str(getattr(p, "source", "") or "").strip()
    if has_project_mark(src, data.limit_marks):
        proj = f"источник массы — проектный документ («{src}»)"
    elif _limit_fact_origin(data, src):
        return ""
    else:
        c = data.candidate("air", p, attr, v, marks=data.limit_marks)
        if c is None:
            return ""
        proj = f"значение — из проектного документа {_cand_place(c)}"
    norm = _dec(getattr(p, "mass_norm", None)) or Decimal(0)
    rows = sorted({n or "—" for n, t in data.izav_rows(code) if _same_mass(t, v)})
    if rows:
        why = "совпадает с т/год строки ИЗАВ " + ", ".join(rows[:5]) + ("…" if len(rows) > 5 else "")
    elif _same_mass(v, norm):
        why = f"совпадает с массой по нормативу той же записи ({_t_plain(norm)} т)"
    else:
        tot = data.totals().get(code)
        full = sum((_dec(getattr(p, a, None)) or Decimal(0) for a in MASS_ATTRS), Decimal(0))
        if not tot or full <= tot * Decimal("1.05"):
            return ""
        why = (f"вместе с ним масса записи {_t_plain(full)} т больше Σ сводки по источникам "
               f"({_sum_text(tot)} т) более чем на 5 %")
    return (f"{_LIMIT_WORDS[attr]} {_t_plain(v)} т {why}, {proj}: лимит задаётся разрешением "
            f"или решением о ВСВ, а не проектом — значение в плату по лимиту не идёт")


def _water_record_suspect(ctx, data: _SuspectData, p) -> str:
    """S3: запись сбросов — только признаки проекта или явного мусора; вода без
    кода со ставкой по наименованию — законное состояние и не помечается.
    (а) и (б) — только при пустом или проектном происхождении массы: масса
    учётного документа (source / источник значения — отчёт ПЭК, 2-ТП (водхоз)…)
    не помечается — у завода или котельной законен выпуск ливневых сточных вод."""
    code = norm_code(getattr(p, "code", ""))
    masses = [_dec(getattr(p, a, None)) or Decimal(0) for a in MASS_ATTRS]
    fact = _water_fact_origin(ctx, p)
    parts = []
    # (а) значение — кандидат проектного документа с тем же ключом
    for attr, v in zip(MASS_ATTRS, masses):
        c = data.candidate("water", p, attr, v) if v > 0 and not fact else None
        if c:
            parts.append(f"масса {_t_plain(v)} т — из проектного документа {_cand_place(c)}: "
                         f"проектная оценка, а не учётный сброс")
            break
    # (б) сток с площадки из проекта
    low = str(getattr(p, "name", "") or "").lower().replace("ё", "е")
    if not code and not fact and _RUNOFF_RX.search(low):
        parts.append("сток с площадки из проекта (дождевой / талый / ливневый / поверхностный), "
                     "а не сброс через учётный выпуск")
    # (в) код из перечня атмосферного воздуха, которого нет среди кодов ставок
    # платы за сбросы (там пять кодов: 0102, 0143, 1502, 0286, 1503), и
    # наименование — не позиция ставок за сбросы (иначе это вещество сбросов с
    # чужим кодом: ставка находится по наименованию — calc._find_rate)
    if code:
        why = _air_code_in_water(data, code, getattr(p, "name", ""))
        if why:
            parts.append(why)
    # (г) пустая запись
    if not code and sum(masses, Decimal(0)) == 0 and not str(getattr(p, "source", "") or "").strip():
        parts.append("пустая запись без кода и массы — терять нечего")
    return "; ".join(parts)


def _record_suspects(ctx, data: _SuspectData, i: int, p) -> list[dict]:
    medium = _medium_value(p)
    if medium not in ("air", "water"):
        return []
    users = _user_attrs(ctx, p, medium)
    base = {"index": i, "code": norm_code(getattr(p, "code", "")) or str(getattr(p, "code", "") or "").strip(),
            "name": str(getattr(p, "name", "") or ""), "medium": medium}
    total = sum((_dec(getattr(p, a, None)) or Decimal(0) for a in MASS_ATTRS), Decimal(0))
    why = "" if users else (_water_record_suspect(ctx, data, p) if medium == "water"
                            else _air_record_suspect(ctx, data, p))
    if why:
        # запись уходит целиком — по её полям признаки не нужны
        return [{**base, "field": "record", "value": _t_plain(total), "reason": why,
                 "action": SUSPECT_DROP}]
    out = []
    if medium == "air":
        for attr in ("mass_limit", "mass_over"):
            why = _limit_suspect(ctx, data, p, attr, users)
            if why:
                out.append({**base, "field": attr, "value": _t_plain(getattr(p, attr)),
                            "reason": why, "action": SUSPECT_CLEAR})
    return out


def ai_pollutant_suspects(ctx, site_dir=None, ndv_is_project: bool = False) -> list[dict]:
    """Вещества базы, испорченные прежним автоприёмом, — по самим полям базы
    (источника значения у таких веществ нет) и, при site_dir, по кандидатам
    приёма площадки (candidates.json — только чтение, сбой чтения = кандидатов
    нет). Чистая функция: ctx НЕ меняется; решение — за пользователем
    (кнопка «Проверки данных» / окна), декларация без site_dir берёт только
    признаки по полям.

    Элемент (КОНТРАКТ для insight, окна и декларации): {"index": i в
    ctx.pollutants, "code", "name", "medium": "air"|"water", "field":
    "record"|"mass_limit"|"mass_over", "value": строка числа (record — сумма
    трёх масс записи), "reason": текст для человека, "action": "drop" (убрать
    запись) | "clear" (обнулить поле)}.

    Признаки:
      S1 (air, record, drop) — код пуст, mass_norm > 0, source пуст: фон или
         доля ПДК таблицы документа; причина сильнее, если имя узнаётся как
         вещество с кодом (codes_for_name) или масса больше Σ сводки
         (air_inventory.substance_totals). Не помечается позиция ставок без
         кода («имя:…») и масса из учётного документа (provenance).
      S2 (air, mass_limit / mass_over, clear) — только при признаке проекта
         (source — метка «ООС» / «проект»; или кандидат проектного документа
         ООС / прочего проекта с тем же ключом и значением — только при
         пустом source или метке пересчёта масс стройки «источники
         выбросов (строительство)» / «сводная таблица (строительство)»:
         source учётного происхождения — разрешение, НДВ, декларация,
         ручной ввод, пересчёт масс действующего предприятия — кандидатом
         не перебивается, Х-296; как у воды; источник значения лимита —
         проект НДВ при выключенном ndv_is_project — признака нет): значение > 0 и
         равно т/год строки ИЗАВ того же кода, или mass_norm записи, или
         norm+limit+over > Σ сводки по коду более чем на 5 %. Без признака
         проекта лимит не помечается: ВСВ предприятия законно равен т/год
         источника, если НДВ для него не установлен. Метка и документ «НДВ»
         признаком проекта по умолчанию НЕ считаются (ВСВ в проекте НДВ
         действующего предприятия законно равен т/год источника в текущем
         состоянии); ndv_is_project=True — считать и их.
      S3 (water, record, drop) — (а) кандидат проектного документа с тем же
         ключом и значением (при site_dir); (б) код пуст и «дождевой / талый /
         ливневый / поверхностный сток»; (а) и (б) — только если масса не из
         учёта (source пуст или метка проекта, источник значения — не учётный
         документ); (в) код из перечня атмосферного воздуха, которого нет среди
         кодов ставок за сбросы (или есть, но под ним другое вещество), и
         наименование — не позиция ставок за сбросы; (г) код пуст, масс нет,
         source пуст. Вода без кода со ставкой по наименованию и вода с кодом
         ставок за сбросы (1502, 0102, 0286, 1503, 0143 «Аммоний-ион») сами по
         себе не признак.
    Массы, введённые или выбранные пользователем (provenance by user /
    user-accepted), не помечаются."""
    data = _SuspectData(ctx, site_dir, ndv_is_project)
    out: list[dict] = []
    for i, p in enumerate(list(getattr(ctx, "pollutants", None) or [])):
        out.extend(_record_suspects(ctx, data, i, p))
    return out


def suspect_reason(ctx, p, field, site_dir=None, ndv_is_project: bool = False) -> str:
    """То же правило ai_pollutant_suspects для одной записи p: причина по полю
    field («record» / «mass_limit» / «mass_over»), пусто — признака нет. Если
    помечена вся запись (drop), её причина возвращается и по любому полю —
    поле испорченной записи в расчёт тоже не идёт."""
    pols = list(getattr(ctx, "pollutants", None) or [])
    i = next((k for k, x in enumerate(pols) if x is p), -1)
    for s in _record_suspects(ctx, _SuspectData(ctx, site_dir, ndv_is_project), i, p):
        if s["field"] == field or s["field"] == "record":
            return s["reason"]
    return ""


def merge_sources(items: list) -> tuple[list, list]:
    """Слить дубли по нормализованному номеру (без номера — по имени).

    Остаётся запись с наибольшим числом веществ (обычно из инвентаризации
    или НДВ), вещества остальных доливаются. Возвращает (перечень, удалённые)."""
    # Ключ — (номер, стадия): № 6001 строительства и № 6001 эксплуатации из
    # одного раздела ООС — РАЗНЫЕ источники (объект Б: в «№ 1
    # Строительная площадка» влились 7 веществ эксплуатации). Запись без
    # стадии сливается с любой того же номера.
    removed: list = []
    out: list = []
    for s in items:
        raw_num, note = split_source_number(s.get("number"))
        num = effective_number(s.get("number"), s.get("name"))
        # «6001 (строительство)» — стадия из графы номера: главнее угаданной
        # по названию/соседям, но не названной в документе
        own = norm_stage(s.get("stage"))
        num_st = stage_in_number(s.get("number"))
        st = own if (own and stage_is_explicit(s)) else (num_st or own)
        keep, num = find_duplicate(out, num, s.get("name"), st)
        cand = dict(s, number=num)
        if num_st and st == num_st and own != num_st:
            cand["stage"], cand["_stage_from"] = st, STAGE_FROM_DOC
        if note and not cand.get("_sub_note"):
            # «6001 (движение техники)» — источник выделения внутри ИЗАВ 6001:
            # вещества — части, самим ИЗАВ они перекрываются
            cand["_sub_note"] = note
            cand["pollutants"] = [dict(p, _partial=True) for p in cand.get("pollutants") or []
                                  if isinstance(p, dict)]
        if keep is None:
            out.append(cand)
            continue
        # богаче по веществам — остаётся (на том же месте перечня); запись по
        # подномеру («6001 (сварочные работы)») сам ИЗАВ не вытесняет; запись
        # из таблицы УПРЗА (текст) главнее ИИ-записи, сколько бы веществ ИИ
        # ни насчитал (пачка 5, зона D)
        richer = len(cand.get("pollutants") or []) > len(keep.get("pollutants") or [])
        cand_text, keep_text = is_text_record(cand), is_text_record(keep)
        if (richer and not cand.get("_sub_note") and not (keep_text and not cand_text)) or \
                (keep.get("_sub_note") and not cand.get("_sub_note")) or \
                (cand_text and not keep_text and not cand.get("_sub_note")):
            out[_index(out, keep)] = cand
            keep, cand = cand, keep
        dropped = merge_into(keep, cand)
        label = f"№{str(s.get('number') or '').strip() or '—'} {str(cand.get('name') or '')[:50]}"
        if cand.get("_sub_note"):
            reason = (f"«{str(s.get('number') or '').strip()}» — источник выделения "
                      f"внутри ИЗАВ №{num}: вещества, которых у №{num} не было, "
                      f"добавлены к нему (без суммирования)")
        else:
            reason = (f"дубль источника №{num or '—'} (оставлена запись "
                      f"«{str(keep.get('name') or '')[:40]}»)")
            if dropped:
                codes = ", ".join(str(p.get("code") or p.get("name") or "") for p in dropped[:6])
                same = doc_of(cand.get("_src")) == doc_of(keep.get("_src"))
                where = ("того же документа" if same
                         else f"({keep.get('_src') or '—'}; ИИ-запись — {cand.get('_src') or '—'})")
                reason += (f"; вещества ИИ-записи {codes} — в таблице УПРЗА {where} "
                           f"их нет, не взяты (таблица главнее)")
        removed.append({"label": label, "reason": reason, "src": cand.get("_src", "")})
    # тот же источник, напечатанный в другом фрагменте документа под другим
    # номером/именем (приложение с расчётом): те же вещества и значения.
    # Идём по снимку списка: absorb_restaged убирает из out соседей, и такую
    # запись надо пропустить (ревью пачки 4: out.index бросал ValueError)
    for cand in list(out):
        if not _contains(out, cand):
            continue
        twin = values_twin(cand, [x for x in out if x is not cand])
        if twin is None or _index(out, twin) > _index(out, cand):
            continue
        wrong, right = norm_stage(cand.get("stage")), norm_stage(twin.get("stage"))
        explicit = stage_is_explicit(cand) and stage_is_explicit(twin)
        _remove(out, cand)
        merge_into(twin, dict(cand, stage=""))
        removed.append({"label": f"№{cand.get('number') or '—'} {str(cand.get('name') or '')[:50]}",
                        "reason": f"те же вещества и значения г/с и т/год, что у "
                                  f"№{twin.get('number') or '—'} «{str(twin.get('name') or '')[:40]}» "
                                  f"из другого фрагмента документа — расчёт того же "
                                  f"источника напечатан ещё раз, вторая запись не нужна",
                        "src": cand.get("_src", "")})
        if explicit and wrong and right and wrong != right:
            changed = restage_chunk(out, cand.get("_src"), wrong, right,
                                    trigger_num=cand.get("number"))
            for it, dup in absorb_restaged(out, changed):
                removed.append({"label": f"№{it.get('number') or '—'} {str(it.get('name') or '')[:50]}",
                                "reason": f"{it.get('_stage_note') or ''}; слита с "
                                          f"№{dup.get('number') or '—'} "
                                          f"«{str(dup.get('name') or '')[:40]}» той же стадии",
                                "src": it.get("_src", "")})
    return out, removed


def audit_sources(ctx) -> list[dict]:
    """Отчёт по источникам: что мусор, где дубли (ничего не меняет)."""
    out: list[dict] = []
    seen: dict = {}
    items = [s for s in ((ctx.extra or {}).get("emission_sources") or []) if isinstance(s, dict)]
    tdocs = text_docs(items)
    for i, s in enumerate((ctx.extra or {}).get("emission_sources") or []):
        if not isinstance(s, dict):
            continue
        v = check_source(s.get("number"), s.get("name"), s.get("pollutants"),
                         doc_has_table=is_ai_record(s) and doc_of(s.get("_src")) in tdocs)
        row = {"index": i, "number": s.get("number"), "name": s.get("name"),
               "ok": v.ok, "suspect": v.suspect, "reason": v.reason,
               "norm_number": v.code, "pollutants": len(s.get("pollutants") or []),
               "src": s.get("_src", "")}
        key = v.code or ("name:" + norm_name(s.get("name")))
        if key in seen:
            row["duplicate_of"] = seen[key]
        else:
            seen[key] = i
        out.append(row)
    return out


def clean_sources(ctx, drop_bad: bool = True, drop_dupes: bool = True) -> dict:
    """Убрать мусор и дубли из источников выбросов. Возвращает отчёт."""
    items = [s for s in ((ctx.extra or {}).get("emission_sources") or [])
             if isinstance(s, dict)]
    report = {"removed_sources": [], "merged_sources": []}
    keep = []
    tdocs = text_docs(items)
    # коды веществ снятых записей: масса, посчитанная по ним пересчётом и
    # больше ни у кого не встречающаяся, из базы убирается (иначе 0401 техники
    # объекта А оставался в массах после ОЧИСТКИ; пачка 6, зона G)
    gone_codes: list = []

    def _codes(rec: dict) -> list:
        return [norm_code(p.get("code")) for p in rec.get("pollutants") or []
                if isinstance(p, dict) and norm_code(p.get("code"))]

    for s in items:
        # ИИ-запись документа, перечень ИЗАВ которого прочитан из таблицы
        # УПРЗА: техника — не ИЗАВ при любом номере (пачка 6, зона G)
        v = check_source(s.get("number"), s.get("name"), s.get("pollutants"),
                         s.get("kind"),
                         doc_has_table=is_ai_record(s) and doc_of(s.get("_src")) in tdocs)
        if drop_bad and not v.ok:
            report["removed_sources"].append(
                {"label": f"№{s.get('number') or '—'} {str(s.get('name') or '')[:50]}",
                 "reason": v.reason, "src": s.get("_src", "")})
            gone_codes.extend(_codes(s))
            continue
        if drop_bad and is_noise_document(s.get("_src"), s.get("_doc")):
            report["removed_sources"].append(
                {"label": f"№{s.get('number') or '—'} {str(s.get('name') or '')[:50]}",
                 "reason": "источник взят из тома «Защита от шума» / "
                           "акустического расчёта — ИЗАВ там нет",
                 "src": s.get("_src", "")})
            gone_codes.extend(_codes(s))
            continue
        keep.append(s)
    if drop_bad:
        # ИИ-записи документа, не подтверждённые его таблицей УПРЗА (номер со
        # стадией или имя), из базы уходят; «604 Строительная площадка» с
        # именем табличного 6001 — в него (пачка 6, зона G: старые базы, где
        # ИИ-записи остались рядом с табличными, чистятся кнопкой ОЧИСТКА).
        # ДО слияния дублей: иначе values_twin/restage_chunk сливали «6003
        # (Газель)» стройки в text 6002 эксплуатации как «расчёт напечатан
        # ещё раз», а приём той же записи давал «не подтверждён» (ревью
        # пачки 6: итог и причина ОЧИСТКИ должны совпадать с приёмом)
        for doc in sorted(tdocs):
            for entry in absorb_ai_orphans(keep, doc):
                row = {"label": entry["label"], "reason": entry["reason"], "src": entry["src"]}
                report["merged_sources" if entry["merged"] else "removed_sources"].append(row)
                gone_codes.extend(entry["codes"])
    if drop_dupes:
        keep, merged = merge_sources(keep)
        report["merged_sources"].extend(merged)
    if drop_bad:
        if gone_codes:
            ctx.extra["emission_sources"] = keep
            report["removed_masses"] = [
                {"label": f"{code} — {_t_plain(mass)} т/год",
                 "reason": "масса была посчитана пересчётом по снятой записи (техника, "
                           "ИИ-источник без подтверждения таблицей УПРЗА, мусор); вещества "
                           "нет ни у одного источника и ни в одной сводной строке — из масс убрано"}
                for code, mass in drop_orphan_auto_masses(ctx, gone_codes)]
    # коды веществ к четырём знакам, имена по перечню, дубли внутри источника;
    # тип по номеру (6001–9999 — неорганизованные); стадия
    for s in keep:
        s["pollutants"], _notes = normalize_pollutants(s.get("pollutants"))
        by_num = number_kind(effective_number(s.get("number"), s.get("name")))
        if by_num and by_num != str(s.get("kind") or ""):
            s["kind"] = by_num
    assign_stages(keep)
    report["restaged_sources"] = [
        {"label": f"№{s.get('number') or '—'} {str(s.get('name') or '')[:50]}",
         "reason": s.pop("_stage_note"), "src": s.get("_src", "")}
        for s in keep if s.get("_stage_note")]
    report["unnumbered_sources"] = [
        {"label": f"№{str(s.get('number') or '').strip() or '—'} {str(s.get('name') or '')[:50]}",
         "reason": "нет цифрового номера ИЗАВ — проставьте номер (0001…, 6001…); "
                   "пока рядом есть пронумерованные источники, в перечень "
                   "инвентаризации не идёт", "src": s.get("_src", "")}
        for s in keep if not _numbered(s)]
    ctx.extra["emission_sources"] = keep
    if drop_bad:
        # сводные строки, не идущие в сводку отчётной стадии (К5: дубль 0401,
        # строка без стадии при обеих стадиях, проектная строка с веществом,
        # которого нет у ИЗАВ таблицы УПРЗА), и массы, заведённые по ним
        # пересчётом: снимаются здесь же, чтобы ОЧИСТКА показала причину
        # (clean_context печатает removed_masses; ревью G2: «12 → 10»
        # выходило без единой строки). Сомнения по самим строкам выдаст
        # пересчёт масс (rebuild_air_masses) следом — здесь они не пишутся
        _near_stage(ctx)
        stage, totals, _skipped, fact_only = _mass_context(ctx)
        summ, excluded = _stage_summary(ctx, stage, fact_only, totals, lambda *a, **k: None)
        gone = _drop_excluded(ctx, stage, summ, excluded, totals,
                              ctx.extra.setdefault("air_mass_auto", {}), lambda *a, **k: None)
        if gone:
            report.setdefault("removed_masses", []).extend(
                {"label": lab, "reason": why} for lab, why in gone)
    return report
