"""Реестр моделей ИИ: что вообще можно использовать и в каком порядке.

Единый источник правды о провайдерах и моделях. Порядок выбора задан
пользователем в ТЗ: **сначала большие бесплатные, потом локальные, и только
потом платный DeepSeek**.

Поля `sec` и `score` — результат замера на РЕАЛЬНОЙ задаче ЭКО.DOC (извлечение
данных из справки-акта: 2 акта + вещества + реквизиты + объект НВОС, 19
проверяемых полей). Замер 18–30.07.2026, ключи пользователя. Числа нужны для
сортировки внутри одного тарифа: при равном качестве быстрее — лучше.
"""
from __future__ import annotations

from dataclasses import dataclass, field

FREE, LOCAL, PAID = "free", "local", "paid"

_TIER_ORDER = {FREE: 0, LOCAL: 1, PAID: 2}


def is_ollama_cloud(model: str) -> bool:
    """Облачная модель ollama.com (ярлык `…-cloud` или `…:cloud`): считается на
    сервере, данные уходят в облако — выдавать её за локальную нельзя."""
    m = (model or "").lower()
    return m.endswith("-cloud") or m.endswith(":cloud")


@dataclass(frozen=True)
class ModelSpec:
    provider: str
    model: str
    tier: str                  # free | local | paid
    label: str = ""            # человекочитаемо для GUI
    limit: str = ""            # известные лимиты бесплатного тарифа
    sec: float = 0.0           # замер: секунд на документ (0 — не замерялось)
    score: str = ""            # замер: качество извлечения, «19/19»
    note: str = ""
    # ПЛ-68 (P9-5): лимиты для ограничителя запросов (providers._rate_acquire) —
    # ТОЛЬКО то, что уже записано текстом в поле limit (числа не по памяти):
    # запросов в минуту (0 — неизвестно) и одновременных запросов (0 — без предела)
    rpm: int = 0
    concurrent: int = 0

    @property
    def id(self) -> str:
        return f"{self.provider}/{self.model}" if self.model else self.provider


# ── бесплатные облачные (первый эшелон) ──────────────────────────────────────
_OLLAMA_CLOUD_LIMIT = "1 запрос одновременно, объём сбрасывается раз в неделю"
_OLLAMA_CLOUD_NOTE = ("облако ollama.com: данные уходят на сервер (обещают не "
                      "логировать и не обучаться); нужна Ollama, вошедшая в "
                      "аккаунт ollama.com")

