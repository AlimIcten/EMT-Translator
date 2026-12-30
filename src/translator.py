"""
EMT Translator - Gemini Çeviri Motoru
Asenkron paralel işlem, dinamik model rotasyonu (Multi-Model Fallback),
urllib tabanlı sıfır-bağımlılıklı HTTP istemcisi, tüm kaynaklarda (WCT + Syosetu)
terim sözlüğü bağlamı ve 4 Katmanlı Kendi Kendine Öğrenen Sözlük (Self-Learning) içerir.
"""

import asyncio
import json
import re
import time
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass
from threading import Event
from typing import Any, Any as APIKeyConfig, Callable, Dict, List, Optional, Set, Tuple

from .api_manager import APIKeyManager
from .config import Config, get_config
from .cancellation import combine_cancellation
from .exceptions import (
    AllKeysExhaustedError,
    APIBudgetError,
    APIHTTPError,
    APIPairUnavailableError,
    APITransportError,
    EmptyResponseError,
    ModelCooldownError,
    RateLimitError,
    TranslationCancelledError,
    TranslationError,
)
from .glossary import (
    AUTO_STOPWORDS_EN,
    AUTO_STOPWORDS_JP,
    Glossary,
    get_glossary,
    is_valid_glossary_term,
)
from .logger import get_logger
from .rate_limiter import RateLimiter, get_rate_limiter
from .scraper import format_fixed_turkish_title, strip_raw_title_prefix
from .character_voices import (
    build_character_relation_context,
    build_character_voice_context,
    extract_mentioned_character_names,
)
from .gemini_client import (GeminiClient, post_json_sync as _post_json_sync,
                            extract_text, response_tokens, parse_numbered_response, retry_delay)
from .translation_qa import (
    find_translation_issue,
    normalize_turkish_punctuation,
    sanitize_short_english_leaks,
    strip_prompt_artifacts,
    verify_polished_line,
)

logger = get_logger()


MAX_CONSECUTIVE_TRANSPORT_ERRORS = 4


def _is_overload(exc) -> bool:
    return isinstance(exc, APIHTTPError) and 500 <= exc.status_code < 600


def _overload_switch_delay(exc, delay: float) -> float:
    """5xx'te model zaten cooldown'da; sıradaki modele uzun bekleme olmadan geç.

    Tüm modeller beklemedeyse ``get_next_async`` en yakın cooldown bitimini bekler.
    """
    if _is_overload(exc):
        return min(delay, 1.0)
    return delay

_CJK_CHAR_RE = re.compile(r"[぀-ゟ゠-ヿ㐀-䶿一-鿿]")
_VOCAL_TOKEN_RE = re.compile(
    r"(?:[aeiou]{2,}|[ah]{2,}|[oh]{2,}|[uh]{2,}|[hmn]{2,}|[um]{2,}|"
    r"[aeiou]*[gk]h+|r(?:ae+|a+|e+|i+|u+)[gk]h+|e{2,}m+|"
    r"ugh|huh|ngh|guh|tch|pff+t|gr+r*)", re.IGNORECASE
)


def has_untranslated_cjk(text: str) -> bool:
    """Metin içinde çevrilmemiş Japonca (Hiragana, Katakana, Kanji) karakter olup olmadığını denetler."""
    if not text:
        return False
    return bool(_CJK_CHAR_RE.search(text))


_ELONGATED_CRY_RE = re.compile(r"(.)\1{2,}", re.IGNORECASE)


def _is_nonlexical_dialogue(text: str) -> bool:
    """Names and elongated cries are not English prose that needs retranslation."""
    dialogue = re.fullmatch(r"[^:\n]{1,80}:\s*\[(.*)\]", text.strip(), re.DOTALL)
    if dialogue is None:
        return False
    words = re.findall(r"[^\W\d_]+", dialogue.group(1))
    return all(_VOCAL_TOKEN_RE.fullmatch(word) or _ELONGATED_CRY_RE.search(word) for word in words)


SEPARATOR_PATTERN = re.compile(r"^[\s\*\-\—\―\=\~\+\_◊◆◇□■●○△▽※✦✧★☆]+$")


def is_separator_paragraph(text: str) -> bool:
    """Metnin yalnız sahne ayırıcı sembollerden oluşup oluşmadığını kontrol eder."""
    cleaned = (text or "").strip()
    return bool(cleaned and SEPARATOR_PATTERN.match(cleaned))


def is_untranslated_output(orig_text: str, trans_text: str, source_type: str) -> bool:
    """Çeviri çıktısının boş, Japonca kalmış veya İngilizce kaynakla birebir aynı olup olmadığını denetler."""
    t_clean = (trans_text or "").strip()
    if not t_clean:
        return True
    # Çıktıda Japonca karakter varsa kesinlikle çevrilmemiştir
    if has_untranslated_cjk(t_clean):
        return True
    # WCT (İngilizce) kaynağında 25 karakterden uzun bir cümle birebir aynı kaldıysa çevrilmemiştir
    o_clean = (orig_text or "").strip()
    if (source_type == "wct" and len(o_clean) > 25 and t_clean.lower() == o_clean.lower()
            and not _is_nonlexical_dialogue(o_clean) and not is_separator_paragraph(o_clean)):
        return True
    return False



@dataclass
class TranslationResult:
    """Tek bir paragraf veya metin biriminin çeviri sonucu."""
    original: str
    translated: str
    tokens_used: int = 0
    duration: float = 0.0
    model_used: str = ""


AUTO_GLOSSARY_SYSTEM_PROMPT = """Sen "Re:Zero kara Hajimeru Isekai Seikatsu" çeviri projesinin Baş Terminoloji Denetçisisin.
Sana bir bölümde birden fazla kez geçmiş olan potansiyel özel isim/terim adayları ("candidates") ve her aday için bölümden örnek bağlam satırları verilecek.

GÖREVİN:
Aday listesinden YALNIZCA bağlamdan %100 kesinleşen gerçek Re:Zero özel karakter isimlerini, ülke/şehir/mekan adlarını, büyü/otorite/ilahi koruma adlarını veya seriye özgü resmi unvan/kurum adlarını seçip Türkçe karşılıklarını döndürmektir.

KESİN RET KURALLARI (Bunları ASLA dahil etme — şüphen varsa atla):
1. Sıradan günlük kelimeleri, meslekleri, fiilleri, sıfatları, zamirleri, deyimleri veya metaforik ifadeleri (『...』 içinde geçse bile: örn. "割り物", "無音", "迷子", "決壊", "花嫁", "支持者", "反逆者", "Magic", "Sword", "General", "強い", "お前") ASLA alma.
2. Cümleleri, diyalog parçalarını, bölüm başlığı kalıplarını veya ünlemleri ASLA alma.
3. Bağlam yetersizse veya kelimenin sözlük anlamı ile serideki özel anlamı arasında en ufak belirsizlik varsa ASLA alma.
4. Karakter özel isimlerini Türkçeleştirme (Örn: "Halibel" -> "Halibel", "ハリベル" -> "Halibel").
5. Unvan, kurum ve yetenekleri Re:Zero Türkçe terminolojisine uygun çevir:
   - "陽剣" / "Yang Sword" -> "Yang Kılıcı"
   - "...の加護" / "Divine Protection of ..." -> "... İlahi Koruması"
   - "...の権能" / "Authority of ..." -> "... Otoritesi"
   - "神将" / "Divine General" -> "İlahi General"
   - "虚飾" / "Vainglory" -> "Kibirbazlık", "傲慢" / "Pride" -> "Kibir", "暴食" / "Gluttony" -> "Oburluk"

Çıktın YALNIZCA geçerli bir JSON nesnesi olmalıdır:
{"terms": [{"src": "...", "tr": "...", "category": "character|location|ability|title", "confidence": "high|medium|low"}]}
Yalnızca kesin emin olduklarını "confidence": "high" ile döndür. Uygun gerçek bir özel isim/terim yoksa {"terms": []} döndür."""


