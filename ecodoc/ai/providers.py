"""Провайдеры LLM. Все — на stdlib (urllib), без новых зависимостей.

Контракт один: Provider.chat(system, user) -> str (текст ответа).
Локальные: ollama, lmstudio (и любой OpenAI-совместимый сервер через base_url).
Облако через локальную Ollama: ollama_cloud (модели ollama.com).
Внешние: anthropic, openai, openrouter, deepseek, gemini, groq, mistral,
xai, together, vsegpt, proxyapi, gigachat, yandexgpt, cohere, cerebras,
moonshot, zai.
"""
from __future__ import annotations

import contextvars
import http.client
import json
import os
import re
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from contextlib import contextmanager
from time import monotonic as _mono   # настоящие часы: ожидание места «одновременно» (тесты подменяют providers.time)

from ecodoc import __version__
from ecodoc.ai import freellm            # общий с STR.RAG справочник бесплатных ИИ
from ecodoc.ai.config import DEFAULT_KEY_ENV, AIConfig, _saved_keys, api_key, config_dir
from ecodoc.ai.registry import is_ollama_cloud


class AIError(RuntimeError):
    """Отказ провайдера ИИ. code — HTTP-код ответа (0 — не HTTP: сеть, формат);
    retry_after — сколько секунд сервер просит подождать (заголовок Retry-After
    или заголовки лимита; None — не назвал). ПЛ-68: по ним chat_with_fallback
    ждёт названное сервером время, а не 6 с, и откладывает модель.

    Волна ЗП-10 (AI9-1): текст отказа — сразу с закрытыми ключами и токенами
    (hide_secrets): одна маска для всех источников — тела ответа сервера (_post),
    ошибки сервера в потоке (_stream_event), отказа OAuth GigaChat и любого
    другого текста отказа. Раньше ключ, повторённый сервером в теле ответа,
    доходил до отчёта приёма (rep.errors, st['ai_errors']) и текста NoJsonError."""

    def __init__(self, *args, code: int = 0, retry_after: float | None = None):
        super().__init__(*(hide_secrets(a) if isinstance(a, str) else a for a in args))
        self.code = int(code or 0)
        self.retry_after = retry_after


# ── маска секретов в текстах отказа (волна ЗП-10: AI9-1, AI9-3, X9-1) ────────
# Главная часть — по ЗНАЧЕНИЮ: ключи из настроек (сохранённые в окне —
# config._saved_keys, переменные окружения провайдеров DEFAULT_KEY_ENV и
# переменные вида «…_API_KEY» / «…_AUTH_KEY» / «…_API_TOKEN» / «…_ACCESS_TOKEN» —
# своё имя переменной ключа в настройках) длиной от _SECRET_MIN знаков → «***»:
# так закрыты и ключи без приставки (Mistral, Cohere, токен Cloudflare, ключ
# авторизации GigaChat в base64, ключ YandexGPT). Регулярки приставок — для чужих
# ключей: sk-… (в т. ч. sk-or-v1-… OpenRouter), gsk_ Groq, csk- Cerebras, xai-,
# nvapi-, hf_, AIza… Google; «Bearer …»; схемы «Basic …» (OAuth GigaChat) и
# «Api-Key …» (YandexGPT) — только длинное слово (от 16 знаков), а не «basic
# plan»; «key=…» / «api_key=…» / «token=…»; «"api_key": "…"»; логин и пароль в
# адресе («https://user:pass@host» → «https://***@host»). Широкого правила
# «token: слово» здесь нет: текст отказа читают freellm.diagnose и
# failure_reason, ложная маска испортила бы разбор причины; «api_key: слово» без
# кавычек — только в Health.error (health._hide_secrets, после разбора причины).
_SECRET_MIN = 8
_SECRET_RES = (
    (re.compile(r"(?i)\b((?:https?|wss?|socks[45]?h?)://)[^\s/@<>\"'()]+@"), r"\1***@"),
    (re.compile(r"\b((?:sk|gsk|csk|xai|nvapi|hf)[-_])[A-Za-z0-9][A-Za-z0-9_\-]{4,}"), r"\1***"),
    (re.compile(r"\bAIza[0-9A-Za-z_\-]{10,}"), "AIza***"),
    (re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9._~+/\-]{4,}=*"), r"\1***"),
    (re.compile(r"(?i)\b((?:basic|api-key)\s+)[A-Za-z0-9._~+/=\-]{16,}"), r"\1***"),
    (re.compile(r"(?i)\b((?:api[_-]?key|access[_-]?token|key|token)=)[^\s&\"',;<>]+"), r"\1***"),
    (re.compile(r"(?i)([\"'](?:api[_-]?key|access[_-]?token)[\"']\s*:\s*[\"'])[^\"']+"), r"\1***"),
)
# имена переменных окружения с ключом (своё имя переменной в настройках — key_env)
_KEY_ENV_NAME_RE = re.compile(r"(?:_API_KEY|_AUTH_KEY|_API_TOKEN|_ACCESS_TOKEN)$", re.I)


# список значений ключей — на _SECRET_TTL секунд настоящих часов: файлы ключей
# не читаются на каждом AIError (маска в конструкторе); смена папки настроек,
# базы или переменной окружения ключа провайдера — пересчёт сразу
_SECRET_TTL = 2.0
_SECRET_CACHE: dict = {}


def _secret_values() -> list[str]:
    """Значения ключей из настроек (длиной от _SECRET_MIN), длинные первыми;
    ключ «ID_аккаунта:токен» (Cloudflare) — и целиком, и по частям."""
    try:
        sig = (str(config_dir()), os.environ.get("ECODOC_WORKSPACE", ""),
               tuple(os.environ.get(n, "") for n in sorted(set(DEFAULT_KEY_ENV.values()))))
    except Exception:
        sig = None
    hit = _SECRET_CACHE.get("v")
    now = _mono()
    if hit and sig is not None and hit[0] == sig and now - hit[1] < _SECRET_TTL:
        return hit[2]
    vals = _read_secret_values()
    _SECRET_CACHE["v"] = (sig, now, vals)
    return vals


def _read_secret_values() -> list[str]:
    raw: list = []
    try:
        raw.extend(v for v in _saved_keys().values() if isinstance(v, str))
    except Exception:
        pass
    names = set(DEFAULT_KEY_ENV.values())
    try:
        names |= {n for n in list(os.environ) if _KEY_ENV_NAME_RE.search(n)}
    except Exception:
        pass
    raw.extend(os.environ.get(n, "") for n in names)
    vals: set = set()
    for v in raw:
        v = str(v or "").strip()
        for part in [v] + re.split(r"[:\s]+", v):
            if len(part) >= _SECRET_MIN:
                vals.add(part)
    return sorted(vals, key=len, reverse=True)


def hide_secrets(text) -> str:
    """Текст отказа ИИ с закрытыми ключами и токенами: ключи из настроек — по
    значению («***»), чужие — по приставке («sk-***», «Bearer ***», «Basic ***»,
    «Api-Key ***», «key=***»), логин и пароль адреса — «https://***@host».
    Одна маска для всех текстов отказа (конструктор AIError, Health.error).
    Строки без ключей не меняются; None — ''. Никогда не бросает исключение."""
    text = "" if text is None else str(text)
    if not text:
        return text
    try:
        for v in _secret_values():
            if v in text:
                text = text.replace(v, "***")
    except Exception:
        pass
    for rx, repl in _SECRET_RES:
        text = rx.sub(repl, text)
    return text


class RateDeferred(AIError):
    """Свободного места в окне лимита запросов (registry.limits_for) ждать
    дольше, чем стоит ждать, пока в цепочке есть следующая модель: модель в этот
    раз не спрашивается (не отказ и не остывание). reason — фраза для отчёта."""

    def __init__(self, message: str, reason: str, wait: float):
        super().__init__(message)
        self.reason = reason
        self.wait = wait


# Х-305 (приёмка ЗП-4, два прогона объекта Б): ovh/gpt-oss-120b дважды обрывал
# ответ на один и тот же фрагмент раздела ООС (7 листов) на одном месте (около
# 13 тыс. знаков) — это предел вывода max_tokens 4096, а finish_reason не читался, и
# анализ получал «JSON с ошибкой разбора». Имя класса и текст причины —
# договорённость с анализом (Х-294: такой фрагмент дробится на половины), не менять.
TRUNCATED_REASON = "ответ обрезан пределом длины ответа"
# finish_reason «ответ кончился пределом длины»: OpenAI и большинство совместимых —
# length; Mistral — ещё model_length (кончился контекст модели); max_tokens — у части
# прокси
_TRUNCATED_FINISH = ("length", "model_length", "max_tokens")
# Волна ЗП-6 (P-5): предел длины кончился, а ответа нет ни знака — рассуждающая
# модель (ovh/Qwen3.8-27B) потратила весь max_tokens на «мысли». Это не обрезка
# ответа: дробить фрагмент и останавливать цепочку незачем, следующая модель
# цепочки может ответить (на cb5e228 такой ответ был «пустой ответ» — дальше).
REASONING_EMPTY = "модель ушла в рассуждения"
# Волна ЗП-6 (P-4): Gemini остановила ответ фильтром (finishReason SAFETY,
# RECITATION…, либо promptFeedback.blockReason без candidates) — отказ модели без
# остывания: следующая модель цепочки, как при пустом ответе
FILTERED_REASON = "ответ остановлен фильтром модели"
# finish_reason «ответ остановлен фильтром» у OpenAI-совместимых: content_filter
# (OpenAI, Mistral, Azure) и sensitive (Z.ai / GLM) — волна ЗП-9 (М7-1)
_FILTER_FINISH = frozenset({"content_filter", "sensitive"})
# Волна ЗП-9 (М7-2, H-9): у звена цепочки не задана модель (Ollama без
# установленной модели, LM Studio без имени модели) — это не «нет ключа» и не
# «сервер недоступен»: пользователь выбирает модель в «Сервис → Выбор ИИ».
# Одна фраза для отчёта приёма, итога цепочки и проверки моделей.
NO_MODEL_REASON = "не выбрана модель (Сервис → Выбор ИИ)"
# «не задана модель», «не задано имя модели», «модель не задана» (и сама фраза
# NO_MODEL_REASON) — в нижнем регистре
_NO_MODEL_RE = re.compile(r"не (?:задан|выбран)[аоы]?\s+(?:имя\s+)?модел|"
                          r"модел[ьи]\s+не (?:задан|выбран)")
# «нет ключа» — по слову «ключ» (_KEY_WORD_RE, определён ниже) или «не задан»
# с пробелом после («не задан API-ключ», «не задан GEMINI_API_KEY», «не задан ID
# аккаунта»), а не «не задана модель» / «не задано имя модели» (М7-2)
_KEY_NOT_SET_RE = re.compile(r"не задан(?![а-яё])")
# отказ всей цепочки: «Все провайдеры недоступны. Последняя ошибка: …»
_CHAIN_LAST = "Последняя ошибка:"
# Волна ЗП-10 (AI9-4): код ответа в тексте отказа — и «HTTP 401» (_post), и
# «HTTP Error 401» (так пишет сам urllib: str(HTTPError)); раньше второй вид не
# читался — «отказ провайдера» без кода, модель не откладывалась
HTTP_CODE_RE = re.compile(r"HTTP(?: Error)? (\d{3})")
# Волна ЗП-10 (AI9-4, E:ai:2): сертификат сервера не прошёл проверку (urllib
# заворачивает ssl.SSLCertVerificationError в URLError — ветка «except
# ssl.SSLError» её не ловила). Отказ не временный: повтор не поможет, пока не
# установлен корневой сертификат. Серверам Сбера (GigaChat) нужен корневой
# сертификат Минцифры — CERT_REASON с подсказкой; прочим — CERT_HEAD.
CERT_HEAD = "сертификат сервера не принят"
CERT_REASON = CERT_HEAD + " — установите корневой сертификат (GIGACHAT_CA_BUNDLE)"
_CERT_RE = re.compile(r"certificate[_ ]verify[_ ]failed|" + CERT_HEAD)


def _cert_error(err) -> bool:
    """Отказ — проверка сертификата сервера (само исключение, его reason у
    URLError или текст «CERTIFICATE_VERIFY_FAILED»)."""
    if isinstance(err, ssl.SSLCertVerificationError) or \
            isinstance(getattr(err, "reason", None), ssl.SSLCertVerificationError):
        return True
    return bool(_CERT_RE.search(str(err or "").lower()))


def _cert_reason(text) -> str:
    """Причина отказа сертификата по тексту отказа: CERT_REASON (сервер Сбера —
    GigaChat), CERT_HEAD (прочие); '' — не отказ сертификата."""
    low = str(text or "").lower()
    if not _CERT_RE.search(low):
        return ""
    return CERT_REASON if "gigachat" in low else CERT_HEAD


def _last_error_text(text) -> str:
    """Текст последней ошибки цепочки («Все провайдеры недоступны. Последняя
    ошибка: …» — хвост после «Последняя ошибка:»), иначе сам текст. Причина
    отказа цепочки — по её последней ошибке, а не по слову «недоступны» шапки
    (волна ЗП-9, М7-2: шапка давала «сервер недоступен» при любой ошибке)."""
    text = str(text or "")
    if _CHAIN_LAST in text:
        tail = text.split(_CHAIN_LAST, 1)[-1].strip()
        if tail:
            return tail
    return text


def _empty_cut_reason(max_tokens: int | None) -> str:
    """«модель ушла в рассуждения (0 знаков при max_tokens N)»."""
    return REASONING_EMPTY + (f" (0 знаков при max_tokens {max_tokens})" if max_tokens
                              else " (0 знаков, предел вывода модели)")


class ResponseTruncated(AIError):
    """Ответ модели обрезан пределом длины ответа (finish_reason «length» у
    OpenAI-совместимых, в том числе в последнем куске потока; MAX_TOKENS у
    Gemini): не испорченный JSON и не сбой провайдера — модель не уложилась в
    max_tokens. reason — фраза для отчёта «ответ обрезан пределом длины ответа
    (max_tokens N)»; max_tokens — предел запроса (None — не задавался, предел
    самой модели); partial — полученная часть ответа (не печатается). Пустая
    partial (0 знаков) — не обрезка ответа: reason «модель ушла в рассуждения
    (0 знаков …)» (волна ЗП-6, P-5), такой отказ не дробит фрагмент и не
    останавливает цепочку (truncation_reason — "")."""

    def __init__(self, message: str, max_tokens: int | None = None, partial: str = "",
                 finish_reason: str = "length"):
        super().__init__(message)
        self.max_tokens = max_tokens
        self.partial = partial or ""
        self.finish_reason = finish_reason
        if self.empty:
            self.reason = _empty_cut_reason(max_tokens)
        else:
            self.reason = TRUNCATED_REASON + (f" (max_tokens {max_tokens})" if max_tokens
                                              else " (предел вывода модели)")

    @property
    def empty(self) -> bool:
        """Не получено ни знака ответа (модель ушла в рассуждения)."""
        return not str(self.partial or "").strip()


def _truncated(label: str, part: str, max_tokens=None, finish: str = "length") -> ResponseTruncated:
    """ResponseTruncated ответа модели label: текст отказа без тела ответа;
    пустая часть — «модель ушла в рассуждения (0 знаков …)», без слов обрезки."""
    part = part or ""
    mt = max_tokens if isinstance(max_tokens, int) and max_tokens > 0 else None
    if not part.strip():
        msg = f"{label}: {_empty_cut_reason(mt)}, finish_reason «{finish}»"
    else:
        msg = (f"{label}: {TRUNCATED_REASON}" + (f" (max_tokens {mt})" if mt else " (предел вывода модели)")
               + f" — получено {len(part)} знаков, finish_reason «{finish}»")
    return ResponseTruncated(msg, max_tokens=mt, partial=part, finish_reason=finish)


# Волна ЗП-6 (P-1, Х-313): какой отказ модели проходит повтором. Временный —
# обрыв потока или соединения, тайм-аут, 5xx, перегрузка, сеть, 429 «в минуту»,
# очередь лимита (RateDeferred), «пропущена после недавнего сбоя» с коротким
# остыванием. Долгий — 401/403 (ключ, регион), 402 (оплата), 413 (фрагмент
# больше предела), суточная и месячная квота, тариф; обрезка ответа и «ушла в
# рассуждения» при temperature 0 повторятся — тоже не временные. Прочие отказы
# (нет JSON, пустой ответ, фильтр модели) — не временные.
_LONG_WORDS = (TRUNCATED_REASON, REASONING_EMPTY, "фрагмент больше предела", "too large",
               "оплат", "payment", "кредит", "средств", "billing", "unauthorized",
               "forbidden", "регион", "суточн", "месячн", "daily", "per-day", "per day", "perday",
               "month", "не входит в бесплатный тариф", "вашем тарифе", "лимит тарифа",
               "tier_not_allowed", "subscription", "снята", "модель недоступна",
               "не задана модель", "не выбрана модель", "подпись клиента", "прав workers ai",
               "signin", "не вошла")
# «ключ» — только отдельным словом («нет ключа», «api-ключ»), а не внутри
# «подключение» / «подключенного» (ревью ЗП-6: русский текст WinError 10054,
# 10053, 10060 считался отказом «нет ключа»)
_KEY_WORD_RE = re.compile(r"(?<![а-яё])ключ")
_TRANSIENT_WORDS = ("обрыв потока",       # STREAM_BROKEN (определён ниже, у потока)
                    "remote end closed", "connection reset",
                    "connection aborted", "forcibly closed", "ответ оборвался", "incompleteread",
                    "timed out", "timeout", "не ответил вовремя", "недоступен", "unreachable",
                    "refused", "getaddrinfo", "сетевая ошибка", "connection", "перегружен",
                    "overloaded", "очередь лимита", "после недавнего сбоя", "rate limit",
                    "лимит или квота исчерпана", "сервер провайдера ответил ошибкой")