_FREE = [
    ModelSpec("mistral", "mistral-small-latest", FREE,
              "Mistral Small — только на платном тарифе Mistral",
              sec=9.1, score="19/19",
              note="10.09.2026: в бесплатный тариф Mistral не входит (лимит "
                   "0 запросов/мин); бесплатные — ministral-14b/8b/3b, codestral"),
    # 15.11.2026: gemini-flash-latest ЗАВИСАЕТ (>30 с), gemini-2.5-flash — 404 новым
    # ключам, pro — платно, gemma — 500. Рабочие и быстрые — flash-lite (JSON
    # целиком за 1,5–2 с). Замера на 19 полях акта по ним нет — идут после
    # замеренных. Общий список моделей — freellm.FREE_MODELS (един с STR.RAG)
    ModelSpec("gemini", "gemini-3.5-flash-lite", FREE,
              "Google Gemini 3.5 Flash-Lite — бесплатный лимит",
              limit="~15 запросов/мин, 1500/сутки",
              note="из РФ отвечает «User location is not supported» — только через VPN; "
                   "прежний gemini-flash-latest 15.11.2026 зависает",
              rpm=15),
    # gemini-3.1-flash-lite на родном адресе рвёт соединение (замер 15.11.2026) — не включена
    ModelSpec("cohere", "command-a-03-2025", FREE,
              "Cohere Command A — бесплатный ключ",
              limit="20 запросов/мин, 1000/мес",
              sec=26.9, score="19/19", note="лимит обрабатывается паузой и повтором",
              rpm=20),
    # Ollama Cloud: облачные модели ollama.com через установленную Ollama
    # (вход в аккаунт — `ollama signin`). Бесплатный тариф пользователя на
    # 10.09.2026: gemma4:31b, gpt-oss:120b/20b, nemotron-3-nano/super/ultra.
    # Мини-замер 10.09 (3 поля из справки): все 3/3; gpt-oss:120b 1,0 с,
    # gemma4 0,7 с, nano 1,9 с, super 11 с, gpt-oss:20b 4,7 с, ultra 62 с.
    # В автопроверку не включены ultra (медленная, дорогая для недельного
    # объёма) и gpt-oss:20b (слабее 120b при той же скорости) — они есть в
    # списке ручного выбора.
    ModelSpec("ollama_cloud", "gpt-oss:120b-cloud", FREE,
              "Ollama Cloud GPT-OSS 120B — бесплатный недельный объём",
              limit=_OLLAMA_CLOUD_LIMIT, note=_OLLAMA_CLOUD_NOTE, concurrent=1),
    ModelSpec("ollama_cloud", "gemma4:31b-cloud", FREE,
              "Ollama Cloud Gemma 4 31B — бесплатно, самая быстрая",
              limit=_OLLAMA_CLOUD_LIMIT, note=_OLLAMA_CLOUD_NOTE, concurrent=1),
    # Mistral на бесплатном тарифе (10.09.2026, по заголовкам лимитов): входят
    # ministral-14b (30 запр/мин), ministral-8b (188), ministral-3b (750),
    # codestral (125); small/medium/magistral — 0 запросов/мин. Протокол КХА:
    # все четыре извлекли данные верно; 14b/8b перестраивают JSON по-своему,
    # 3b и codestral держат заданную схему (codestral — 15 с). Из РФ без VPN.
    # 15.11.2026 заголовки ответа ministral-14b: x-ratelimit-limit-req-minute 2,
    # x-ratelimit-limit-tokens-minute 40000 (было 30 и 937 тыс.); четыре потока
    # приёма получали 429 на втором одновременном запросе. Лимит из заголовков
    # ответа программа читает сама (providers._learn_limits) — число здесь только
    # для первого запроса и для показа в списке моделей
    ModelSpec("mistral", "ministral-14b-latest", FREE,
              "Mistral Ministral 14B — бесплатный тариф",
              limit="2 запроса/мин, 40 тыс. токенов/мин (по заголовкам ответа 15.11.2026; "
                    "10.09.2026 было 30 запросов/мин)",
              note="из РФ без VPN; на бесплатном тарифе запросы могут идти в "
                   "обучение моделей Mistral — см. Admin → Privacy",
              rpm=2),
    # Groq: живые модели на 10.09.2026 — gpt-oss-120b/20b, qwen3.6/3.8-27b
    # (последние на бесплатном тарифе упираются в лимит токенов); Llama 3.3
    # у Groq больше нет. Лимиты — из заголовков ответа Groq.
    ModelSpec("groq", "openai/gpt-oss-120b", FREE,
              "Groq GPT-OSS 120B — бесплатный лимит, очень быстро",
              limit="1000 запросов/сутки, 8000 токенов/мин",
              note="8000 токенов/мин — примерно один кусок документа (14 тыс. "
                   "символов) в минуту; работает только через VPN (из РФ — 403)",
              # 8000 токенов/мин ≈ один фрагмент документа — не чаще раза в минуту
              rpm=1),
    ModelSpec("ollama_cloud", "nemotron-3-super:cloud", FREE,
              "Ollama Cloud Nemotron 3 Super — бесплатный недельный объём",
              limit=_OLLAMA_CLOUD_LIMIT, note=_OLLAMA_CLOUD_NOTE, concurrent=1),
    ModelSpec("ollama_cloud", "nemotron-3-nano:30b-cloud", FREE,
              "Ollama Cloud Nemotron 3 Nano 30B — бесплатный недельный объём",
              limit=_OLLAMA_CLOUD_LIMIT, note=_OLLAMA_CLOUD_NOTE, concurrent=1),
    ModelSpec("zai", "glm-4.7-flash", FREE,
              "Z.ai GLM-4.7-Flash — бесплатная модель",
              limit="1 запрос одновременно",
              note="из РФ без VPN; «размышления» выключены — 2,7 с вместо 11 с "
                   "при том же качестве (замер 10.09.2026); бесплатный тариф "
                   "часто отвечает «перегружен» (429); условия коммерческого "
                   "использования явно не прописаны",
              concurrent=1),
    # Cloudflare Workers AI: 10 000 «нейронов» в сутки бесплатно — примерно
    # 60 запросов к gpt-oss-120b среднего размера; сверх лимита — отказ, не
    # списание. 10.09.2026: токен пользователя с правами Workers AI работает
    # (ответ 3,9 с), в аккаунте 31 текстовая модель.
    ModelSpec("cloudflare", "@cf/openai/gpt-oss-120b", FREE,
              "Cloudflare Workers AI GPT-OSS 120B — бесплатный суточный объём",
              limit="10 000 нейронов/сутки ≈ 60 запросов",
              note="нужны токен с правами Workers AI и ID аккаунта"),
    # OVHcloud AI Endpoints (15.11.2026): БЕЗ ключа и регистрации, хостинг в ЕС
    # (по заявлению OVH данные не хранятся и не идут на обучение). Лимит — 2 запроса
    # в минуту на IP и НА КАЖДУЮ модель. Замер на русском акте → JSON (6 полей):
    # gpt-oss-120b 6/6 за 1,9 с (документ 26 тыс. токенов — 4,4 с), Qwen3.8-27B 6/6
    # за 12 с; Llama/Mistral ~1 с, но JSON в ```-обёртке (снимается).
    ModelSpec("ovh", "gpt-oss-120b", FREE,
              "OVHcloud GPT-OSS 120B — бесплатно без ключа (ЕС)",
              limit="2 запроса/мин на модель, без ключа и регистрации",
              note="внешнее облако без ключа: лимит считается по IP — на общем выходе "
                   "VPN квоту могут делить другие; данные по заявлению OVH не хранятся",
              rpm=2),
    ModelSpec("ovh", "Qwen3.8-27B", FREE,
              "OVHcloud Qwen3.8 27B — бесплатно без ключа (ЕС)",
              limit="2 запроса/мин на модель", note="рассуждает: ~12 с на ответ", rpm=2),
    ModelSpec("ovh", "Meta-Llama-3_3-70B-Instruct", FREE,
              "OVHcloud Llama 3.3 70B — бесплатно без ключа (ЕС)",
              limit="2 запроса/мин на модель", rpm=2),
    ModelSpec("ovh", "Mistral-Small-3.2-24B-Instruct-2506", FREE,
              "OVHcloud Mistral Small 3.2 — бесплатно без ключа (ЕС)",
              limit="2 запроса/мин на модель", rpm=2),
    ModelSpec("cerebras", "gpt-oss-120b", FREE,
              "Cerebras GPT-OSS 120B",
              note="10.09.2026: HTTP 402 «Payment required» — бесплатный "
                   "доступ закрыт, нужна оплата в кабинете Cerebras"),
    # список пользователя (08.09.2026): бесплатные Nemotron и Gemma 4 (vision)
    ModelSpec("openrouter", "nvidia/nemotron-3-ultra-550b-a55b:free", FREE,
              "OpenRouter Nemotron 3 Ultra 550B — бесплатная",
              limit="20 запросов/мин, 50–1000/сутки", rpm=20),
    # nemotron-3-super:free с 15.11.2026 снята (404 «unavailable for free»)
    ModelSpec("openrouter", "nvidia/nemotron-3.5-super-vl:free", FREE,
              "OpenRouter Nemotron 3.5 Super VL — бесплатная, умеет картинки",
              limit="20 запросов/мин, 50 запросов/сутки на все :free (1000 после "
                    "пополнения на $10)", rpm=20),
    ModelSpec("openrouter", "nvidia/nemotron-3.5-lightning:free", FREE,
              "OpenRouter Nemotron 3.5 Lightning — бесплатная, быстрая",
              limit="20 запросов/мин, 50–1000/сутки", rpm=20),
    ModelSpec("openrouter", "google/gemma-4-31b-it:free", FREE,
              "OpenRouter Gemma 4 31B — бесплатная, умеет картинки (паспорта-сканы)",
              limit="20 запросов/мин, 50–1000/сутки", rpm=20),
    ModelSpec("mistral", "mistral-large-latest", FREE,
              "Mistral Large", sec=25.1, score="19/19",
              note="10.09.2026: на бесплатном тарифе недоступна "
                   "(403 tier_not_allowed)"),
]

