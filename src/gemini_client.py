"""Başlık, metin ve sözlük için ortak HTTP, muhasebe ve yanıt sınırı.

Retry-After: RFC 9110 §10.2.3. Sunucu hata gövdesi kullanıcı metni veya
anahtar içerebildiğinden loglanmaz ve istisna mesajına taşınmaz.
"""

import asyncio
import json
import math
import re
import random
import time
import urllib.parse
from email.utils import parsedate_to_datetime

from .exceptions import (APIBudgetError, APIHTTPError, APITransportError, EmptyResponseError,
                         RateLimitError, TranslationCancelledError)
from .rate_limiter import interruptible_sleep


def parse_retry_after(value, now=None):
    """Saniye veya HTTP-date; bozuk/negatif değer bekleme yaratmaz."""
    if not isinstance(value, str):
        return 0.0
    value = value.strip()
    if value.isascii() and value.isdigit():
        try:
            seconds = float(value)
            return seconds if math.isfinite(seconds) else 0.0
        except ValueError:
            return 0.0
    try:
        parsed = parsedate_to_datetime(value)
        if parsed.tzinfo is None:
            return 0.0
        seconds = parsed.timestamp() - (time.time() if now is None else now)
        return max(0.0, seconds) if math.isfinite(seconds) else 0.0
    except (ValueError, TypeError, OverflowError):
        return 0.0


def post_json_sync(url, params, payload, timeout=90.0):
    from .http_pool import pooled_request_bytes

    # Anahtar URL'ye değil başlığa konur; taşıma hataları URL'yi sızdırmaz.
    query_params = {k: v for k, v in params.items() if k != "key"}
    query = urllib.parse.urlencode(query_params)
    full_url = f"{url}?{query}" if query else url
    headers = {"Content-Type": "application/json", "User-Agent": "EMT-Translator/3.9"}
    if params.get("key"):
        headers["x-goog-api-key"] = params["key"]
    body = json.dumps(payload).encode("utf-8")
    try:
        status, response_headers, response_bytes = pooled_request_bytes(
            "POST", full_url, headers=headers, body=body, timeout=timeout)
    except TimeoutError:
        raise APITransportError(timed_out=True) from None
    except Exception:
        raise APITransportError() from None
    if not 200 <= status < 300:
        retry = next((v for k, v in response_headers.items() if k.lower() == "retry-after"), None)
        reason = ""
        try:
            error = json.loads(response_bytes).get("error", {})
            details = error.get("details", []) if isinstance(error, dict) else []
            if any(d.get("reason") == "API_KEY_INVALID" for d in details
                   if isinstance(d, dict)):
                reason = "API_KEY_INVALID"
            elif status == 429 and isinstance(error, dict):
                msg_low = str(error.get("message") or "").lower()
                is_daily = any(
                    "perday" in str(v.get("quotaId") or "").lower()
                    for d in details if isinstance(d, dict)
                    for v in (d.get("violations") or ()) if isinstance(v, dict)
                )
                if is_daily or any(tok in msg_low for tok in ("per day", "perday", "daily")):
                    reason = "DAILY_QUOTA_EXHAUSTED"
        except (ValueError, UnicodeError, AttributeError, TypeError):
            pass
        raise APIHTTPError(status, parse_retry_after(retry), reason)
    try:
        result = json.loads(response_bytes)
    except (ValueError, UnicodeError):
        raise EmptyResponseError("API yanıtı geçerli JSON değil") from None
    if not isinstance(result, dict):
        raise EmptyResponseError("API yanıtı JSON nesnesi olmalı")
    return result


def extract_text(data):
    """Düşünce parçalarını dışla, parçalı yanıtı birleştir, kesik yanıtı reddet."""
    try:
        candidate = data["candidates"][0]
        if candidate.get("finishReason") not in (None, "STOP"):
            raise EmptyResponseError("API yanıtı tamamlanmadı veya engellendi")
        parts = candidate["content"]["parts"]
        text = "".join(part.get("text", "") for part in parts
                       if not part.get("thought")).strip()
    except (KeyError, IndexError, TypeError, AttributeError):
        raise EmptyResponseError("API yanıtında geçerli metin bulunamadı") from None
    if not text:
        raise EmptyResponseError("API boş metin döndürdü")
    return text


def response_tokens(data):
    usage = data.get("usageMetadata")
    if not isinstance(usage, dict):
        return None
    total = usage.get("totalTokenCount")
    parts = [usage.get(k) for k in ("promptTokenCount", "candidatesTokenCount", "thoughtsTokenCount")]
    valid_parts = [v for v in parts if type(v) is int and v >= 0]
    parts_sum = sum(valid_parts) if valid_parts else None
    if type(total) is int and total >= 0:
        if total == 0 and parts_sum and parts_sum > 0:
            return parts_sum
        return total
    return parts_sum