class GeminiTranslator:
    """Gemini API tabanlı, çoklu model rotasyonlu çevirmen."""

    SYSTEM_INSTRUCTION_JP = """Sen "Re:Zero kara Hajimeru Isekai Seikatsu" web romanını Japoncadan Türkçeye çeviren profesyonel bir edebiyat çevirmenisin.

KURALLAR:
1. Metni akıcı, doğal ve edebi bir Türkçeye çevir; kelimesi kelimesine mekanik çeviriden ve gereksiz zamir/özne tekrarından ("O, onun...") kaçın. Japonca tırnak (「」/『』), köşeli ayraç (《》/«») veya çift çizgi (――) bırakma, standart Türkçe noktalama ("...", —) kullan. Orijinal metinde özellikle İngilizce yazılmamış kısımlarda İngilizce kalıp ("That's right" vb.) bırakma.
2. Metindeki *...* italik vurgu/iç monolog işaretlerini ve varsa 漢字（furigana） çift anlam ipuçlarını doğal Türkçe karşılığıyla koru.
3. <<...>> işaretleri içindeki özel terimleri koru, işaretleri kaldırarak cümleye doğal biçimde yerleştir.
4. Yalnızca özel karakter isimlerine eklenen saygı/hitap eklerini (-sama, -san, -kun, -chan, -tan, -dono, -sensei) isme bitişik olarak koru (Örn: Emilia-tan, Subaru-kun); normal kelimelere, unvanlara veya fiillere kesinlikle saygı eki ekleme.
5. Japonca özel zamirleri veya deyimleri "yani..." diye açıklayarak uzatma; karakterin tavrına uygun kısa, vurucu ve doğal Türkçe karşılık kullan.
6. Düşünme adımı açıksa önce gizli özneyi, konuşmacının tonunu ve deyim karşılığını kısaca tart; ardından yalnız nihai çeviriyi yaz.
7. Sana gönderilen numaralı "[1] ...", "[2] ..." satır formatını birebir koruyarak sadece çeviriyi döndür; "(Konuşan: ...)" gibi yardımcı etiketleri çıktıya yazma, fazladan açıklama ekleme.

ÖRNEK:
[1] 彼はゆっくりと息を吐き、その場に崩れ落ちた。
-> [1] Yavaşça nefesini bırakıp olduğu yere yığıldı.
[2] 「まったく、仕方ない奴だ」
-> [2] "Gerçekten de, iflah olmaz bir adamsın." """

    SYSTEM_INSTRUCTION_EN = """Sen "Re:Zero kara Hajimeru Isekai Seikatsu" web romanını İngilizceden (Witch Cult Translations) Türkçeye çeviren profesyonel bir edebiyat çevirmenisin.

KURALLAR:
1. Metni akıcı, doğal ve edebi bir Türkçeye çevir; kelimesi kelimesine mekanik çeviriden ve gereksiz zamir/özne tekrarından ("O, onun...") kaçın. Çevrilmemiş İngilizce kalıp ("That's right" vb.) bırakma, standart Türkçe noktalama ("...", —) kullan.
2. Metindeki *...* italik iç monolog/vurgu işaretlerini ve WCT "İsim: [...]" diyalog yapısını koru.
3. Özel karakter isimlerini ve varsa saygı eklerini (-sama, -san, -kun, -chan, -tan, -dono, -sensei) olduğu gibi koru.
4. Düşünme adımı açıksa önce özneyi, konuşmacının tonunu ve deyim karşılığını kısaca tart; ardından yalnız nihai çeviriyi yaz.
5. Sana gönderilen numaralı "[1] ...", "[2] ..." satır formatını birebir koruyarak sadece çeviriyi döndür; "(Konuşan: ...)" gibi yardımcı etiketleri çıktıya yazma, fazladan açıklama ekleme.

ÖRNEK:
[1] He let out a long breath, his knees finally giving out beneath him.
-> [1] Uzun bir nefes verdi; dizleri sonunda ağırlığını taşıyamayıp çözüldü.
[2] *No... that can't be right.*
-> [2] *Hayır... böyle olmamalı.*"""

    POLISH_SYSTEM_INSTRUCTION = """Sen "Re:Zero kara Hajimeru Isekai Seikatsu" Türkçe roman çevirisinin sadık baş editörüsün.
Görevin verilen her satır için KAYNAK ile TASLAK çeviriyi karşılaştırıp YALNIZCA şu somut kusurları düzeltmektir:
1. İmla, noktalama ve *...* italik tutarsızlıkları.
2. Çeviri hatası, eksik/yanlış anlam, yanlış zamir/özne veya sözlük sapması.
3. Yabancı dil kalıntısı (çevrilmemiş İngilizce/Japonca).
4. Belirgin çeviri kokusu, aşırı devriklik, gereksiz "O, onun..." tekrarı veya karakter sesine aykırı ton.

KESİN SADAKAT KURALLARI:
- Anlam ekleme, olay/duygu değiştirme, cümle çıkarma veya özetleme yapma.
- Satır zaten doğru ve doğal ise BİREBİR aynı bırak.
- Çıktıda yalnızca "[numara] nihai Türkçe satır" biçimini kullan; "TASLAK:", "KAYNAK:", "DÜZELTME:" veya "(Konuşan: ...)" etiketi yazma."""

    SEPARATOR_PATTERN = SEPARATOR_PATTERN
    DEFAULT_THINKING_LEVEL = "low"
    DEFAULT_CHUNK_SIZE = 28
    DEFAULT_BATCH_CHARS = 8500

    @staticmethod
    def _normalize_thinking_level(level: Optional[str]) -> str:
        from .ai_providers import normalize_thinking_level
        return normalize_thinking_level(level, default="low")

    @classmethod
    def _thinking_config(cls, level: Optional[str]) -> Optional[Dict[str, Any]]:
        norm = cls._normalize_thinking_level(level)
        if norm == "off":
            return {"thinkingLevel": "OFF", "thinkingBudget": 0}
        if norm == "minimal":
            return {"thinkingLevel": "MINIMAL"}
        if norm == "low":
            return {"thinkingLevel": "LOW"}
        if norm == "high":
            return {"thinkingLevel": "HIGH"}
        return None

    def __init__(
        self,
        api_manager: APIKeyManager,
        rate_limiter: RateLimiter,
        glossary: Optional[Glossary] = None,
        *, log=None, post=None, cancel_event=None,
        smart_api_manager: Optional[APIKeyManager] = None,
        thinking_level: str = DEFAULT_THINKING_LEVEL,
        default_chunk_size: int = DEFAULT_CHUNK_SIZE,
        default_batch_chars: int = DEFAULT_BATCH_CHARS,
    ):
        self.logger = logger if log is None else log
        self.default_cancel_event = cancel_event
        self.api_manager = api_manager
        self.smart_api_manager = smart_api_manager
        self.rate_limiter = rate_limiter
        self.glossary = glossary
        self.thinking_level = self._normalize_thinking_level(thinking_level)
        self.default_chunk_size = max(6, min(45, int(default_chunk_size or self.DEFAULT_CHUNK_SIZE)))
        self.default_batch_chars = max(1500, min(14000, int(default_batch_chars or self.DEFAULT_BATCH_CHARS)))
        is_gemini = (getattr(api_manager, "provider", "gemini") or "gemini") == "gemini"
        self._post_fn = post if post is not None else (lambda *a, **kw: _post_json_sync(*a, **kw))
        client_post = post if (post is not None or not is_gemini) else self._post_fn
        self.client = GeminiClient(api_manager, rate_limiter, post=client_post)
        smart_is_gemini = (getattr(smart_api_manager, "provider", "gemini") or "gemini") == "gemini" if smart_api_manager is not None else True
        smart_post = post if (post is not None or not smart_is_gemini) else self._post_fn
        self._smart_client = (
            GeminiClient(smart_api_manager, rate_limiter, post=smart_post)
            if smart_api_manager is not None
            else None
        )
        self.last_title_model: str = ""
        self.last_chapter_summary: str = ""
        self.last_chapter_relations: List[str] = []
        self._last_chunk_had_qa_retry: bool = False
        self.status_callback: Optional[Callable[[str], None]] = None

    def _smart_pair_and_client(self):
        if self.smart_api_manager is not None and self._smart_client is not None:
            return self.smart_api_manager, self._smart_client
        return self.api_manager, self.client

    def _notify(self, message: str):
        self.logger.info(message)
        if self.status_callback:
            try:
                self.status_callback(message)
            except Exception:
                self.logger.exception("Translator status callback başarısız oldu")

    def _is_separator(self, text: str) -> bool:
        stripped = text.strip()
        if not stripped:
            return True
        return bool(self.SEPARATOR_PATTERN.match(stripped))

    def _build_system_instruction(self, source_type: str, context_text: str = "") -> str:
        """Keep systemInstruction 100% static so provider prefix/prompt caching hits on every chunk."""
        del context_text  # dynamic context lives in the user prompt block
        return self.SYSTEM_INSTRUCTION_EN if source_type == "wct" else self.SYSTEM_INSTRUCTION_JP

    def _build_dynamic_context_block(
        self,
        raw_joined: str,
        source_type: str,
        *,
        exclude_terms: Optional[Set[str]] = None,
        fallback_character_names: Optional[List[str]] = None,
        previous_chapter_summary: str = "",
        previous_context: Optional[List[str]] = None,
        include_speaker_hint_rule: bool = False,
    ) -> str:
        """Build per-chunk dynamic glossary, character voice, relation, and rolling context header."""
        sections: List[str] = []
        if self.glossary:
            dyn_max_terms = max(30, min(60, len(raw_joined) // 90))
            compact = self.glossary.get_compact_context(
                raw_joined,
                max_terms=dyn_max_terms,
                exclude_terms=exclude_terms,
            )
            if compact:
                sections.append(compact)

        mentioned_names = extract_mentioned_character_names(raw_joined, max_characters=8)
        voice_ctx = build_character_voice_context(
            raw_joined,
            max_characters=8,
            fallback_names=fallback_character_names,
        )
        if voice_ctx:
            sections.append(voice_ctx)

        combined_names = list(dict.fromkeys(list(mentioned_names) + list(fallback_character_names or ())))
        rel_ctx = build_character_relation_context(combined_names, max_pairs=6)
        if rel_ctx:
            sections.append(rel_ctx)

        if previous_chapter_summary and previous_chapter_summary.strip():
            sections.append(
                "ÖNCEKİ BÖLÜM ÖZETİ (ÇEVİRME; yalnızca olay ve hitap sürekliliği için oku):\n"
                + previous_chapter_summary.strip()[:650]
            )

        if previous_context:
            trimmed_ctx = [line.strip()[:350] for line in previous_context[-4:] if line and line.strip()]
            if trimmed_ctx:
                sections.append(
                    "REFERANS BAĞLAM (BUNU ÇEVİRME; yalnızca sahne devamlılığı, özne ve hitap tutarlılığı için oku):\n"
                    + "\n".join(f"> {line}" for line in trimmed_ctx)
                )

        if include_speaker_hint_rule:
            sections.append(
                "KONUŞMACI İPUCU: '(Konuşan: İsim)' ön eki yalnız konuşma tonu, özne ve hitap içindir; çıktıya yazma."
            )

        return ("\n\n".join(sections) + "\n\n") if sections else ""

    @staticmethod
    def _build_qa_retry_hint(qa_issues: Set[str]) -> str:
        hints: List[str] = []
        if "partial_english_leak" in qa_issues:
            hints.append("orijinalde olmayan İngilizce ifade ('That's right' vb.) bırakma")
        if "untranslated_cjk" in qa_issues:
            hints.append("hiç Japonca karakter (Hiragana/Katakana/Kanji) bırakma")
        if "truncated_or_summarized" in qa_issues:
            hints.append("hiçbir cümleyi özetleme veya atlama; paragrafı eksiksiz çevir")
        if "excessive_expansion_or_repetition" in qa_issues:
            hints.append("gereksiz tekrar veya uydurma ekleme yapmadan yalnız kaynak cümleyi çevir")
        if "glossary_mismatch" in qa_issues:
            hints.append("[Terimler: ...] ve <<...>> özel isim karşılıklarını aynen koru")
        if "wct_dialogue_format_broken" in qa_issues:
            hints.append("WCT 'İsim: [...]' diyalog biçimini ve tırnak/ayraçları koru")
        if not hints:
            return ""
        return "ÖNEMLİ DÜZELTME: Önceki denemede sorun tespit edildi — " + "; ".join(hints) + ".\n\n"

    @staticmethod
    def _is_dialogue_line(text: str) -> bool:
        s = (text or "").strip()
        if not s:
            return False
        if s[0] in ('"', '“', '「', '『', '«', '—', '―'):
            return True
        return bool(re.match(r"^[^:\n]{1,50}:\s*\[", s))

    def _build_smart_chunks(
        self,
        paragraphs: List[str],
        chunk_size: int = 12,
        max_chars: int = 2800,
    ) -> Tuple[List[List[Tuple[int, str]]], List[Tuple[int, TranslationResult]]]:
        """Split paragraphs into chunks respecting scene separators and dialogue boundaries."""
        separator_items: List[Tuple[int, TranslationResult]] = []
        # Group non-separator runs separated by explicit scene breaks (* * *).
        segments: List[List[Tuple[int, str]]] = []
        current_seg: List[Tuple[int, str]] = []
        for idx, p in enumerate(paragraphs):
            if self._is_separator(p):
                separator_items.append((
                    idx,
                    TranslationResult(
                        original=p,
                        translated=p,
                        tokens_used=0,
                        duration=0.0,
                        model_used="none",
                    ),
                ))
                if current_seg:
                    segments.append(current_seg)
                    current_seg = []
            else:
                current_seg.append((idx, p))
        if current_seg:
            segments.append(current_seg)

        soft_min = max(4, chunk_size - 2)
        soft_max = max(chunk_size, chunk_size + 2)
        chunks: List[List[Tuple[int, str]]] = []

        for seg in segments:
            current_chunk: List[Tuple[int, str]] = []
            current_chars = 0
            for pos, item in enumerate(seg):
                p_len = len(item[1])
                would_exceed_chars = bool(current_chunk) and (current_chars + p_len > max_chars)
                reached_target = len(current_chunk) >= chunk_size
                reached_hard = len(current_chunk) >= soft_max
                if current_chunk and (would_exceed_chars or reached_hard):
                    chunks.append(current_chunk)
                    current_chunk = []
                    current_chars = 0
                elif current_chunk and reached_target:
                    # Avoid splitting mid-dialogue if the next line continues dialogue.
                    prev_is_dlg = self._is_dialogue_line(current_chunk[-1][1])
                    curr_is_dlg = self._is_dialogue_line(item[1])
                    if not (prev_is_dlg and curr_is_dlg):
                        chunks.append(current_chunk)
                        current_chunk = []
                        current_chars = 0
                elif len(current_chunk) >= soft_min:
                    # Prefer ending chunk cleanly right after a dialogue block finishes.
                    prev_is_dlg = self._is_dialogue_line(current_chunk[-1][1])
                    curr_is_dlg = self._is_dialogue_line(item[1])
                    if prev_is_dlg and not curr_is_dlg and current_chars >= int(max_chars * 0.65):
                        chunks.append(current_chunk)
                        current_chunk = []
                        current_chars = 0
                current_chunk.append(item)
                current_chars += p_len
            if current_chunk:
                chunks.append(current_chunk)

        return chunks, separator_items

    def _overload_budget(self) -> int:
        """5xx için ayrı deneme payı: her farklı model artan cooldown ile ~5 tur."""
        models = {c.model_name for c in self.api_manager.model_configs}
        return max(12, len(models) * 5)

    async def _sleep_Responsive(self, delay: float, cancel_event: Optional[Event] = None):
        end_time = time.monotonic() + max(0.0, delay)
        while True:
            if cancel_event and cancel_event.is_set():
                raise TranslationCancelledError(message="Çeviri bekleme sırasında durduruldu")
            remaining = end_time - time.monotonic()
            if remaining <= 0:
                return
            await asyncio.sleep(min(0.25, remaining))

    async def _call_gemini(
        self,
        prompt: str,
        system_instruction: str,
        key_config: APIKeyConfig,
        temperature: float = 0.3,
        cancel_event: Optional[Event] = None,
        *,
        client: Optional[GeminiClient] = None,
        max_output_tokens: Optional[int] = None,
        timeout: float = 90.0,
        thinking_level_override: Optional[str] = None,
    ) -> Tuple[str, int]:
        """Gemini REST API'sine urllib üzerinden tüm modellerle %100 uyumlu asenkron istek gönderir."""
        cancel_event = combine_cancellation(self.default_cancel_event, cancel_event)
        if cancel_event and cancel_event.is_set():
            raise TranslationCancelledError(message="Çeviri API çağrısı öncesinde durduruldu")

        out_tokens = (
            int(max_output_tokens)
            if max_output_tokens is not None
            else (16384 if self.default_batch_chars >= 4000 else 8192)
        )
        gen_cfg: Dict[str, Any] = {
            "temperature": temperature,
            "maxOutputTokens": out_tokens,
        }
        effective_thinking = self.thinking_level if thinking_level_override is None else thinking_level_override
        thinking_cfg = self._thinking_config(effective_thinking)
        if thinking_cfg is not None:
            gen_cfg["thinkingConfig"] = thinking_cfg

        safety = [
            {"category": "HARM_CATEGORY_HARASSMENT", "threshold": "BLOCK_NONE"},
            {"category": "HARM_CATEGORY_HATE_SPEECH", "threshold": "BLOCK_NONE"},
            {"category": "HARM_CATEGORY_SEXUALLY_EXPLICIT", "threshold": "BLOCK_NONE"},
            {"category": "HARM_CATEGORY_DANGEROUS_CONTENT", "threshold": "BLOCK_NONE"},
        ]
        payload = {
            "systemInstruction": {"parts": [{"text": system_instruction}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": gen_cfg,
            "safetySettings": safety,
        }

        fallback_payload = {
            "contents": [{"role": "user", "parts": [
                {"text": f"{system_instruction}\n\n---\n\n{prompt}"}]}],
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max(out_tokens, 2048),
            },
            "safetySettings": safety,
        }
        active_client = self.client if client is None else client
        data = await active_client.generate(
            key_config, payload, cancel_event=cancel_event,
            timeout=timeout, fallback_payload=fallback_payload)
        return extract_text(data), response_tokens(data) or 0

    async def translate_title(
        self,
        title: str,
        source_type: str = "syosetu",
        cancel_event: Optional[Event] = None,
        chapter_key: str = "",
        is_arc_title: bool = False,
        max_cooldown_wait: float = 45.0,
    ) -> str:
        """
        Bölüm veya Arc başlığını tek satır olarak çevirir.
        - Asla '[1]' öneki bırakmaz.
        - 'Bölüm 10.27' gibi bozuk numaralandırmaları önlemek için sadece saf başlığı çevirip
          ardından 'Bölüm X: <Başlık>' sabit şablonuna oturtur.
        """
        cancel_event = combine_cancellation(self.default_cancel_event, cancel_event)
        if not title or self._is_separator(title):
            return title

        core_text = title.strip() if is_arc_title else strip_raw_title_prefix(title)
        if not core_text:
            return format_fixed_turkish_title(chapter_key, "") if chapter_key else title

        preprocessed = (
            self.glossary.pre_process(core_text, safe_only=True)
            if (self.glossary and source_type == "syosetu")
            else core_text
        )
        prompt = (
            "Aşağıdaki başlığı yazım hatasız, doğal ve edebi bir Türkçeye çevir. "
            "Sadece aşağıdaki başlığı Türkçeye çevir, başına kesinlikle [1] gibi numara veya açıklama yazma; "
            "Japonca tırnak (『』/「」) bırakma, varsa lakapları standart Türkçe tırnak (\"...\") içinde yaz:\n"
            f"{preprocessed}"
        )
        # Başlık çevirisinde '[1] ... numaralı formatı koru' kuralı OLMAMALI!
        sys_inst = (
            "Sen 'Re:Zero kara Hajimeru Isekai Seikatsu' web romanını Türkçeye çeviren "
            "profesyonel bir edebiyat çevirmenisin. Sana verilen başlığı tek satır olarak, "
            "başına [1] gibi satır numarası koymadan doğrudan Türkçeye çevir."
        )
        if self.glossary:
            compact = self.glossary.get_compact_context(core_text)
            if compact:
                sys_inst = f"{sys_inst}" + chr(10) + chr(10) + f"{compact}"

        title_mgr, title_client = self._smart_pair_and_client()
        max_attempts = max(6, max(len(title_mgr.model_configs), len(title_mgr.keys) * 2))
        overload_budget = max(6, len({c.model_name for c in title_mgr.model_configs}) * 2)
        title_thinking = "off" if self.thinking_level == "off" else "minimal"
        overloads = 0
        consecutive_transport_errors = 0
        last_error = None
        failed_models = set()
        attempt = 0
        while attempt < max_attempts:
            if cancel_event and cancel_event.is_set():
                raise TranslationCancelledError(message="Başlık çevirisi durduruldu")
            try:
                key_cfg = await title_mgr.get_next_async(
                    is_fallback=(attempt > 0), cancel_event=cancel_event,
                    exclude_models=failed_models, max_total_wait=max_cooldown_wait,
                )
            except AllKeysExhaustedError:
                if title_mgr is not self.api_manager and title_mgr.shared_quota_suspected:
                    self.api_manager.shared_quota_suspected = True
                raise
            except ModelCooldownError as exc:
                last_error = exc
                wait_kind = "hız sınırı beklemesinde" if getattr(exc, "category", "") == "rpm_limit" else "yoğunluk beklemesinde"
                self.logger.warning(
                    "Başlık çevirisi için tüm zeki modeller %s (%.0fs); deneme sonlandırılıyor.",
                    wait_kind,
                    exc.retry_after,
                )
                break
            if key_cfg.model_name in failed_models:
                failed_models.clear()
            delay = retry_delay(attempt)
            try:
                translated, _ = await self._call_gemini(
                    prompt,
                    sys_inst,
                    key_cfg,
                    temperature=0.2,
                    cancel_event=cancel_event,
                    client=title_client,
                    max_output_tokens=512,
                    timeout=30.0,
                    thinking_level_override=title_thinking,
                )
                consecutive_transport_errors = 0
                self.rate_limiter.report_success()
                clean_title = translated.splitlines()[0].strip()
                clean_title = re.sub(r"^\s*\[\d+\]\s*", "", clean_title)
                if self.glossary:
                    clean_title = self.glossary.post_process(clean_title)
                clean_title = normalize_turkish_punctuation(clean_title).strip()
                clean_title = strip_raw_title_prefix(clean_title) or clean_title.strip('"\'“”『』「」').strip()
                if is_untranslated_output(core_text, clean_title, source_type):
                    raise EmptyResponseError(message="Başlık boş veya çevrilmeden döndü")
                self.last_title_model = key_cfg.model_name
                if not is_arc_title and chapter_key:
                    return format_fixed_turkish_title(chapter_key, clean_title)
                return clean_title
            except RateLimitError as exc:
                consecutive_transport_errors = 0
                last_error = exc
                if key_cfg._cooldown_until <= time.monotonic():
                    title_mgr.mark_rate_limited(key_cfg, cooldown=max(60.0, exc.retry_after))
                if title_mgr.has_immediately_ready_pair():
                    self._notify(f"Kota (429): {key_cfg.model_name} -> Sıradaki anahtar/modele hızlı geçiş...")
                    delay = 0.25
                else:
                    wait_s = self.rate_limiter.report_rate_limit_error()
                    self._notify(f"Kota (429): {key_cfg.model_name} -> Yedek modele geçiliyor ({wait_s:.0f}s)...")
                    delay = min(wait_s, 3.0)
            except (TranslationCancelledError, APIBudgetError):
                raise
            except APIPairUnavailableError as exc:
                last_error = exc
                delay = min(delay, 0.25)
            except TranslationError as e:
                last_error = e
                self._notify(f"API Uyarısı ({key_cfg.model_name}): {e.message[:110]}")
                delay = _overload_switch_delay(e, delay)
                if isinstance(e, APITransportError):
                    consecutive_transport_errors += 1
                    failed_models.add(key_cfg.model_name)
                    if consecutive_transport_errors >= MAX_CONSECUTIVE_TRANSPORT_ERRORS:
                        raise APITransportError(timed_out=e.timed_out)
                else:
                    consecutive_transport_errors = 0
                if _is_overload(e) and overloads < overload_budget:
                    overloads += 1
                    await self._sleep_Responsive(delay, cancel_event)
                    continue
            except AllKeysExhaustedError:
                if title_mgr is not self.api_manager and title_mgr.shared_quota_suspected:
                    self.api_manager.shared_quota_suspected = True
                raise
            except Exception as e:
                consecutive_transport_errors = 0
                last_error = e
                failed_models.add(key_cfg.model_name)
                self.logger.warning(f"Başlık çeviri hatası ({key_cfg.model_name}): {e}")

            attempt += 1
            if attempt < max_attempts:
                await self._sleep_Responsive(delay, cancel_event)

        if title_mgr is not self.api_manager and title_mgr.shared_quota_suspected:
            self.api_manager.shared_quota_suspected = True
        if isinstance(last_error, ModelCooldownError):
            wait_kind = (
                "hız sınırı beklemesinde"
                if getattr(last_error, "category", "") == "rpm_limit"
                else "yoğunluk beklemesinde"
            )
            detail = f": Tüm zeki modeller {wait_kind} (~{max(1, int(round(last_error.retry_after)))}s)"
        else:
            detail = f": {last_error}" if last_error is not None else ""
        raise TranslationError('TITLE_TRANSLATION_FAILED', f'Başlık çevirisi tüm denemelerde başarısız oldu{detail}')

    async def _translate_chunk(
        self,
        indexed_paragraphs: List[Tuple[int, str]],
        source_type: str,
        cancel_event: Optional[Event] = None,
        previous_context: Optional[List[str]] = None,
        *,
        fallback_character_names: Optional[List[str]] = None,
        previous_chapter_summary: str = "",
        speaker_hints: Optional[Dict[int, str]] = None,
    ) -> List[Tuple[int, TranslationResult]]:
        """Bir grup paragrafı tek API çağrısında numaralandırarak çevirir."""
        self._last_chunk_had_qa_retry = False
        if not indexed_paragraphs:
            return []

        raw_joined = "\n".join(p for _, p in indexed_paragraphs)
        sys_inst = self._build_system_instruction(source_type)

        hint_names: List[str] = []
        used_speaker_hint = False
        prompt_lines = []
        exclude_terms: Set[str] = set()
        expected_safe_terms: List[Tuple[str, str]] = []
        if self.glossary:
            expected_safe_terms = self.glossary.extract_matched_safe_terms(raw_joined, max_terms=45)
            if source_type == "syosetu":
                # Exclude safe terms already substituted as <<...>> so compact context quota goes to remaining terms.
                exclude_terms = {src for src, _tr in expected_safe_terms}

        for local_idx, (orig_idx, text) in enumerate(indexed_paragraphs, start=1):
            processed = (
                self.glossary.pre_process(text, safe_only=True)
                if (self.glossary and source_type == "syosetu")
                else text
            )
            sp = (speaker_hints or {}).get(orig_idx, "").strip()
            if sp and sp != "???":
                used_speaker_hint = True
                if sp not in hint_names:
                    hint_names.append(sp)
                prompt_lines.append(f"[{local_idx}] (Konuşan: {sp}) {processed}")
            else:
                prompt_lines.append(f"[{local_idx}] {processed}")

        merged_fallbacks = list(dict.fromkeys(list(hint_names) + list(fallback_character_names or ())))
        context_block = self._build_dynamic_context_block(
            raw_joined,
            source_type,
            exclude_terms=exclude_terms or None,
            fallback_character_names=merged_fallbacks or None,
            previous_chapter_summary=previous_chapter_summary,
            previous_context=previous_context,
            include_speaker_hint_rule=used_speaker_hint,
        )

        header = (
            context_block
            + "Aşağıdaki numaralı satırların tamamını eksiksiz ve akıcı bir Türkçeye çevir. "
            "Çıktıda kesinlikle Japonca veya çevrilmemiş cümle bırakma; yalnızca [numara] Türkçe çeviri formatında yanıt ver:\n\n"
        )
        start_t = time.monotonic()

        max_attempts = max(8, max(len(self.api_manager.model_configs), len(self.api_manager.keys) * 2))
        overload_budget = self._overload_budget()
        overloads = 0
        consecutive_transport_errors = 0
        failed_models = set()
        last_error = None
        last_qa_issues: Set[str] = set()
        had_qa_retry = False
        accepted = {}
        accepted_models = {}
        total_tokens = 0

        attempt = 0
        while attempt < max_attempts:
            if cancel_event and cancel_event.is_set():
                raise TranslationCancelledError(message="Paragraf çevirisi durduruldu")
            key_cfg = await self.api_manager.get_next_async(
                is_fallback=(attempt > 0), cancel_event=cancel_event,
                exclude_models=failed_models,
            )
            if key_cfg.model_name in failed_models:
                failed_models.clear()
            delay = retry_delay(attempt)
            try:
                retry_hint = self._build_qa_retry_hint(last_qa_issues) if attempt > 0 else ""
                pending_lines = [line for i, line in enumerate(prompt_lines, 1) if i not in accepted]
                neighbor_block = ""
                if attempt > 0 and accepted:
                    pending_set = [i for i in range(1, len(indexed_paragraphs) + 1) if i not in accepted]
                    neighbor_rows: List[str] = []
                    added_n: Set[int] = set()
                    for p_i in pending_set:
                        for n_i in (p_i - 1, p_i + 1):
                            if n_i in accepted and n_i not in added_n:
                                added_n.add(n_i)
                                neighbor_rows.append(f"(Satır {n_i}): {accepted[n_i][:220]}")
                    if neighbor_rows:
                        neighbor_rows.sort()
                        neighbor_block = (
                            "KABUL EDİLEN KOMŞU SATIRLAR (ÇEVİRME, SADECE BAĞLAM):\n"
                            + "\n".join(neighbor_rows[:6])
                            + "\n\n"
                        )

                prompt = header + retry_hint + neighbor_block + "\n".join(pending_lines)
                retry_temp = min(0.65, 0.3 + (attempt * 0.1))
                response_text, tokens = await self._call_gemini(
                    prompt,
                    sys_inst,
                    key_cfg,
                    temperature=retry_temp,
                    cancel_event=cancel_event,
                )
                consecutive_transport_errors = 0
                self.rate_limiter.report_success()
                total_tokens += tokens

                pending_indices = [i for i in range(1, len(indexed_paragraphs) + 1) if i not in accepted]
                parsed_map = self._parse_numbered_response(
                    response_text, len(indexed_paragraphs), expected_indices=pending_indices
                )
                invalid_lines = []
                qa_issues_this_try: Set[str] = set()
                for local_idx, (_, orig_text) in enumerate(indexed_paragraphs, start=1):
                    if local_idx in accepted:
                        continue
                    cand_line = parsed_map.get(local_idx, "").strip()
                    if self.glossary and cand_line:
                        cand_line = self.glossary.post_process(cand_line)
                    if cand_line:
                        cand_line = normalize_turkish_punctuation(strip_prompt_artifacts(cand_line))
                    # Avoid infinite retries on glossary_mismatch after 2 attempts (e.g. pronoun/nickname drift).
                    line_expected = expected_safe_terms if attempt < 2 else None
                    qa_issue = find_translation_issue(
                        orig_text,
                        cand_line,
                        source_type,
                        expected_terms=line_expected,
                    )
                    if (
                        attempt >= 2
                        and qa_issue == "partial_english_leak"
                        and not is_untranslated_output(orig_text, cand_line, source_type)
                    ):
                        sanitized = sanitize_short_english_leaks(orig_text, cand_line, source_type)
                        if find_translation_issue(orig_text, sanitized, source_type) is None:
                            cand_line = sanitized
                            qa_issue = None
                    if is_untranslated_output(orig_text, cand_line, source_type) or qa_issue is not None:
                        invalid_lines.append(local_idx)
                        if qa_issue:
                            qa_issues_this_try.add(qa_issue)
                    else:
                        accepted[local_idx] = cand_line
                        accepted_models[local_idx] = key_cfg.model_name

                if invalid_lines:
                    had_qa_retry = True
                    last_qa_issues = qa_issues_this_try
                    reason_str = f", neden: {','.join(sorted(qa_issues_this_try))}" if qa_issues_this_try else ""
                    raise EmptyResponseError(
                        message=f"Çevrilmemiş/Japonca kalan veya boş satır tespit edildi ({len(invalid_lines)}/{len(indexed_paragraphs)} satır, indeks: {invalid_lines[:4]}{reason_str})"
                    )

                duration = time.monotonic() - start_t
                per_item_tokens, token_remainder = divmod(total_tokens, len(indexed_paragraphs))
                per_item_dur = duration / max(1, len(indexed_paragraphs))

                results: List[Tuple[int, TranslationResult]] = []
                for local_idx, (orig_idx, orig_text) in enumerate(indexed_paragraphs, start=1):
                    trans_line = accepted[local_idx]
                    results.append(
                        (
                            orig_idx,
                            TranslationResult(
                                original=orig_text,
                                translated=trans_line,
                                tokens_used=per_item_tokens + (local_idx <= token_remainder),
                                duration=per_item_dur,
                                model_used=accepted_models[local_idx],
                            ),
                        )
                    )
                self._last_chunk_had_qa_retry = had_qa_retry
                return results

            except RateLimitError as e:
                consecutive_transport_errors = 0
                last_error = e
                if key_cfg._cooldown_until <= time.monotonic():
                    self.api_manager.mark_rate_limited(key_cfg, cooldown=max(60.0, e.retry_after))
                if self.api_manager.has_immediately_ready_pair():
                    self._notify(
                        f"Kota sınırı ({key_cfg.model_name} / ...{key_cfg.key[-4:]}) -> "
                        f"Diğer anahtar/modele hızlı geçiş..."
                    )
                    delay = 0.25
                else:
                    wait_s = self.rate_limiter.report_rate_limit_error()
                    self._notify(
                        f"Kota sınırı ({key_cfg.model_name} / ...{key_cfg.key[-4:]}) -> "
                        f"Diğer anahtar/modele geçiliyor..."
                    )
                    delay = min(wait_s, 3.0)

            except (TranslationCancelledError, APIBudgetError):
                raise
            except APIPairUnavailableError as e:
                last_error = e
                delay = min(delay, 0.25)
            except TranslationError as e:
                last_error = e
                self._notify(f"API Uyarısı ({key_cfg.model_name}): {e.message[:110]}")
                delay = _overload_switch_delay(e, delay)
                if isinstance(e, APITransportError):
                    consecutive_transport_errors += 1
                    failed_models.add(key_cfg.model_name)
                    if consecutive_transport_errors >= MAX_CONSECUTIVE_TRANSPORT_ERRORS:
                        raise APITransportError(timed_out=e.timed_out)
                else:
                    consecutive_transport_errors = 0
                if _is_overload(e) and overloads < overload_budget:
                    # 5xx sunucu yoğunluğu ayrı ve daha uzun bir payla sınırlanır;
                    # kalite/boş yanıt deneme hakkını tüketmez.
                    overloads += 1
                    await self._sleep_Responsive(delay, cancel_event)
                    continue

            except EmptyResponseError as e:
                consecutive_transport_errors = 0
                last_error = e
                failed_models.add(key_cfg.model_name)
                self.logger.warning(f"Eksik/Boş yanıt ({key_cfg.model_name}), tekrar deneniyor: {e}")

            except AllKeysExhaustedError:
                raise

            except Exception as e:
                consecutive_transport_errors = 0
                last_error = e
                failed_models.add(key_cfg.model_name)
                self.logger.warning(f"Beklenmeyen çeviri hatası ({key_cfg.model_name}): {e}")

            attempt += 1
            if attempt < max_attempts:
                await self._sleep_Responsive(delay, cancel_event)

        raise TranslationError(
            "CHUNK_TRANSLATION_FAILED",
            f"Tüm denemelere rağmen metin grubu çevrilemedi. Son hata: {last_error}",
        )

    def _parse_numbered_response(
        self,
        response_text: str,
        expected_count: int,
        *,
        expected_indices: Optional[List[int]] = None,
    ) -> dict:
        return parse_numbered_response(response_text, expected_count, expected_indices=expected_indices)

    @staticmethod
    def _extract_context_window(paragraph: str, term: str, radius: int = 85) -> str:
        text = (paragraph or "").strip()
        if not text:
            return ""
        pos = text.find(term)
        if pos < 0:
            pos = text.lower().find(term.lower())
        if pos < 0 or len(text) <= radius * 2:
            return text[:180]
        start = max(0, pos - radius)
        end = min(len(text), pos + len(term) + radius)
        prefix = "…" if start > 0 else ""
        suffix = "…" if end < len(text) else ""
        return f"{prefix}{text[start:end].strip()}{suffix}"

    @classmethod
    def _collect_candidate_contexts(
        cls,
        candidates: List[str],
        original_paragraphs: List[str],
        translated_paragraphs: Optional[List[str]] = None,
        *,
        per_candidate: int = 2,
    ) -> Dict[str, List[str]]:
        """Her aday terim için bölümden en az 1-2 gerçek bağlam cümlesi garanti eder."""
        contexts: Dict[str, List[str]] = {}
        for cand in candidates:
            low_c = cand.lower()
            snippets: List[str] = []
            for idx, orig_p in enumerate(original_paragraphs):
                if len(snippets) >= per_candidate:
                    break
                if cand in orig_p or low_c in orig_p.lower():
                    win = cls._extract_context_window(orig_p, cand)
                    if not win:
                        continue
                    if translated_paragraphs is not None and idx < len(translated_paragraphs):
                        tr_p = (translated_paragraphs[idx] or "").strip()
                        if tr_p:
                            snippets.append(f"Kaynak: {win} | Çeviri: {tr_p[:140]}")
                            continue
                    snippets.append(win)
            if snippets:
                contexts[cand] = snippets
        return contexts

    @staticmethod
    def _parse_auto_glossary_entries(
        raw_json: str,
        allowed_candidates: Set[str],
    ) -> List[Tuple[str, str]]:
        """Oto-sözlük JSON çıktısını güven/kategori kapılarından geçirerek doğrular."""
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_json, flags=re.IGNORECASE).strip()
        parsed = json.loads(cleaned)
        raw_terms = parsed.get("terms", []) if isinstance(parsed, dict) else []
        allowed_categories = {
            "", "character", "characters", "location", "locations",
            "ability", "abilities", "title", "titles", "term", "terms",
            "organization", "faction", "group",
        }
        verified_pairs: List[Tuple[str, str]] = []
        for entry in raw_terms:
            if not isinstance(entry, dict):
                continue
            if entry.get("keep") is False:
                continue
            confidence = str(entry.get("confidence", "high")).strip().lower()
            if confidence and confidence != "high":
                continue
            category = str(entry.get("category", "")).strip().lower()
            if category not in allowed_categories:
                continue
            src_val = str(entry.get("src", "")).strip()
            tr_val = str(entry.get("tr", "")).strip()
            if src_val.lower() in allowed_candidates and tr_val:
                verified_pairs.append((src_val, tr_val))
        return verified_pairs

    async def pre_scan_chapter_terms(
        self,
        original_paragraphs: List[str],
        source_type: str = "wct",
        cancel_event: Optional[Event] = None,
    ) -> List[Tuple[str, str]]:
        """Pre-lock frequent unknown proper nouns before chapter translation for intra-chapter consistency."""
        cancel_event = combine_cancellation(self.default_cancel_event, cancel_event)
        if not self.glossary or not original_paragraphs:
            return []
        if cancel_event and cancel_event.is_set():
            return []
        candidates = self._mine_frequent_unknown_candidates(
            original_paragraphs, source_type=source_type, min_freq=3, max_candidates=14
        )
        if len(candidates) < 2:
            return []
        cand_contexts = self._collect_candidate_contexts(
            candidates, original_paragraphs, per_candidate=2
        )
        contextual_candidates = [c for c in candidates if c in cand_contexts]
        if len(contextual_candidates) < 2:
            return []
        context_blocks = [
            f"- {cand}:\n  " + "\n  ".join(cand_contexts[cand])
            for cand in contextual_candidates
        ]
        user_prompt = (
            f"Aday Terimler ({source_type.upper()}): {json.dumps(contextual_candidates, ensure_ascii=False)}\n\n"
            "Her Aday İçin Bölümden Örnek Bağlamlar:\n" + "\n".join(context_blocks)
        )
        payload = {
            "systemInstruction": {"parts": [{"text": AUTO_GLOSSARY_SYSTEM_PROMPT}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {
                "temperature": 0.1,
                "maxOutputTokens": 1024,
                "responseMimeType": "application/json",
            },
        }
        fallback_payload = {
            "contents": [{"role": "user", "parts": [{"text": f"{AUTO_GLOSSARY_SYSTEM_PROMPT}\n\n{user_prompt}"}]}],
            "generationConfig": {"temperature": 0.1, "maxOutputTokens": 1024},
        }
        try:
            smart_mgr, smart_client = self._smart_pair_and_client()
            key_cfg = await smart_mgr.get_next_async(
                is_fallback=False, cancel_event=cancel_event, max_total_wait=15.0
            )
            resp = await smart_client.generate(
                key_cfg, payload, cancel_event=cancel_event, timeout=30.0,
                fallback_payload=fallback_payload,
            )
            raw_json = extract_text(resp)
            allowed_set = {c.lower() for c in contextual_candidates}
            verified_pairs = self._parse_auto_glossary_entries(raw_json, allowed_set)
            if not verified_pairs:
                return []
            added = self.glossary.add_auto_learned_terms(verified_pairs)
            if added:
                self._notify(f"[Ön-Sözlük]: Bölüm içi tutarlılık için {len(added)} terim sabitlendi.")
            return added
        except (TranslationCancelledError, APIBudgetError):
            raise
        except Exception as exc:
            self.logger.debug(f"Bölüm ön terim taraması atlandı: {exc}")
            return []

    @classmethod
    def _should_polish_chunk(
        cls,
        chunk_items: List[Tuple[int, str]],
        had_qa_retry: bool,
    ) -> bool:
        """Selectively polish chunks with high dialogue density, long prose, or QA retries."""
        if not chunk_items:
            return False
        if had_qa_retry:
            return True
        total_chars = sum(len(text) for _, text in chunk_items)
        if total_chars >= 2200:
            return True
        dlg_count = sum(1 for _, text in chunk_items if cls._is_dialogue_line(text))
        return (dlg_count / len(chunk_items)) >= 0.35

    async def _polish_chunk(
        self,
        chunk_items: List[Tuple[int, str]],
        draft_results: List[Tuple[int, TranslationResult]],
        source_type: str,
        *,
        fallback_character_names: Optional[List[str]] = None,
        speaker_hints: Optional[Dict[int, str]] = None,
        cancel_event: Optional[Event] = None,
    ) -> List[Tuple[int, TranslationResult]]:
        """Optional Layer-C faithful literary polish pass with strict guardrails."""
        if not chunk_items or not draft_results:
            return draft_results
        draft_by_orig = {orig_idx: res for orig_idx, res in draft_results}
        raw_joined = "\n".join(text for _, text in chunk_items)
        hint_names: List[str] = []
        blocks: List[str] = []
        for local_idx, (orig_idx, orig_text) in enumerate(chunk_items, start=1):
            draft = draft_by_orig[orig_idx].translated
            sp = (speaker_hints or {}).get(orig_idx, "").strip()
            sp_note = f" (Konuşan: {sp})" if sp and sp != "???" else ""
            if sp and sp != "???" and sp not in hint_names:
                hint_names.append(sp)
            blocks.append(f"[{local_idx}]{sp_note} KAYNAK: {orig_text}\n[{local_idx}] TASLAK: {draft}")

        merged_fallbacks = list(dict.fromkeys(list(hint_names) + list(fallback_character_names or ())))
        ctx_parts: List[str] = []
        if self.glossary:
            compact = self.glossary.get_compact_context(raw_joined, max_terms=max(30, min(50, len(raw_joined) // 90)))
            if compact:
                ctx_parts.append(compact)
        voice_ctx = build_character_voice_context(raw_joined, max_characters=8, fallback_names=merged_fallbacks or None)
        if voice_ctx:
            ctx_parts.append(voice_ctx)
        rel_ctx = build_character_relation_context(
            list(dict.fromkeys(extract_mentioned_character_names(raw_joined, 8) + merged_fallbacks)),
            max_pairs=6,
        )
        if rel_ctx:
            ctx_parts.append(rel_ctx)

        ctx_header = ("\n\n".join(ctx_parts) + "\n\n") if ctx_parts else ""
        prompt = (
            ctx_header
            + "Aşağıdaki satırların TASLAK çevirilerini KAYNAK metne %100 sadık kalarak gözden geçir. "
            "Yalnızca somut imla, çeviri, yabancı dil kalıntısı, devriklik veya karakter sesi kusurlarını düzelt; "
            "zaten doğal ve doğru olan satırı birebir koru. Yalnızca [numara] nihai Türkçe satır döndür:\n\n"
            + "\n\n".join(blocks)
        )
        try:
            polish_mgr, polish_client = self._smart_pair_and_client()
            key_cfg = await polish_mgr.get_next_async(
                is_fallback=False, cancel_event=cancel_event, max_total_wait=20.0
            )
            response_text, polish_tokens = await self._call_gemini(
                prompt,
                self.POLISH_SYSTEM_INSTRUCTION,
                key_cfg,
                temperature=0.25,
                cancel_event=cancel_event,
                client=polish_client,
                timeout=90.0,
            )
            parsed = self._parse_numbered_response(
                response_text, len(chunk_items), expected_indices=list(range(1, len(chunk_items) + 1))
            )
            if not parsed:
                return draft_results
            per_tok, rem = divmod(polish_tokens, len(chunk_items))
            polished_out: List[Tuple[int, TranslationResult]] = []
            accepted_count = 0
            for local_idx, (orig_idx, orig_text) in enumerate(chunk_items, start=1):
                base_res = draft_by_orig[orig_idx]
                revised_raw = parsed.get(local_idx, "")
                chosen, ok = verify_polished_line(orig_text, base_res.translated, revised_raw, source_type)
                if ok and chosen != base_res.translated:
                    accepted_count += 1
                polished_out.append((
                    orig_idx,
                    TranslationResult(
                        original=base_res.original,
                        translated=chosen,
                        tokens_used=base_res.tokens_used + per_tok + (local_idx <= rem),
                        duration=base_res.duration,
                        model_used=base_res.model_used,
                    ),
                ))
            if accepted_count > 0:
                self._notify(f"[Üst Kalite]: {accepted_count}/{len(chunk_items)} satır edebi olarak iyileştirildi.")
            return polished_out
        except (TranslationCancelledError, APIBudgetError):
            raise
        except Exception as exc:
            self.logger.debug(f"Seçici edebi cilalama atlandı (ilk çeviri korundu): {exc}")
            return draft_results

    async def retranslate_single_paragraph(
        self,
        original_text: str,
        source_type: str = "syosetu",
        *,
        before_context: Optional[List[str]] = None,
        after_context: Optional[List[str]] = None,
        speaker_hint: str = "",
        thinking_level_override: Optional[str] = None,
        cancel_event: Optional[Event] = None,
    ) -> TranslationResult:
        """Retranslate a single paragraph with surrounding context using the smart model."""
        cancel_event = combine_cancellation(self.default_cancel_event, cancel_event)
        if cancel_event and cancel_event.is_set():
            raise TranslationCancelledError(message="Paragraf yeniden çevirisi durduruldu")
        orig_clean = (original_text or "").strip()
        if not orig_clean:
            raise TranslationError("EMPTY_PARAGRAPH", "Boş paragraf yeniden çevrilemez.")
        if self._is_separator(orig_clean):
            return TranslationResult(original=orig_clean, translated=orig_clean, model_used="none")

        sys_inst = self._build_system_instruction(source_type)
        processed = (
            self.glossary.pre_process(orig_clean, safe_only=True)
            if (self.glossary and source_type == "syosetu")
            else orig_clean
        )
        ctx_block = self._build_dynamic_context_block(
            orig_clean,
            source_type,
            fallback_character_names=[speaker_hint] if (speaker_hint and speaker_hint != "???") else None,
            previous_context=list(before_context or ())[-2:],
            include_speaker_hint_rule=bool(speaker_hint and speaker_hint != "???"),
        )
        after_block = ""
        after_trimmed = [line.strip()[:260] for line in (after_context or ())[:2] if line and line.strip()]
        if after_trimmed:
            after_block = (
                "SONRAKİ SATIRLAR (ÇEVİRME; yalnız bağlam için oku):\n"
                + "\n".join(f"> {line}" for line in after_trimmed)
                + "\n\n"
            )
        sp_prefix = f"(Konuşan: {speaker_hint.strip()}) " if speaker_hint and speaker_hint != "???" else ""
        prompt = (
            ctx_block
            + after_block
            + "Yalnızca aşağıdaki [1] numaralı satırı doğal ve sadık biçimde Türkçeye çevir:\n\n"
            + f"[1] {sp_prefix}{processed}"
        )
        start_t = time.monotonic()
        mgr, client = self._smart_pair_and_client()
        max_attempts = min(6, max(4, len(mgr.model_configs)))
        failed_models = set()
        last_error: Optional[Exception] = None
        for attempt in range(max_attempts):
            if cancel_event and cancel_event.is_set():
                raise TranslationCancelledError(message="Paragraf yeniden çevirisi durduruldu")
            key_cfg = await mgr.get_next_async(
                is_fallback=(attempt > 0), cancel_event=cancel_event,
                exclude_models=failed_models, max_total_wait=30.0,
            )
            if key_cfg.model_name in failed_models:
                failed_models.clear()
            try:
                resp_text, tokens = await self._call_gemini(
                    prompt,
                    sys_inst,
                    key_cfg,
                    temperature=min(0.55, 0.25 + attempt * 0.1),
                    cancel_event=cancel_event,
                    client=client,
                    max_output_tokens=2048,
                    timeout=30.0,
                    thinking_level_override=thinking_level_override,
                )
                parsed = self._parse_numbered_response(resp_text, 1, expected_indices=[1])
                cand = (parsed.get(1) or resp_text).strip()
                if self.glossary and cand:
                    cand = self.glossary.post_process(cand)
                cand = normalize_turkish_punctuation(strip_prompt_artifacts(cand))
                if is_untranslated_output(orig_clean, cand, source_type):
                    raise EmptyResponseError("Paragraf boş veya çevrilmeden döndü.")
                if attempt < 2 and find_translation_issue(orig_clean, cand, source_type) == "partial_english_leak":
                    raise EmptyResponseError("Paragrafta İngilizce kalıntı tespit edildi.")
                cand = sanitize_short_english_leaks(orig_clean, cand, source_type)
                return TranslationResult(
                    original=orig_clean,
                    translated=cand,
                    tokens_used=tokens,
                    duration=time.monotonic() - start_t,
                    model_used=key_cfg.model_name,
                )
            except (TranslationCancelledError, AllKeysExhaustedError, APIBudgetError):
                raise
            except (RateLimitError, APIPairUnavailableError) as exc:
                last_error = exc
                self.logger.warning("Tek paragraf yeniden çeviri denemesi başarısız (%s): %s", key_cfg.model_name, exc)
                await self._sleep_Responsive(0.5, cancel_event)
            except Exception as exc:
                last_error = exc
                self.logger.warning("Tek paragraf yeniden çeviri denemesi başarısız (%s): %s", key_cfg.model_name, exc)
                if _is_overload(exc):
                    await self._sleep_Responsive(_overload_switch_delay(exc, 1.0), cancel_event)
                else:
                    failed_models.add(key_cfg.model_name)
                    await self._sleep_Responsive(min(retry_delay(attempt), 1.5), cancel_event)
        raise TranslationError("PARAGRAPH_RETRANSLATE_FAILED", f"Paragraf yeniden çevrilemedi: {last_error}")

    async def summarize_chapter_memory(
        self,
        original_paragraphs: List[str],
        translated_paragraphs: List[str],
        source_type: str = "syosetu",
        cancel_event: Optional[Event] = None,
    ) -> Tuple[str, List[str]]:
        """Generate a compact 2-4 sentence chapter summary and key address/relationship notes."""
        cancel_event = combine_cancellation(self.default_cancel_event, cancel_event)
        if cancel_event and cancel_event.is_set():
            return "", []
        usable = [
            p.strip() for p in (translated_paragraphs or [])
            if p and p.strip() and p.strip() != "[MERGED]" and not self._is_separator(p)
        ]
        if len(usable) < 3:
            return "", []
        # Sample beginning, middle, and ending to stay tiny in tokens while covering the whole chapter.
        if len(usable) > 24:
            mid = len(usable) // 2
            sample = usable[:8] + ["..."] + usable[mid - 4:mid + 4] + ["..."] + usable[-8:]
        else:
            sample = usable
        excerpt = "\n".join(s[:220] for s in sample)[:4200]
        sys_p = (
            "Sen bir Re:Zero bölüm editörüsün. Verilen Türkçe bölüm kesitinden "
            "sonraki bölümün çevirisinde tutarlılık sağlayacak çok kısa bir özet çıkar.\n"
            "Çıktı YALNIZCA geçerli JSON olsun: "
            '{"summary": "2-4 cümlelik olay özeti (en fazla 400 karakter)", '
            '"relations": ["en fazla 4 kısa hitap/lakap/durum notu"]}'
        )
        payload = {
            "systemInstruction": {"parts": [{"text": sys_p}]},
            "contents": [{"role": "user", "parts": [{"text": excerpt}]}],
            "generationConfig": {
                "temperature": 0.1,
                "maxOutputTokens": 512,
                "responseMimeType": "application/json",
            },
        }
        fallback_payload = {
            "contents": [{"role": "user", "parts": [{"text": f"{sys_p}\n\n{excerpt}"}]}],
            "generationConfig": {"temperature": 0.1, "maxOutputTokens": 512},
        }
        try:
            smart_mgr, smart_client = self._smart_pair_and_client()
            key_cfg = await smart_mgr.get_next_async(
                is_fallback=False, cancel_event=cancel_event, max_total_wait=15.0
            )
            resp = await smart_client.generate(
                key_cfg, payload, cancel_event=cancel_event, timeout=30.0,
                fallback_payload=fallback_payload,
            )
            raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", extract_text(resp), flags=re.IGNORECASE).strip()
            data = json.loads(raw)
            summary = str(data.get("summary") or "").strip()[:420]
            rels_raw = data.get("relations")
            rels = [str(r).strip()[:140] for r in rels_raw if str(r).strip()][:4] if isinstance(rels_raw, list) else []
            self.last_chapter_summary = summary
            self.last_chapter_relations = rels
            return summary, rels
        except (TranslationCancelledError, APIBudgetError):
            raise
        except Exception as exc:
            self.logger.debug(f"Bölüm özeti çıkarımı atlandı: {exc}")
            return "", []

    async def translate_batch(
        self,
        paragraphs: List[str],
        on_progress: Optional[Callable[[int, int, TranslationResult], None]] = None,
        source_type: str = "syosetu",
        chunk_size: Optional[int] = None,
        on_chunk_done: Optional[Callable[[List[Tuple[int, TranslationResult]]], None]] = None,
        cancel_event: Optional[Event] = None,
        max_chars: Optional[int] = None,
        *,
        initial_context: Optional[List[str]] = None,
        previous_chapter_summary: str = "",
        speaker_hints: Optional[Dict[int, str]] = None,
        polish_mode: bool = False,
    ) -> List[TranslationResult]:
        """Paragrafları gruplar (chunk) halinde çevirir ve her chunk sonunda anlık callback tetikler."""
        cancel_event = combine_cancellation(self.default_cancel_event, cancel_event)
        total = len(paragraphs)
        final_results: List[Optional[TranslationResult]] = [None] * total

        if cancel_event and cancel_event.is_set():
            raise TranslationCancelledError(message="Çeviri başlatılırken durduruldu")

        eff_chunk_size = self.default_chunk_size if chunk_size is None else max(1, int(chunk_size))
        eff_max_chars = self.default_batch_chars if max_chars is None else max(500, int(max_chars))
        chunks, separator_items = self._build_smart_chunks(
            paragraphs, chunk_size=eff_chunk_size, max_chars=eff_max_chars
        )
        separator_indices = {idx for idx, _ in separator_items}
        completed_count = 0
        for idx, res in separator_items:
            final_results[idx] = res
            completed_count += 1

        # Tüm sahne ayırıcılarını (* * *) 15 kez ayrı ayrı değil, TEK SEFERDE kaydet!
        if separator_items:
            if on_chunk_done:
                on_chunk_done(separator_items)
            if on_progress:
                on_progress(completed_count, total, separator_items[-1][1])

        prev_context: List[str] = [
            line.strip() for line in (initial_context or []) if line and line.strip()
        ][-4:]
        active_scene_cast: List[str] = []
        prev_chunk_last_idx: Optional[int] = None

        for chunk in chunks:
            if cancel_event and cancel_event.is_set():
                raise TranslationCancelledError(message="Çeviri chunk sınırında durduruldu")
            curr_first_idx = chunk[0][0]
            # Reset rolling context and active scene cast across explicit scene breaks (* * *).
            if prev_chunk_last_idx is not None:
                if any(prev_chunk_last_idx < s_idx < curr_first_idx for s_idx in separator_indices):
                    prev_context = []
                    active_scene_cast = []
            elif any(s_idx < curr_first_idx for s_idx in separator_indices) and not initial_context:
                prev_context = []
                active_scene_cast = []

            chunk_results = await self._translate_chunk(
                chunk,
                source_type,
                cancel_event=cancel_event,
                previous_context=prev_context,
                fallback_character_names=active_scene_cast or None,
                previous_chapter_summary=previous_chapter_summary,
                speaker_hints=speaker_hints,
            )
            had_qa_retry = bool(self._last_chunk_had_qa_retry)
            if polish_mode and self._should_polish_chunk(chunk, had_qa_retry):
                chunk_results = await self._polish_chunk(
                    chunk,
                    chunk_results,
                    source_type,
                    fallback_character_names=active_scene_cast or None,
                    speaker_hints=speaker_hints,
                    cancel_event=cancel_event,
                )
            if on_chunk_done:
                on_chunk_done(chunk_results)
            for orig_idx, res in chunk_results:
                final_results[orig_idx] = res
                completed_count += 1
            prev_context = [res.translated for _, res in chunk_results[-4:] if res.translated.strip()]
            chunk_raw_text = "\n".join(text for _, text in chunk)
            new_names = extract_mentioned_character_names(chunk_raw_text, max_characters=4)
            if new_names:
                active_scene_cast = list(dict.fromkeys(new_names + active_scene_cast))[:4]
            prev_chunk_last_idx = chunk[-1][0]
            if chunk_results and on_progress:
                on_progress(completed_count, total, chunk_results[-1][1])

        return [
            r if r is not None else TranslationResult(original=paragraphs[i], translated="")
            for i, r in enumerate(final_results)
        ]

    # ============== 4 KATMANLI OTOMATİK SÖZLÜK ÖĞRENME SİSTEMİ ==============

    def _mine_frequent_unknown_candidates(
        self,
        original_paragraphs: List[str],
        source_type: str,
        min_freq: int = 2,
        max_candidates: int = 22,
    ) -> List[str]:
        if not self.glossary or not original_paragraphs:
            return []

        full_text = "\n".join(original_paragraphs)
        counts: Counter = Counter()

        if source_type == "wct":
            multi_re = re.compile(
                r"\b([A-Z][a-z]{2,15}(?:\s+(?:of|the|in|on|[A-Z][a-z]{2,15})){1,3})\b"
            )
            for m in multi_re.findall(full_text):
                cand = m.strip()
                low_c = cand.lower()
                if low_c.startswith(("the ", "in ", "on ", "of ")):
                    cand = cand.split(" ", 1)[1].strip()
                    low_c = cand.lower()
                if (
                    4 <= len(cand) <= 38
                    and low_c not in AUTO_STOPWORDS_EN
                    and not self.glossary.has_term(cand)
                    and is_valid_glossary_term(cand, "Test", strict_auto=True)
                ):
                    counts[cand] += 1

            single_proper_re = re.compile(r"\b([A-Z][a-z]{3,15})\b")
            for m in single_proper_re.findall(full_text):
                cand = m.strip()
                if (
                    cand.lower() not in AUTO_STOPWORDS_EN
                    and not self.glossary.has_term(cand)
                    and is_valid_glossary_term(cand, "Test", strict_auto=True)
                ):
                    counts[cand] += 1
        else:
            jp_candidates: Set[str] = set()
            kata_re = re.compile(r"[\u30a1-\u30faー・]{3,}")
            for m in kata_re.findall(full_text):
                cand = m.lstrip("・ー").rstrip("・")
                if 3 <= len(cand) <= 18:
                    jp_candidates.add(cand)

            bracket_re = re.compile(r"『([\u4e00-\u9fff\u30a0-\u30ffの]{2,10})』")
            for m in bracket_re.findall(full_text):
                jp_candidates.add(m.strip())

            kanji_title_re = re.compile(
                r"([\u4e00-\u9fff]{1,5}(?:の加護|の権能|神将|剣聖|剣鬼|陽剣|魔剣|将|帝|族|騎士団))"
            )
            for m in kanji_title_re.findall(full_text):
                jp_candidates.add(m.strip())

            for cand in jp_candidates:
                if (
                    cand
                    and cand not in AUTO_STOPWORDS_JP
                    and not self.glossary.has_term(cand)
                    and is_valid_glossary_term(cand, "Test", strict_auto=True)
                ):
                    counts[cand] = full_text.count(cand)

        qualified = [term for term, freq in counts.most_common() if freq >= min_freq]
        return qualified[:max_candidates]

    async def extract_new_glossary_terms(
        self,
        original_paragraphs: List[str],
        translated_paragraphs: List[str],
        source_type: str = "wct",
        cancel_event: Optional[Event] = None,
    ) -> List[Tuple[str, str]]:
        cancel_event = combine_cancellation(self.default_cancel_event, cancel_event)
        if not self.glossary:
            return []
        if cancel_event and cancel_event.is_set():
            return []

        self.last_chapter_summary = ""
        self.last_chapter_relations = []
        candidates = self._mine_frequent_unknown_candidates(
            original_paragraphs, source_type=source_type, min_freq=2, max_candidates=20
        )
        if not candidates:
            return []

        cand_contexts = self._collect_candidate_contexts(
            candidates, original_paragraphs, translated_paragraphs, per_candidate=2
        )
        contextual_candidates = [c for c in candidates if c in cand_contexts]
        if not contextual_candidates:
            return []

        context_blocks = [
            f"- {cand}:\n  " + "\n  ".join(cand_contexts[cand])
            for cand in contextual_candidates
        ]

        user_prompt = (
            f"Aday Terimler ({source_type.upper()}): {json.dumps(contextual_candidates, ensure_ascii=False)}\n\n"
            "Her Aday İçin Bölümden Örnek Bağlamlar:\n"
            + "\n".join(context_blocks)
            + "\n\nAyrıca aynı JSON nesnesine isteğe bağlı \"summary\" (2-4 cümlelik Türkçe bölüm özeti, max 400 karakter) "
            "ve \"relations\" (en fazla 4 kısa karakter hitap/lakap notu) alanlarını da ekle."
        )

        payload = {
            "systemInstruction": {"parts": [{"text": AUTO_GLOSSARY_SYSTEM_PROMPT}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {
                "temperature": 0.1,
                "maxOutputTokens": 2048,
                "responseMimeType": "application/json",
            },
        }
        fallback_payload = {
            "contents": [{"role": "user", "parts": [{"text": f"{AUTO_GLOSSARY_SYSTEM_PROMPT}\n\n{user_prompt}"}]}],
            "generationConfig": {"temperature": 0.1, "maxOutputTokens": 2048},
        }

        try:
            smart_mgr, smart_client = self._smart_pair_and_client()
            key_cfg = await smart_mgr.get_next_async(
                is_fallback=False, cancel_event=cancel_event, max_total_wait=15.0
            )
            resp = await smart_client.generate(
                key_cfg, payload, cancel_event=cancel_event, timeout=40.0,
                fallback_payload=fallback_payload,
            )
            raw_json = extract_text(resp)
            try:
                cleaned_j = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_json, flags=re.IGNORECASE).strip()
                parsed_obj = json.loads(cleaned_j)
                if isinstance(parsed_obj, dict):
                    s_txt = str(parsed_obj.get("summary") or "").strip()[:420]
                    if s_txt:
                        self.last_chapter_summary = s_txt
                    r_raw = parsed_obj.get("relations")
                    if isinstance(r_raw, list):
                        self.last_chapter_relations = [
                            str(x).strip()[:140] for x in r_raw if str(x).strip()
                        ][:4]
            except Exception:
                pass
            allowed_set = {c.lower() for c in contextual_candidates}
            verified_pairs = self._parse_auto_glossary_entries(raw_json, allowed_set)

            if not verified_pairs:
                return []

            added = self.glossary.add_auto_learned_terms(verified_pairs)
            if added:
                preview = ", ".join(f"{s}={t}" for s, t in added[:4])
                suffix = f" (+{len(added) - 4} daha)" if len(added) > 4 else ""
                self._notify(f"[Oto-Sözlük]: {len(added)} yeni terim öğrenildi ({preview}{suffix})")
            return added
        except (TranslationCancelledError, APIBudgetError):
            raise
        except Exception as exc:
            self.logger.debug(f"Oto-sözlük çıkarımı atlandı: {exc}")
            return []


def create_translator(config: Optional[Config] = None, *, services=None) -> GeminiTranslator:
    """Build using an explicit session, or the legacy single-project defaults."""
    cfg = deepcopy(config or (services.get_config() if services is not None else get_config()))
    log = services.logger if services is not None else logger
    if services is not None:
        data_dir = services.paths[1]
        api_manager = APIKeyManager.from_config(cfg, directory=data_dir, log=log)
        rate_limiter = services.rate_limiter
    else:
        from .config import get_platform_paths
        data_dir = get_platform_paths()[1]
        api_manager = APIKeyManager.from_config(cfg)
        rate_limiter = get_rate_limiter(cfg.rate_limit.rpm, cfg.rate_limit.delay_between_requests)
    smart_api_manager = None
    try:
        from .model_discovery import build_smart_api_manager
        smart_api_manager, _ = build_smart_api_manager(
            cfg, data_dir, log=log, purpose="Kalıcı başlık ve sözlük çevirisi"
        )
    except Exception:
        smart_api_manager = None
    glossary = None
    if cfg.glossary.enabled:
        try:
            glossary = (services.get_glossary(cfg.glossary.path) if services is not None
                        else get_glossary(cfg.glossary.path))
        except Exception as exc:
            log.warning(f"Sözlük yüklenemedi, sözlüksüz devam ediliyor: {exc}")
    user_prefs = {}
    try:
        if services is not None and hasattr(services, "load_user_settings"):
            user_prefs = services.load_user_settings() or {}
        else:
            from .config import load_user_settings
            user_prefs = load_user_settings() or {}
    except Exception:
        user_prefs = {}
    options = {'log': log, 'post': services.post_json, 'cancel_event': services.cancel_event} if services is not None else {}
    return GeminiTranslator(
        api_manager=api_manager,
        rate_limiter=rate_limiter,
        glossary=glossary,
        smart_api_manager=smart_api_manager,
        thinking_level=str(user_prefs.get("translation_thinking_level") or GeminiTranslator.DEFAULT_THINKING_LEVEL),
        default_chunk_size=int(user_prefs.get("translation_chunk_size") or GeminiTranslator.DEFAULT_CHUNK_SIZE),
        default_batch_chars=int(user_prefs.get("translation_batch_chars") or GeminiTranslator.DEFAULT_BATCH_CHARS),
        **options,
    )
