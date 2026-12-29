"""Проверка выпущенного XML. Схемы выбирает специалист, обмена с ведомством нет."""
from __future__ import annotations

import base64
import binascii
import hashlib
from pathlib import Path
import re
from urllib.parse import quote, unquote

from lxml import etree

MAX_SCHEMAS = 16
MAX_SCHEMA = 2 * 1024**2
MAX_BUNDLE = 8 * 1024**2
MAX_REPORT = 32 * 1024**2

_ROOTS = {
    "2tp-air": "Форма2ТПВоздух",
    "2tp-water": "Форма2ТПВодхоз",
    "2tp-waste": "DATA_PACKET_NI",
    "declaration-nvos": "ДекларацияНВОС",
    "pek": "ОтчётПЭК",
    "waste-report-iii": "СправкаДвижениеОтходов",
}
_XSD = "{http://www.w3.org/2001/XMLSchema}"
_BASE = "memory:///"


class _OnlyFiles(etree.Resolver):
    """libxml2 загружает include/import только из выбранного набора байтов."""

    def __init__(self, files):
        self.files = files

    def resolve(self, url, pubid, context):
        name = unquote(url[len(_BASE):]) if url.startswith(_BASE) else ""
        if name not in self.files:
            raise OSError("Схема ссылается на ресурс вне выбранного набора.")
        return self.resolve_string(self.files[name], context, base_url=url)


def _tree(data, files=None, name="report.xml"):
    parser = etree.XMLParser(load_dtd=False, resolve_entities=False, no_network=True,
                             huge_tree=False, recover=False)
    parser.resolvers.add(_OnlyFiles(files or {}))
    root = etree.fromstring(data, parser, base_url=_BASE + quote(name))
    if root.getroottree().docinfo.doctype:
        raise ValueError("Документы с DTD не поддерживаются.")
    return root


def read_report(path):
    with Path(path).open("rb") as stream:
        data = stream.read(MAX_REPORT + 1)
    if len(data) > MAX_REPORT:
        raise ValueError("Размер отчёта превышает 32 МиБ.")
    return _tree(data), hashlib.sha256(data).hexdigest()


def _schemas(schemas):
    if not isinstance(schemas, dict) or not 1 <= len(schemas) <= MAX_SCHEMAS:
        raise ValueError("Выберите от 1 до 16 файлов XSD. Главная схема должна быть первой.")
    files = {}
    total = 0
    for name, encoded in schemas.items():
        if (not isinstance(name, str) or not re.fullmatch(r"[\w][\w .()-]{0,174}\.xsd", name, re.I)
                or name.casefold() in {k.casefold() for k in files}):
            raise ValueError("Нужны разные имена .xsd без пути к папке.")
        if not isinstance(encoded, str) or len(encoded) > 4 * ((MAX_SCHEMA + 2) // 3):
            raise ValueError("Схема должна быть передана в base64, до 2 МиБ на файл.")
        try:
            data = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError):
            raise ValueError("Повреждены данные файла XSD.") from None
        total += len(data)
        if not data or len(data) > MAX_SCHEMA or total > MAX_BUNDLE:
            raise ValueError("Нужны непустые XSD до 2 МиБ каждая, в сумме до 8 МиБ.")
        files[name] = data
    return files


def _compile(files):
    first = next(iter(files))
    for name, data in files.items():
        doc = _tree(data, files, name)
        if doc.tag != _XSD + "schema":
            raise ValueError(f"{name} не содержит корневой элемент xs:schema.")
        for node in doc.iter():
            if node.get("{http://www.w3.org/XML/1998/namespace}base") is not None:
                raise ValueError("Схемы с изменением базового адреса не поддерживаются.")
            if node.tag in (_XSD + "include", _XSD + "import", _XSD + "redefine", _XSD + "override"):
                target = node.get("schemaLocation", "")
                if not target or unquote(target.removeprefix("./")) not in files:
                    raise ValueError(f"{name}, строка {node.sourceline}. Нужна зависимая XSD из того же "
                                     "набора. Поддерживаются только имена файлов без подпапок и адресов.")

                node.set("schemaLocation", _BASE + quote(unquote(target.removeprefix("./"))))
        files[name] = etree.tostring(doc, encoding="utf-8")
        if name == first:
            main = doc
    return etree.XMLSchema(main)


