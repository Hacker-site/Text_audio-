"""/start, help, settings, language, voice, files and job cancellation."""
from __future__ import annotations

import logging
from html import escape

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import CallbackQuery, Message

from handlers.context import App
from keyboards import menus
from services.tts.styles import MAX_STYLE_CHARS, PRESETS
from utils.security import RateLimiter

router = Router(name="menu")
log = logging.getLogger(__name__)
_access_requests = RateLimiter(1, 3600)


def welcome(app: App) -> str:
    return (f"🎙️ <b>{escape(app.settings.bot_name)}</b>\n\n"
            "Send text or a .txt file to get voice.\nSend a voice note or audio file to get text.\n\n"
            "टेक्स्ट भेजें → आवाज़ पाएँ। ऑडियो भेजें → टेक्स्ट पाएँ।")


def help_text(app: App) -> str:
    s = app.settings
    return (
        "❓ <b>Help / सहायता</b>\n\n"
        "📝 Text to Voice: send text, long pasted text, or a UTF-8 .txt file.\n"
        "🎤 Audio to Text: send voice, MP3, WAV, M4A, OGG, OPUS, FLAC and more. You get TXT (and SRT).\n"
        "🌐 Language and 🔊 Voice Settings change future jobs.\n\n"
        f"<b>Limits</b>\nDownload: {s.max_download_mb} MB · Upload: {s.max_upload_mb} MB\n"
        f"Text: {s.max_tts_chars:,} characters · Audio: {s.max_audio_minutes} minutes\n"
        "Speech services have their own quotas.\n\n/start /menu /help /id")


async def _edit(query: CallbackQuery, text: str, markup) -> None:
    try:
        await query.message.edit_text(text, reply_markup=markup, parse_mode="HTML")
    except TelegramBadRequest as exc:
        if "not modified" not in str(exc):
            await query.message.answer(text, reply_markup=markup, parse_mode="HTML")


@router.message(CommandStart())
@router.message(Command("menu"))
async def start(message: Message, app: App):
    prefs = await app.repo.get_prefs(message.from_user.id)
    await message.answer(welcome(app), reply_markup=menus.main_menu(prefs.lyrics), parse_mode="HTML")


@router.message(Command("help"))
async def show_help(message: Message, app: App):
    await message.answer(help_text(app), reply_markup=menus.back_menu(), parse_mode="HTML")


@router.message(Command("id"))
async def show_id(message: Message):
    await message.answer(f"Your Telegram ID: {message.from_user.id}")


@router.callback_query(F.data == "lyrics:toggle")
async def toggle_lyrics(query: CallbackQuery, app: App):
    prefs = await app.repo.get_prefs(query.from_user.id)
    prefs.lyrics = not prefs.lyrics
    await app.repo.save_prefs(query.from_user.id, prefs)
    await _edit(query, welcome(app), menus.main_menu(prefs.lyrics))
    await query.answer("Song mode ON: TXT में सिर्फ़ गाने के बोल मिलेंगे। अब गाना भेजें।"
                       if prefs.lyrics else "Song mode OFF", show_alert=True)


@router.callback_query(F.data == "noop")
async def noop(query: CallbackQuery):
    await query.answer()


@router.callback_query(F.data == "access:request")
async def ask_access(query: CallbackQuery, app: App, bot: Bot):
    user = query.from_user
    if not _access_requests.allow(user.id):
        return await query.answer("Request already sent. अनुरोध पहले ही भेजा जा चुका है।", show_alert=True)
    note = f"🙋 Access request\nID: {user.id}\nName: {user.full_name}\nUsername: @{user.username or '-'}"
    for admin_id in app.settings.admin_ids:
        try:
            await bot.send_message(admin_id, note, reply_markup=menus.approval(user.id), parse_mode=None)
        except TelegramAPIError as exc:
            log.warning("could not reach admin %s: %s", admin_id, exc)
    await query.answer("Sent to the admin. एडमिन को भेज दिया गया।", show_alert=True)


