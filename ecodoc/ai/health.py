"""Проверка моделей ИИ на работоспособность и выбор лучшей на текущий момент.

Требование ТЗ: «при запуске приложения надо чтобы все модели проверялись на
работу/лимит и выбирался лучший для использования на текущий момент по
ранжированию: сначала большие бесплатные, потом локальные и уже потом дипсик
(только он платный)».

Проверка — короткий запрос к каждой модели, у которой есть ключ (для локальных
— доступность сервера). Результат кэшируется: гонять полную проверку на каждый
запуск дорого и упирается в лимиты, поэтому кэш живёт `_TTL` и обновляется в
фоне либо по кнопке «Проверить модели».
"""
from __future__ import annotations

from ecodoc.core.atomic import atomic_replace

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ecodoc.ai import freellm, registry
from ecodoc.ai.config import (AIConfig, DEFAULT_KEY_ENV, OFFLINE_CHOICE, config_dir, has_key,
                               load_config, mark_choice, model_allowed, save_config)
from ecodoc.ai.registry import FREE, LOCAL, PAID, ModelSpec

_TTL = 6 * 3600
_PING_TIMEOUT = 90
_SYSTEM = "Отвечай одним словом, без пояснений."
_USER = "Ответь словом: работает"


def health_path() -> Path:
    return config_dir() / "ai_health.json"


@dataclass
class Health:
    """Состояние одной модели по последней проверке."""
    provider: str
    model: str
    tier: str
    ok: bool = False
    sec: float = 0.0
    error: str = ""
    code: int = 0
    reason: str = ""
    checked: float = 0.0

    @property
    def id(self) -> str:
        return f"{self.provider}/{self.model}" if self.model else self.provider




_ADDR_RE = re.compile(r"\b(?:https?|wss?)://[^\s<>\"'()]+:?\s*", re.I)


def _no_addr(err: str) -> str:
    """Текст отказа без адресов запроса (их не показываем — ни адреса, ни его
    строки запроса)."""
    text = _ADDR_RE.sub("", str(err or ""))
    return re.sub(r"\s+", " ", text).strip(" :;,—-")







_HEALTH_SECRET_RES = (
    (re.compile(r"(?i)\b((?:api[_-]?key|access[_-]?token)\s*:\s*)(?![\"'])[^\s\"',;<>]{8,}"), r"\1***"),
)


def _hide_secrets(text: str) -> str:
    """Текст отказа с закрытыми ключами и токенами для Health.error (хранится
    в кэше проверки): общая маска providers.hide_secrets плюс «api_key: ***».
    Волна ЗП-9 (REV7-AI-6), волна ЗП-10 (AI9-3)."""
    from ecodoc.ai.providers import hide_secrets
    text = hide_secrets(text)
    for rx, repl in _HEALTH_SECRET_RES:
        text = rx.sub(repl, text)
    return text