# Ревью ЗП-6 (зона PR): сетевой отказ узнаётся и по коду ошибки сокета или SSL,
# а не только по английскому тексту исключения. На русской Windows текст WinError
# русский: 10054 «Удаленный хост принудительно разорвал существующее
# подключение», 10053 «…разорвала установленное подключение», 10060 «…не получен
# нужный отклик…»; SSL EOF — «[SSL: UNEXPECTED_EOF_WHILE_READING] EOF occurred in
# violation of protocol» — без слов connection / closed. Раньше такой сброс
# соединения был «нет ключа» / «отказ провайдера» (долгий отказ), и смешанный
# отказ «обрезка + сброс» оставался «обрезкой» без повтора в конце партии.
# Обрыв — соединение сброшено или закрыто посреди запроса; медленно — сервер не
# ответил за срок; нет связи — соединение не установлено.
_NET_DROP_RE = re.compile(r"remote end closed|connection reset|connection aborted|forcibly closed|"
                          r"broken pipe|winerror 1005[34]\b|errno (?:32|103|104|10053|10054)\b|"
                          r"unexpected_eof|eof occurred")
_NET_SLOW_RE = re.compile(r"timed out|timeout|winerror 10060\b|errno (?:110|10060)\b")
# Волна ЗП-9 (М7-3): нет связи — и русский текст других падежей («[WinError
# 10051] … для недоступной сети», «…для недоступного узла»), и коды «сеть
# недоступна / отключена / узел недоступен» (WinError 10050, 10051, 10065;
# errno 101, 113); раньше 10051 в форме «сетевая ошибка (…)» был «обрыв
# соединения». Краткие «недоступна» / «недоступны» — не сеть: «модель
# недоступна на вашем тарифе», «модель снята или недоступна этому ключу»
# (freellm), шапка «Все провайдеры недоступны…» — долгие отказы и итог цепочки.
_NET_DOWN_RE = re.compile(r"недоступ(?:ен|ной|ного|ном|ную|ным)(?![а-яё])|unreachable|refused|"
                          r"getaddrinfo|winerror 100(?:5[01]|6[15])\b|"
                          r"errno (?:101|111|113|11001|11002|10051|10061)\b")
# сетевые признаки, которые проверяются раньше слов долгого отказа: текст
# исключения сокета может содержать «подключение» и т. п.
_NET_WORDS = ("сетевая ошибка", "обрыв", "ответ оборвался", "incompleteread", "не ответил вовремя")
CONN_DROPPED = "обрыв соединения"     # failure_reason: соединение сброшено посреди запроса


def _net_failure(text: str) -> bool:
    """Отказ сети (обрыв или сброс соединения, тайм-аут, нет связи) по тексту
    отказа в нижнем регистре — на любом языке системы (коды WinError, errno, SSL)."""
    return bool(any(w in text for w in _NET_WORDS) or _NET_DROP_RE.search(text)
                or _NET_SLOW_RE.search(text) or _NET_DOWN_RE.search(text))


def _net_phrase(text: str) -> str:
    """Короткая причина сетевого отказа по тексту отказа в нижнем регистре:
    «не ответил вовремя» (тайм-аут), «сервер недоступен» (нет связи), «обрыв
    соединения» (сброс, SSL EOF, прочая сетевая ошибка), «обрыв потока», «ответ
    оборвался»; '' — не сетевой отказ (_net_failure). Без HTTP-кода и адреса.
    Одно правило для отчёта приёма (failure_reason) и проверки моделей
    (health._reason): волна ЗП-7 — проверка моделей на русской Windows писала
    «нет ключа» при сбросе соединения («подключение» содержит «ключ»)."""
    if not _net_failure(text):
        return ""
    if "обрыв потока" in text:              # STREAM_BROKEN (определён ниже, у потока)
        return "обрыв потока"
    if "ответ оборвался" in text:
        return "ответ оборвался"
    if _NET_SLOW_RE.search(text) or "не ответил вовремя" in text:
        return "не ответил вовремя"
    if _NET_DOWN_RE.search(text):
        return "сервер недоступен"
    return CONN_DROPPED


def _net_reason(text, code: int = 0) -> str:
    """Причина отказа сети без ответа сервера: текст «…: сетевая ошибка (…)» из
    _post или сброс соединения на любом языке системы (WinError, errno, SSL EOF)
    → фраза _net_phrase; есть HTTP-код или признаков нет — ''."""
    low = str(text or "").lower()
    if code or not ("сетевая ошибка" in low or _NET_DROP_RE.search(low)):
        return ""
    return _net_phrase(low) or CONN_DROPPED


def transient_failure(why, model: str = "") -> bool:
    """Временный ли отказ модели (повтор фрагмента позже может дать ответ).
    why — причина из списка skipped («обрыв потока», «сервер недоступен (HTTP
    503)»…), текст отказа, сам AIError или пара (модель, причина); model —
    «провайдер/модель»: если она сейчас отложена надолго (_hard_cooling — ключ,
    оплата, суточная квота), отказ не временный, какой бы ни была причина.
    True — обрыв потока или соединения, тайм-аут, 5xx, сеть, 429 «в минуту»,
    очередь лимита (RateDeferred), «пропущена после недавнего сбоя» с коротким
    остыванием; False — долгие отказы (401/402/403/413, суточная или месячная
    квота, тариф), обрезка ответа, «ушла в рассуждения» и прочие (нет JSON,
    пустой ответ). Сеть узнаётся и по коду WinError / errno / SSL (ревью ЗП-6:
    русский текст сброса соединения), сам отказ и его причина failure_reason
    дают один ответ."""
    if isinstance(why, (tuple, list)):
        if len(why) > 1:
            model = model or str(why[0] or "")
            why = why[1]
        else:
            why = why[0] if why else ""
    if isinstance(why, RateDeferred):
        return True
    if isinstance(why, ResponseTruncated):
        return False
    if model and _hard_cooling(str(model)):
        return False
    code = 0
    if isinstance(why, BaseException):
        code = _code_of(why)
        if code in (401, 402, 403, 413) or _is_too_big(why) or (_is_rate(why) and _is_daily(why)):
            return False
    text = str(why or "").lower()
    if not text.strip():
        return False
    # волна ЗП-10 (AI9-4): и «http error 401» (формат urllib); сертификат
    # сервера не принят — не временный (повтор не поможет)
    if re.search(r"http(?: error)? 4(01|02|03|13)\b", text) or _cert_reason(text):
        return False
    if _net_failure(text):
        # ревью ЗП-6: признаки сети — раньше слов долгого отказа (русский текст
        # WinError содержит «подключение»; SSL EOF — без английских слов обрыва)
        return True
    if any(w in text for w in _LONG_WORDS) or _KEY_WORD_RE.search(text):
        return False
    if code >= 500 or re.search(r"http(?: error)? 5\d\d\b", text):
        return True
    if code == 429 or re.search(r"http(?: error)? 429\b", text):
        return True                          # 429 «в минуту» (суточная — выше, по словам)
    return any(w in text for w in _TRANSIENT_WORDS)


def truncation_reason(err) -> str:
    """Причина «ответ обрезан пределом длины ответа (…)», если отказ — обрезка
    ответа пределом длины: сам ResponseTruncated с непустой полученной частью,
    или отказ всей цепочки («Все провайдеры недоступны…»), у которого обрезан
    ответ хоть одной модели (поле skipped), а остальные спрошенные модели либо
    тоже обрезали ответ, либо отказали надолго (transient_failure — нет), или
    текст такого отказа (без поля skipped); иначе "". Ревью ЗП-5 (зона PR):
    анализ по ней не кладёт фрагмент в повтор конца партии — при temperature 0
    тот же фрагмент обрежется снова; Х-294 (зона AI) — дробит фрагмент на
    половины. Волна ЗП-6 (P-1): если хоть одна модель цепочки не ответила
    временно (обрыв потока, тайм-аут, 5xx, очередь лимита), это не обрезка —
    "" (фрагмент идёт в повтор конца партии, где та модель может ответить);
    пустая обрезка («модель ушла в рассуждения») — тоже не обрезка."""
    if isinstance(err, ResponseTruncated):
        return "" if err.empty else err.reason
    skipped = getattr(err, "skipped", None)
    if skipped:
        cut = ""
        for item in skipped:
            pair = isinstance(item, (tuple, list)) and len(item) > 1
            lab, why = (str(item[0] or ""), str(item[1])) if pair else ("", str(item or ""))
            if TRUNCATED_REASON in why:
                cut = cut or why
            elif transient_failure(why, lab):
                return ""
        return cut
    return TRUNCATED_REASON if TRUNCATED_REASON in str(err or "") else ""


# Х-294 (зона AI, группа 3): фрагмент больше 2 листов, ответ на который обрезан
# пределом длины, анализ дробит на половины — спрашивать по нему остальные
# модели цепочки незачем (каждая — до минуты, половины разберёт и первая). В
# блоке truncation_stops_chain() chat_with_fallback_ex на ResponseTruncated не
# идёт к следующей модели, а сразу отдаёт этот отказ (поля skipped — модели до
# него и он сам, model — «провайдер/модель»). Вне блока (cli, GUI, фрагмент в 1–2
# листа) — к следующей модели, как при любом отказе провайдера.
_TRUNC_STOP: contextvars.ContextVar = contextvars.ContextVar("ecodoc_ai_trunc_stop", default=False)


@contextmanager
def truncation_stops_chain(on: bool = True):
    """Запросы chat_with_fallback в этом блоке на обрезанном ответе
    (ResponseTruncated) не идут к следующей модели цепочки (см. _TRUNC_STOP)."""
    token = _TRUNC_STOP.set(bool(on))
    try:
        yield
    finally:
        _TRUNC_STOP.reset(token)


def _stop_on_truncated(err, skipped: list, lab: str) -> None:
    """В блоке truncation_stops_chain: обрезанный ответ — отказ цепочки сразу.
    Волна ЗП-6 (P-0, вторая часть): не получено ни знака (модель ушла в
    рассуждения, finish_reason «length» при пустом ответе) — это не обрезка:
    цепочка идёт дальше (следующая модель и уступившие очередь лимита), как
    при прежнем «пустом ответе» (перепрогон объекта А: на пустой обрезке
    ovh/Qwen цепочка останавливалась, живые модели после неё не спрашивались)."""
    if isinstance(err, ResponseTruncated) and _TRUNC_STOP.get() and not err.empty:
        err.skipped = list(skipped)
        err.model = lab
        raise err


_URL_USERINFO_RE = re.compile(r"(?i)^([a-z][a-z0-9+.\-]*://)[^/@\s]*@")


def _mask(url: str) -> str:
    """Адрес запроса для сообщений об ошибках: без строки запроса (там могут
    быть ключи) и без логина с паролем («https://user:pass@host/v1» →
    «https://host/v1» — свой адрес сервера или прокси; волна ЗП-10, X9-1)."""
    url = str(url or "").split("?", 1)[0].split("#", 1)[0]
    return _URL_USERINFO_RE.sub(r"\1", url)


# Groq и Cerebras стоят за Cloudflare, который отбивает подпись urllib по
# умолчанию («Python-urllib/3.x») ошибкой 403 «error code: 1010». Это бан по
# подписи клиента, а не по стране: 10.09.2026 тот же запрос по тому же каналу
# с этой подписью давал 403, со своей — 200. Поэтому подпись ставим всегда.
USER_AGENT = f"EcoDoc/{__version__}"

# потолок ожидания ответа для текущего потока: проверка моделей при запуске
# не должна висеть по 5 минут на одной медленной модели
_TIMEOUT_CAP: contextvars.ContextVar = contextvars.ContextVar(
    "ecodoc_ai_timeout_cap", default=None)


@contextmanager
def timeout_cap(seconds: float):
    """Ограничить ожидание каждого запроса к ИИ в этом потоке."""
    token = _TIMEOUT_CAP.set(seconds)
    try:
        yield
    finally:
        _TIMEOUT_CAP.reset(token)


# ── соединение: прокси, который не отвечает (Х-52, 13.11.2026) ──────────────
# urllib берёт прокси из переменных окружения, а на Windows — из реестра
# (системный прокси). После переключения VPN-клиента системный прокси остался
# включённым и указывал на порт, который никто не слушает (ProxyEnable=1,
# 127.0.0.1:12338, WinError 10061): ВСЕ провайдеры ИИ отвечали «сервер
# недоступен» за 2 с, `ecodoc ai-health` советовал «проверьте ключи и
# интернет», хотя напрямую отвечали 7 моделей. Теперь запрос, не дошедший до
# сервера из-за прокси (отказ соединения с прокси, сбой туннеля, прокси не
# слушает порт), один раз повторяется напрямую; прокси помечается «не отвечает»
# — дальше запросы идут напрямую, прокси не дёргается; раз в _PROXY_RETRY_SEC
# дешёвая проверка порта (без запроса к провайдеру) возвращает работу через
# прокси, если он снова поднялся (программа живёт долго, VPN перезапускают).
# Когда прокси НУЖЕН (напрямую сервер недоступен либо отвечает HTTP 403 — блок
# по адресу), пометка 300 с не ждёт: при неудаче прямого запроса порт прокси
# проверяется сразу, слушает — пометка снимается и запрос повторяется через
# прокси (ревью волны ЗБ: прокси «моргнул», и 5 минут все запросы шли мимо VPN).
# Прокси работает — всё идёт через него, как раньше. Ключи и тела запросов в
# сообщения не попадают; из адреса прокси печатаются только хост и порт.
_PROXY_RETRY_SEC = 300
_PROXY_PROBE_SEC = 2.0
_PROXY_DOWN: dict = {}        # адрес прокси (как у urllib) → {until, label, direct_ok}
_PROXY_LOCK = threading.Lock()


class ProxyDownError(OSError):
    """Прокси не отвечает, и напрямую сервер тоже недоступен. note — готовая
    фраза для пользователя, cause — исходная ошибка прямого соединения."""

    def __init__(self, note: str, cause: Exception):
        self.note = note
        self.cause = cause
        super().__init__(f"{note} ({getattr(cause, 'reason', cause)})")


def _proxy_for(url: str) -> tuple[str, bool]:
    """(прокси, через который urllib пошлёт запрос на этот адрес; задан ли он
    переменными окружения). ('', False) — запрос идёт напрямую: прокси не задан
    или адрес в исключениях (no_proxy / «не использовать для локальных»)."""
    try:
        env = urllib.request.getproxies_environment()
        # urlopen строит общий опенер один раз за процесс и запоминает прокси
        # на тот момент (ProxyHandler читает настройки при создании): смотрим
        # то, чем он пойдёт на самом деле, а не нынешние настройки системы —
        # прокси, выключенный в Windows уже после запуска программы, опенер
        # помнит и дальше
        opener = getattr(urllib.request, "_opener", None)
        if opener is not None:
            handler = next((h for h in getattr(opener, "handlers", [])
                            if isinstance(h, urllib.request.ProxyHandler)), None)
            proxies = dict(getattr(handler, "proxies", None) or {})
        else:
            proxies = env or urllib.request.getproxies()
        req = urllib.request.Request(url)
        proxy = str(proxies.get(req.type) or "")
        if not proxy or (req.host and urllib.request.proxy_bypass(req.host)):
            return "", False
        return proxy, proxy in env.values()
    except Exception:
        return "", False


def _proxy_addr(proxy: str) -> str:
    """«127.0.0.1:12338» из адреса прокси — без схемы, логина и пароля."""
    p = urllib.parse.urlsplit(proxy if "://" in proxy else "//" + proxy)
    try:
        port = p.port
    except ValueError:
        port = None
    host = p.hostname or ""
    return f"{host}:{port}" if (host and port) else (host or "?")


def _proxy_label(proxy: str, from_env: bool) -> str:
    return (("прокси из переменных окружения " if from_env else "системный прокси ")
            + _proxy_addr(proxy))


def _proxy_alive(proxy: str) -> bool:
    """Слушает ли кто-нибудь порт прокси (короткое TCP-соединение, без запроса)."""
    import socket
    p = urllib.parse.urlsplit(proxy if "://" in proxy else "//" + proxy)
    try:
        port = p.port or {"https": 443, "socks5": 1080, "socks4": 1080, "socks": 1080}.get(p.scheme, 80)
        with socket.create_connection((p.hostname or "", port), timeout=_PROXY_PROBE_SEC):
            return True
    except (OSError, ValueError):
        return False


def _refused(err: BaseException) -> bool:
    """Отказ соединения (ConnectionRefused, WinError 10061) где-то в цепочке ошибки."""
    seen = set()
    while err is not None and id(err) not in seen:
        seen.add(id(err))
        if isinstance(err, ConnectionRefusedError) or \
                getattr(err, "winerror", None) == 10061 or getattr(err, "errno", None) in (10061, 111, 61):
            return True
        nxt = getattr(err, "reason", None)
        err = nxt if isinstance(nxt, BaseException) else (err.__cause__ or err.__context__)
    return False


def _proxy_failed(err: Exception, proxy: str) -> bool:
    """Запрос не дошёл до сервера из-за прокси? Только ошибки установки
    соединения (URLError: при заданном прокси соединение идёт с ним): отказ
    соединения, сбой туннеля CONNECT либо порт прокси никто не слушает. Обрыв
    и тайм-аут при чтении ответа (запрос уже ушёл) — не сюда: повтор POST
    выполнил бы запрос дважды."""
    if not isinstance(err, urllib.error.URLError) or isinstance(err, urllib.error.HTTPError):
        return False
    if _refused(err) or "tunnel connection failed" in str(err).lower():
        return True
    return not _proxy_alive(proxy)


