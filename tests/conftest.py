"""Общие фикстуры: каждый тест получает ИЗОЛИРОВАННОЕ рабочее пространство.

Без этого workspace.root() на машине с OneDrive указал бы на реальную общую
базу пользователя (и мог бы запустить одноразовый перенос ~/ЭКО.DOC).

OCR изолирован так же (волна C, зона T1, 12.11.2026): кэш распознавания —
временная папка теста, а установленный на машине ABBYY FineReader тестам «не
виден». Раньше ECODOC_HOME у тестов был временный → ocr.engine = auto, и на
машине с FineReader тест со сканом запускал настоящую программу и читал/писал
кэш машины %LOCALAPPDATA%\\EcoDoc\\ocr_cache: результат и время прогона
зависели от машины (замер 12.11: test_source_page::test_api_source_page_and_meta
— настоящий запуск FineReader, 9,5 с). Тесту, которому нужен именно настоящий
FineReader этой машины, — метка @pytest.mark.real_finereader: программа
остаётся, без программы тест пропускается; кэш OCR и у такого теста временный
(иначе тест с новым PDF при каждом прогоне дописывал запись в кэш машины —
ревью волны C). Кэш машины — только по явному параметру метки
real_finereader(machine_cache=True): тесту, который читает распознанный снимок
настоящего листа и новых записей не создаёт.
"""
import shutil
from pathlib import Path

import pytest

REAL_FINEREADER = "real_finereader"
# тесты других зон, которым нужен настоящий FineReader: метка ставится здесь
# (pytest_collection_modifyitems), чтобы не править чужие файлы; значение —
# параметры метки
_REAL_FINEREADER_TESTS = {
    # живой FineReader по снимку листа 2 протокола Лабпрофи (файл кэша OneDrive, один и
    # тот же): результат лежит в кэше OCR машины, повторный прогон программу не запускает
    "test_stage_d1.py::test_air_protocol_value_column_by_coordinates_snapshot": {"machine_cache": True},
    # test_source_page.py::test_api_source_page_and_meta метку больше не носит (волна ЗБ,
    # зона B11, Х-40, 13.11.2026): лист с коротким текстовым слоем «ИНН 7801234564» в OCR
    # не уходит и чтением OCR не заменяется — тест от распознавания не зависит
}


ALLOW_NETWORK = "allow_network"
# попытки выйти в сеть, остановленные _no_network: [(тест, что, адрес)] — итог прогона
NET_ATTEMPTS: list = []


def pytest_configure(config):
    config.addinivalue_line(
        "markers", f"{REAL_FINEREADER}(machine_cache=False): тесту нужен настоящий ABBYY FineReader этой машины "
                   "(программа не прячется, без неё тест пропускается); кэш OCR остаётся временным, "
                   "machine_cache=True — кэш машины (только для теста, который новых записей не создаёт)")
    config.addinivalue_line(
        "markers", f"{ALLOW_NETWORK}: тесту нужна сеть — запрет сети conftest (_no_network) для него снят")


def pytest_terminal_summary(terminalreporter):
    """Итог прогона: сколько попыток выйти в сеть остановил запрет (0 — тесты
    сеть не трогали)."""
    if NET_ATTEMPTS:
        tests = sorted({t for t, _w, _a in NET_ATTEMPTS})
        terminalreporter.write_line(f"сеть в тестах: остановлено попыток {len(NET_ATTEMPTS)} "
                                    f"(тестов {len(tests)}: {', '.join(tests[:5])}{' …' if len(tests) > 5 else ''})")


def pytest_collection_modifyitems(config, items):
    for item in items:
        nodeid = item.nodeid.replace("\\", "/")
        for suffix, kwargs in _REAL_FINEREADER_TESTS.items():
            if nodeid.endswith(suffix):
                item.add_marker(getattr(pytest.mark, REAL_FINEREADER)(**kwargs))


@pytest.fixture()
def make_pdf():
    """Создать PDF с кириллицей: make_pdf(path, ["текст листа 1", ...]).

    Через insert_htmlbox, а не insert_text: при вставке текста шрифтом из файла
    PyMuPDF переиспользует набор глифов первой страницы, и буквы, которых там
    не было, подменяются похожими латинскими — «ИНН» превращается в «UHH», и
    тест начинает проверять не то, что задумано.
    """
    def _make(path, pages):
        import fitz
        doc = fitz.open()
        for text in pages:
            page = doc.new_page()
            page.insert_htmlbox(fitz.Rect(40, 40, 560, 780), f"<p>{text}</p>")
        doc.save(path)
        doc.close()
        return Path(path)
    return _make