def _reason(err: str, provider: str = "", unknown: str | None = None) -> tuple[int, str]:
    """HTTP-код и человекочитаемая причина из текста ошибки провайдера.

    Разбор по коду и тексту — общий с STR.RAG (freellm.diagnose): регион, подпись
    клиента, срок ключа, оплата, лимит 0, суточный лимит со временем сброса,
    снятая модель, перегрузка, прокси не отвечает. Здесь остаются только фразы
    сетевого слоя ЭКО.DOC.

    Волна ЗП-7: сетевой отказ узнаётся тем же правилом, что в отчёте приёма
    (providers._net_reason / _net_phrase: коды WinError, errno, SSL EOF на любом
    языке системы) — «обрыв соединения», «не ответил вовремя», «сервер
    недоступен», без HTTP-кода и адреса. Раньше на русской Windows сброс
    соединения («…разорвал существующее подключение») был «нет ключа»: «ключ»
    искался подстрокой; теперь — отдельным словом (providers._KEY_WORD_RE) или
    «не задан». Нераспознанный текст — без адреса запроса (не первые 60 знаков
    вместе с адресом); unknown — что вернуть вместо него (providers.failure_reason
    передаёт "": сырой текст в отчёт приёма не идёт).

    Волна ЗП-9: причина — той же фразой, что в отчёте приёма
    (providers.failure_reason): «ответ остановлен фильтром модели (…)», «модель
    ушла в рассуждения (…)», «ответ обрезан…» — целиком и без метки модели (было:
    первые 60 знаков вместе с «провайдер/модель:», скобка обрывалась);
    нераспознанный текст — «отказ провайдера (HTTP N)», а не тело ответа сервера
    (в нём бывает повторённый ключ; сырой текст — только в Health.error, с
    закрытыми ключами, _hide_secrets); «не задана модель» / «не задано имя
    модели» — providers.NO_MODEL_REASON раньше ветки ключа; «нет ключа» — по
    слову «ключ» или «не задан» с пробелом после (providers._KEY_NOT_SET_RE), а
    не «не задана модель»; отказ цепочки («Все провайдеры недоступны. Последняя
    ошибка: …») — по последней ошибке.

    Волна ЗП-10 (AI9-4): код читается и из «HTTP Error 401» (формат urllib —
    отказ OAuth GigaChat был «отказ провайдера» без кода); сертификат сервера
    не принят — providers.CERT_REASON (GigaChat) / CERT_HEAD, раньше разбора
    freellm («certificate has expired» не «срок ключа истёк»)."""
    from ecodoc.ai import providers
    err = providers._last_error_text(err)
    m = providers.HTTP_CODE_RE.search(err)
    code = int(m.group(1)) if m else 0
    cert = providers._cert_reason(err)
    if cert:
        return code, cert
    why = freellm.diagnose(code, err, None, provider)
    if why:
        return code, why
    low = err.lower()
    if any(w in low for w in (providers.REASONING_EMPTY, providers.FILTERED_REASON,
                              providers.TRUNCATED_REASON)):
        return code, providers.failure_reason(providers.AIError(err, code=code))
    if providers._NO_MODEL_RE.search(low):
        return code, providers.NO_MODEL_REASON
    net = providers._net_reason(low, code)
    if net:
        return code, net
    if any(w in low for w in ("недоступ", "connection", "refused", "getaddrinfo")):
        return code, "сервер недоступен"
    if "timed out" in low or "timeout" in low:
        return code, "не ответил вовремя"
    if providers._net_failure(low):


        return code, providers._net_phrase(low)
    if providers._KEY_NOT_SET_RE.search(low) or providers._KEY_WORD_RE.search(low):
        return code, "нет ключа"
    if unknown is not None:
        return code, unknown
    if code >= 500:
        return code, "сервер недоступен"


    return code, providers.failure_reason(providers.AIError(err, code=code)) or "отказ провайдера"


def _ollama_models() -> list[str]:
    from ecodoc.ai.detect import _ollama_models as det
    return det()


def _ollama_up() -> bool:
    """Ollama отвечает? Установлена, но не запущена — поднимаем сами (freellm:
    15.11.2026 из-за незапущенной Ollama не отвечали и локальные, и облачные)."""
    from ecodoc.ai.detect import _ollama_running
    return _ollama_running() or freellm.ensure_ollama("http://localhost:11434")


