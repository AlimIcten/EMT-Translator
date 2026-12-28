"""
EMT Translator - Özel Hata Sınıfları
Proje genelinde kullanılan istisna (exception) tanımları.
"""


class EMTBaseError(Exception):
    """Tüm EMT hatalarının temel sınıfı."""
    pass


# ============== API & Çeviri Hataları ==============

class APIError(EMTBaseError):
    """Genel API hatası."""
    pass


class QuotaExceededError(APIError):
    """API kotası tükendi (HTTP 429)."""
    def __init__(self, api_key: str = "", message: str = "API kotası aşıldı"):
        key_preview = f" (Key: ...{api_key[-4:]})" if len(api_key) > 4 else ""
        super().__init__(f"{message}{key_preview}")


class RateLimitError(APIError):
    """Hız limiti aşıldı (HTTP 429), kısa süre sonra tekrar denenebilir."""
    def __init__(
        self,
        retry_after: int = 0,
        message: str = "Rate limit aşıldı",
        key_suffix: str = "",
        model: str = "",
    ):
        self.retry_after = retry_after
        self.key_suffix = key_suffix
        self.model = model
        self.message = message
        wait_info = f" ({retry_after}s sonra tekrar deneyin)" if retry_after else ""
        super().__init__(f"{message}{wait_info}")


class ServiceUnavailableError(APIError):
    """API geçici olarak kullanılamıyor (HTTP 503)."""
    pass


class ModelCooldownError(APIError):
    """Tüm uygun modeller geçici cooldown durumunda."""
    def __init__(self, retry_after: float, message: str = "Modeller geçici olarak beklemede", *, category: str = "overloaded"):
        self.retry_after = max(0.0, retry_after)
        self.category = str(category or "overloaded")
        super().__init__(f"{message} ({self.retry_after:.1f}s sonra tekrar deneyin)")


class GeminiResponseError(APIError):
    """Gemini yanıtı beklenen şemaya veya bütünlük koşullarına uymuyor."""
    def __init__(self, message: str = "Geçersiz veya boş Gemini yanıtı"):
        self.message = message
        super().__init__(message)


class EmptyResponseError(GeminiResponseError):
    """Gemini boş yanıt döndürdüğünde veya satır sayısı eksik olduğunda fırlatılır."""
    def __init__(self, message: str = "Gemini boş yanıt döndürdü"):
        super().__init__(message)


class AllKeysExhaustedError(APIError):
    """Tanımlı tüm API anahtarlarının günlük kotası tükendi."""
    def __init__(
        self,
        message: str = "Tüm API anahtarlarının günlük kotası doldu",
        *,
        category: str = "exhausted",
        cooldown_seconds: float = 0.0,
        shared_quota_suspected: bool = False,
    ):
        self.message = message
        self.category = str(category or "exhausted")
        self.cooldown_seconds = max(0.0, float(cooldown_seconds or 0.0))
        self.shared_quota_suspected = bool(shared_quota_suspected)
        super().__init__(message)


class TranslationError(APIError):
    """Çeviri işlemi sırasında oluşan mantıksal hata veya filtre engeli."""
    def __init__(self, code_or_preview: str = "TRANSLATION_ERROR", message: str = "Çeviri hatası"):
        self.code = code_or_preview
        self.message = message
        super().__init__(f"[{code_or_preview}] {message}" if code_or_preview else message)


class TranslationCancelledError(TranslationError):
    """Kullanıcı veya uygulama yaşam döngüsü tarafından iptal edilen çeviri."""
    def __init__(self, message: str = "Çeviri iptal edildi"):
        super().__init__("CANCELLED", message)


class APIPairUnavailableError(TranslationError):
    """Başka bir iş seçilen çiftin bütçesini/durumunu değiştirdi; yeniden seç."""
    def __init__(self):
        super().__init__("API_PAIR_UNAVAILABLE", "Seçili anahtar/model artık kullanılamıyor; yeniden seçim gerekiyor")


class APIHTTPError(TranslationError):
    """HTTP durumu ve yeniden deneme politikasını taşıyan, içeriksiz hata."""

    def __init__(self, status_code: int, retry_after: float = 0.0, reason: str = ""):
        self.status_code = status_code
        self.retry_after = max(0.0, retry_after)
        self.reason = str(reason or "")
        self.invalid_key = (self.reason == "API_KEY_INVALID" or status_code == 401)
        self.billing_insufficient = (status_code == 402 or self.reason == "BILLING_INSUFFICIENT")
        self.permission_denied = (status_code == 403 and not self.invalid_key)
        self.daily_quota_exhausted = (status_code == 429 and self.reason == "DAILY_QUOTA_EXHAUSTED")
        self.transient = status_code in (408, 429) or 500 <= status_code < 600
        code = {400: "MODEL_BAD_REQUEST", 401: "API_AUTH_FAILED",
                402: "BILLING_INSUFFICIENT",
                403: "API_PERMISSION_DENIED", 404: "MODEL_NOT_FOUND",
                429: "API_RATE_LIMIT"}.get(status_code, "HTTP_ERROR")
        if 500 <= status_code < 600:
            code = "MODEL_OVERLOADED"
        if self.billing_insufficient:
            code = "BILLING_INSUFFICIENT"
        if self.invalid_key:
            code = "API_AUTH_FAILED"
        super().__init__(code, f"API HTTP {status_code}")

    @property
    def error_category(self) -> str:
        if self.invalid_key:
            return "auth_invalid"
        if self.billing_insufficient:
            return "billing_empty"
        if self.daily_quota_exhausted:
            return "daily_quota"
        if self.status_code == 429:
            return "rpm_limit"
        if self.status_code == 404:
            return "model_not_found"
        if 500 <= self.status_code < 600:
            return "server_overload"
        if self.status_code == 403:
            return "auth_invalid"
        if self.status_code == 400:
            return "bad_request"
        return "http_error"


