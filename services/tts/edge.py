"""Microsoft Edge online voices via the unofficial `edge-tts` package (no API key).

It is not an official API: it has no guaranteed quota and can stop working.
"""
from __future__ import annotations

from pathlib import Path

from services.tts.base import TTSProvider, Voice, VoiceOptions
from utils.errors import PermanentProviderError, ProviderError

_CATALOG = {
    "hi": [("hi-IN-SwaraNeural", "female", "Swara"), ("hi-IN-MadhurNeural", "male", "Madhur")],
    "en": [("en-IN-NeerjaNeural", "female", "Neerja (India)"), ("en-IN-PrabhatNeural", "male", "Prabhat (India)"),
           ("en-US-AriaNeural", "female", "Aria (US)"), ("en-US-GuyNeural", "male", "Guy (US)"),
           ("en-GB-SoniaNeural", "female", "Sonia (UK)"), ("en-GB-RyanNeural", "male", "Ryan (UK)")],
    "bn": [("bn-IN-TanishaaNeural", "female", "Tanishaa"), ("bn-IN-BashkarNeural", "male", "Bashkar")],
    "ta": [("ta-IN-PallaviNeural", "female", "Pallavi"), ("ta-IN-ValluvarNeural", "male", "Valluvar")],
    "te": [("te-IN-ShrutiNeural", "female", "Shruti"), ("te-IN-MohanNeural", "male", "Mohan")],
    "mr": [("mr-IN-AarohiNeural", "female", "Aarohi"), ("mr-IN-ManoharNeural", "male", "Manohar")],
    "gu": [("gu-IN-DhwaniNeural", "female", "Dhwani"), ("gu-IN-NiranjanNeural", "male", "Niranjan")],
    "kn": [("kn-IN-SapnaNeural", "female", "Sapna"), ("kn-IN-GaganNeural", "male", "Gagan")],
    "ml": [("ml-IN-SobhanaNeural", "female", "Sobhana"), ("ml-IN-MidhunNeural", "male", "Midhun")],
    "pa": [],
    "ur": [("ur-PK-UzmaNeural", "female", "Uzma"), ("ur-PK-AsadNeural", "male", "Asad")],
    "es": [("es-ES-ElviraNeural", "female", "Elvira"), ("es-ES-AlvaroNeural", "male", "Alvaro")],
    "fr": [("fr-FR-DeniseNeural", "female", "Denise"), ("fr-FR-HenriNeural", "male", "Henri")],
    "de": [("de-DE-KatjaNeural", "female", "Katja"), ("de-DE-ConradNeural", "male", "Conrad")],
    "pt": [("pt-BR-FranciscaNeural", "female", "Francisca"), ("pt-BR-AntonioNeural", "male", "Antonio")],
    "ru": [("ru-RU-SvetlanaNeural", "female", "Svetlana"), ("ru-RU-DmitryNeural", "male", "Dmitry")],
    "ar": [("ar-SA-ZariyahNeural", "female", "Zariyah"), ("ar-SA-HamedNeural", "male", "Hamed")],
    "ja": [("ja-JP-NanamiNeural", "female", "Nanami"), ("ja-JP-KeitaNeural", "male", "Keita")],
    "zh": [("zh-CN-XiaoxiaoNeural", "female", "Xiaoxiao"), ("zh-CN-YunxiNeural", "male", "Yunxi")],
}


class EdgeTTS(TTSProvider):
    name = "edge"
    max_bytes = 4000
    max_chars = 3000

    def available(self) -> bool:
        try:
            import edge_tts  # noqa: F401
        except ImportError:
            return False
        return True

    def voices(self, lang: str) -> list[Voice]:
        return [Voice(i, lang, g, label) for i, g, label in _CATALOG.get(lang, [])]

    async def synthesize(self, text: str, options: VoiceOptions, target: Path) -> None:
        try:
            import edge_tts
        except ImportError as exc:
            raise PermanentProviderError(detail="edge-tts is not installed") from exc
        try:
            communicate = edge_tts.Communicate(
                text, options.voice.id, rate=f"{options.speed:+d}%", pitch=f"{options.pitch:+d}Hz")
            await communicate.save(str(target))
        except Exception as exc:  # the library raises many unrelated types
            raise ProviderError("api_failure", f"edge: {type(exc).__name__}: {exc}") from exc
        if not target.exists() or target.stat().st_size == 0:
            raise ProviderError("api_failure", "edge returned no audio")