def _proxy_is_down(proxy: str) -> bool:
    st = _PROXY_DOWN.get(proxy)
    if not st:
        return False
    if st["until"] > time.time():
        return True
    if _proxy_alive(proxy):                 # срок вышел, порт снова слушают — пробуем через прокси
        with _PROXY_LOCK:
            _PROXY_DOWN.pop(proxy, None)
        return False
    st["until"] = time.time() + _PROXY_RETRY_SEC
    return True


def proxy_note() -> str:
    """Фраза о прокси, который не отвечает, — для причины отказа, `ecodoc
    ai-health` и вкладки «Сервис»: «системный прокси 127.0.0.1:12338 не
    отвечает — запросы идут напрямую» либо «…, напрямую сервер тоже недоступен:
    проверьте VPN»; '' — прокси не задан или работает."""
    now = time.time()
    down = [st for st in list(_PROXY_DOWN.values()) if st["until"] > now]
    if not down:
        return ""
    st = next((s for s in down if s.get("direct_ok")), down[0])
    return st["label"] + (" не отвечает — запросы идут напрямую" if st.get("direct_ok")
                          else " не отвечает, напрямую сервер тоже недоступен: проверьте VPN")


def _urlopen(req, timeout, context=None, direct: bool = False):
    """Единственное место, где сетевой слой ИИ открывает соединение: обычный
    urlopen (прокси — как настроено в системе/окружении) либо, direct, —
    мимо любого прокси (ProxyHandler({}))."""
    if not direct:
        return urllib.request.urlopen(req, timeout=timeout, context=context)
    handlers: list = [urllib.request.ProxyHandler({})]
    if context is not None:
        handlers.append(urllib.request.HTTPSHandler(context=context))
    return urllib.request.build_opener(*handlers).open(req, timeout=timeout)


def _open(req, timeout, context=None):
    """Открыть соединение (общая функция сетевого слоя ИИ). Прокси работает —
    через него; не отвечает — один повтор напрямую и пометка на время процесса
    (см. блок выше). Напрямую сервер тоже недоступен (или отвечает 403), а
    помеченный раньше прокси снова слушает порт — пометка снимается, запрос
    идёт через прокси. Прокси по-прежнему не слушает и напрямую сервер
    недоступен — ProxyDownError с фразой для пользователя."""
    proxy, from_env = _proxy_for(req.full_url)
    if not proxy:
        return _urlopen(req, timeout, context)
    # запрос — как его собрал вызывающий: urllib при заходе через прокси
    # переписывает сам Request (set_proxy: host становится адресом прокси, в
    # заголовки дописывается Proxy-authorization) — повтор напрямую тем же
    # объектом ушёл бы снова на прокси, а логин прокси — на сервер
    orig = (req.full_url, req.data, dict(req.headers), req.get_method())

    def _fresh():
        return urllib.request.Request(orig[0], data=orig[1], headers=orig[2], method=orig[3])

    def _mark_down() -> None:
        with _PROXY_LOCK:
            _PROXY_DOWN[proxy] = {"until": time.time() + _PROXY_RETRY_SEC,
                                  "label": _proxy_label(proxy, from_env),
                                  "direct_ok": (_PROXY_DOWN.get(proxy) or {}).get("direct_ok")}

    # прокси помечен «не отвечает» раньше — в этот раз его не пробуем
    skipped = _proxy_is_down(proxy)
    if not skipped:
        try:
            return _urlopen(req, timeout, context)
        except (urllib.error.URLError, OSError) as e:
            if not _proxy_failed(e, proxy):
                raise
            _mark_down()
        req = _fresh()

    def _back_to_proxy():
        """Напрямую не вышло, а прокси в этот раз не пробовали (пометка стоит с
        прошлого запроса). Ревью волны ЗБ (13.11.2026): на машине, где прокси
        НУЖЕН (VPN-клиент; напрямую сервер недоступен или отвечает 403 — блок
        по стране), после одного отказа прокси все запросы 300 с шли мимо него
        и падали, хотя прокси поднялся через секунду. Дешёвая проверка порта:
        прокси снова слушает — пометка снимается, запрос один раз повторяется
        через прокси (новым Request). → ответ либо None (прокси по-прежнему не
        слушает или снова отказал)."""
        if not skipped or not _proxy_alive(proxy):
            return None
        with _PROXY_LOCK:
            _PROXY_DOWN.pop(proxy, None)
        try:
            return _urlopen(_fresh(), timeout, context)
        except (urllib.error.URLError, OSError) as e2:
            if not _proxy_failed(e2, proxy):
                raise                       # сервер ответил ошибкой через прокси — это и есть ответ
            _mark_down()
            return None

    st = _PROXY_DOWN.get(proxy) or {"label": _proxy_label(proxy, from_env)}
    try:
        resp = _urlopen(req, timeout, context, direct=True)
    except urllib.error.HTTPError as e:
        st["direct_ok"] = True              # сервер ответил (пусть и ошибкой) — напрямую он доступен
        if e.code == 403:
            # отказ по адресу (блок по стране): запрос сервером не выполнен —
            # повтор через поднявшийся прокси его не задвоит
            resp = _back_to_proxy()
            if resp is not None:
                try:
                    e.close()               # ответ-отказ прямого запроса больше не нужен
                except Exception:
                    pass
                return resp
        raise
    except urllib.error.URLError as e:
        resp = _back_to_proxy()
        if resp is not None:
            return resp
        st = _PROXY_DOWN.get(proxy) or st
        if not st.get("direct_ok"):
            st["direct_ok"] = False
        raise ProxyDownError(st["label"] + " не отвечает, напрямую сервер тоже недоступен: "
                             "проверьте VPN", e) from e
    st["direct_ok"] = True
    return resp


# ── ограничитель запросов (ПЛ-68, P9-5) ──────────────────────────────────────
# Перепрогон объекта А 13.11.2026: 45 фрагментов раздела ООС в 4–6 потоков без
# общего ограничителя — выбранная модель отвечала 429, каждый фрагмент ждал 6 с,
# спрашивал её ещё раз и только потом шёл к запасной (831 с на документ). Лимиты
# провайдеров записаны в реестре (registry.limits_for: запросов в минуту и
# одновременных — только то, что там уже было текстом). Общий на процесс
# потокобезопасный ограничитель — скользящее окно 60 с по провайдеру — стоит в
# одном месте отправки, _post: запрос ждёт свободное место, а не уходит за
# ответом 429. Чей запрос — говорит rate_scope (chat_with_fallback, проверка
# моделей health.check_one); без него (прямой _post, список моделей Ollama) —
# без ограничителя. Локальные Ollama и LM Studio лимитов не имеют.
_RATE_WINDOW = 60.0
_RATE_MAX_WAIT = 30.0     # ждать места дольше — уступить очередь следующей модели цепочки
_CONC_MAX_WAIT = 5.0      # занято место «N одновременно» — ждать не дольше (сколько продлится чужой запрос, неизвестно)
_RATE_COND = threading.Condition()
_RATE_LOG: dict = {}      # окно → [время запроса, …] (последние 60 с)
_RATE_BUSY: dict = {}     # провайдер → запросов в работе
_RATE_Q: dict = {}        # окно → [билет ждущего потока, …] — места окна по очереди прихода
_RATE_CTX: contextvars.ContextVar = contextvars.ContextVar("ecodoc_ai_rate_scope", default=None)
# четвёртый заход ПЛ-68 (ревью живого прогона раздела ООС 15.11.2026): лимит из
# заголовков ответа сервера главнее реестра. Mistral шлёт его в каждом ответе
# (x-ratelimit-limit-req-minute / x-ratelimit-remaining-req-minute): 15.11.2026
# у ministral-14b — 2 запроса в минуту (в реестре с 10.09 было 30), и 4 потока
# получали 429 на втором одновременном запросе, модель откладывалась на 120 с,
# а фрагменты уходили к медленной запасной. «провайдер/модель» → запросов в
# минуту по заголовкам; окно такой модели — своё (ключ «провайдер/модель»),
# остаток окна сервера сверяется с окном процесса (запросы другой программы на
# том же ключе тоже занимают места)
_LEARNED: dict = {}
_LIMIT_HEADERS = (("x-ratelimit-limit-req-minute", "x-ratelimit-remaining-req-minute"),
                  ("x-ratelimit-limit-requests-minute", "x-ratelimit-remaining-requests-minute"),
                  # OVHcloud: x-ratelimit-limit-minute: 2 (на модель)
                  ("x-ratelimit-limit-minute", "x-ratelimit-remaining-minute"))


def _header_int(headers, name: str) -> int | None:
    try:
        v = headers.get(name)
    except Exception:
        return None
    try:
        return int(float(str(v).strip())) if v not in (None, "") else None
    except ValueError:
        return None


def _learn_limits(provider: str, model: str, headers, rejected: bool = False) -> None:
    """Лимит запросов в минуту модели и остаток её окна — из заголовков ответа
    (только с явной единицей «в минуту» в имени заголовка). rejected — сервер
    ответил 429 «в минуту»: окно модели с известным по заголовкам лимитом
    заполнено. Окно процесса дополняется до занятого на сервере (метки «сейчас»):
    следующие запросы ждут места или уступают очередь, а не уходят за 429."""
    if not provider or provider in _LOCAL_PROVIDERS:
        return
    try:
        low = {str(k).lower(): v for k, v in (headers or {}).items()}
    except Exception:
        low = {}
    key = _cd_key(provider, model)
    lim = rem = None
    for lim_h, rem_h in _LIMIT_HEADERS:
        lim = _header_int(low, lim_h)
        if lim is not None:
            rem = _header_int(low, rem_h)
            break
    if lim is None or lim <= 0:
        # «лимит 0» — модель не на тарифе (ветка «лимит тарифа: 0»); без заголовков
        # отказ 429 говорит о заполненном окне только при уже известном лимите
        if not rejected or key not in _LEARNED:
            return
        lim = _LEARNED[key]
    with _RATE_COND:
        _LEARNED[key] = lim
        used = lim if rejected else (lim - rem if rem is not None else 0)
        now = time.time()
        log = [t for t in _RATE_LOG.get(key, []) if t > now - _RATE_WINDOW]
        while len(log) < min(used, lim):
            log.append(now)
        _RATE_LOG[key] = log
        _RATE_COND.notify_all()


def _limits(provider: str, model: str = "") -> tuple[int, int, str]:
    """(запросов в минуту, одновременных, ключ окна): лимит из заголовков ответа
    (окно модели) главнее реестра (окно провайдера — лимит ключа/аккаунта)."""
    from ecodoc.ai.registry import limits_for
    rpm, conc = limits_for(provider, model)
    key = _cd_key(provider, model)
    if key in _LEARNED:
        return int(_LEARNED[key]), conc, key
    # у OVH лимит считается НА МОДЕЛЬ (2 запроса/мин каждой), а не на весь IP
    return rpm, conc, (key if provider in freellm.PER_MODEL_LIMIT else provider)


@contextmanager
def rate_scope(provider: str, model: str = "", max_wait: float | None = None):
    """Запросы _post в этом блоке — запросы модели provider/model: идут через
    ограничитель; max_wait — сколько секунд готовы ждать места в окне лимита
    (дольше — RateDeferred), None — ждать сколько нужно (не дольше окна)."""
    token = _RATE_CTX.set((provider, model or "", max_wait))
    try:
        yield
    finally:
        _RATE_CTX.reset(token)


