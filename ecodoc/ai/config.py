"""Конфигурация ИИ-слоя: ~/.ecodoc/config.json, секция "ai".

Ключи API никогда не пишутся в файл — только имена переменных окружения.
"""
from __future__ import annotations

import json
import os
import threading
from uuid import uuid4
from dataclasses import dataclass, field, asdict
from pathlib import Path

from ecodoc.core import network_mode
from ecodoc.core.atomic import write_text_atomic



choice_lock = threading.RLock()
OFFLINE_CHOICE = "Режим без сети. Выберите локальную модель Ollama или LM Studio в разделе «Сервис → Выбор ИИ»."


def model_allowed(provider: str, model: str = "", base_url: str = "") -> bool:
    if not network_mode.offline():
        return True
    from ecodoc.ai.registry import is_ollama_cloud
    if provider not in ("ollama", "lmstudio") or is_ollama_cloud((model or "").strip()):
        return False
    url = (os.environ.get("OLLAMA_HOST_URL") or "http://localhost:11434"
           if provider == "ollama" else "http://localhost:1234/v1")
    return network_mode.local_url(base_url or url)


def choice_stamp(cfg):
    det = cfg.detected if isinstance(cfg.detected, dict) else {}
    return cfg.provider, cfg.model, det.get("choice_id"), det.get("auto_pick"), det.get("picked_by")


def mark_choice(cfg, source):
    det = cfg.detected if isinstance(cfg.detected, dict) else {}
    cfg.detected = {**det, "choice_id": uuid4().hex, "picked_by": source, "free_migrated": True}


def config_dir() -> Path:
    """Папка настроек этой машины (env ECODOC_HOME читается при каждом
    обращении — иначе смена переменной после импорта не действует)."""
    return Path(os.environ.get("ECODOC_HOME", "") or Path.home() / ".ecodoc")


def config_path() -> Path:
    return config_dir() / "config.json"


def keys_path() -> Path:
    return config_dir() / "keys.json"




DEFAULT_KEY_ENV = {
    "cohere": "COHERE_API_KEY",
    "cerebras": "CEREBRAS_API_KEY",
    "moonshot": "MOONSHOT_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "groq": "GROQ_API_KEY",
    "mistral": "MISTRAL_API_KEY",
    "zai": "ZAI_API_KEY",
    "cloudflare": "CLOUDFLARE_API_TOKEN",
    "xai": "XAI_API_KEY",
    "together": "TOGETHER_API_KEY",
    "vsegpt": "VSEGPT_API_KEY",
    "proxyapi": "PROXYAPI_API_KEY",
    "gigachat": "GIGACHAT_AUTH_KEY",
    "yandexgpt": "YANDEX_API_KEY",
}


@dataclass
class AIConfig:
    provider: str = ""
    model: str = ""
    embed_model: str = ""
    base_url: str = ""
    key_env: str = ""

    fallbacks: list = field(default_factory=list)

    detected: dict = field(default_factory=dict)


def load_config() -> AIConfig:
    cp = config_path()
    if cp.exists():
        data = json.loads(cp.read_text(encoding="utf-8-sig")).get("ai", {})
        known = {f for f in AIConfig.__dataclass_fields__}
        return AIConfig(**{k: v for k, v in data.items() if k in known})
    return AIConfig()


def save_config(cfg: AIConfig) -> Path:
    with choice_lock:
        config_dir().mkdir(parents=True, exist_ok=True)
        cp, data = config_path(), {}
        if cp.exists():
            data = json.loads(cp.read_text(encoding="utf-8-sig"))
        data["ai"] = asdict(cfg)
        write_text_atomic(cp, json.dumps(data, ensure_ascii=False, indent=2))
        return cp


def _read_keys(path: Path) -> dict:
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return {}
    return {}


def shared_keys_path() -> Path | None:
    """Файл ключей в ОБЩЕЙ базе (OneDrive) — ключ вводится один раз и
    работает на всех компьютерах пользователя. None, если база недоступна."""
    try:
        from ecodoc.core import workspace
        return workspace.root() / "ai_keys.json"
    except Exception:
        return None


def _saved_keys() -> dict:
    """Ключи: локальные (этой машины) поверх общих (из базы)."""
    keys = {}
    sp = shared_keys_path()
    if sp is not None:
        keys.update(_read_keys(sp))
    keys.update(_read_keys(keys_path()))
    return keys


def save_key(provider: str, key: str, shared: bool = False) -> Path:
    """Сохранить API-ключ провайдера. Пустой ключ — удалить сохранённый.

    shared=False — только на этой машине (~/.ecodoc/keys.json);
    shared=True  — в общую базу (OneDrive): ключ подхватится на всех
    компьютерах пользователя. Ключи не попадают в git — база отдельно.
    """
    path = (shared_keys_path() if shared else None) or keys_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    keys = _read_keys(path)
    if key:
        keys[provider] = key
    else:
        keys.pop(provider, None)
    path.write_text(json.dumps(keys, ensure_ascii=False, indent=2),
                    encoding="utf-8")
    return path


def has_key(provider: str) -> bool:
    if provider == "ovh":
        return True
    env = DEFAULT_KEY_ENV.get(provider, "")
    if env and os.environ.get(env):
        return True
    return bool(_saved_keys().get(provider))


def api_key(cfg: AIConfig) -> str:







    saved = _saved_keys().get(cfg.provider, "")
    if saved:
        return saved
    foreign = {v for p, v in DEFAULT_KEY_ENV.items() if p != cfg.provider}
    if cfg.key_env and cfg.key_env not in foreign and os.environ.get(cfg.key_env):
        return os.environ[cfg.key_env]
    env = DEFAULT_KEY_ENV.get(cfg.provider, "")
    return os.environ.get(env, "") if env else ""
