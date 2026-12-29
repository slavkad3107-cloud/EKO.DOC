"""Локальные черновики полей. Изменение базы возможно только через обычное сохранение."""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from contextlib import contextmanager
from datetime import datetime

from ecodoc.ai.config import config_dir
from ecodoc.core import workspace
from ecodoc.core.atomic import write_text_atomic

_lock = threading.Lock()


_key = re.compile(
    r"organization\.(?:name|short_name|inn|kpp|ogrn|okpo|okved|oktmo|address|director_name|"
    r"director_position|phone|email)|period\.year|"
    r"objects\[[0-9]{1,6}\]\.(?:name|code|category|address|oktmo)|"
    r"extra\.(?:site_address|site_address_order|air_sources_presence|hygiene_norms_checked|"
    r"oos\.date|ndv\.summation_groups_auto|approver\.(?:position|fio|basis)|"
    r"waste_contracts\.[0-9]{1,6}\.address|declaration\.byproduct_dates\.[0-9]{11}\.(?:basis|formed|placed)|"
    r"tp2_air\.(?:mass_year|registry_mass_t|actual_mass_t|previous_total_t|change_explanation|"
    r"no_code|primary_confirmed|sources\.(?:total|organized|gou)|energy\.40[1-5])|"
    r"water\.(?:intake_m3_day|supply_m3_day|agricultural_m3_day|circulation_capacity_m3_day|"
    r"regional_limits_checked|regional_limit_met))"
)
_secret = re.compile(r"(?:\b(?:api[_ -]?key|token|password|пароль|токен)\s*[:=]|"
                     r"\bbearer\s+\S+|\b(?:sk-|ghp_|github_pat_)[a-z0-9_-]{10,}|"
                     r"-----BEGIN [\w ]*PRIVATE KEY)", re.I)
_max_count = 8


def _safe_fields(fields) -> bool:
    return (isinstance(fields, dict) and len(fields) <= 300 and
            all(isinstance(k, str) and _key.fullmatch(k) and
                (isinstance(v, bool) or isinstance(v, str) and not _secret.search(v))
                for k, v in fields.items()) and len(json.dumps(fields)) <= 200000)


def _file(org: str, site: str):
    p = workspace.site_dir(org, site) / "context.json"
    if not p.is_file():
        raise FileNotFoundError("Не найдена площадка для черновика.")
    name = hashlib.sha256(str(p.resolve()).encode("utf-8")).hexdigest()
    return config_dir() / "form_drafts" / (name + ".json")


def _records(path):
    if not path.exists():
        return []
    records = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(records, list) or not all(isinstance(r, dict) for r in records):
        raise ValueError("Повреждён локальный черновик. База площадки не затронута.")
    return records


@contextmanager
def _writing(path):


    from ecodoc.core import site_lock
    with _lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        end = time.monotonic() + 3
        while (handle := site_lock._try_file_lock(path.with_suffix(".lock"), {})) is None:
            if time.monotonic() >= end:
                raise TimeoutError("Черновики заняты другим окном. Повторите запись.")
            time.sleep(.025)
        try:
            yield
        finally:
            site_lock._release_file(handle)


def recent(org: str, site: str) -> list:
    with _lock:


        return [r if _safe_fields(r["fields"]) else dict(r, fields={}, unsupported=True)
                for r in _records(_file(org, site)) if r.get("fields")]


def review(org: str, site: str, record: dict) -> dict:
    """Повторная сверка при нажатии, даже если список давно открыт."""
    with _lock:
        rows = _records(_file(org, site))
        item = next((r for r in rows if r["id"] == record["id"]), None)
        if not item or not item["fields"] or item["seq"] != record["seq"]:
            raise ValueError("Черновик изменён или убран в другом окне. Обновите список.")
        version = workspace.context_version(workspace.site_dir(org, site) / "context.json")
        if not version or version != record["version"] or version != item["version"]:
            raise ValueError("Организация или площадка изменилась. Перечитайте данные.")
        if not _safe_fields(item["fields"]):
            raise ValueError("В старом черновике есть поля вне формы. Перенос недоступен.")
        return item


def put(org: str, site: str, record: dict) -> bool:
    """Пустые поля закрывают конкретный черновик. Поздний пакет не оживит его."""
    ident = record["id"]
    seq, version, fields = record["seq"], record["version"], record["fields"]
    if not (isinstance(ident, str) and re.fullmatch(r"[a-zA-Z0-9-]{8,80}", ident)
            and isinstance(seq, int) and seq > 0 and isinstance(version, str)
            and 0 < len(version) <= 256 and isinstance(fields, dict) and len(fields) <= 300):
        raise ValueError("Не удалось распознать черновик.")
    if not _safe_fields(fields):
        raise ValueError("Проверьте поля и размер черновика. Ключи и пароли не сохраняются.")
    path = _file(org, site)
    with _writing(path):
        records = _records(path)
        old = next((r for r in records if r["id"] == ident), None)
        if "expected" in record and (not old or old["seq"] != record["expected"]):
            raise ValueError("Копия изменена или убрана в другом окне. Обновите список.")
        if old:
            if old["version"] != version:
                raise ValueError("Этот черновик относится к другой версии карточки.")
            if old["seq"] >= seq or not old["fields"]:
                return False
        elif fields:
            if version != workspace.context_version(workspace.site_dir(org, site) / "context.json"):
                raise ValueError("Карточка изменилась. Проверьте ввод перед выходом.")
            if sum(bool(r["fields"]) for r in records) >= _max_count:
                raise ValueError("Заняты все 8 копий. Сверьте и уберите лишние черновики.")
        item = {"id": ident, "version": version, "seq": seq, "fields": fields,
                "date": datetime.now().strftime("%d.%m.%Y %H:%M:%S")}
        others = [r for r in records if r["id"] != ident]
        rows = [item, *others]

        keep = [r for r in rows if r["fields"]]
        keep.extend([r for r in rows if not r["fields"]][:64])
        write_text_atomic(path, json.dumps(keep, ensure_ascii=False))
        return True