def _rate_acquire(provider: str, model: str = "", max_wait: float | None = None) -> tuple[float, bool]:
    """Занять место в ограничителе: одновременных (ждём освобождения), затем
    окно 60 с (ждём, пока самый старый запрос окна выйдет из него). → (время
    записи запроса в окно по часам модуля, занято ли одновременное место).
    Ждать окна дольше max_wait — RateDeferred (место не занимается).

    Места окна — по очереди прихода (четвёртый заход ПЛ-68): ожидание считается
    сразу с учётом ждущих впереди, и если оно дольше max_wait, модель уступает
    очередь сразу, а не после max_wait напрасного ожидания (живой прогон: потоки
    ждали 30 с и всё равно уходили к следующей модели)."""
    if provider in _LOCAL_PROVIDERS:
        return time.time(), False
    rpm, conc, _wkey = _limits(provider, model)
    if not rpm and not conc:                 # лимитов не знаем — не ждём
        return time.time(), False
    took = False
    if conc:
        # место «N запросов одновременно» (Z.ai, Ollama Cloud) занято: ждём, но
        # не дольше max_wait, если дальше в цепочке есть кому ответить (третий
        # заход ПЛ-68: живой прогон раздела ООС 15.11.2026 — запрос к Z.ai висел
        # 52 с, и потоки стояли за ним без предела). Ожидание места — по
        # настоящим часам (_mono): поток спит на условии, а не на time.sleep
        # сколько ждать занятого места: сколько ещё продлится чужой запрос, не
        # знаем (живой прогон 15.11.2026, четвёртый заход: запрос к Z.ai висел 52 с
        # и кончился обрывом, пять потоков прождали его место по 30 с) — при
        # запасной ждём не дольше _CONC_MAX_WAIT
        cap = None if max_wait is None else min(max_wait, _CONC_MAX_WAIT)
        with _RATE_COND:
            t_c = _mono()
            while _RATE_BUSY.get(provider, 0) >= conc:
                left = None if cap is None else cap - (_mono() - t_c)
                if left is not None and left <= 0:
                    raise RateDeferred(
                        f"{provider}/{model}: занято место лимита «{conc} запрос одновременно»",
                        f"очередь лимита {conc} запрос одновременно (место занято) — спрошена "
                        f"следующая модель", float(cap or 0))
                _RATE_COND.wait(timeout=1.0 if left is None else min(1.0, left))
            _RATE_BUSY[provider] = _RATE_BUSY.get(provider, 0) + 1
            took = True
    t0 = time.time()
    ticket = object()
    qkey = None
    try:
        while True:
            with _RATE_COND:
                rpm, _c, wkey = _limits(provider, model)   # лимит мог уточниться по заголовкам
                if qkey != wkey:                           # окно сменилось — в конец его очереди
                    if qkey is not None and ticket in _RATE_Q.get(qkey, []):
                        _RATE_Q[qkey].remove(ticket)
                    _RATE_Q.setdefault(wkey, []).append(ticket)
                    qkey = wkey
                now = time.time()
                log = [t for t in _RATE_LOG.get(wkey, []) if t > now - _RATE_WINDOW]
                _RATE_LOG[wkey] = log
                q = _RATE_Q[wkey]
                pos = q.index(ticket)
                free = (rpm - len(log)) if rpm else pos + 1
                if pos < free:                     # место есть и ждущие впереди его не займут
                    log.append(now)
                    q.remove(ticket)
                    qkey = None
                    _RATE_COND.notify_all()
                    return now, took
                # моё место освободится, когда из окна выйдет (pos − free)-я по
                # старшинству запись (по кругу — через окно)
                j = pos - max(free, 0)
                s = sorted(log)
                proj = (s[j % len(s)] + _RATE_WINDOW * (1 + j // len(s)) - now) if s else \
                    _RATE_WINDOW * (1 + j // max(rpm, 1))
                proj = max(proj, 0.01)
                if max_wait is not None and (now - t0) + proj > max_wait:
                    q.remove(ticket)
                    qkey = None
                    _RATE_COND.notify_all()
                    if took:
                        took = False
                        _rate_release(provider, True)
                    raise RateDeferred(
                        f"{provider}/{model}: очередь лимита {rpm} запросов/мин — ждать {proj:.0f} с",
                        f"очередь лимита {rpm} запросов/мин (ждать {proj:.0f} с) — спрошена следующая модель",
                        proj)
                head = pos == 0
                if not head:
                    # не первый в очереди — ждём своей очереди (по настоящим часам;
                    # первый будит всех, когда займёт место)
                    _RATE_COND.wait(timeout=0.5)
                    continue
                wait = max((s[0] + _RATE_WINDOW - now) if s else 0.01, 0.01)
            time.sleep(wait)
    except BaseException:
        if took:
            _rate_release(provider, True)
        raise
    finally:
        if qkey is not None:
            with _RATE_COND:
                if ticket in _RATE_Q.get(qkey, []):
                    _RATE_Q[qkey].remove(ticket)
                _RATE_COND.notify_all()


def _rate_release(provider: str, took: bool) -> None:
    if not took:
        return
    with _RATE_COND:
        _RATE_BUSY[provider] = max(_RATE_BUSY.get(provider, 0) - 1, 0)
        _RATE_COND.notify_all()


def _seconds(value) -> float | None:
    """Секунды из значения заголовка лимита: «2», «1.5», «2m59.56s», «250ms»,
    дата HTTP; эпоха (с или мс) — секунд от сейчас. None — не разобрано или
    не от 0 до суток."""
    import re
    from email.utils import parsedate_to_datetime
    v = str(value or "").strip()
    if not v:
        return None
    sec = None
    try:
        sec = float(v)
        if sec > 1e12:                       # эпоха в миллисекундах (OpenRouter X-RateLimit-Reset)
            sec = sec / 1000 - time.time()
        elif sec > 1e9:                      # эпоха в секундах
            sec = sec - time.time()
    except ValueError:
        m = re.fullmatch(r"(?:(\d+(?:\.\d+)?)h)?(?:(\d+(?:\.\d+)?)m(?!s))?(?:(\d+(?:\.\d+)?)s)?"
                         r"(?:(\d+(?:\.\d+)?)ms)?", v)
        if m and any(m.groups()):
            h, mi, s, ms = (float(x) if x else 0.0 for x in m.groups())
            sec = h * 3600 + mi * 60 + s + ms / 1000
        else:
            try:
                sec = parsedate_to_datetime(v).timestamp() - time.time()
            except (TypeError, ValueError, IndexError, OverflowError):
                return None
    return sec if sec is not None and 0 < sec <= 86400 else None


def _retry_after(headers, body: str = "") -> float | None:
    """Сколько секунд сервер просит подождать: Retry-After, затем заголовки
    сброса лимита запросов (x-ratelimit-reset-requests у OpenAI-совместимых,
    X-RateLimit-Reset у OpenRouter), затем «retryDelay» в теле отказа Gemini."""
    import re
    try:
        low = {str(k).lower(): v for k, v in (headers or {}).items()}
    except Exception:
        low = {}
    for name in ("retry-after", "x-ratelimit-reset-requests", "x-ratelimit-reset"):
        sec = _seconds(low.get(name))
        if sec is not None:
            return sec
    m = re.search(r'"retryDelay"\s*:\s*"(\d+(?:\.\d+)?)s"', body or "")
    return _seconds(m.group(1)) if m else None


# ── ответ потоком (Х-214, волна ЗП-5, 16.11.2026) ────────────────────────────
# Живой прогон раздела ООС 15.11.2026: длинный запрос к Mistral и Z.ai (и к OVH —
# объект Б, фрагмент в 7 листов) рвался ровно через ~52 с ожидания «Remote end
# closed connection without response» на каждой попытке, короткие отвечали, а
# OpenRouter, присылающий поток, отвечал и через 255 с: в сети пользователя
# соединение, по которому ничего не идёт, рвётся по простою. OpenAI-совместимые
# провайдеры теперь спрашиваются с "stream": true, ответ собирается из кусков
# SSE (data: {…choices[0].delta.content…}, data: [DONE]) — куски идут, пока
# модель пишет, простоя нет. HTTP-отказ (429 и пр.) и сбой до первого куска —
# как прежде; обрыв посреди потока — отказ «обрыв потока» (следующая модель
# цепочки; два подряд — модель отложена, как другие обрывы). Сервер, ответивший
# не потоком (application/json), — прежний разбор. Провайдер, не принимающий
# поле stream (HTTP 400/415/422/501, пока поток у него ни разу не прошёл), —
# один повтор прежним запросом и дальше без потока (_NO_STREAM). Выключатель —
# переменная окружения ECODOC_AI_STREAM=0; у класса провайдера — stream = False.
STREAM_BROKEN = "обрыв потока"
# Волна ЗП-6 (F:AI-F5): память «поток не принимает / поток проходил» — по модели
# («провайдер адрес модель»): одна модель, отвергшая поле stream, не переводит
# весь провайдер на запросы без потока, а модель, не принимающая поток, получает
# откат и после того, как у соседней модели того же адреса поток проходил
_NO_STREAM: set = set()        # «провайдер адрес модель» — поле stream не принимает (откат по 400)
_STREAM_OK: set = set()        # «провайдер адрес модель» — ответ на запрос с потоком уже был
_NO_STREAM_CODES = (400, 415, 422, 501)
# Волна ЗП-6 (F:AI-F6): предел времени ВСЕГО ответа потоком. Тайм-аут сокета
# (300 с) ограничивает паузу между кусками; ответ, который идёт непрерывно, но
# дольше 300 с (OpenRouter отвечал и через 255 с), раньше обрывался «timed out» с
# остыванием модели на 5 мин. При заданном timeout_cap (проверка моделей) весь
# поток — не дольше него, как прежде.
_STREAM_WHOLE_SEC = 900.0
# 400 «слишком большой запрос» (не про поток): откат без потока его не лечит,
# второй запрос — лишний расход лимита (у OVH 2 запроса в минуту на модель)
_TOO_LONG_WORDS = ("context length", "context_length", "context window", "maximum context",
                   "too long", "too many tokens", "reduce the length", "too large")


def stream_enabled() -> bool:
    """Спрашивать OpenAI-совместимых потоком (по умолчанию да; ECODOC_AI_STREAM=0 — нет)."""
    return str(os.environ.get("ECODOC_AI_STREAM", "1")).strip().lower() not in (
        "0", "no", "false", "off", "нет")


def _stream_event(obj, acc: dict, url: str, event: str = "") -> None:
    """Один кусок потока OpenAI-совместимого ответа → в накопитель acc."""
    if not isinstance(obj, dict):
        raise ValueError(f"кусок потока — не объект JSON ({type(obj).__name__})")
    err = obj.get("error")
    if err or event == "error":
        # ошибка сервера посреди потока (OpenRouter: «Provider disconnected»,
        # finish_reason «error»): код HTTP — как у отказа до потока, иначе обрыв
        e = err if isinstance(err, dict) else {"message": err or obj}
        msg = str(e.get("message") or e)[:300]
        try:
            code = int(e.get("code") or e.get("status") or 0)
        except (TypeError, ValueError):
            code = 0
        if 400 <= code <= 599:
            ex = AIError(f"{_mask(url)}: HTTP {code}: {msg}", code=code)
        else:
            ex = AIError(f"{_mask(url)}: {STREAM_BROKEN} (ошибка сервера в потоке: {msg})")
        # волна ЗП-6 (М5-9): ошибка внутри уже начатого потока (HTTP 200) — не
        # отказ поля stream: без повтора без потока и без отметки _NO_STREAM
        ex.in_stream = True
        raise ex
    acc["id"] = acc["id"] or str(obj.get("id") or "")
    acc["model"] = acc["model"] or str(obj.get("model") or "")
    if obj.get("usage"):
        acc["usage"] = obj["usage"]
    if not obj.get("choices") and isinstance(obj.get("response"), str):
        # Workers AI (Cloudflare) у части моделей шлёт кусок своего вида {"response": …}
        acc["parts"].append(obj["response"])
    for ch in obj.get("choices") or []:
        if not isinstance(ch, dict) or ch.get("index", 0) not in (0, None):
            continue
        delta = ch.get("delta") or ch.get("message") or {}
        if isinstance(delta, dict):
            if delta.get("role"):
                acc["role"] = str(delta["role"])
            if delta.get("content") is not None:
                acc["parts"].append(_as_text(delta["content"]))
        if ch.get("finish_reason"):
            acc["finish"] = str(ch["finish_reason"])     # у последнего куска


def _read_stream(resp, url: str, timeout: float) -> dict:
    """Ответ на запрос с "stream": true → словарь как у ответа без потока:
    {"choices": [{"index": 0, "message": {"role", "content"}, "finish_reason"}],
    "id", "model"[, "usage"]}. Сервер прислал не поток (Content-Type не
    text/event-stream и тело не «data:») — разбор целого JSON, как прежде.
    Сбой чтения до первого куска — исходное исключение (его разбирает _post,
    как прежде); после — AIError «обрыв потока»; поток кончился без [DONE] и без
    finish_reason — тоже обрыв. Тайм-аут сокета ограничивает только паузу между
    кусками; весь ответ — не дольше _STREAM_WHOLE_SEC (не меньше timeout), а
    при заданном timeout_cap (проверка моделей) — не дольше timeout (волна
    ЗП-6, F:AI-F6). Пустое событие «data:» / «data: » (сердцебиение) —
    пропускается, как по правилам SSE (волна ЗП-6, М5-8)."""
    try:
        ctype = str(resp.headers.get("Content-Type") or "")
    except Exception:
        ctype = ""
    if "event-stream" not in ctype.lower():
        raw = resp.read().decode("utf-8")
        if not raw.lstrip().startswith(("data:", ":")):
            return json.loads(raw)                  # сервер без потока — прежний путь
        rest = iter(raw.splitlines(True))

        def readline() -> str:
            return next(rest, "")
    else:
        def readline() -> str:
            return resp.readline().decode("utf-8")
    acc = {"parts": [], "finish": None, "role": "", "id": "", "model": "", "usage": None}
    got = done = False
    pending: list[str] = []
    event = ""
    whole = float(timeout or 300)
    if not _TIMEOUT_CAP.get():
        whole = max(whole, _STREAM_WHOLE_SEC)
    t_end = _mono() + whole
    while True:
        try:
            line = readline()
        except (OSError, http.client.HTTPException, ValueError) as e:
            if not got:
                raise                               # до первого куска — как прежде
            raise AIError(f"{_mask(url)}: {STREAM_BROKEN} после {len(acc['parts'])} кусков "
                          f"({type(e).__name__}: {e})") from e
        if not line:
            break                                   # соединение закрыто
        if _mono() > t_end:
            raise AIError(f"{_mask(url)}: сетевая ошибка (timed out: ответ потоком идёт "
                          f"дольше {whole:.0f} с)")
        s = line.rstrip("\r\n")
        if not s:                                   # пустая строка — конец события
            if pending:
                raise ValueError("кусок потока — не JSON: " + "\n".join(pending)[:80])
            event = ""
            continue
        if s.startswith(":"):
            continue                                # комментарий: держит соединение
        field, _sep, value = s.partition(":")
        value = value[1:] if value.startswith(" ") else value
        if field == "event":
            event = value.strip()
            continue
        if field != "data":
            continue
        if not pending and not value.strip():
            continue                                # пустое событие data (сердцебиение)
        if not pending and value.strip() == "[DONE]":
            done = True
            break
        pending.append(value)
        try:
            obj = json.loads("\n".join(pending))
        except ValueError:
            continue                                # данные события в несколько строк
        pending = []
        _stream_event(obj, acc, url, event)
        got = True
    if not done and acc["finish"] is None:
        raise AIError(f"{_mask(url)}: {STREAM_BROKEN} — соединение закрыто до конца ответа"
                      f" (кусков: {len(acc['parts'])})")
    out = {"id": acc["id"], "model": acc["model"], "object": "chat.completion",
           "choices": [{"index": 0,
                        "message": {"role": acc["role"] or "assistant",
                                    "content": "".join(acc["parts"])},
                        "finish_reason": acc["finish"]}]}
    if acc["usage"]:
        out["usage"] = acc["usage"]
    return out


def _post(url: str, payload: dict, headers: dict, timeout: int = 300,
          insecure: bool = False, ssl_ctx: ssl.SSLContext | None = None) -> dict:
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": USER_AGENT,
                 **headers}, method="POST")
    cap = _TIMEOUT_CAP.get()
    if cap:
        timeout = min(timeout, cap)
    ctx = ssl_ctx or (ssl._create_unverified_context() if insecure else None)
    # Х-214: запрос с "stream": true — ответ собирается из кусков SSE (_read_stream)
    stream = isinstance(payload, dict) and payload.get("stream") is True
    scope = _RATE_CTX.get()
    took = False
    if scope:                                # ПЛ-68: ждать места в лимите провайдера
        _stamp, took = _rate_acquire(*scope)
        _SENT_TL.t = _stamp                  # когда запрос ушёл (для пробных запросов)
        _SENT_TL.ep = _epoch(_cd_key(scope[0], scope[1]))   # для «3 отказа подряд»
    try:
        with _open(req, timeout, ctx) as resp:
            if scope:                        # лимит и остаток окна — из заголовков ответа (и потокового)
                _learn_limits(scope[0], scope[1], getattr(resp, "headers", None))
            if stream:
                return _read_stream(resp, url, timeout)
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:500]
        # у Mistral модель, не входящая в бесплатный тариф (small/medium/
        # magistral), отвечает обычным 429 — отличает её только заголовок
        # «лимит 0 запросов в минуту» (проверено 10.09.2026 по всем 27 моделям)
        if (e.headers or {}).get("x-ratelimit-limit-req-minute") == "0":
            body += " [лимит тарифа: 0 запросов/мин]"
        if scope:
            # 429 «в минуту» у модели с лимитом из заголовков — окно сервера полно
            # (суточная квота — не окно: её ведёт остывание на час)
            rej = e.code == 429 and not _is_daily(AIError(body))
            _learn_limits(scope[0], scope[1], e.headers, rejected=rej)
        # ПЛ-68: код и названное сервером ожидание — полями ошибки
        raise AIError(f"{_mask(url)}: HTTP {e.code}: {body}", code=e.code,
                      retry_after=_retry_after(e.headers, body) if e.code in (429, 503) else None)
    except ProxyDownError as e:
        # прокси не отвечает, и напрямую сервер недоступен — причина прямо
        # (а не «сервер недоступен … проверьте ключи и интернет»)
        raise AIError(f"{_mask(url)}: недоступен — {e}")
    except urllib.error.URLError as e:
        if _cert_error(e):
            # волна ЗП-10 (AI9-4): сертификат сервера не принят — не «сервер
            # недоступен» (тот — временный, а этот не пройдёт сам)
            why = CERT_REASON if "gigachat" in str(url).lower() else CERT_HEAD
            raise AIError(f"{_mask(url)}: {why} ({e.reason})")
        raise AIError(f"{_mask(url)}: недоступен ({e.reason})")
    except OSError as e:  # таймауты, обрывы соединения
        raise AIError(f"{_mask(url)}: сетевая ошибка ({e})")
    except http.client.HTTPException as e:
        # обрыв ответа на середине (IncompleteRead), «плохая строка статуса» —
        # не OSError: без этой ветки исключение уходило мимо запасной модели и
        # роняло приём всего документа (перепрогон объекта А 14.11.2026: раздел
        # ООС в PDF, «IncompleteRead(264 bytes read)»)
        raise AIError(f"{_mask(url)}: ответ оборвался ({type(e).__name__}: {e})")
    except ValueError as e:  # не-JSON ответ, в т. ч. обрезанный байт UTF-8
        raise AIError(f"{_mask(url)}: не-JSON ответ ({e})")
    finally:
        if scope:
            _rate_release(scope[0], took)


class Provider:
    name = ""

    def __init__(self, cfg: AIConfig):
        self.cfg = cfg
        self.model = cfg.model

    def chat(self, system: str, user: str) -> str:
        raise NotImplementedError