def check_one(spec: ModelSpec) -> Health:
    """Один короткий запрос к модели. Никогда не бросает исключение."""
    from ecodoc.ai.providers import (AIError, _as_text, get_provider, rate_scope, timeout_cap,
                                     unexpected_answer)

    h = Health(provider=spec.provider, model=spec.model, tier=spec.tier,
               checked=time.time())
    model = spec.model
    if not model_allowed(spec.provider, model):
        h.reason = OFFLINE_CHOICE
        return h
    if spec.provider in ("ollama", "ollama_cloud"):
        _ollama_up()
    if spec.provider == "ollama_cloud":

        if not _ollama_up():
            h.reason = "сервер недоступен"
            h.error = "Ollama не запущена — облачные модели идут через неё"
            return h
    elif spec.tier == LOCAL:
        installed = _ollama_models() if spec.provider == "ollama" else []
        if spec.provider == "ollama":
            if not installed:
                h.reason = "сервер недоступен"
                h.error = "Ollama не запущена"
                return h



            from ecodoc.ai import detect
            if model:
                cands = [model]
            else:
                best = detect.pick_chat_model(installed)
                cands = ([best] if best else []) + [
                    m for m in installed if m != best
                    and not any(k in m.lower() for k in ("bge", "embed", "nomic"))]
            base = detect._ollama_bases()[0]
            bad = ""
            model = ""
            for cand in cands[:4]:
                ok_m, why = freellm.ollama_model_ok(base, cand)
                if ok_m:
                    model = cand
                    break
                bad = bad or why
            if not model:
                h.reason = "модель недоступна"
                h.error = bad or "в Ollama нет чат-моделей"
                return h
    elif not has_key(spec.provider):
        h.reason = "нет ключа"
        h.error = "ключ не задан"
        return h

    h.model = model
    cfg = AIConfig(provider=spec.provider, model=model)
    if spec.provider == "gigachat":



        from ecodoc.ai.providers import GigaChatProvider
        GigaChatProvider.forget_refusal()
    t0 = time.time()
    try:



        with timeout_cap(_PING_TIMEOUT), rate_scope(spec.provider, model):
            answer = get_provider(cfg).chat(_SYSTEM, _USER)
        if not _as_text(answer).strip():




            raise AIError(f"{spec.provider}/{model}: пустой ответ модели")
        h.ok = True
        h.sec = round(time.time() - t0, 1)
        h.reason = "работает"
    except Exception as e:
        h.sec = round(time.time() - t0, 1)



        raw = str(unexpected_answer(spec.provider, e) or e)
        h.code, h.reason = _reason(raw[:300], spec.provider)
        h.error = _hide_secrets(raw)[:300]
    return h


def check_all(specs: list[ModelSpec] | None = None,
              workers: int = 8) -> list[Health]:
    """Проверить все модели параллельно и сохранить результат в кэш.

    Облачные модели Ollama — по очереди, одним потоком: бесплатный тариф
    ollama.com пускает 1 запрос одновременно, и параллельные проверки ложно
    получали бы «лимит». Порядок результатов совпадает с порядком `specs`."""
    specs = [s for s in (specs if specs is not None else registry.ALL)
             if model_allowed(s.provider, s.model)]
    queued = [i for i, s in enumerate(specs) if s.provider == "ollama_cloud"]
    in_queue = set(queued)
    rest = [i for i in range(len(specs)) if i not in in_queue]
    results: list = [None] * len(specs)
    with ThreadPoolExecutor(max_workers=workers) as ex:
        one_by_one = ex.submit(lambda: [check_one(specs[i]) for i in queued])
        for i, h in zip(rest, ex.map(check_one, [specs[i] for i in rest])):
            results[i] = h
        for i, h in zip(queued, one_by_one.result()):
            results[i] = h
    save_cache(results)
    return results


