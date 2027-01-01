"""Inline keyboards."""
from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from services.tts.styles import PRESETS

LANGUAGES = {
    "auto": "🔎 Auto", "hi": "हिन्दी Hindi", "en": "English", "bn": "বাংলা", "ta": "தமிழ்", "te": "తెలుగు",
    "mr": "मराठी", "gu": "ગુજરાતી", "kn": "ಕನ್ನಡ", "ml": "മലയാളം", "pa": "ਪੰਜਾਬੀ", "ur": "اردو",
    "es": "Español", "fr": "Français", "de": "Deutsch", "pt": "Português", "ru": "Русский",
    "ar": "العربية", "ja": "日本語", "zh": "中文",
}


def _button(text: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data)


def _markup(*rows) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[list(r) for r in rows])


BACK = _button("⬅️ Main menu", "menu:main")


def main_menu(lyrics: bool = False) -> InlineKeyboardMarkup:
    return _markup(
        [_button("🎤 Audio to Text", "menu:stt"), _button("📝 Text to Voice", "menu:tts")],
        [_button("🌐 Select Language", "menu:lang"), _button("🔊 Voice Settings", "menu:voice")],
        [_button(f"🎵 Song mode (lyrics): {'ON' if lyrics else 'OFF'}", "lyrics:toggle")],
        [_button("📂 My Files", "menu:files"), _button("❓ Help", "menu:help")],
    )


def back_menu() -> InlineKeyboardMarkup:
    return _markup([BACK])


def cancel_keyboard(job_id: str) -> InlineKeyboardMarkup:
    return _markup([_button("✖️ Cancel", f"cancel:{job_id}")])


def language_menu(kind: str, current: str) -> InlineKeyboardMarkup:
    """kind is 'tts' or 'stt'."""
    buttons = [_button(("✅ " if code == current else "") + label, f"lang:{kind}:{code}")
               for code, label in LANGUAGES.items()]
    rows = [buttons[i:i + 3] for i in range(0, len(buttons), 3)]
    return _markup(*rows, [BACK])


def language_root(tts_lang: str, stt_lang: str) -> InlineKeyboardMarkup:
    return _markup(
        [_button(f"🎙️ Voice language: {LANGUAGES[tts_lang]}", "langmenu:tts")],
        [_button(f"🎤 Transcription language: {LANGUAGES[stt_lang]}", "langmenu:stt")],
        [BACK])


def voice_menu(prefs, supports_pitch: bool) -> InlineKeyboardMarkup:
    mark = lambda on: "✅ " if on else ""  # noqa: E731
    rows = [
        [_button(mark(prefs.gender == g) + label, f"set:gender:{g}")
         for g, label in (("female", "👩 Female"), ("male", "👨 Male"))],
        [_button("🗣️ Choose voice", "menu:voices"), _button("🎭 अंदाज़ / Style", "menu:style")],
        [_button("➖ Slower", "set:speed:-10"), _button(f"Speed {prefs.speed:+d}%", "noop"),
         _button("➕ Faster", "set:speed:10")],
    ]
    if supports_pitch:
        rows.append([_button("➖ Lower", "set:pitch:-2"), _button(f"Pitch {prefs.pitch:+d}", "noop"),
                     _button("➕ Higher", "set:pitch:2")])
    rows.append([_button(mark(prefs.audio_format == f) + f.upper(), f"set:audio_format:{f}")
                 for f in ("mp3", "wav", "ogg")])
    rows.append([_button(f"SRT subtitles: {'ON' if prefs.srt else 'OFF'}", "set:srt:toggle")])
    rows.append([BACK])
    return _markup(*rows)


def style_menu(current: str) -> InlineKeyboardMarkup:
    buttons = [_button(("✅ " if key == current else "") + label, f"style:{key}")
               for key, (label, _) in PRESETS.items()]
    return _markup(*[buttons[i:i + 2] for i in range(0, len(buttons), 2)], [BACK])


def voices_menu(voices, current: str) -> InlineKeyboardMarkup:
    rows = [[_button(("✅ " if v.id == current else "") + ("👩 " if v.gender == "female" else "👨 ") + v.label,
                     f"voice:{v.id}")]
            for v in voices]
    return _markup([_button(("✅ " if not current else "") + "Automatic", "voice:")], *rows, [BACK])


def files_menu(files: list[dict]) -> InlineKeyboardMarkup:
    rows = [[_button(f"📄 {f['name']}"[:60], f"file:{f['id']}")] for f in files]
    if files:
        rows.append([_button("🗑️ Clear list", "files:clear")])
    return _markup(*rows, [BACK])


def request_access() -> InlineKeyboardMarkup:
    return _markup([_button("🙋 Request access", "access:request")])


def approval(user_id: int) -> InlineKeyboardMarkup:
    return _markup([_button("✅ Approve", f"adm:approve:{user_id}"), _button("🚫 Ban", f"adm:ban:{user_id}")])


def admin_menu(mode: str, maintenance: bool) -> InlineKeyboardMarkup:
    return _markup(
        [_button(("✅ " if mode == "public" else "") + "🌍 Public", "adm:public:0"),
         _button(("✅ " if mode == "private" else "") + "🔒 Private", "adm:private:0")],
        [_button(f"🛠️ Maintenance: {'ON' if maintenance else 'OFF'}", "adm:maintenance:0")],
        [_button("📊 Status", "adm:status:0"), _button("👥 Users", "adm:users:0")],
        [_button("⚙️ Settings", "adm:settings:0"), _button("📣 Broadcast", "adm:broadcast:0")],
    )


def users_menu(page: int, has_next: bool) -> InlineKeyboardMarkup:
    nav = []
    if page > 0:
        nav.append(_button("◀️", f"adm:users:{page - 1}"))
    if has_next:
        nav.append(_button("▶️", f"adm:users:{page + 1}"))
    return _markup(*([nav] if nav else []), [_button("⬅️ Admin", "adm:home:0")])


def provider_menu(tts: str, stt: str, tts_names: list[str], stt_names: list[str]) -> InlineKeyboardMarkup:
    return _markup(
        [_button(("✅ " if n == tts else "") + f"TTS: {n}", f"prov:tts:{n}") for n in tts_names],
        [_button(("✅ " if n == stt else "") + f"STT: {n}", f"prov:stt:{n}") for n in stt_names],
        [_button("⬅️ Admin", "adm:home:0")])


def broadcast_confirm() -> InlineKeyboardMarkup:
    return _markup([_button("📣 Send to everyone", "bc:send"), _button("Cancel", "bc:cancel")])