def style_text(current: str) -> str:
    own = "" if current in PRESETS else f"\nअभी: <i>{escape(current)}</i>"
    return ("🎭 <b>बोलने का अंदाज़</b>\nनीचे चुनें, या अपने शब्दों में लिखें:\n"
            "<code>/style मीठी और धीमी, जैसे दोस्त से बात</code>\n"
            f"यह सिर्फ़ Gemini आवाज़ पर चलता है।{own}")


@router.message(Command("style"))
async def set_own_style(message: Message, command: CommandObject, app: App):
    prefs = await app.repo.get_prefs(message.from_user.id)
    text = " ".join((command.args or "").split())
    if len(text) > MAX_STYLE_CHARS:
        return await message.answer(f"कृपया {MAX_STYLE_CHARS} अक्षर के अंदर लिखें।")
    if text:
        prefs.style = text
        await app.repo.save_prefs(message.from_user.id, prefs)
        return await message.answer("✅ अंदाज़ सेव हो गया। अब टेक्स्ट भेजें।")
    await message.answer(style_text(prefs.style), reply_markup=menus.style_menu(prefs.style), parse_mode="HTML")


@router.callback_query(F.data.startswith("style:"))
async def set_style(query: CallbackQuery, app: App):
    key = query.data.removeprefix("style:")
    if key not in PRESETS:
        return await query.answer()
    prefs = await app.repo.get_prefs(query.from_user.id)
    prefs.style = key
    await app.repo.save_prefs(query.from_user.id, prefs)
    await _edit(query, style_text(key), menus.style_menu(key))
    await query.answer("Saved ✅")


async def _voice_screen(query: CallbackQuery, app: App) -> None:
    prefs = await app.repo.get_prefs(query.from_user.id)
    providers = app.tts.chain(await app.tts_provider())
    pitch = providers[0].supports_pitch if providers else True
    await _edit(query, "🔊 <b>Voice Settings</b>", menus.voice_menu(prefs, pitch))


@router.callback_query(F.data.startswith("menu:"))
async def menu(query: CallbackQuery, app: App):
    page = query.data.split(":")[1]
    user_id = query.from_user.id
    prefs = await app.repo.get_prefs(user_id)
    if page == "main":
        await _edit(query, welcome(app), menus.main_menu(prefs.lyrics))
    elif page == "stt":
        await _edit(query, "🎤 Send me a voice message or an audio file.\nमुझे ऑडियो भेजें।", menus.back_menu())
    elif page == "tts":
        await _edit(query, "📝 Send me text or a .txt file.\nमुझे टेक्स्ट या .txt फ़ाइल भेजें।", menus.back_menu())
    elif page == "help":
        await _edit(query, help_text(app), menus.back_menu())
    elif page == "lang":
        await _edit(query, "🌐 <b>Language</b>", menus.language_root(prefs.tts_lang, prefs.stt_lang))
    elif page == "voice":
        await _voice_screen(query, app)
    elif page == "voices":
        providers = app.tts.chain(await app.tts_provider())
        lang = prefs.tts_lang
        if not providers or (lang == "auto" and not providers[0].multilingual):
            await query.answer("First choose a voice language under 🌐. पहले भाषा चुनें।", show_alert=True)
            return
        await _edit(query, "🗣️ Choose a voice", menus.voices_menu(providers[0].voices(lang), prefs.voice))
    elif page == "style":
        await _edit(query, style_text(prefs.style), menus.style_menu(prefs.style))
    elif page == "files":
        files = await app.repo.list_files(user_id)
        text = "📂 <b>My Files</b>\nTap to receive again." if files else "📂 No files yet. अभी कोई फ़ाइल नहीं।"
        await _edit(query, text, menus.files_menu(files))
    await query.answer()