@pytest.fixture(autouse=True)
def _isolate_workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("ECODOC_WORKSPACE", str(tmp_path / "_ws_default"))
    # и папку ГОТОВЫХ документов (волна ЗП-1, зона ZTI, P9-28, 14.11.2026):
    # без подмены workspace.results_root() в тестах — настоящая «Загрузки\ЭКО.DOC»
    # пользователя; восемь файлов тестов без своей подмены складывали туда папки
    # «Ф1», «Орг», «W4», «W4НМУ», «ООО_Тест», а одновременные прогоны разных
    # агентов писали одни и те же файлы. Тест, задающий ECODOC_RESULTS сам
    # (monkeypatch.setenv в теле или своей фикстуре), получает своё значение —
    # оно ставится позже; проверка — tests/test_isolation.py
    monkeypatch.setenv("ECODOC_RESULTS", str(tmp_path / "_results"))
    # и настройки ИИ: тесты не читают реальный ~/.ecodoc (конфиг и КЛЮЧИ
    # пользователя) и не ходят в сеть под его ключами
    monkeypatch.setenv("ECODOC_HOME", str(tmp_path / "_cfg"))
    # ключи провайдеров из окружения машины тоже прячем — иначе результат
    # тестов зависит от того, у кого какие ключи прописаны
    from ecodoc.ai.config import DEFAULT_KEY_ENV
    for env in DEFAULT_KEY_ENV.values():
        monkeypatch.delenv(env, raising=False)
    # папка бланков-образцов: пустая временная, иначе формы генерировались бы
    # по бланкам конкретного компьютера и тесты зависели бы от его содержимого
    forms = tmp_path / "_forms"
    forms.mkdir(exist_ok=True)
    monkeypatch.setenv("ECODOC_FORMS", str(forms))
    monkeypatch.setenv("ECODOC_FORMS_SEARCH", str(forms))


@pytest.fixture(autouse=True)
def _isolate_ocr(request, tmp_path, monkeypatch):
    """Кэш OCR — во временной папке теста; FineReader машины не находится
    (реестр ABBYY, пути по умолчанию, PATH), поэтому сканы в тестах идут через
    Tesseract, как на машине без FineReader. Явный путь к программе в
    настройках (ocr.finereader_exe — поддельный exe теста) и подмены самих
    тестов (fr._run, fr._FOUND, fr.load_settings …) работают как раньше.
    Метка real_finereader оставляет программу (программы нет — тест
    пропускается), но кэш и у неё временный; кэш машины — только при
    real_finereader(machine_cache=True)."""
    from ecodoc.parsers import ocr_finereader as fr
    monkeypatch.setattr(fr, "_FOUND", {})                  # не брать найденный exe из кэша процесса
    marker = request.node.get_closest_marker(REAL_FINEREADER)
    if not (marker and marker.kwargs.get("machine_cache")):
        monkeypatch.setenv("ECODOC_OCR_CACHE", str(tmp_path / "_ocr_cache"))
    if marker:
        if fr.find_finereader(refresh=True) is None:
            pytest.skip("ABBYY FineReader на этой машине не найден")
        return
    monkeypatch.setattr(fr, "_registry_install_path", lambda: "")
    monkeypatch.setattr(fr, "_DEFAULT_PATHS", ())
    real_which = shutil.which
    exe_name = fr._EXE_NAME.lower()
    monkeypatch.setattr(shutil, "which",
                        lambda name, *a, **k: None if str(name).lower() == exe_name else real_which(name, *a, **k))


@pytest.fixture(autouse=True)
def _isolate_word(monkeypatch):
    """Word этой машины тестам «не виден» (волна ЗБ, зона B2, ЗБ-7, 13.11.2026):
    программа ПЭК при генерации узнаёт номера страниц содержания у настоящего
    Word (pek_program.measure_toc_pages — запуск WINWORD, ~10 с на документ);
    в тестах это выключено переменной ECODOC_TOC_PAGES=off, как на машине без
    Word. Тест, которому нужен настоящий Word, включает его сам:
    monkeypatch.setenv("ECODOC_TOC_PAGES", "auto")."""
    monkeypatch.setenv("ECODOC_TOC_PAGES", "off")


_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0", "::", ""}
NET_BLOCKED = "сеть в тестах запрещена"


def _is_local(host) -> bool:
    """Адрес этой машины: localhost, 127.x.x.x, ::1, имя компьютера."""
    import ipaddress
    import socket
    h = str(host if host is not None else "").strip("[]").lower()
    if h in _LOCAL_HOSTS or h == socket.gethostname().lower():
        return True
    try:
        ip = ipaddress.ip_address(h.split("%", 1)[0])
    except ValueError:
        return False
    return ip.is_loopback or ip.is_unspecified