class OllamaProvider(Provider):
    name = "ollama"
    default_url = "http://localhost:11434"
    cloud = False            # облачные ярлыки (…-cloud) — у OllamaCloudProvider

    @property
    def base(self) -> str:
        return (self.cfg.base_url or
                os.environ.get("OLLAMA_HOST_URL", self.default_url)).rstrip("/")

    def chat(self, system: str, user: str) -> str:
        out = _post(f"{self.base}/api/chat", {
            "model": self.model,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": user}],
            "stream": False,
            "options": {"temperature": 0, "num_ctx": 16384},
        }, {})
        return out.get("message", {}).get("content", "")

    def _tags(self) -> list[str]:
        """Модели Ollama (/api/tags) — локальные либо облачные (self.cloud).
        Сервер не ответил — AIError «…: недоступен (…)» / «сетевая ошибка (…)» /
        «HTTP N», ответ не того вида — «неожиданный ответ (…)» (волна ЗП-10,
        AI9-2: «Ollama не запущена» ≠ «моделей нет»)."""
        url = f"{self.base}/api/tags"
        req = urllib.request.Request(url)
        try:
            with _open(req, 5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            raise AIError(f"{_mask(url)}: HTTP {e.code}: {e.reason}", code=e.code)
        except ProxyDownError as e:
            raise AIError(f"{_mask(url)}: недоступен — {e}")
        except urllib.error.URLError as e:
            raise AIError(f"{_mask(url)}: недоступен ({e.reason})")
        except (OSError, http.client.HTTPException) as e:
            raise AIError(f"{_mask(url)}: сетевая ошибка ({e})")
        except ValueError as e:
            raise AIError(f"{_mask(url)}: неожиданный ответ ({e!r})")
        try:
            # облачные ярлыки лежат в том же списке Ollama, но они НЕ локальные
            names = [m["name"] for m in data.get("models", [])
                     if is_ollama_cloud(m["name"]) == self.cloud]
        except (AttributeError, KeyError, TypeError) as e:
            raise AIError(f"{_mask(url)}: неожиданный ответ ({e!r})")
        # сервер ответил — запомненный отказ этого адреса снят (ревью ЗП-10:
        # Ollama запустили, окно «Выбор ИИ» список получило — приём не ждёт срока)
        if (_OLLAMA_MODEL_CACHE.get("down") or ("",))[0] == self.base:
            _OLLAMA_MODEL_CACHE.pop("down", None)
        return names

    def list_models(self) -> list[str]:
        """Модели Ollama; сервер не ответил — [] (прежний контракт; отказ
        отдельно — _tags)."""
        try:
            return self._tags()
        except Exception:
            return []


class OllamaCloudProvider(OllamaProvider):
    """Облачные модели ollama.com через установленную Ollama.

    Ollama, вошедшая в аккаунт ollama.com (`ollama signin`), отдаёт облачные
    модели (`gpt-oss:120b-cloud`, `nemotron-3-super:cloud` …) тем же /api/chat,
    что и локальные, но считаются они на сервере ollama.com — поэтому это
    отдельный провайдер, а не «Ollama (локально, приватно)»: данные уходят в
    облако. Чтобы модель заработала, её ярлык надо один раз скачать (это
    килобайты) — делаем сами, если Ollama ответила «модель не найдена».
    """
    name = "ollama_cloud"
    cloud = True

    def _pull(self) -> None:
        _post(f"{self.base}/api/pull", {"model": self.model, "stream": False},
              {}, timeout=120)

    def chat(self, system: str, user: str) -> str:
        try:
            return super().chat(system, user)
        except AIError as e:
            if "HTTP 404" not in str(e):
                raise self._explain(e)
        try:                                    # ярлыка нет — скачать и повторить
            self._pull()
            return super().chat(system, user)
        except AIError as e:
            raise self._explain(e)

    @staticmethod
    def _explain(e: AIError) -> AIError:
        low = str(e).lower()
        if any(w in low for w in ("http 401", "unauthorized", "sign in", "signin")):
            return AIError("ollama_cloud: Ollama на этом компьютере не вошла в "
                           f"аккаунт ollama.com — выполните «ollama signin» ({e})")
        return e


def _compat_answer(out: dict, label: str, max_tokens=None, strict: bool = True):
    """Содержимое ответа OpenAI-совместимого /chat/completions (как пришло:
    строка, список частей или None) по choices[0]. Х-305: finish_reason
    «length» (у потока — последнего куска) — ResponseTruncated, а не обрезанный
    текст, который анализ принял бы за испорченный JSON. strict — прежняя
    строгость (нет choices/message — KeyError: «неожиданный ответ» у
    _ask_model); иначе нет содержимого — None. Волна ЗП-7: finish_reason
    «content_filter» без текста ответа — AIError «ответ остановлен фильтром
    модели (content_filter)», как у Gemini (_gemini_answer), а не «пустой ответ
    модели»: причина в отчёте приёма правдивая; отказ без остывания. Волна ЗП-9
    (М7-1): так же «sensitive» — признак фильтра у Z.ai (GLM) (_FILTER_FINISH)."""
    if strict:
        ch = out["choices"][0]
        content = ch["message"]["content"]
    else:
        ch = (out.get("choices") or [{}])[0] or {}
        content = (ch.get("message") or {}).get("content") if isinstance(ch, dict) else None
    fr = str((ch.get("finish_reason") if isinstance(ch, dict) else "") or "").strip().lower()
    if fr in _TRUNCATED_FINISH:
        # пустая часть — «модель ушла в рассуждения (0 знаков …)», не обрезка (ЗП-6, P-5)
        raise _truncated(label, _as_text(content), max_tokens, fr)
    if fr in _FILTER_FINISH and not _as_text(content).strip():
        raise AIError(f"{label}: {FILTERED_REASON} ({fr})")
    return content


def _stream_rejected(err) -> bool:
    """Отказ до потока — это модель не принимает поле stream (откат на запрос
    без потока поможет)? Волна ЗП-6 (F:AI-F5): HTTP 400/422 — только если тело
    ответа упоминает stream; 415/501 — сервер не принимает сам вид запроса;
    «запрос слишком большой» (413-подобные, «context length», «too long») —
    никогда: второй запрос тот же отказ, а в лимит — лишний."""
    code = int(getattr(err, "code", 0) or 0)
    if code not in _NO_STREAM_CODES:
        return False
    # тело ответа — после «HTTP NNN:» (адрес до него может содержать что угодно)
    body = str(err or "").lower().split(f"http {code}:", 1)[-1]
    if _is_too_big(err) or any(w in body for w in _TOO_LONG_WORDS):
        return False
    if code in (400, 422):
        return "stream" in body
    return True


class OpenAICompatProvider(Provider):
    """OpenAI-совместимый /v1/chat/completions — покрывает большинство API."""
    name = "openai"
    base_url = "https://api.openai.com/v1"
    extra: dict = {}             # доп. поля запроса у конкретного провайдера
    # Х-214: спрашивать потоком (SSE) — соединение не простаивает, пока модель
    # пишет длинный ответ; False — провайдер поток не принимает (прежний запрос)
    stream = True

    def _key(self) -> str:
        return api_key(self.cfg)

    def _base(self) -> str:
        return (self.cfg.base_url or self.base_url).rstrip("/")

    def chat(self, system: str, user: str) -> str:
        key = self._key()
        if not key and self.name not in ("lmstudio",):
            raise AIError(f"{self.name}: не задан API-ключ "
                          f"(переменная окружения, см. `ecodoc ai setup`)")
        return self._complete({
            "model": self.model,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": user}],
            "temperature": 0,
            **self.extra,
        }, {"Authorization": f"Bearer {key}"} if key else {})

    def _stream_on(self, skey: str) -> bool:
        """Спрашивать ли потоком: выключатель ECODOC_AI_STREAM, флаг класса,
        откат по 400 (_NO_STREAM) и необязательный флаг модели в реестре (поле
        stream у ModelSpec, если его заведут: False — без потока)."""
        if not (self.stream and stream_enabled()) or skey in _NO_STREAM:
            return False
        try:
            from ecodoc.ai.registry import by_id
            spec = by_id(_cd_key(self.name, self.model))
        except Exception:
            spec = None
        return getattr(spec, "stream", True) is not False

    def _send(self, url: str, payload: dict, headers: dict) -> dict:
        """Запрос: потоком, если можно (Х-214); модель отвергла поле stream
        (_stream_rejected: HTTP 400/422 с упоминанием stream, 415/501), а поток у
        неё ещё ни разу не прошёл, — один повтор прежним запросом, и дальше эта
        модель этого адреса спрашивается без потока. Волна ЗП-6: память — по
        модели (F:AI-F5); ошибка внутри уже начатого потока (М5-9) и 400 «запрос
        слишком большой» (F:AI-F5) — без повтора и без отметки."""
        skey = f"{self.name} {_mask(url)} {payload.get('model') or self.model or ''}".rstrip()
        if not self._stream_on(skey):
            return _post(url, payload, headers)
        try:
            out = _post(url, {**payload, "stream": True}, headers)
        except AIError as e:
            if (getattr(e, "in_stream", False) or isinstance(e, RateDeferred)
                    or skey in _STREAM_OK or not _stream_rejected(e)):
                raise
            out = _post(url, payload, headers)       # прежний запрос, без потока
            _NO_STREAM.add(skey)
            return out
        _STREAM_OK.add(skey)
        return out

    def _complete(self, payload: dict, headers: dict, strict: bool = True):
        """/chat/completions → содержимое ответа (_compat_answer: finish_reason
        «length» — ResponseTruncated)."""
        url = f"{self._base()}/chat/completions"
        out = self._send(url, payload, headers)
        return _compat_answer(out, f"{self.name}/{self.model}", payload.get("max_tokens"), strict)


def _compat(nm: str, url: str):
    return type(f"{nm.title()}Provider", (OpenAICompatProvider,),
                {"name": nm, "base_url": url})

OpenRouterProvider = _compat("openrouter", "https://openrouter.ai/api/v1")
DeepSeekProvider = _compat("deepseek", "https://api.deepseek.com/v1")
GroqProvider = _compat("groq", "https://api.groq.com/openai/v1")
MistralProvider = _compat("mistral", "https://api.mistral.ai/v1")
XAIProvider = _compat("xai", "https://api.x.ai/v1")
TogetherProvider = _compat("together", "https://api.together.xyz/v1")
VseGPTProvider = _compat("vsegpt", "https://api.vsegpt.ru/v1")
ProxyAPIProvider = _compat("proxyapi", "https://api.proxyapi.ru/openai/v1")
CerebrasProvider = _compat("cerebras", "https://api.cerebras.ai/v1")
MoonshotProvider = _compat("moonshot", "https://api.moonshot.ai/v1")


class ZaiProvider(OpenAICompatProvider):
    """Z.ai (Zhipu) GLM: бесплатные glm-4.7-flash / glm-4.5-flash, из РФ без VPN.

    «Размышления» у GLM включены по умолчанию — выключаем: замер 10.09.2026 на
    извлечении из справки дал 2,7 с вместо 11,4 с при том же результате."""
    name = "zai"
    base_url = "https://api.z.ai/api/paas/v4"
    extra = {"thinking": {"type": "disabled"}}


class CloudflareProvider(OpenAICompatProvider):
    """Cloudflare Workers AI: 10 000 «нейронов» в сутки бесплатно.

    Нужны токен с правами Workers AI и ID аккаунта (он входит в адрес).
    Ключ — либо «ID_аккаунта:токен», либо только токен, а ID отдельно:
    сохранённый `cloudflare_account` или переменная CLOUDFLARE_ACCOUNT_ID."""
    name = "cloudflare"

    def _key(self) -> str:
        raw = api_key(self.cfg)
        acc, sep, token = raw.partition(":")
        if not sep:
            acc, token = "", raw
        self._account = (acc or _saved_keys().get("cloudflare_account", "")
                         or os.environ.get("CLOUDFLARE_ACCOUNT_ID", ""))
        return token

    def _base(self) -> str:
        if not getattr(self, "_account", ""):
            raise AIError("cloudflare: не задан ID аккаунта (ключ вида "
                          "«ID_аккаунта:токен» или CLOUDFLARE_ACCOUNT_ID)")
        return ("https://api.cloudflare.com/client/v4/accounts/"
                f"{self._account}/ai/v1")


class OvhProvider(OpenAICompatProvider):
    """OVHcloud AI Endpoints: БЕЗ ключа и БЕЗ заголовка Authorization (даже
    фиктивный токен даёт 401/403). 2 запроса в минуту на модель — ограничитель
    запросов (rate_scope + spec.rpm) держит окно каждой модели отдельно.
    Рассуждающим моделям нужен запас токенов, иначе ответ целиком уходит в
    «мысли» и приходит пустым; JSON Llama/Mistral приходит в ```-обёртке."""
    name = "ovh"
    base_url = freellm.OVH_BASE

    def chat(self, system: str, user: str) -> str:
        payload = {
            "model": self.model,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": user}],
            "temperature": 0,
            "max_tokens": 4096,
            **freellm.ovh_payload_extra(self.model),
        }
        # Х-214: потоком (обрыв по простою у OVH — объект Б); Х-305: ответ,
        # обрезанный max_tokens (finish_reason «length»), — ResponseTruncated, а
        # не обрезанный JSON (два прогона объекта Б, фрагмент в 7 листов)
        try:
            text = _as_text(self._complete(payload, {}, strict=False))
        except ResponseTruncated as e:
            if not e.empty:
                raise
            text = self._retry_thinking(payload, e)
        if not text.strip():
            raise AIError("ovh: пустой ответ (модель ушла в рассуждения — нужен больший "
                          "запас токенов)")
        return freellm.strip_json_fence(text)

    def _retry_thinking(self, payload: dict, first: ResponseTruncated) -> str:
        """Волна ЗП-6 (P-5): рассуждающая модель (Qwen3.8-27B) потратила весь
        max_tokens на «мысли» и не дала ни знака (finish_reason «length») — один
        повтор той же модели с бóльшим запасом: freellm.OVH_RETRY_MAX_TOKENS
        (настройка OVH живёт в общем с STR.RAG модуле; 16384 — если её там
        нет). Повтор идёт тем же _post — через тот же ограничитель окна OVH (2
        запроса в минуту на модель), а не мимо него. Снова ни знака — AIError
        «модель ушла в рассуждения (0 знаков при max_tokens N)»: не обрезка (не
        дробит фрагмент, не останавливает цепочку, без остывания).

        Волна ЗП-7: повтор очередь лимита не уступает — модель уже выбрана и
        ответила, повтор ждёт места в окне (rate_scope с max_wait None). Раньше
        при занятом окне повтор уступал очередь (RateDeferred), модель уходила
        в «уступившие», и в конце цепочки её спрашивали заново с 4096 токенов:
        три запроса к OVH вместо двух и лишняя минута окна."""
        from contextlib import nullcontext
        try:
            big = int(getattr(freellm, "OVH_RETRY_MAX_TOKENS", 16384) or 0)
        except (TypeError, ValueError):
            big = 16384
        cur = int(payload.get("max_tokens") or 0)
        lab = f"{self.name}/{self.model}"
        if big <= cur:
            raise AIError(f"{lab}: {first.reason}")
        scope = _RATE_CTX.get()
        try:
            with (rate_scope(scope[0], scope[1], None) if scope else nullcontext()):
                return _as_text(self._complete({**payload, "max_tokens": big}, {}, strict=False))
        except ResponseTruncated as e:
            if not e.empty:
                raise
            raise AIError(f"{lab}: {_empty_cut_reason(big)}") from e


LMStudioProvider = _compat("lmstudio", "http://localhost:1234/v1")


class AnthropicProvider(Provider):
    name = "anthropic"

    def chat(self, system: str, user: str) -> str:
        key = api_key(self.cfg)
        if not key:
            raise AIError("anthropic: не задан ANTHROPIC_API_KEY")
        out = _post("https://api.anthropic.com/v1/messages", {
            "model": self.model or "claude-sonnet-5",
            "max_tokens": 8192,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        }, {"x-api-key": key, "anthropic-version": "2023-06-01"})
        return "".join(b.get("text", "") for b in out.get("content", []))


class GeminiProvider(Provider):
    name = "gemini"

    def chat(self, system: str, user: str) -> str:
        key = api_key(self.cfg)
        if not key:
            raise AIError("gemini: не задан GEMINI_API_KEY")
        model = self.model or "gemini-3.5-flash-lite"   # 2.5-flash новым ключам — 404
        # ключ — заголовком, а не в URL: URL попадает в сообщения об ошибках
        out = _post(
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model}:generateContent",
            {"systemInstruction": {"parts": [{"text": system}]},
             "contents": [{"role": "user", "parts": [{"text": user}]}],
             "generationConfig": {"temperature": 0}},
            {"x-goog-api-key": key})
        return _gemini_answer(out, f"gemini/{model}")


# Волна ЗП-6 (P-4): finishReason Gemini, при котором ответа нет — фильтр
_GEMINI_BLOCKED = ("SAFETY", "RECITATION", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "OTHER")


def _gemini_answer(out: dict, label: str) -> str:
    """Текст ответа Gemini generateContent. Волна ЗП-6 (P-4): раньше бралась
    только первая часть (candidates[0].content.parts[0].text) и finishReason не
    читался — ответ из нескольких частей терял хвост («JSON с ошибкой разбора»
    на 235–535 знаке), ответ, оборванный пределом или фильтром, шёл как
    обычный текст. Теперь: склейка всех частей с полем text, кроме частей
    «мыслей» (thought: true); MAX_TOKENS — ResponseTruncated (как finish_reason
    «length» у OpenAI-совместимых); SAFETY, RECITATION, PROHIBITED_CONTENT,
    BLOCKLIST, SPII, OTHER и запрос, отклонённый целиком (promptFeedback.
    blockReason без candidates), — AIError «ответ остановлен фильтром модели
    (причина)», без остывания. Нет candidates без причины — KeyError (как
    прежде: «неожиданный ответ»)."""
    cands = out.get("candidates") if isinstance(out, dict) else None
    if not cands:
        block = ((out.get("promptFeedback") or {}) if isinstance(out, dict) else {}).get("blockReason")
        if block:
            raise AIError(f"{label}: {FILTERED_REASON} ({block})")
        return out["candidates"][0]["content"]["parts"][0]["text"]   # прежний KeyError/IndexError
    cand = cands[0] or {}
    parts = ((cand.get("content") or {}).get("parts")) or []
    text = "".join(str(p.get("text") or "") for p in parts
                   if isinstance(p, dict) and "text" in p and not p.get("thought"))
    fr = str(cand.get("finishReason") or "").strip().upper()
    if fr == "MAX_TOKENS":
        raise _truncated(label, text, None, "max_tokens")
    if fr in _GEMINI_BLOCKED:
        raise AIError(f"{label}: {FILTERED_REASON} ({fr})")
    return text