@router.callback_query(F.data.startswith("langmenu:"))
async def language_list(query: CallbackQuery, app: App):
    kind = query.data.split(":")[1]
    prefs = await app.repo.get_prefs(query.from_user.id)
    current = prefs.tts_lang if kind == "tts" else prefs.stt_lang
    await _edit(query, "Choose a language / भाषा चुनें", menus.language_menu(kind, current))
    await query.answer()


@router.callback_query(F.data.startswith("lang:"))
async def set_language(query: CallbackQuery, app: App):
    _, kind, code = query.data.split(":")
    if kind not in ("tts", "stt") or code not in menus.LANGUAGES:
        return await query.answer()
    prefs = await app.repo.get_prefs(query.from_user.id)
    if kind == "tts":
        prefs.tts_lang, prefs.voice = code, ""
    else:
        prefs.stt_lang = code
    await app.repo.save_prefs(query.from_user.id, prefs)
    await _edit(query, "🌐 <b>Language</b>", menus.language_root(prefs.tts_lang, prefs.stt_lang))
    await query.answer("Saved ✅")


@router.callback_query(F.data.startswith("set:"))
async def set_option(query: CallbackQuery, app: App):
    _, key, value = query.data.split(":")
    prefs = await app.repo.get_prefs(query.from_user.id)
    if key == "gender" and value in ("female", "male"):
        prefs.gender, prefs.voice = value, ""
    elif key == "speed" and value in ("10", "-10"):
        prefs.speed = max(-50, min(100, prefs.speed + int(value)))
    elif key == "pitch" and value in ("2", "-2"):
        prefs.pitch = max(-20, min(20, prefs.pitch + int(value)))
    elif key == "audio_format" and value in ("mp3", "wav", "ogg"):
        prefs.audio_format = value
    elif key == "srt":
        prefs.srt = not prefs.srt
    else:
        return await query.answer()
    await app.repo.save_prefs(query.from_user.id, prefs)
    await _voice_screen(query, app)
    await query.answer("Saved ✅")


@router.callback_query(F.data.startswith("voice:"))
async def set_voice(query: CallbackQuery, app: App):
    prefs = await app.repo.get_prefs(query.from_user.id)
    prefs.voice = query.data.removeprefix("voice:")
    # Remember the gender too, so a fallback engine uses a matching voice.
    providers = app.tts.chain(await app.tts_provider())
    if prefs.voice and providers:
        lang = "en" if prefs.tts_lang == "auto" else prefs.tts_lang
        for voice in providers[0].voices(lang):
            if voice.id == prefs.voice:
                prefs.gender = voice.gender
    await app.repo.save_prefs(query.from_user.id, prefs)
    await _voice_screen(query, app)
    await query.answer("Saved ✅")


@router.callback_query(F.data.startswith("file:"))
async def resend_file(query: CallbackQuery, app: App, bot: Bot):
    record = await app.repo.get_file(query.from_user.id, query.data.split(":")[1])
    if not record:
        return await query.answer("Not found", show_alert=True)
    chat_id = query.message.chat.id
    ext = record["name"].rsplit(".", 1)[-1]
    send = {"mp3": bot.send_audio, "ogg": bot.send_voice}.get(ext, bot.send_document)
    try:
        await send(chat_id, record["file_id"])
        await query.answer()
    except TelegramAPIError:
        await query.answer("Telegram could not resend this file.", show_alert=True)


@router.callback_query(F.data == "files:clear")
async def clear_files(query: CallbackQuery, app: App):
    await app.repo.clear_files(query.from_user.id)
    await _edit(query, "📂 List cleared.", menus.back_menu())
    await query.answer()


@router.callback_query(F.data.startswith("cancel:"))
async def cancel_job(query: CallbackQuery, app: App):
    user_id = query.from_user.id
    ok = await app.queue.cancel(query.data.split(":")[1], user_id, app.access.is_admin(user_id))
    if ok:
        await query.message.edit_text("✖️ Cancelled / रद्द किया गया")
    await query.answer("Cancelled" if ok else "Nothing to cancel")