@pytest.fixture(autouse=True)
def _no_network(request, monkeypatch):
    """Сеть в тестах запрещена (волна ЗП-9, зона ZT, SEAM-3): соединение не с
    этой машиной (socket.connect / connect_ex, а через них urlopen, requests,
    http.client) и поиск имени в DNS (getaddrinfo не локального имени) дают
    OSError «сеть в тестах запрещена». Прежде тест обслуживания окна
    (test_models_refresh) при открытой сети обходил 34 страницы сторожа форм —
    медленно и недетерминированно, а в сети без доступа ошибки молча глотались.
    Системный прокси (реестр Windows) тестам не виден — NO_PROXY=*: иначе запрос
    уходил бы через локальный порт прокси мимо запрета. Локальные серверы
    (127.0.0.1, ::1, localhost) работают. Тесту, которому сеть нужна, — метка
    @pytest.mark.allow_network. Остановленные попытки — в итоге прогона
    (pytest_terminal_summary)."""
    monkeypatch.setenv("NO_PROXY", "*")
    monkeypatch.setenv("no_proxy", "*")
    if request.node.get_closest_marker(ALLOW_NETWORK):
        return
    import socket
    real_connect, real_connect_ex, real_gai = socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo
    nodeid = request.node.nodeid

    def _blocked(what, addr):
        NET_ATTEMPTS.append((nodeid, what, repr(addr)[:80]))
        return f"{NET_BLOCKED} ({what} {addr!r}); тесту с сетью — метка @pytest.mark.{ALLOW_NETWORK}"

    def connect(self, address):
        if isinstance(address, tuple) and address and not _is_local(address[0]):
            raise OSError(_blocked("connect", address))
        return real_connect(self, address)

    def connect_ex(self, address):
        if isinstance(address, tuple) and address and not _is_local(address[0]):
            raise OSError(_blocked("connect", address))
        return real_connect_ex(self, address)

    def getaddrinfo(host, *a, **k):
        if host is not None and not _is_local(host):
            import ipaddress
            try:
                ipaddress.ip_address(str(host).strip("[]").split("%", 1)[0])   # адрес цифрами — без DNS
            except ValueError:
                raise socket.gaierror(_blocked("getaddrinfo", host)) from None
        return real_gai(host, *a, **k)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)


@pytest.fixture(autouse=True)
def _pin_today_for_norms(monkeypatch):
    """«Сегодня» справочника нормативов закреплено (волна ЗП-8, зона RD):
    СанПиН 1.2.3685-21 и 2.1.3684-21 действуют до 01.03.2027, а генератор без
    даты документа берёт refdata.today() — без закрепления проверки «пробелов
    нет» начали бы падать сами по себе с 01.03.2027. Тест про срок действия
    подменяет дату сам (monkeypatch.setattr(refdata, "today", …))."""
    from datetime import date

    from ecodoc.core import refdata
    monkeypatch.setattr(refdata, "today", lambda: date(2026, 11, 26))


# ── листы Октябрьской для тестов реквизитов (волна ЗП-5, зона RQ, SEAM-3) ──
# Были фикстурами fx / offline модуля tests/test_card_03_requisites.py, и три
# других файла (test_org_evidence_save, test_crosscheck_org_provenance,
# test_org_manual_then_card) импортировали их оттуда: модуль грузился дважды под
# двумя именами, переименование в нём ломало сбор чужих файлов. Имена —
# однозначные и без autouse: свои fx / offline объявлены ещё во многих модулях,
# общая фикстура с тем же именем молча подменила бы пропавшую там. Константы
# (CARD_FILE, KPP, …) — tests/org_card_helpers.py.

@pytest.fixture(scope="module")
def card03_fx():
    """Тексты листов документов Октябрьской (tests/fixtures/oktyabrskaya/texts.json)."""
    from tests.org_card_helpers import load_texts
    return load_texts()


@pytest.fixture()
def card03_offline(monkeypatch):
    """Приём без сети: ECODOC_OFFLINE, без онлайн-ОКТМО, кэш ОКТМО чист."""
    from ecodoc.intake import intake
    monkeypatch.setenv("ECODOC_OFFLINE", "1")
    monkeypatch.delenv("ECODOC_OKTMO_ONLINE", raising=False)
    intake._OKTMO_CACHE.clear()
    yield
    intake._OKTMO_CACHE.clear()