class GigaChatProvider(Provider):
    """Сбер GigaChat: OAuth по Authorization key -> Bearer-токен.

    У Сбера сертификаты НУЦ Минцифры («Russian Trusted Root CA»), которых нет
    в стандартном хранилище Python. Отключать проверку TLS для запросов с
    ключом небезопасно, поэтому: либо установите корневой сертификат Минцифры
    (переменная GIGACHAT_CA_BUNDLE = путь к .pem), либо осознанно разрешите
    небезопасный режим (GIGACHAT_INSECURE=1).
    """
    name = "gigachat"

    def _ssl_ctx(self):
        ca = os.environ.get("GIGACHAT_CA_BUNDLE", "")
        if ca:
            return ssl.create_default_context(cafile=ca)
        if os.environ.get("GIGACHAT_INSECURE", "") == "1":
            return ssl._create_unverified_context()
        return None  # системное хранилище; если нет сертификата — ошибка ниже

    # class-level: {"value": str, "exp": epoch} — токен; {"refused": {"key",
    # "until", "msg", "code"}} — ключ авторизации не принят (OAuth 401/403)
    _token_cache: dict = {}

    @staticmethod
    def _key_id(auth: str) -> str:
        import hashlib
        return hashlib.sha256(str(auth).encode("utf-8")).hexdigest()

    @classmethod
    def forget_refusal(cls) -> None:
        """Забыть отказ OAuth по ключу (проверка моделей спрашивает сервер заново)."""
        cls._token_cache.pop("refused", None)

    def _token(self) -> str:
        # токен живёт ~30 мин — кэшируем на 25, иначе 2×N HTTP на N чанков
        hit = GigaChatProvider._token_cache
        if hit.get("value") and hit.get("exp", 0) > time.time():
            return hit["value"]
        auth = api_key(self.cfg)
        if not auth:
            raise AIError("gigachat: не задан GIGACHAT_AUTH_KEY")
        # волна ЗП-10 (E:ai:1): тот же ключ OAuth уже не принял (401/403) — до
        # конца срока (как остывание провайдера по ключу, _DAY_COOL) за токеном не
        # ходим: на большом документе это были сотни запросов с негодным ключом к
        # серверу авторизации Сбера. Другой ключ (пользователь ввёл новый) —
        # спрашивается сразу; проверка моделей — заново (forget_refusal).
        ref = hit.get("refused") or {}
        if ref.get("key") == self._key_id(auth) and ref.get("until", 0) > time.time():
            raise AIError(ref.get("msg") or "gigachat oauth: ключ не принят", code=ref.get("code", 0))
        req = urllib.request.Request(
            "https://ngw.devices.sberbank.ru:9443/api/v2/oauth",
            data=b"scope=GIGACHAT_API_PERS",
            headers={"Authorization": f"Basic {auth}",
                     "RqUID": str(uuid.uuid4()),
                     "User-Agent": USER_AGENT,
                     "Content-Type": "application/x-www-form-urlencoded"},
            method="POST")
        try:
            with _open(req, 30, self._ssl_ctx()) as r:
                token = json.loads(r.read())["access_token"]
                GigaChatProvider._token_cache = {"value": token,
                                                 "exp": time.time() + 25 * 60}
                return token
        except urllib.error.HTTPError as e:
            # волна ЗП-10 (AI9-4, E:ai:1): отказ OAuth — с кодом ответа (было
            # «HTTP Error 401: Unauthorized» без кода: «отказ провайдера»,
            # провайдер не откладывался, по 4 запроса за токеном на фрагмент и
            # повтор конца партии); тело ответа — через общую маску (AIError)
            try:
                body = e.read().decode("utf-8", "replace")[:300].strip()
            except Exception:
                body = ""
            err = AIError(f"gigachat oauth: HTTP {e.code}: {body or e.reason}", code=e.code)
            if e.code in (401, 403):
                GigaChatProvider._token_cache = {"refused": {
                    "key": self._key_id(auth), "until": time.time() + _DAY_COOL,
                    "msg": str(err), "code": e.code}}
            raise err
        except (urllib.error.URLError, OSError, KeyError, ValueError,
                http.client.HTTPException) as e:
            if _cert_error(e):
                # urllib заворачивает ssl.SSLCertVerificationError в URLError —
                # прежняя ветка «except ssl.SSLError» была недостижима (E:ai:2)
                raise AIError(
                    f"gigachat oauth: {CERT_REASON}: корневой сертификат Минцифры "
                    "(GIGACHAT_CA_BUNDLE=путь к .pem, скачать: https://www.gosuslugi.ru/crt) "
                    f"или GIGACHAT_INSECURE=1 (небезопасно). Детали: {e}")
            raise AIError(f"gigachat oauth: {e}")

    def chat(self, system: str, user: str) -> str:
        out = _post("https://gigachat.devices.sberbank.ru/api/v1/chat/completions", {
            "model": self.model or "GigaChat",
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": user}],
            "temperature": 0,
        }, {"Authorization": f"Bearer {self._token()}"}, ssl_ctx=self._ssl_ctx())
        return out["choices"][0]["message"]["content"]


class CohereProvider(Provider):
    """Cohere Chat API v2 — бесплатный trial-ключ (20 запросов/мин).

    Ключ: dashboard.cohere.com/api-keys → COHERE_API_KEY (или ввод в
    «Сервис → Выбор ИИ», хранится локально в ~/.ecodoc/keys.json).
    """
    name = "cohere"

    def chat(self, system: str, user: str) -> str:
        key = api_key(self.cfg)
        if not key:
            raise AIError("cohere: не задан COHERE_API_KEY "
                          "(бесплатный ключ: dashboard.cohere.com/api-keys)")
        out = _post("https://api.cohere.com/v2/chat", {
            "model": self.model or "command-a-03-2025",
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": user}],
            "temperature": 0,
        }, {"Authorization": f"Bearer {key}"})
        msg = out.get("message", {})
        return "".join(c.get("text", "") for c in msg.get("content", []))


class YandexGPTProvider(Provider):
    name = "yandexgpt"

    def chat(self, system: str, user: str) -> str:
        key = api_key(self.cfg)
        folder = os.environ.get("YANDEX_FOLDER_ID", "")
        if not key or not folder:
            raise AIError("yandexgpt: нужны YANDEX_API_KEY и YANDEX_FOLDER_ID")
        model = self.model or "yandexgpt-lite/latest"
        out = _post(
            "https://llm.api.cloud.yandex.net/foundationModels/v1/completion",
            {"modelUri": f"gpt://{folder}/{model}",
             "completionOptions": {"temperature": 0, "maxTokens": "8000"},
             "messages": [{"role": "system", "text": system},
                          {"role": "user", "text": user}]},
            {"Authorization": f"Api-Key {key}"})
        return out["result"]["alternatives"][0]["message"]["text"]


PROVIDERS: dict[str, type] = {p.name: p for p in (
    OllamaProvider, LMStudioProvider,
    AnthropicProvider, OpenAICompatProvider, OpenRouterProvider,
    DeepSeekProvider, GeminiProvider, GroqProvider, MistralProvider,
    XAIProvider, TogetherProvider, VseGPTProvider, ProxyAPIProvider,
    GigaChatProvider, YandexGPTProvider, CohereProvider, CerebrasProvider,
    MoonshotProvider, OllamaCloudProvider, ZaiProvider, CloudflareProvider,
    OvhProvider,
)}


def get_provider(cfg: AIConfig) -> Provider:
    if cfg.provider not in PROVIDERS:
        raise AIError(f"Неизвестный провайдер {cfg.provider!r}. "
                      f"Доступны: {', '.join(sorted(PROVIDERS))}")
    return PROVIDERS[cfg.provider](cfg)


_OLLAMA_MODEL_CACHE: dict = {}

# «остывание» провайдера: после сетевого сбоя не долбим его каждый чанк
# (иначе N файлов × таймаут). Ключ — «провайдер» (сбой всего провайдера: нет
# связи, ключ не принят, блок по региону) либо «провайдер/модель» (ПЛ-68: лимит,
# сбой сервера, тайм-аут одной модели — у OpenRouter 12 моделей, отказ одной не
# выключает остальные); значение — epoch, до которого он пропускается. Ошибки
# формата не кулдаунят (могут быть специфичны для одного запроса).
_COOLDOWN: dict = {}
_COOLDOWN_SEC = 300
_LOCAL_PROVIDERS = {"ollama", "lmstudio"}
_RATE_WAIT = 6      # пауза при HTTP 429 (лимит запросов в минуту) перед повтором
# ПЛ-68 (P9-5): остывание по виду отказа
_RATE_FAILS = 3          # 429 «в минуту» подряд — модель откладывается
_RATE_COOL = 120         # … на Retry-After либо на 120 с
_RATE_INLINE_MAX = 30.0  # Retry-After дольше — не ждём на месте, сразу откладываем
_DAY_COOL = 3600         # суточная квота, «лимит тарифа: 0», ключ не принят — на час
_SERVER_COOL = 120       # 500/502/503/529 — сервер провайдера сбоит
_SERVER_CODES = (500, 502, 503, 529)
# локальный сервер (Ollama, LM Studio) не принял соединение — на 60 с; столько
# же помнится отказ списка моделей Ollama (_ollama_default_model_ex)
_LOCAL_COOL = 60
# обрыв соединения сервером посреди запроса (не «недоступен»): «Remote end closed
# connection without response», сброс соединения
_DROP_WORDS = ("remote end closed", "connection reset", "connection aborted", "forcibly closed",
               STREAM_BROKEN)        # Х-214: обрыв посреди потока — тоже обрыв, а не «сервер недоступен»
_DROP_FAILS = 2          # обрывов подряд — модель откладывается на _SERVER_COOL
_DROPS: dict = {}        # «провайдер/модель» → обрывов подряд
_FAILS: dict = {}        # «провайдер/модель» → отказов 429 «в минуту» подряд
_COOL_WHY: dict = {}     # ключ остывания → (причина, срок в с, когда отложена[, вид[, конец последнего сбоя сервера]])
_LAST = threading.local()  # пропущенные модели последнего chat_with_fallback потока
# четвёртый заход ПЛ-68 (ревью живого прогона раздела ООС 15.11.2026):
# «3 отказа подряд» — это три отказа на запросы, ушедшие ПОСЛЕ прошлого отказа
# или ответа: 429 параллельных потоков на одновременные запросы (Mistral: 3,7 и
# 3,8 с) — один залп, а не «подряд». «провайдер/модель» → номер события: растёт
# с каждым засчитанным отказом и ответом; запрос помнит номер на момент отправки,
# его отказ засчитывается, только если с тех пор событий не было (порядок
# точный, не зависит от точности часов)
_EPOCH: dict = {}
# «провайдер/модель» → когда к модели ушёл последний запрос: пока остывает вся
# цепочка, модель, отложенная по 429 или сбою сервера, получает не больше
# одного пробного запроса за окно лимита (60 с), а не запрос на каждом
# фрагменте в каждом потоке (ревью: Mistral — 11 запросов на 10 фрагментов, и
# каждый 429 продлевал остывание до «сейчас + 120 с»)
_SENT_AT: dict = {}
_PROBE_GAP = _RATE_WINDOW
# остывание, при котором (пока остывает вся цепочка) модель пробуется не чаще
# раза в окно; «rate-named» — срок назвал сервер (Retry-After): до его конца не
# пробуется вовсе
_PROBE_KINDS = ("rate", "server", "rate-named")
_COOL_LOCK = threading.Lock()
# последний запрос _post потока (после ожидания места): t — когда ушёл, ep —
# номер события модели на момент отправки (_EPOCH)
_SENT_TL = threading.local()


def _epoch(key: str) -> int:
    with _COOL_LOCK:
        return _EPOCH.get(str(key), 0)


def _note_sent(key: str, started: float) -> float:
    """Когда на самом деле ушёл запрос к модели key (после ожидания места в
    ограничителе; без _post — начало попытки); отметить его для пробных
    запросов. → это время."""
    sent = getattr(_SENT_TL, "t", None) or started
    with _COOL_LOCK:
        if sent > _SENT_AT.get(str(key), float("-inf")):
            _SENT_AT[str(key)] = sent
    return sent
# третий заход ПЛ-68: запрос больше предела модели (живой прогон раздела ООС
# 15.11.2026 — Groq HTTP 413 «Request too large … tokens per minute (TPM):
# Limit 8000, Requested 10423» на каждом фрагменте, каждый раз после ожидания
# места в очереди лимита 1 фрагмент/мин, до 300 с). Такой отказ — не остывание
# (меньший фрагмент модель примет), а предел размера: «провайдер/модель» →
# (размер запроса в знаках, с которого модель его не примет, когда замечено,
# причина). Запросы не меньше предела модели не отправляются (не ждут очереди);
# предел живёт час (_DAY_COOL) — тариф могут поднять
_TOO_BIG: dict = {}


def _is_too_big(err) -> bool:
    """Отказ «запрос больше предела модели»: HTTP 413 либо текст «request too
    large» / «payload too large» (у Groq бывает и с кодом 429) — повтор запроса
    того же размера бесполезен, ни на месте, ни после остывания."""
    text = str(err or "").lower()
    return (_code_of(err) == 413 or "request too large" in text
            or "payload too large" in text or "request entity too large" in text)


def _too_big_size(key: str) -> int:
    """Размер запроса (знаков), с которого модель key его не примет; 0 — не знаем."""
    rec = _TOO_BIG.get(str(key))
    if not rec or time.time() - rec[1] >= _DAY_COOL:
        return 0
    return int(rec[0])


def _note_too_big(key: str, err, size: int) -> None:
    """Запомнить предел размера запроса модели по отказу 413: размер этого
    запроса, а если сервер назвал предел и запрошенное («Limit 8000, Requested
    10423» — токены) — пропорционально меньше. Предел только снижается."""
    import re
    lim = int(size or 0)
    m = re.search(r"limit\D{0,3}(\d+)\D{1,4}requested\D{0,3}(\d+)", str(err or ""), re.I)
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        if 0 < a < b:
            lim = int(size * a / b)
    lim = max(lim, 1)
    old = _too_big_size(key)
    if not old or lim < old:
        _TOO_BIG[str(key)] = (lim, time.time(), failure_reason(err))


def too_big_reason(key: str, size: int) -> str:
    """Причина не спрашивать модель key запросом размера size (знаков):
    «фрагмент больше предела модели (HTTP 413)»; '' — спрашивать можно."""
    lim = _too_big_size(key)
    if not lim or int(size or 0) < lim:
        return ""
    return str(_TOO_BIG[str(key)][2] or "фрагмент больше предела модели")


def _cd_key(provider: str, model: str = "") -> str:
    """Ключ остывания модели: «провайдер/модель» (без модели — «провайдер»)."""
    return f"{provider}/{model}" if model else provider


def _cool_until(key: str) -> float:
    """До какого времени модель (ключ «провайдер/модель» или «провайдер»)
    пропускается: остывание всего провайдера или этой модели — что дольше."""
    prov = str(key).split("/", 1)[0]
    until = _COOLDOWN.get(prov, 0)
    if key != prov:
        until = max(until, _COOLDOWN.get(key, 0))
    return until


def _cooling(key: str) -> bool:
    return _cool_until(key) > time.time()


def _hard_cooling(key: str) -> bool:
    """Модель (или её провайдер) отложена надолго — на срок _DAY_COOL: суточная
    или месячная квота, «лимит тарифа: 0», ключ не принят. В этот срок ответа не
    будет, сколько ни спрашивай (третий заход ПЛ-68: живой прогон раздела ООС
    15.11.2026 — пробный ключ Cohere «1000 API calls / month» спрашивался на
    каждом фрагменте, пока вся цепочка остывала)."""
    now = time.time()
    prov = str(key).split("/", 1)[0]
    for k in dict.fromkeys((str(key), prov)):
        if _COOLDOWN.get(k, 0) > now and (_COOL_WHY.get(k) or ("", 0, 0))[1] >= _DAY_COOL:
            return True
    return False


def _cool(key: str, sec: float, why: str, kind: str = "") -> None:
    """Отложить модель (провайдера) на sec секунд; уже назначенный более
    долгий срок не укорачивается (и его причина остаётся). kind — вид отказа:
    «rate» (429 «в минуту»), «server» (5xx) — пока остывает вся цепочка, такая
    модель пробуется не чаще раза в окно; прочие — по правилу 28.10."""
    now = time.time()
    if now + sec >= _COOLDOWN.get(key, 0):
        _COOLDOWN[key] = now + sec
        _COOL_WHY[key] = (why, sec, now, kind)


def _cool_kind(key: str) -> str:
    """Вид остывания модели (или её провайдера): «rate», «server», «» — прочие."""
    now = time.time()
    prov = str(key).split("/", 1)[0]
    for k in dict.fromkeys((str(key), prov)):
        rec = _COOL_WHY.get(k)
        if _COOLDOWN.get(k, 0) > now and rec:
            return rec[3] if len(rec) > 3 else ""
    return ""


def _note_server_fail(key: str) -> None:
    """Отметить конец отказа сервера (5xx, обрыв) у модели, отложенной по сбою
    сервера (вид «server»): от него считается следующий пробный запрос
    (_probe_wait). Отметка живёт в записи остывания (_COOL_WHY) — новое
    остывание начинается без неё. Остывание, кончающееся раньше окна после
    этого отказа, тянется до конца окна (не на новые 120 с): иначе модель,
    отказавшая пробе за секунды до конца остывания, сразу после него
    спрашивалась бы снова без пробы."""
    key = str(key)
    with _COOL_LOCK:
        now = time.time()
        rec = _COOL_WHY.get(key)
        until = _COOLDOWN.get(key, 0)
        if rec and len(rec) > 3 and rec[3] == "server" and until > now:
            _COOL_WHY[key] = tuple(rec[:4]) + (max(now, rec[4] if len(rec) > 4 else now),)
            if until < now + _PROBE_GAP:
                _COOLDOWN[key] = now + _PROBE_GAP


def _server_fail_end(key: str) -> float:
    """Когда кончился последний отказ сервера модели в её текущем остывании
    вида «server» (_note_server_fail); нет отметки — минус бесконечность."""
    rec = _COOL_WHY.get(str(key))
    if rec and len(rec) > 4 and rec[3] == "server":
        return float(rec[4])
    return float("-inf")


_PROBE_GAP_CTX: contextvars.ContextVar = contextvars.ContextVar("ecodoc_ai_probe_gap", default=None)


@contextmanager
def probe_gap(seconds: float | None):
    """Промежуток между пробными запросами к остывающей модели в этом блоке
    (None — окно лимита, _PROBE_GAP). Повтор в конце партии: первый пробный —
    через окно после последнего запроса пула, следующие — через _RATE_WAIT
    (как повтор на месте после 429), пока не кончится бюджет ожидания."""
    token = _PROBE_GAP_CTX.set(seconds)
    try:
        yield
    finally:
        _PROBE_GAP_CTX.reset(token)


def _probe_wait(key: str, kinds: tuple = ("rate", "server"), gap: float | None = None) -> float:
    """Через сколько секунд остывающую модель можно спросить пробным запросом:
    при остывании вида из kinds (429 «в минуту», сбой сервера) — когда с
    последнего запроса к ней пройдёт gap (по умолчанию — окно лимита,
    _PROBE_GAP); срок, названный сервером («rate-named»), и прочие остывания —
    их конец.

    Сбой сервера (вид «server»): кроме того, не раньше окна _PROBE_GAP после
    КОНЦА последнего отказа сервера (_server_fail_end), каким бы ни был gap.
    Ревью волны ЗП-7: промежуток от отправки при медленном отказе (обрыв через
    ~52 с, 503 шлюза через 20 с) к следующему фрагменту уже прошёл, повтор конца
    партии (gap 6 с) не тратил бюджет ожидания и спрашивал лежащий сервер на
    каждом фрагменте: 20 фрагментов — 20 запросов и 20 минут. Короткий gap
    повтора — пауза после 429 (окно лимита считается от запросов), а не после
    сбоя сервера."""
    now = time.time()
    left = max(_cool_until(key) - now, 0.0)
    kind = _cool_kind(key)
    if not left or kind not in kinds:
        return left
    if gap is None:
        gap = _PROBE_GAP_CTX.get()
    if gap is None:
        gap = _PROBE_GAP
    at = _SENT_AT.get(str(key), float("-inf")) + gap
    if kind == "server":
        at = max(at, _server_fail_end(key) + _PROBE_GAP)
    return min(left, max(at - now, 0.0))