# ── локальные (второй эшелон: без интернета и лимитов, но медленно) ──────────
_LOCAL = [
    ModelSpec("ollama", "", LOCAL, "Ollama — локально на этом компьютере",
              limit="без лимитов", note="модель подбирается из установленных"),
    ModelSpec("lmstudio", "", LOCAL, "LM Studio — локально"),
]

# ── платные (последний эшелон) ───────────────────────────────────────────────
_PAID = [
    ModelSpec("deepseek", "deepseek-chat", PAID,
              "DeepSeek Chat — платный (дёшево)",
              sec=9.7, score="19/19", note="по ТЗ — только после бесплатных и локальных"),
    ModelSpec("openai", "gpt-4o-mini", PAID, "OpenAI GPT-4o mini — платный",
              note="ключ из ТЗ: квота исчерпана (HTTP 429)"),
    ModelSpec("anthropic", "claude-3-5-haiku-latest", PAID,
              "Anthropic Claude Haiku — платный",
              note="ключ из ТЗ: недостаточно средств (HTTP 400)"),
    ModelSpec("moonshot", "kimi-k2-0905-preview", PAID, "Moonshot Kimi — платный",
              note="ключ в ТЗ пустой"),
    ModelSpec("gigachat", "GigaChat", PAID, "GigaChat (Сбер) — платный"),
    ModelSpec("yandexgpt", "yandexgpt-lite/latest", PAID, "YandexGPT — платный"),
]