def _error_line(entry):
    detail = " ".join(entry.message.split())[:300]
    return (f"Строка {entry.line}. " if entry.line else "") + detail


def check_xml(form, xml_path, schemas=None, expected_year=None):
    """Проверить синтаксис, форму, период и (по выбору) XSD. Приём не подтверждается.

    schemas — {имя: base64}, основная схема первой. Происхождение и применимость
    конкретной редакции схемы к отчётному периоду проверяет сам специалист.
    """
    info = {"status": "error", "root": "", "purpose": "technical", "year": "",
            "sha256": "", "schema": "", "schema_hashes": {}, "errors": []}
    try:
        doc, digest = read_report(xml_path)
    except etree.XMLSyntaxError as exc:
        info.update(status="invalid", message=f"XML повреждён, строка {exc.lineno}. Файл не загружайте.",
                    errors=[" ".join(str(exc).split())[:300]])
        return info
    except (OSError, ValueError, TypeError) as exc:
        detail = str(exc) if isinstance(exc, ValueError) else "Файл недоступен."
        info.update(message="Не удалось проверить XML. Файл не загружайте.", errors=[detail])
        return info
    year = doc.get("YEAR") if form == "2tp-waste" else doc.findtext("ОтчётныйГод")
    info.update(root=doc.tag, sha256=digest, year=str(year or "").strip())
    if form in _ROOTS and _ROOTS[form] != doc.tag:
        info["errors"].append(f"Ожидался корневой элемент {_ROOTS[form]}.")
    if form == "2tp-waste" and doc.tag == "DATA_PACKET_NI":
        if doc.get("DocType") != "3":
            info["errors"].append("В конверте 2-ТП (отходы) ожидается DocType=3.")
        elif doc.find("ORG_INFO") is None:
            info["errors"].append("В конверте отсутствует блок ORG_INFO.")
        else:
            info["purpose"] = "envelope"
    if expected_year and form in _ROOTS and str(expected_year) != info["year"]:
        info["errors"].append(f"Год в файле не совпадает с отчётным годом {expected_year}.")
    if info["errors"]:
        info.update(status="invalid", message="XML не соответствует выбранной форме или году. "
                                               "Не загружайте его. Проверьте выгрузку.")
        return info

    label = ("Конверт 2-ТП (отходы)." if info["purpose"] == "envelope" else
             "Внутренний XML для сверки. Этот файл не предназначен для загрузки в кабинет.")
    if schemas is None:
        info.update(status="unverified", message=f"{label} Проверен синтаксис. XSD не выбрана. "
                                                  "Приём ведомством не проверен.")
        return info
    try:
        files = _schemas(schemas)
        info["schema"] = next(iter(files))
        info["schema_hashes"] = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
        schema = _compile(files)
        if not schema.validate(doc):
            errors = [_error_line(e) for e in schema.error_log[:20]]
            info.update(status="invalid", message=f"{label} XML не соответствует выбранной XSD "
                        f"«{info['schema']}». Не загружайте файл. Проверьте данные и редакцию схемы.",
                        errors=errors or ["Проверка по XSD не пройдена."])
        else:
            info.update(status="valid", message=f"{label} XML соответствует выбранной XSD "
                        f"«{info['schema']}». Актуальность схемы и приём ведомством не проверены.")
    except (etree.LxmlError, ValueError, TypeError, OSError) as exc:
        detail = " ".join(str(exc).split())[:360]
        info.update(status="error", message=f"{label} Проверка по XSD не завершена. "
                    "Проверьте выбранные схемы до использования файла.", errors=[detail])
    return info