def _probe_ok(key: str, take: bool = False) -> bool:
    """Остывающую по 429 или сбою сервера модель можно спросить пробным
    запросом: к ней не уходило запросов последние _PROBE_GAP секунд (окно
    лимита сервера прошло; после сбоя сервера — и с конца последнего отказа,
    _probe_wait); срок, названный сервером, — только после его конца.
    take — занять пробу (отметить запрос сейчас)."""
    with _COOL_LOCK:
        now = time.time()
        if _probe_wait(key) > 0:
            return False
        if take:
            _SENT_AT[str(key)] = now
        return True


_PROBE_STEP = 5.0     # шаг ожидания пробы: чужой ответ, снявший остывание, замечается за 5 с


class WaitBudget:
    """Общий на партию приёма срок ожидания пробного запроса к модели,
    отложенной по 429 «в минуту» (потоки пула analyze_docs): отсчёт — с первого
    ожидания. Модель, у которой окно лимита не освобождается дольше, — в повтор
    в конце партии (у него свой бюджет)."""

    def __init__(self, seconds: float):
        self.seconds = float(seconds)
        self.deadline: float | None = None
        self._lock = threading.Lock()

    def until(self) -> float:
        with self._lock:
            if self.deadline is None:
                self.deadline = time.time() + self.seconds
            return self.deadline


_WAIT_CTX: contextvars.ContextVar = contextvars.ContextVar("ecodoc_ai_wait_budget", default=None)


@contextmanager
def wait_budget(budget: "WaitBudget | None"):
    """Запросы chat_with_fallback в этом блоке могут ждать пробы отложенной по
    429 «в минуту» модели в пределах общего срока budget (None — не ждать)."""
    token = _WAIT_CTX.set(budget)
    try:
        yield
    finally:
        _WAIT_CTX.reset(token)


def _wait_probe(key: str, deadline: float) -> bool:
    """Ждать, пока отложенную модель можно спросить: остывание снято (ответ
    другого потока) — True; подошла и занята своя проба — True; не успеть до
    deadline — False. Ждём шагами _PROBE_STEP по часам модуля."""
    while True:
        if not _cooling(key):
            return True
        w = _probe_wait(key)
        if w <= 0 and _probe_ok(key, take=True):
            return True
        now = time.time()
        if _cool_kind(key) not in ("rate",) or now + max(w, 0.0) > deadline:
            return False
        sleep(min(max(w, 0.05), _PROBE_STEP))


def _code_of(err) -> int:
    """HTTP-код отказа: поле code либо «HTTP 401» / «HTTP Error 401» в тексте
    (волна ЗП-10, AI9-4: формат urllib тоже)."""
    try:
        code = int(getattr(err, "code", 0) or 0)
    except (TypeError, ValueError):
        code = 0
    if not code:
        m = HTTP_CODE_RE.search(str(err))
        code = int(m.group(1)) if m else 0
    return code


def _is_rate(err) -> bool:
    text = str(err).lower()
    return _code_of(err) == 429 or "rate limit" in text


def _is_daily(err) -> bool:
    """429 с суточной квотой (daily / per-day, у OpenRouter
    «free-models-per-day»; месячная квота пробного ключа Cohere — «/ month»;
    «quota» без «minute» и без короткого Retry-After) либо «лимит тарифа: 0»
    (модель не входит в бесплатный тариф Mistral) — ждать минуту бесполезно."""
    text = str(err).lower()
    if "лимит тарифа: 0" in text:
        return True
    if any(w in text for w in ("daily", "per-day", "per day", "perday", "/ month", "per month", "monthly")):
        return True
    ra = getattr(err, "retry_after", None)
    return "quota" in text and "minute" not in text and not (ra and ra <= _RATE_COOL)


def failure_reason(err) -> str:
    """Короткая причина отказа модели для отчёта приёма — фраза health._reason
    («лимит или квота исчерпана», «сервер недоступен», «не ответил вовремя»…)
    и HTTP-код; без тела ответа сервера, адресов и текста исключения.

    Волна ЗП-9 (М7-2, H-9): отказ всей цепочки («Все провайдеры недоступны.
    Последняя ошибка: …») — по её последней ошибке, а не по слову «недоступны»
    шапки; «не задана модель» / «не задано имя модели» — NO_MODEL_REASON (было
    «нет ключа»: ключ искался по словам «не задан»)."""
    text = str(err or "")
    code = _code_of(err)
    if isinstance(err, (RateDeferred, ResponseTruncated)):
        return err.reason
    tail = _last_error_text(text)
    if tail != text:
        # код отказа цепочки — код её последней ошибки
        err, text = AIError(tail, code=code), tail
    low = text.lower()
    cert = _cert_reason(low)
    if cert:
        # волна ЗП-10 (AI9-4): сертификат сервера не принят — своя причина (было:
        # «отказ провайдера», у запроса чата — «сервер недоступен»)
        return cert
    if TRUNCATED_REASON in low:
        # Х-305: тот же отказ, пересказанный текстом; волна ЗП-10 (М9-2) — с
        # пояснением в скобках, как у самого ResponseTruncated и у фильтра
        m = re.search(TRUNCATED_REASON + r"(?: \([^()]*\))?", text, re.I)
        return m.group(0) if m else TRUNCATED_REASON
    if STREAM_BROKEN in low:
        # Х-214: поток оборвался посередине (до первого куска — прежние причины)
        return STREAM_BROKEN
    if _is_too_big(err):
        # раньше — «лимит или квота исчерпана (HTTP 413)»: ждать бесполезно,
        # модель не примет фрагмент такого размера
        why = "фрагмент больше предела модели"
    elif _NO_MODEL_RE.search(low):
        why = NO_MODEL_REASON
    elif "пустой ответ" in low:
        why = "пустой ответ модели"
    elif REASONING_EMPTY in low or FILTERED_REASON in low:
        # ЗП-6: «модель ушла в рассуждения (0 знаков при max_tokens N)» (P-5),
        # «ответ остановлен фильтром модели (RECITATION)» (Gemini, P-4)
        m = re.search(f"(?:{REASONING_EMPTY}|{FILTERED_REASON})(?: \\([^()]*\\))?", text, re.I)
        why = m.group(0) if m else (REASONING_EMPTY if REASONING_EMPTY in low else FILTERED_REASON)
    elif "неожиданный ответ" in low:
        why = "неожиданный ответ провайдера"
    elif "ответ оборвался" in low:
        why = "ответ оборвался"
    elif "не-json ответ" in low:
        why = "ответ не JSON"
    elif _net_reason(low, code):
        # ревью ЗП-6 (зона PR): сетевой отказ — до health._reason, которая искала
        # «ключ» подстрокой («подключение» в русском тексте WinError 10054 давало
        # «нет ключа») и не знала SSL EOF («отказ провайдера»): в skipped шла
        # причина долгого отказа, и смешанный отказ «обрезка + сброс» оставался
        # обрезкой без повтора. Тайм-аут и «нет связи» — прежние фразы. Правило
        # общее с проверкой моделей (_net_reason / _net_phrase, волна ЗП-7)
        why = _net_reason(low, code)
    else:
        try:
            from ecodoc.ai.health import _reason
            # unknown="" — не распознано: сырой текст (и адрес) не печатаем
            _c, why = _reason(text, unknown="")
        except Exception:
            why = ""
        if not why or why == text[:60]:
            why = "сервер недоступен" if code >= 500 else "отказ провайдера"
    return why + (f" (HTTP {code})" if code and f"HTTP {code}" not in why else "")


def _mark_dead(key: str, err: Exception) -> None:
    """Отложить модель (или весь провайдер) по виду отказа. key — «провайдер/
    модель» либо «провайдер». ПЛ-68: 429 «в минуту» — после 3 отказов подряд на
    Retry-After либо 120 с (подряд — на запросы, ушедшие после прошлого отказа
    или ответа: залп параллельных потоков — один отказ; отказ, пока модель
    отложена, срок не продлевает); суточная квота и «лимит тарифа: 0» — на час;
    500/502/503/529 — на 120 с; ключ не принят / блок по региону (401/403) —
    провайдер на час; нужна оплата (402) — модель на час; нет связи — провайдер
    на 300 с; тайм-аут — модель на 300 с.
    Локальные (Ollama, LM Studio): тайм-аут — не остывание (модель долго жуёт
    большой документ), отказ соединения — 60 с."""
    key = str(key)
    provider, _, model = key.partition("/")
    text = str(err).lower()
    code = _code_of(err)
    if isinstance(err, ResponseTruncated):
        # Х-305: модель ответила, но не уложилась в предел длины ответа — не сбой
        # сервера: не остывание (меньший фрагмент она разберёт)
        return
    if _is_too_big(err):
        # запрос больше предела модели — не остывание (меньший фрагмент модель
        # примет): предел размера запоминает _ask_model (_note_too_big)
        return
    why = failure_reason(err)
    conn = any(w in text for w in ("недоступ", "connection", "unreachable",
                                   "refused", "getaddrinfo"))
    # ревью ЗП-6: и по коду WinError / errno (русский текст «…не получен нужный отклик…»)
    slow = bool(_NET_SLOW_RE.search(text))
    # неверный/заблокированный ключ (401/403) — это не временный сбой:
    # выключаем провайдера надолго, иначе он тормозит КАЖДЫЙ документ;
    # модель не на тарифе (Mistral Large: 403 tier_not_allowed) — только её
    if code in (401, 403) or "http 401" in text or "http 403" in text:
        only_model = model and ("tier_not_allowed" in text or "not available in your subscription" in text)
        _cool(key if only_model else provider, _DAY_COOL, why)
        return
    if code == 402 or "http 402" in text or "payment required" in text:
        # волна ЗП-6 (P-3): «нужна оплата (бесплатный доступ закрыт)» — до оплаты
        # модель не ответит: откладывается на час, как суточная квота (раньше —
        # без остывания, и её спрашивали на каждом фрагменте: Mistral 20.11.2026 —
        # 21 запрос из 63); пока остывает вся цепочка — не спрашивается (hard_skip)
        _cool(key, _DAY_COOL, why, "day")
        return
    if provider in _LOCAL_PROVIDERS:
        # локальный сервер: таймаут = модель долго жуёт большой документ,
        # а не «сервер умер» — не пропускаем из-за этого остальные файлы;
        # остывание (короткое) только при явном отказе соединения
        if conn and not slow:
            _cool(provider, _LOCAL_COOL, why)
        return
    # номер события модели на момент отправки запроса с этим отказом (ставит
    # _ask_model): отказ запроса, ушедшего до прошлого отказа или ответа, — тот
    # же залп параллельных потоков, не «подряд»
    sent_ep = getattr(err, "epoch", None)
    if _is_rate(err):
        if _is_daily(err):
            _FAILS.pop(key, None)
            _cool(key, _DAY_COOL, why, "day")
            return
        ra = getattr(err, "retry_after", None)
        with _COOL_LOCK:
            counted = sent_ep is None or sent_ep == _EPOCH.get(key, 0)
            if counted:
                _FAILS[key] = _FAILS.get(key, 0) + 1
                _EPOCH[key] = _EPOCH.get(key, 0) + 1
            n = _FAILS.get(key, 0)
        if ra and ra > _RATE_INLINE_MAX:
            # сервер сам назвал долгое ожидание — до его конца не спрашиваем
            _cool(key, min(ra, _DAY_COOL), why, "rate-named")
        elif _cooling(key):
            # модель уже отложена: отказ пробного запроса или запроса из того же
            # залпа срок не продлевает (ревью: каждый 429 сдвигал конец
            # остывания на «сейчас + 120 с», и оно не кончалось, пока шёл пул)
            return
        elif counted and n >= _RATE_FAILS:
            _cool(key, ra if ra else _RATE_COOL, why, "rate-named" if ra else "rate")
        return
    if code in _SERVER_CODES:
        if not _cooling(key):                # отказ пробного запроса срок не продлевает
            _cool(key, _SERVER_COOL, why, "server")
        # но следующая проба — через окно после конца этого отказа (ревью ЗП-7)
        _note_server_fail(key)
        return
    if any(w in text for w in _DROP_WORDS) or (not conn and _NET_DROP_RE.search(text)):
        # ревью ЗП-6: сброс соединения и по коду WinError 10053/10054, errno, SSL
        # EOF (на русской Windows текст сброса — без английских слов, и такой
        # обрыв не засчитывался вовсе)
        # сервер принял запрос и оборвал соединение без ответа (живой прогон
        # 15.11.2026, четвёртый заход: Mistral и Z.ai — «Remote end closed
        # connection without response» через ~52 с на долгом запросе, при том что
        # соседние запросы отвечали). Это не «сервер недоступен»: один обрыв не
        # откладывает весь провайдер на 5 мин (так Mistral, единственная
        # работавшая модель, выпала из цепочки, и два фрагмента остались без
        # ответа); обрывы подряд (_DROP_FAILS, залп — один) — модель на 120 с
        with _COOL_LOCK:
            counted = sent_ep is None or sent_ep == _EPOCH.get(key, 0)
            if counted:
                _DROPS[key] = _DROPS.get(key, 0) + 1
                _EPOCH[key] = _EPOCH.get(key, 0) + 1
            n = _DROPS.get(key, 0)
        if counted and n >= _DROP_FAILS and not _cooling(key):
            _cool(key, _SERVER_COOL, why, "server")
        _note_server_fail(key)               # пока отложена по сбою сервера — проба от конца обрыва
        return
    if conn:
        _cool(provider, _COOLDOWN_SEC, why)
    elif slow:
        _cool(key, _COOLDOWN_SEC, why)


def _note_ok(key: str, started: float | None = None) -> None:
    """Модель ответила: счётчик 429 подряд — с нуля, остывание снято. started —
    когда ушёл этот запрос: остывание, назначенное ПОСЛЕ его отправки (пока он
    шёл, другие потоки получили три 429 подряд), ответ не снимает — живой прогон
    раздела ООС 15.11.2026: ответ Mistral на запрос, начатый за 40 с до отметки,
    снимал её, и следующие фрагменты снова получали 429."""
    key = str(key)
    prov = key.split("/", 1)[0]
    fresh = [k for k in (key, prov) if started is not None and k in _COOLDOWN
             and (_COOL_WHY.get(k) or (None, 0, float("-inf")))[2] > started]
    if fresh:
        return
    with _COOL_LOCK:
        _FAILS.pop(key, None)
        _DROPS.pop(key, None)
        _EPOCH[key] = _EPOCH.get(key, 0) + 1   # отказы запросов, ушедших раньше, — не «подряд»
    for k in {key, prov}:
        if k in _COOLDOWN:
            _COOLDOWN.pop(k, None)


def _cool_reason(key: str) -> str:
    prov = str(key).split("/", 1)[0]
    for k in (key, prov):
        if _COOLDOWN.get(k, 0) > time.time() and k in _COOL_WHY:
            return _COOL_WHY[k][0]
    return ""


def _span(sec: float) -> str:
    import math
    if sec < 60:
        return f"{max(int(round(sec)), 1)} с"
    if sec < 3600:
        return f"{int(math.ceil(sec / 60 - 1e-9))} мин"
    return f"{int(math.ceil(sec / 3600 - 1e-9))} ч"


def cooldown_note(model: str, since: float = 0.0) -> str:
    """«отложена на 2 мин» — модель (или её провайдер) отложена после отказа не
    раньше since (начало партии); '' — не откладывалась."""
    key = str(model or "").rstrip("/")
    prov = key.split("/", 1)[0]
    for k in dict.fromkeys((key, prov)):
        rec = _COOL_WHY.get(k)
        if rec and rec[2] >= since:
            return (f"отложена на {_span(rec[1])}" if k == key
                    else f"провайдер {prov} отложен на {_span(rec[1])}")
    return ""


def chain_cooldown_left(cfg: AIConfig, size: int = 0, probe: bool = False,
                        gap: float | None = None) -> float:
    """Сколько секунд до конца ближайшего остывания, если остывает ВСЯ цепочка
    (основная и запасные); 0 — какая-то модель цепочки не остывает. size —
    размер запроса (знаков): модели, которым он больше предела (HTTP 413), не
    в счёт — они его не примут, остывают или нет. probe — для повтора в конце
    партии: модель, отложенная по 429 «в минуту» без названного сервером срока
    или по сбою сервера (5xx, обрывы подряд — вид «server»), в счёт до своего
    пробного запроса (минута от последнего запроса к ней — окно лимита сервера,
    _probe_wait; gap — свой промежуток), а не до конца остывания 120 с: тот же
    пробный запрос делает и chat_with_fallback_ex (_PROBE_KINDS, _probe_ok).
    Раньше сбой сервера считался до конца остывания (120 с — дольше бюджета
    повтора analyzer.RETRY_WAIT_MAX), и фрагмент, у единственной модели
    которого был один 5xx, в повтор конца партии не шёл. После сбоя сервера
    проба — не раньше окна после конца последнего отказа (_probe_wait): повтор
    ждёт его из своего бюджета, и лежащий сервер с медленным отказом получает в
    повторе одну-две пробы, а не запрос на каждом фрагменте. Срок, названный
    сервером («rate-named»), и прочие остывания — до их конца."""
    now = time.time()
    left = []
    for a in [{"provider": cfg.provider, "model": cfg.model}] + list(cfg.fallbacks or []):
        if not isinstance(a, dict) or not a.get("provider"):
            continue
        key = _cd_key(a["provider"], a.get("model", "") or "")
        if size and too_big_reason(key, size):
            continue
        until = _cool_until(key)
        if until <= now:
            return 0.0
        left.append(_probe_wait(key, ("rate", "server"), gap) if probe else until - now)
    return min(left) if left else 0.0