ALL: list[ModelSpec] = _FREE + _LOCAL + _PAID


def by_id(spec_id: str) -> ModelSpec | None:
    return next((s for s in ALL if s.id == spec_id), None)


def for_provider(provider: str) -> list[ModelSpec]:
    return [s for s in ALL if s.provider == provider]


# лимит из поля limit — на весь ключ/аккаунт, а не на одну модель: бесплатные
# модели OpenRouter («…:free» — 20 запросов/мин на все бесплатные), облако
# Ollama (1 запрос одновременно на аккаунт ollama.com), пробный ключ Cohere
# (20 запросов/мин на ключ). Модели этих провайдеров, которых нет в реестре
# (живой список OpenRouter, ручной выбор), получают тот же лимит
_ACCOUNT_LIMIT = {"openrouter": ":free", "ollama_cloud": "", "cohere": ""}


def limits_for(provider: str, model: str = "") -> tuple[int, int]:
    """(запросов в минуту, одновременных) для ограничителя запросов (ПЛ-68);
    (0, 0) — ограничений не знаем. Модель реестра — её поля rpm/concurrent;
    иначе — лимит аккаунта (_ACCOUNT_LIMIT) по записям того же провайдера;
    прочие — (0, 0): числа только из реестра, не по догадке."""
    spec = by_id(f"{provider}/{model}" if model else provider)
    if spec is not None:
        return spec.rpm, spec.concurrent
    tail = _ACCOUNT_LIMIT.get(provider)
    if tail is None or not str(model or "").endswith(tail):
        return 0, 0
    vals = {(s.rpm, s.concurrent) for s in ALL if s.provider == provider
            and s.model.endswith(tail) and (s.rpm or s.concurrent)}
    return vals.pop() if len(vals) == 1 else (0, 0)


def sort_key(spec: ModelSpec) -> tuple:
    """Порядок предпочтения: тариф → качество → скорость.

    Незамеренные модели идут после замеренных того же тарифа (о них меньше
    известно), но раньше следующего тарифа."""
    quality = -int(spec.score.split("/")[0]) if spec.score else 0
    speed = spec.sec if spec.sec else 10_000
    return (_TIER_ORDER.get(spec.tier, 9), quality, speed)


def ranked(specs: list[ModelSpec] | None = None) -> list[ModelSpec]:
    """Все модели в порядке предпочтения (бесплатные → локальные → платные)."""
    return sorted(specs if specs is not None else ALL, key=sort_key)


def tier_label(tier: str) -> str:
    return {FREE: "бесплатно", LOCAL: "локально", PAID: "платно"}.get(tier, tier)


def all_specs() -> list[ModelSpec]:
    """Вшитый реестр + бесплатные модели OpenRouter из живого списка (без
    дублей по id)."""
    seen = {s.id for s in ALL}
    out = list(ALL)
    try:
        from ecodoc.ai.detect import dynamic_openrouter_specs
        for s in dynamic_openrouter_specs():
            if s.id not in seen:
                out.append(s)
                seen.add(s.id)
    except Exception:
        pass
    return out

