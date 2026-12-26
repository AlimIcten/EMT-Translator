"""Çoklu yapay zeka sağlayıcı kataloğu ve ortak yapılandırma yardımcıları.

Varsayılan sağlayıcı 'gemini'dir; mevcut Gemini kurulumları ve anahtarları %100 korunur.
Diğer tüm sağlayıcılar OpenAI-uyumlu (/chat/completions) protokol üzerinden çalışır.
"""
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlparse


DEFAULT_PROVIDER = "gemini"
VALID_THINKING_LEVELS: Tuple[str, ...] = ("off", "minimal", "low", "high", "default")


@dataclass(frozen=True)
class ProviderSpec:
    id: str
    label: str
    protocol: str  # "gemini" or "openai"
    base_url: str
    default_models: Tuple[str, ...]
    default_rpm: int
    env_key: str
    key_hint: str
    thinking_style: str  # "gemini", "deepseek", "openai_reasoning", "none"
    docs_hint: str


PROVIDERS: Dict[str, ProviderSpec] = {
    "gemini": ProviderSpec(
        id="gemini",
        label="Google Gemini",
        protocol="gemini",
        base_url="https://generativelanguage.googleapis.com/v1beta",
        default_models=(
            "gemini-4-helium",
            "gemini-4-hydrogen",
            "gemini-3.8-flash",
            "gemini-3.7-flash",
            "gemini-3.6-flash",
            "gemini-3.5-flash",
            "gemini-3.5-flash-lite",
            "gemini-3.1-flash-lite",
        ),
        default_rpm=5,
        env_key="GEMINI_API_KEYS",
        key_hint="AIza...",
        thinking_style="gemini",
        docs_hint="aistudio.google.com",
    ),
    "deepseek": ProviderSpec(
        id="deepseek",
        label="DeepSeek",
        protocol="openai",
        base_url="https://api.deepseek.com/v1/chat/completions",
        default_models=(
            "deepseek-flash",
            "deepseek-v4-pro",
        ),
        default_rpm=60,
        env_key="DEEPSEEK_API_KEYS",
        key_hint="sk-...",
        thinking_style="deepseek",
        docs_hint="platform.deepseek.com",
    ),
    "openrouter": ProviderSpec(
        id="openrouter",
        label="OpenRouter",
        protocol="openai",
        base_url="https://openrouter.ai/api/v1/chat/completions",
        default_models=(
            "deepseek/deepseek-chat",
            "qwen/qwen3-235b-a22b",
            "google/gemini-2.5-flash",
        ),
        default_rpm=30,
        env_key="OPENROUTER_API_KEYS",
        key_hint="sk-or-...",
        thinking_style="openai_reasoning",
        docs_hint="openrouter.ai",
    ),
    "openai": ProviderSpec(
        id="openai",
        label="OpenAI",
        protocol="openai",
        base_url="https://api.openai.com/v1/chat/completions",
        default_models=(
            "gpt-4.1-mini",
            "gpt-4.1",
            "gpt-4o-mini",
        ),
        default_rpm=30,
        env_key="OPENAI_API_KEYS",
        key_hint="sk-...",
        thinking_style="openai_reasoning",
        docs_hint="platform.openai.com",
    ),
    "groq": ProviderSpec(
        id="groq",
        label="Groq",
        protocol="openai",
        base_url="https://api.groq.com/openai/v1/chat/completions",
        default_models=(
            "qwen/qwen3-32b",
            "openai/gpt-oss-120b",
            "llama-3.3-70b-versatile",
        ),
        default_rpm=10,
        env_key="GROQ_API_KEYS",
        key_hint="gsk_...",
        thinking_style="none",
        docs_hint="console.groq.com",
    ),
    "cerebras": ProviderSpec(
        id="cerebras",
        label="Cerebras",
        protocol="openai",
        base_url="https://api.cerebras.ai/v1/chat/completions",
        default_models=(
            "qwen-3-235b-a22b",
            "gpt-oss-120b",
            "llama-3.3-70b",
        ),
        default_rpm=30,
        env_key="CEREBRAS_API_KEYS",
        key_hint="csk-...",
        thinking_style="none",
        docs_hint="cloud.cerebras.ai",
    ),
    "custom": ProviderSpec(
        id="custom",
        label="Özel (OpenAI Uyumlu)",
        protocol="openai",
        base_url="",
        default_models=("custom-model",),
        default_rpm=30,
        env_key="CUSTOM_API_KEYS",
        key_hint="sk-...",
        thinking_style="none",
        docs_hint="Özel OpenAI-uyumlu sunucu URL'si",
    ),
}

PROVIDER_ORDER: Tuple[str, ...] = (
    "gemini",
    "deepseek",
    "openrouter",
    "openai",
    "groq",
    "cerebras",
    "custom",
)


def normalize_provider_id(provider: Optional[str]) -> str:
    norm = str(provider or DEFAULT_PROVIDER).strip().lower()
    return norm if norm in PROVIDERS else DEFAULT_PROVIDER


def get_provider_spec(provider: Optional[str]) -> ProviderSpec:
    return PROVIDERS[normalize_provider_id(provider)]


def normalize_thinking_level(level: Optional[str], default: str = "low") -> str:
    norm = str(level or default).strip().lower()
    if norm in VALID_THINKING_LEVELS:
        return norm
    if norm in ("disabled", "none"):
        return "off"
    if norm in ("medium", "xhigh", "max"):
        return "high"
    return default


def resolve_chat_completions_url(provider: Optional[str], custom_base_url: str = "") -> str:
    spec = get_provider_spec(provider)
    if spec.id != "custom":
        return spec.base_url
    raw = str(custom_base_url or "").strip().rstrip("/")
    if not raw:
        return ""
    parsed = urlparse(raw)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return ""
    if raw.endswith("/chat/completions"):
        return raw
    if raw.endswith("/v1"):
        return f"{raw}/chat/completions"
    return f"{raw}/v1/chat/completions"


def is_valid_custom_base_url(value: str) -> bool:
    raw = str(value or "").strip()
    if not raw:
        return True
    parsed = urlparse(raw)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def provider_options_payload() -> List[Dict[str, object]]:
    return [
        {
            "id": PROVIDERS[pid].id,
            "label": PROVIDERS[pid].label,
            "protocol": PROVIDERS[pid].protocol,
            "default_models": list(PROVIDERS[pid].default_models),
            "default_rpm": PROVIDERS[pid].default_rpm,
            "key_hint": PROVIDERS[pid].key_hint,
            "docs_hint": PROVIDERS[pid].docs_hint,
            "supports_thinking": PROVIDERS[pid].thinking_style != "none",
        }
        for pid in PROVIDER_ORDER
    ]