def now() -> float:
    """Время по часам модуля (тесты подменяют providers.time)."""
    return time.time()


def sleep(seconds: float) -> None:
    """Пауза по часам модуля (тесты подменяют providers.time)."""
    if seconds > 0:
        time.sleep(seconds)


def take_skipped() -> list:
    """Пропущенные модели последнего chat_with_fallback в этом потоке —
    [(модель, причина)] — и очистить."""
    out = list(getattr(_LAST, "skipped", None) or [])
    _LAST.skipped = []
    return out


def _ollama_default_model_ex(cfg: AIConfig) -> tuple[str, "AIError | None"]:
    """(первая установленная модель Ollama, отказ сервера). Ollama не ответила
    (не запущена) — ('', AIError «…: недоступен (…)»); ответила, моделей нет —
    ('', None). Кэшируется на процесс только найденная модель: пустой результат
    запоминался, и окно до перезапуска программы писало «не выбрана модель»,
    хотя Ollama уже работала (волна ЗП-10, AI9-2, E:ai:3).

    Отказ сервера помнится коротко — _LOCAL_COOL секунд по часам модуля (тем же,
    что у остывания) для того же адреса: в этот срок список не спрашивается,
    отдаётся тот же отказ. Ревью ЗП-10: отказ соединения с localhost на Windows
    идёт ~4,7 с, а без памяти /api/tags спрашивался на каждом фрагменте и при
    каждом повторе (0b06905 — один раз за процесс: помнил пустой результат).
    Свежий отказ, кроме того, откладывает провайдера «ollama» по виду отказа
    (_mark_dead, как отказ запроса чата с названной моделью: нет соединения — на
    _LOCAL_COOL): при запасных моделях Ollama дальше пропускается остыванием, а
    единственное звено повтор конца партии спрашивает один раз — после срока.
    Ответ сервера (здесь или в окне — _tags) память отказа снимает."""
    hit = _OLLAMA_MODEL_CACHE.get("model")
    if hit:
        return hit, None
    base = ""
    try:
        prov = get_provider(AIConfig(**{**cfg.__dict__, "provider": "ollama", "model": ""}))
        base = prov.base
        held = _OLLAMA_MODEL_CACHE.get("down")
        now = time.time()
        # отказ того же адреса, срок не вышел (и часы не шли назад)
        if held and held[0] == base and held[1] <= now < held[2]:
            return "", held[3]
        installed = prov._tags()
    except AIError as e:
        err = e
    except Exception as e:                    # неожиданное — тоже не «моделей нет»
        err = AIError(f"ollama: неожиданный ответ ({e!r})")
    else:
        model = installed[0] if installed else ""
        if model:
            _OLLAMA_MODEL_CACHE["model"] = model
        return model, None
    t = time.time()
    _OLLAMA_MODEL_CACHE["down"] = (base, t, t + _LOCAL_COOL, err)
    _mark_dead("ollama", AIError(f"ollama: {err}", code=getattr(err, "code", 0)))
    return "", err


def _ollama_default_model(cfg: AIConfig) -> str:
    """Первая установленная модель Ollama ('' — не ответила или моделей нет);
    найденная кэшируется на процесс (_ollama_default_model_ex)."""
    return _ollama_default_model_ex(cfg)[0]


def _as_text(content) -> str:
    """Содержимое ответа модели → строка. None → «»; список частей
    (OpenAI-совместимые могут вернуть [{type: text, text: …}]) → склейка."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for c in content:
            if isinstance(c, dict):
                parts.append(str(c.get("text") or ""))
            elif isinstance(c, str):
                parts.append(c)
        return "".join(parts)
    return str(content)


# Волна ЗП-10 (М9-1): неожиданная форма ответа провайдера ({"choices": []},
# {"id": …} без choices, не тот тип) или обрыв ответа в коде самого провайдера —
# один список для отчёта приёма (_ask_model) и проверки моделей
# (health.check_one): одна причина «неожиданный ответ провайдера» в обоих местах
_UNEXPECTED_ANSWER = (KeyError, IndexError, TypeError, AttributeError, ValueError,
                      http.client.HTTPException)


def unexpected_answer(provider: str, err: BaseException) -> "AIError | None":
    """AIError «провайдер: неожиданный ответ (…)» для исключения неожиданной
    формы ответа (_UNEXPECTED_ANSWER); None — это не такой сбой (AIError и
    прочие исключения разбираются как есть)."""
    if isinstance(err, AIError) or not isinstance(err, _UNEXPECTED_ANSWER):
        return None
    return AIError(f"{provider}: неожиданный ответ ({err!r})")


# провайдеры, которым обязательно нужна явная модель (иначе 400 «model is required»)
_NEED_MODEL = {"ollama", "lmstudio", "openrouter", "deepseek", "groq",
               "mistral", "together", "vsegpt", "proxyapi", "openai", "xai"}


def _ask_model(c: AIConfig, key: str, system: str, user: str,
               max_wait: float | None) -> tuple[str, str | None, AIError | None]:
    """Один запрос к одной модели (с повтором на месте при 429 «в минуту»).
    → («ok», ответ, None) | («deferred», None, RateDeferred) | («fail», None, ошибка)."""
    retried = False
    while True:
        started = time.time()
        ep0 = _epoch(key)                    # без _post — номер события на начало попытки
        _SENT_TL.t = None
        _SENT_TL.ep = None
        try:
            with rate_scope(c.provider, c.model, max_wait):
                text = get_provider(c).chat(system, user)
        except RateDeferred as e:
            return "deferred", None, e
        except AIError as e:
            _note_sent(key, started)
            if _is_too_big(e):
                # запрос больше предела модели: запросы такого размера ей больше
                # не шлём (без очереди лимита и без остывания), меньшие — шлём
                _note_too_big(key, e, len(system or "") + len(user or ""))
                return "fail", None, e
            try:
                # для «3 отказа подряд»: были ли отказы или ответы после отправки
                ep = getattr(_SENT_TL, "ep", None)
                e.epoch = ep0 if ep is None else ep
            except Exception:
                pass
            _mark_dead(key, e)   # сбой → «остывание» по виду отказа, не долбим каждый чанк
            # 429 = упёрлись в лимит запросов в минуту (бесплатные ключи: у Cohere
            # 20/мин). Ждём названное сервером время (Retry-After), иначе 6 с, и
            # пробуем ЭТУ же модель ещё раз — уходить на запасную из-за секундной
            # паузы незачем; но не после суточной квоты и не когда модель уже
            # отложена (3 отказа подряд)
            if not retried and _is_rate(e) and not _is_daily(e) and not _cooling(key):
                retried = True
                ra = getattr(e, "retry_after", None)
                if ra is None and _limits(c.provider, c.model)[2] == key:
                    # лимит модели известен по заголовкам ответа, окно сервера
                    # полно (_learn_limits): ждать места или уступить очередь
                    # решает ограничитель, а не пауза 6 с наугад
                    continue
                sleep(ra if ra is not None else _RATE_WAIT)
                continue
            return "fail", None, e
        except _UNEXPECTED_ANSWER as e:
            # неожиданная форма ответа провайдера или обрыв ответа в коде самого
            # провайдера (не через _post) — идём к следующему, а не роняем приём
            # документа (14.11.2026: IncompleteRead дошёл до прогона)
            return "fail", None, unexpected_answer(c.provider, e)
        text = _as_text(text)
        if not text.strip():
            # модель вернула пустой content (null у OpenAI-совместимых при
            # обрыве/фильтре): это не сетевой сбой — провайдера не «остужаем»,
            # идём к следующему; иначе падало 'NoneType' has no attribute 'strip'
            return "fail", None, AIError(f"{c.provider}/{c.model}: пустой ответ модели")
        _note_ok(key, _note_sent(key, started))
        return "ok", text, None


def chat_with_fallback_ex(cfg: AIConfig, system: str, user: str) -> tuple[str, str, list]:
    """Вернуть (ответ, 'provider/model', пропущенные); при отказе основного —
    идём по fallbacks. Пропущенные — [(«провайдер/модель», причина)] моделей,
    которые в этот раз не ответили или не спрашивались (причина — короткая
    фраза failure_reason: «лимит или квота исчерпана (HTTP 429)», «сервер
    недоступен»…), в порядке цепочки. Отказ всех — AIError «Все провайдеры
    недоступны…» с тем же списком в поле skipped.

    «Остывание» (_COOLDOWN) пропускает модель после сбоя, но только пока есть
    кому её заменить: если ВСЯ цепочка остывает, второй проход пробует их снова,
    начиная с той, чьё остывание кончается раньше. Иначе один тайм-аут выключал
    ИИ на весь пакет (перепрогон объекта А 28.10.2026: 22 документа из 24
    прошли «без модели» за минуту, в базе пропали телефон и прочие ИИ-поля).

    ПЛ-68: запрос ждёт места в лимите провайдера (rate_scope → _post); если
    ждать дольше _RATE_MAX_WAIT, а дальше в цепочке есть кому ответить, модель
    в этот раз уступает очередь (RateDeferred) и спрашивается последней, если не
    ответил никто. Модель, ответившая HTTP 413 на запрос не больше этого
    (too_big_reason), не спрашивается и в «остывает вся цепочка» не в счёт.

    Четвёртый заход ПЛ-68 (ревью живой приёмки): если остывает вся цепочка,
    модель, отложенная по 429 «в минуту» или сбою сервера, получает не больше
    одного пробного запроса за окно лимита (_probe_ok), а не запрос на каждом
    фрагменте; отказ пробы срок не продлевает (_mark_dead). В партии приёма
    (wait_budget) поток ждёт своей пробы или снятия остывания чужим ответом в
    пределах общего срока партии; вне партии — отказ сразу.

    Ответ, обрезанный пределом длины (ResponseTruncated, Х-305), — отказ модели
    без остывания, дальше следующая; в блоке truncation_stops_chain (Х-294) —
    сразу этот отказ с полем skipped, остальные модели не спрашиваются."""
    attempts = [{"provider": cfg.provider, "model": cfg.model}] + list(cfg.fallbacks)
    size = len(system or "") + len(user or "")

    def key_of(a: dict) -> str:
        return _cd_key(a["provider"], a.get("model", "") or "")

    def too_big(a: dict) -> str:
        return too_big_reason(key_of(a), size)

    # модели, которым запрос больше предела (HTTP 413), его не примут — не в счёт
    # и при решении «остывает вся цепочка»
    usable = [a for a in attempts if not too_big(a)]
    cooling = [a for a in usable if _cooling(key_of(a))]
    if cooling and len(cooling) == len(usable):
        # всем остывать некому уступить — пробуем, самый «свежий» сбой последним
        attempts = sorted(attempts, key=lambda a: _cool_until(key_of(a)))
        ignore_cooldown = True
    else:
        ignore_cooldown = False
    # остывает всё, но кто-то — ненадолго (429 «в минуту», сбой сервера,
    # тайм-аут): спрашиваем только таких; отложенные на час (квота на сутки или
    # месяц, «лимит тарифа: 0», ключ не принят) в этот срок не ответят — их не
    # спрашиваем на каждом фрагменте. Отложены надолго все — пробуются все, как
    # прежде (правило 28.10)
    hard_skip = ignore_cooldown and any(not _hard_cooling(key_of(a)) for a in usable)

    def probe_limited(a: dict) -> bool:
        # остывает вся цепочка, а модель отложена по 429 «в минуту» или сбою
        # сервера: пробный запрос — не чаще раза в окно лимита (_probe_ok), а не
        # на каждом фрагменте; правило 28.10 («остывают все — пробовать») для
        # тайм-аута и сбоя связи — как прежде (четвёртый заход ПЛ-68, ревью)
        k = key_of(a)
        return ignore_cooldown and _cooling(k) and _cool_kind(k) in _PROBE_KINDS

    def skip_cool(a: dict) -> bool:
        k = key_of(a)
        if not _cooling(k):
            return False
        if not ignore_cooldown or (hard_skip and _hard_cooling(k)):
            return True
        return probe_limited(a) and not _probe_ok(k)

    last_err = None
    skipped: list[tuple[str, str]] = []
    deferred: list[tuple[AIConfig, str, str]] = []
    waiting: list[dict] = []        # отложены по 429 «в минуту», проба — позже
    for i, att in enumerate(attempts):
        prov = att["provider"]
        model = att.get("model", "") or ""
        key = key_of(att)
        lab = f"{prov}/{model}"
        big = too_big(att)
        if big:
            # фрагмент больше предела модели: не спрашиваем и не ждём её очереди
            last_err = AIError(f"{prov}: {big} — пропущен")
            skipped.append((lab, big))
            continue
        if skip_cool(att) or (probe_limited(att) and not _probe_ok(key, take=True)):
            if probe_limited(att) and _cool_kind(key) == "rate" and model:
                waiting.append(att)
            why = _cool_reason(key)
            last_err = AIError(f"{prov}: пропущен после недавнего сбоя "
                               + (f"({why}) " if why else "")
                               + "(файл остаётся в приёме — повторите анализ позже)")
            skipped.append((lab, why or "отложена после недавнего сбоя"))
            continue
        if not model and prov in _NEED_MODEL:
            # у ollama автоматически берём первую установленную модель
            # (список кэшируется — иначе HTTP-запрос на каждый анализируемый файл)
            if prov == "ollama":
                model, down = _ollama_default_model_ex(cfg)
                if down is not None:
                    # волна ЗП-10 (AI9-2): Ollama не ответила (не запущена) —
                    # «сервер недоступен», отказ временный (повтор конца
                    # партии), как в проверке моделей; не «не выбрана модель»
                    # (текст отказа _tags: «…/api/tags: недоступен (…)», «сетевая
                    # ошибка (…)», «HTTP N», «неожиданный ответ (…)»). Отказ
                    # помнится _LOCAL_COOL с, свежий — откладывает «ollama»
                    # (_ollama_default_model_ex): список не спрашивается на
                    # каждом фрагменте (ревью ЗП-10)
                    last_err = AIError(f"{prov}: {down}", code=down.code)
                    skipped.append((lab, failure_reason(last_err) or "сервер недоступен"))
                    continue
            if not model:
                last_err = AIError(f"{prov}: не задана модель — пропущен")
                skipped.append((lab, NO_MODEL_REASON))     # та же фраза, что у failure_reason
                continue
        lab = f"{prov}/{model}"
        c = AIConfig(**{**cfg.__dict__, "provider": prov, "model": model})
        # ждать места в лимите долго — только если дальше в цепочке никого
        later = any(not skip_cool(b) and not too_big(b) for b in attempts[i + 1:])
        state, text, err = _ask_model(c, key, system, user, _RATE_MAX_WAIT if later else None)
        if state == "ok":
            return text, lab, skipped
        last_err = err
        skipped.append((lab, failure_reason(err)))
        _stop_on_truncated(err, skipped, lab)    # Х-294: фрагмент дробится, цепочку не перебираем
        if state == "deferred":
            deferred.append((c, key, lab))
    # уступившие очередь лимита — никто не ответил: ждём их место
    for c, key, lab in deferred:
        state, text, err = _ask_model(c, key, system, user, None)
        skipped = [s for s in skipped if s[0] != lab]
        if state == "ok":
            return text, lab, skipped
        last_err = err
        skipped.append((lab, failure_reason(err)))
        _stop_on_truncated(err, skipped, lab)
    # остывает вся цепочка, а модель отложена по 429 «в минуту» и её пробу
    # занял другой поток (или окно не прошло): в партии приёма (wait_budget)
    # ждём своей пробы или снятия остывания чужим ответом — в пределах общего
    # на партию срока; вне партии (cli, GUI) — отказ сразу, как прежде
    budget = _WAIT_CTX.get()
    for att in (waiting if budget is not None else []):
        key = key_of(att)
        lab = f"{att['provider']}/{att.get('model', '') or ''}"
        if not _wait_probe(key, budget.until()):
            continue
        c = AIConfig(**{**cfg.__dict__, "provider": att["provider"], "model": att.get("model", "") or ""})
        state, text, err = _ask_model(c, key, system, user, None)
        skipped = [s for s in skipped if s[0] != lab]
        if state == "ok":
            return text, lab, skipped
        last_err = err
        skipped.append((lab, failure_reason(err)))
        _stop_on_truncated(err, skipped, lab)
    err = AIError(f"Все провайдеры недоступны. Последняя ошибка: {last_err}",
                  code=getattr(last_err, "code", 0) or 0,
                  retry_after=getattr(last_err, "retry_after", None))
    err.skipped = skipped
    raise err


def chat_with_fallback(cfg: AIConfig, system: str, user: str) -> tuple[str, str]:
    """Вернуть (ответ, 'provider/model'); при отказе основного — идём по
    fallbacks (chat_with_fallback_ex). Прежняя подпись — для cli, ai/task и
    GUI; пропущенные модели этого вызова — take_skipped() в том же потоке."""
    _LAST.skipped = []
    try:
        text, model, skipped = chat_with_fallback_ex(cfg, system, user)
    except AIError as e:
        _LAST.skipped = list(getattr(e, "skipped", None) or [])
        raise
    _LAST.skipped = skipped
    return text, model