class APITransportError(TranslationError):
    """Yanıt alınamayan istek; teslimat ve token tüketimi bilinmiyor."""

    def __init__(self, timed_out: bool = False):
        self.timed_out = timed_out
        super().__init__("API_TIMEOUT" if timed_out else "API_NETWORK_ERROR",
                         "API isteği zaman aşımına uğradı" if timed_out else "API bağlantısı başarısız")


# ============== Web Kazıma (Scraping) Hataları ==============

class ScrapingError(EMTBaseError):
    """Web scraping temel hatası."""
    def __init__(self, *args, retryable: bool = False):
        self.retryable = bool(retryable)
        super().__init__(*args)


class ScrapingHTTPError(ScrapingError):
    """HTTP status ve retry bilgisini taşıyan scraper hatası."""

    def __init__(
        self,
        status_code: int,
        url: str,
        message: str = "",
        retry_after: float = 0.0,
    ):
        self.status_code = status_code
        self.retry_after = max(0.0, retry_after)
        detail = message or f"HTTP {status_code}"
        super().__init__(f"{detail} ({url})")


class PageNotFoundError(ScrapingError):
    """Aranan bölüm veya sayfa bulunamadı (404)."""
    def __init__(self, url: str = "", message: str = "Sayfa bulunamadı"):
        super().__init__(f"{message}: {url}" if url else message)


class ContentParseError(ScrapingError):
    """HTML içerik ayıklanamadı."""
    def __init__(self, selector: str = "", message: str = "İçerik parse edilemedi"):
        super().__init__(f"{message} (Seçici: {selector})" if selector else message)


class SourceNotAvailableError(ScrapingError):
    """İlgili kaynakta aranan bölüm veya Arc mevcut değil."""
    def __init__(self, source: str = "", message: str = "Bölüm bu kaynakta bulunamadı"):
        super().__init__(f"{message} (Kaynak: {source})" if source else message)


NetworkError = ScrapingError


# ============== Checkpoint Hataları ==============

class CheckpointError(EMTBaseError):
    """İlerleme kaydı (checkpoint) temel hatası."""
    pass


class CheckpointNotFoundError(CheckpointError):
    """Belirtilen bölüme ait checkpoint dosyası bulunamadı."""
    pass


class CheckpointCorruptedError(CheckpointError):
    """Checkpoint JSON dosyası bozulmuş veya okunamıyor."""
    pass


class CheckpointConflictError(CheckpointError):
    """Yüklenen kayıt başka bir yazar tarafından değiştirildi veya silindi."""
    pass


class JobBusyError(CheckpointError):
    """Aynı veriye ait uzun işin başka bir sahibi var; kayıt değiştirilmedi."""
    pass


# ============== EPUB Hataları ==============

class EPUBError(EMTBaseError):
    """EPUB oluşturma hatası."""
    pass


EPUBWriteError = EPUBError


# ============== Konfigürasyon & Sözlük Hataları ==============

class ConfigError(EMTBaseError):
    """Konfigürasyon temel hatası."""
    pass


class ConfigNotFoundError(ConfigError):
    """Ayar dosyası bulunamadı."""
    pass


class ConfigValidationError(ConfigError):
    """Ayar dosyasında geçersiz/eksik parametre var."""
    pass


class SecretStorageError(ConfigValidationError):
    """Anahtar okunamadı/doğrulanamadı; hata metni sır veya Java ayrıntısı içermez."""
    pass


class APIBudgetError(ConfigValidationError):
    """Kalıcı kota doğrulanamadı/kaydedilemedi; yeni HTTP denemesi yapılmamalı."""
    pass


class AndroidExportError(EMTBaseError):
    """Android dışa aktarma hatası; kullanıcıya gösterilebilir durum kodu taşır."""

    def __init__(self, status_code: str, message: str):
        self.status_code = status_code
        super().__init__(f"{status_code}: {message}")


class GlossaryError(EMTBaseError):
    """Sözlük temel hatası."""
    pass


class GlossaryNotFoundError(GlossaryError):
    """Sözlük dosyası bulunamadı."""
    pass