def parse_numbered_response(text, expected_count, *, expected_indices=None):
    """Sıra bağımsız, çok satırlı ayrıştırma; kısmi retry indeks eşlemesi ve çelişki elemesi yapar."""
    parsed, ambiguous = {}, set()
    current, buffer = None, []
    numbered = False

    valid_indices = (
        sorted({int(i) for i in expected_indices if 1 <= int(i) <= expected_count})
        if expected_indices is not None
        else None
    )

    def store():
        if current is None or not 1 <= current <= expected_count:
            return
        value = " ".join(buffer).strip()
        if current in parsed and parsed[current] != value:
            ambiguous.add(current)
        else:
            parsed[current] = value

    for raw in text.splitlines():
        line = raw.strip()
        match = re.match(r"^\[(\d+)\]\s*(.*)", line)
        if match:
            numbered = True
            store()
            current, buffer = int(match[1]), [match[2].strip()]
        elif line and current is not None:
            buffer.append(line)
    store()
    for index in ambiguous:
        parsed.pop(index, None)

    if valid_indices:
        expected_set = set(valid_indices)
        sequential_keys = set(range(1, len(valid_indices) + 1))
        # Model kısmi yeniden denemede çıktıyı 1..K olarak yeniden numaraladıysa
        # (ör. valid_indices=[2, 5] iken parsed={1: ..., 2: ...}), çakışan indeks
        # olsa bile 1..K -> valid_indices eşlemesini güvenle uygula.
        if (
            numbered
            and len(parsed) == len(valid_indices)
            and set(parsed.keys()) == sequential_keys
            and sequential_keys != expected_set
        ):
            return {target_idx: parsed[pos] for pos, target_idx in enumerate(valid_indices, start=1)}

        matched_expected = {i for i in valid_indices if i in parsed}
        if not matched_expected:
            if len(valid_indices) == 1:
                only_idx = valid_indices[0]
                if not numbered and text.strip():
                    return {only_idx: text.strip()}
                if 1 in parsed and len(parsed) == 1:
                    return {only_idx: parsed[1]}
            return {}

        # Eksik 1-tabanlı yeniden numaralama (ör. valid_indices=[2, 3, 5] iken parsed={1: a, 2: b}):
        # 1 beklenmediği halde gelmişse indeksler kaymıştır; yanlış eşleme yapmamak için reddet.
        if 1 in parsed and 1 not in expected_set and (set(parsed.keys()) - expected_set):
            return {}

        return {i: parsed[i] for i in valid_indices if i in parsed}

    if not numbered and expected_count == 1 and text.strip():
        parsed[1] = text.strip()
    return parsed


class GeminiClient:
    def __init__(self, api_manager, rate_limiter, post=None):
        self.api_manager = api_manager
        self.rate_limiter = rate_limiter
        self.post = post or post_json_sync

    async def pause_before_retry(self, attempt, cancel_event=None):
        await interruptible_sleep(retry_delay(attempt), cancel_event)

    async def generate(self, key_config, payload, *, cancel_event=None,
                       timeout=90.0, fallback_payload=None):
        from urllib.parse import quote
        from .model_discovery import default_model_rpm
        encoded_model = quote(key_config.model_name, safe="")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{encoded_model}:generateContent"
        pair_key = f"{key_config.key_preview}:{key_config.model_name}"
        pair_rpm = default_model_rpm(key_config.model_name)
        for variant in range(2 if fallback_payload is not None else 1):
            persistent = self.api_manager.budget is not None
            if not persistent:
                await self.rate_limiter.acquire(
                    cancel_event=cancel_event,
                    pair_key=pair_key,
                    pair_rpm=pair_rpm,
                )
            if cancel_event and cancel_event.is_set():
                raise TranslationCancelledError()
            attempt_id = await self.api_manager.acquire_usage(key_config, cancel_event)
            if persistent:
                self.rate_limiter.record_dispatch(pair_key=pair_key)
            try:
                data = await asyncio.to_thread(self.post, url, {"key": key_config.key}, payload, timeout)
                self.api_manager.record_tokens(key_config, response_tokens(data), attempt_id)
            except APIBudgetError:
                raise
            except Exception as exc:
                self.api_manager.record_failure(key_config, attempt_id)
                if isinstance(exc, APIHTTPError):
                    if (exc.status_code == 400 and not exc.invalid_key and variant == 0
                            and fallback_payload is not None):
                        payload = fallback_payload
                        continue
                    self.api_manager.apply_http_error(key_config, exc)
                    if exc.status_code == 429:
                        raise RateLimitError(retry_after=exc.retry_after, model=key_config.model_name) from None
                raise
            self.rate_limiter.report_success()
            if cancel_event and cancel_event.is_set():
                raise TranslationCancelledError()
            return data


def retry_delay(attempt):
    return min(30.0, 2.0 ** min(attempt, 5)) + random.uniform(0, 0.25)