def save_cache(results: list[Health]) -> Path:
    p = health_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    from uuid import uuid4
    tmp = p.with_suffix("."+uuid4().hex+".tmp")
    tmp.write_text(json.dumps({"checked": time.time(),
                               "items": [asdict(h) for h in results]},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    atomic_replace(tmp, p)
    return p


def load_cache() -> tuple[float, list[Health]]:
    """(время проверки, состояния). (0, []) — кэша нет или он битый."""
    p = health_path()
    if not p.exists():
        return 0.0, []
    try:
        data = json.loads(p.read_text(encoding="utf-8-sig"))
        known = set(Health.__dataclass_fields__)
        items = [Health(**{k: v for k, v in it.items() if k in known})
                 for it in data.get("items", [])]
        return float(data.get("checked") or 0), items
    except (OSError, json.JSONDecodeError, TypeError):
        return 0.0, []


def fresh(ttl: int = _TTL) -> list[Health]:
    """Состояния из кэша, если он ещё свеж; иначе пустой список."""
    checked, items = load_cache()
    return items if items and time.time() - checked < ttl else []


def ranked_working(results: list[Health]) -> list[Health]:
    """Рабочие модели в порядке ТЗ: бесплатные → локальные → платный DeepSeek.

    Внутри тарифа — по замеру качества/скорости из реестра, но модель, которая
    только что ответила быстрее, поднимается выше при равных данных реестра."""



    order = {s.id: i for i, s in enumerate(registry.ranked(registry.all_specs()))}
    ok = [h for h in results if h.ok and model_allowed(h.provider, h.model)]
    return sorted(ok, key=lambda h: (order.get(h.id, order.get(h.provider, 999)),
                                     h.sec or 999))


def pick_best(results: list[Health] | None = None,
              max_fallbacks: int = 6) -> tuple[AIConfig, list[Health]]:
    """Собрать конфиг: лучшая рабочая модель + цепочка запасных по ранжированию."""
    results = results if results is not None else (fresh() or check_all())
    working = ranked_working(results)
    cfg = load_config()
    if not working:
        return cfg, results
    best, *rest = working
    if cfg.provider != best.provider or not model_allowed(best.provider, best.model, cfg.base_url):
        cfg.base_url = ""
        cfg.key_env = DEFAULT_KEY_ENV.get(best.provider, "")
    cfg.provider, cfg.model = best.provider, best.model
    seen = {(best.provider, best.model)}
    fbs = []
    for h in rest:
        if (h.provider, h.model) in seen:
            continue
        seen.add((h.provider, h.model))
        fbs.append({"provider": h.provider, "model": h.model})
        if len(fbs) >= max_fallbacks:
            break
    cfg.fallbacks = fbs
    det = cfg.detected if isinstance(cfg.detected, dict) else {}
    det["free_migrated"] = True
    det["picked_by"] = "health"
    cfg.detected = det
    return cfg, results


def apply_best(results: list[Health] | None = None) -> AIConfig:
    """Выбрать лучшую модель и сохранить конфиг."""
    cfg, checked = pick_best(results)
    if cfg.provider and ranked_working(checked):
        mark_choice(cfg, "health")
        save_config(cfg)
    return cfg


def summary(results: list[Health]) -> str:
    """Текстовая сводка для CLI и вкладки «Сервис»."""
    lines = ["── Состояние моделей ИИ ──"]
    for h in sorted(results, key=lambda x: (not x.ok, x.tier, x.sec or 999)):
        mark = "✅" if h.ok else "✖"
        tier = registry.tier_label(h.tier)
        sec = f"{h.sec:>5.1f} с" if h.sec else "     —"
        lines.append(f"  {mark} {h.id:44} {tier:9} {sec}  {h.reason}")
    working = ranked_working(results)



    note = _proxy_note()
    if working:
        lines.append(f"\nВыбрана: {working[0].id} "
                     f"({registry.tier_label(working[0].tier)})")
        if len(working) > 1:
            lines.append("Запасные: " + ", ".join(h.id for h in working[1:6]))
        if note:
            lines.append(f"⚠ {note} (модели, которым нужен VPN, без него могут быть "
                         "недоступны — включите VPN-клиент или уберите прокси из настроек).")
    elif note and "проверьте VPN" in note:
        lines.append(f"\n⚠ Ни одна модель не ответила: {note} "
                     "(включите VPN-клиент или уберите прокси из настроек).")
    else:
        lines.append("\n⚠ Ни одна модель не ответила — проверьте ключи и интернет "
                     "(Сервис → Выбор ИИ) или установите Ollama.")
        if note:
            lines.append(f"⚠ {note}.")
    return "\n".join(lines)


def _proxy_note() -> str:
    """Фраза сетевого слоя о прокси, который не отвечает ('' — всё в порядке)."""
    try:
        from ecodoc.ai.providers import proxy_note
        return proxy_note()
    except Exception:
        return ""
