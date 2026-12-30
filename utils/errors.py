"""User-facing errors. Every message is shown in English and Hindi."""
from __future__ import annotations

MESSAGES: dict[str, tuple[str, str]] = {
    "unsupported_format": ("Unsupported file format.", "यह फ़ाइल फ़ॉर्मैट समर्थित नहीं है।"),
    "empty_text": ("The text is empty.", "टेक्स्ट खाली है।"),
    "bad_encoding": ("Cannot read this text file. Save it as UTF-8 and resend.",
                     "यह टेक्स्ट फ़ाइल पढ़ी नहीं जा सकी। UTF-8 में सेव करके दोबारा भेजें।"),
    "text_too_long": ("The text is longer than the configured limit ({limit} characters). Nothing was converted.",
                      "टेक्स्ट तय सीमा ({limit} अक्षर) से लंबा है। कुछ भी कन्वर्ट नहीं किया गया।"),
    "invalid_audio": ("This file has no readable audio, or it is damaged.",
                      "इस फ़ाइल में पढ़ने योग्य ऑडियो नहीं है या फ़ाइल खराब है।"),
    "file_too_large": ("File is too large. Limit: {limit} MB.", "फ़ाइल बहुत बड़ी है। सीमा: {limit} MB।"),
    "audio_too_long": ("Audio is longer than the limit of {limit} minutes. Nothing was transcribed.",
                       "ऑडियो {limit} मिनट की सीमा से लंबा है। कुछ भी ट्रांसक्राइब नहीं किया गया।"),
    "no_speech": ("No speech was detected.", "कोई आवाज़ (बोली) नहीं मिली।"),
    "api_failure": ("The speech service failed. Please try again later.",
                    "स्पीच सेवा विफल हुई। कृपया बाद में कोशिश करें।"),
    "network_timeout": ("The request timed out. Please try again.",
                        "अनुरोध का समय समाप्त हो गया। दोबारा कोशिश करें।"),
    "quota": ("The speech provider's quota or rate limit is used up. Try later or ask the admin to switch provider.",
              "प्रोवाइडर का कोटा खत्म हो गया है। बाद में कोशिश करें या एडमिन से प्रोवाइडर बदलने को कहें।"),
    "provider_unavailable": ("No speech provider is configured. Admin: add STT_API_KEY in your hosting settings.",
                             "कोई स्पीच प्रोवाइडर सेट नहीं है। एडमिन होस्टिंग में STT_API_KEY जोड़ें।"),
    "ffmpeg": ("Audio processing (FFmpeg) failed.", "ऑडियो प्रोसेसिंग (FFmpeg) विफल हुई।"),
    "download": ("Could not download the file from Telegram.", "Telegram से फ़ाइल डाउनलोड नहीं हो सकी।"),
    "interrupted": ("Processing was interrupted too many times. Please send it again.",
                    "प्रोसेसिंग बार-बार रुक गई। कृपया दोबारा भेजें।"),
    "job_timeout": ("The job took longer than allowed and was stopped.",
                    "काम तय समय से ज़्यादा चला, इसलिए रोक दिया गया।"),
    "database": ("A database error occurred. Please try again.", "डेटाबेस त्रुटि हुई। दोबारा कोशिश करें।"),
    "queue_full": ("The bot is busy. Please try again in a few minutes.",
                   "बॉट अभी व्यस्त है। कुछ मिनट बाद कोशिश करें।"),
    "too_many_jobs": ("You already have jobs running. Wait for them to finish.",
                      "आपके काम पहले से चल रहे हैं। उनके पूरा होने तक रुकें।"),
    "rate_limited": ("Too many requests. Please slow down.", "बहुत ज़्यादा अनुरोध। थोड़ा रुकें।"),
    "bad_key": ("The speech service rejected the API key. Admin: check STT_API_KEY / GEMINI_API_KEY.",
                "API key गलत है या स्वीकार नहीं हुई। एडमिन STT_API_KEY / GEMINI_API_KEY जाँचें।"),
    "unknown": ("Something went wrong.", "कुछ गड़बड़ हो गई।"),
}


def message(code: str, **params) -> str:
    en, hi = MESSAGES.get(code, MESSAGES["unknown"])
    return f"❌ {en.format(**params)}\n❌ {hi.format(**params)}"


class BotError(Exception):
    """An error with a safe, translatable explanation."""

    code = "unknown"

    def __init__(self, code: str | None = None, detail: str = "", **params):
        self.code = code or self.code
        self.params = params
        super().__init__(detail or self.code)

    @property
    def user_message(self) -> str:
        return message(self.code, **self.params)


class ProviderError(BotError):
    """Temporary provider failure: worth retrying."""
    code = "api_failure"
    retry_after: float = 0.0   # seconds the service asked us to wait


class PermanentProviderError(BotError):
    """Retrying the same provider will not help (auth, quota, missing package)."""
    code = "provider_unavailable"


class AudioError(BotError):
    code = "ffmpeg"
