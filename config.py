"""Configuration loaded only from environment variables (or a local .env file)."""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    load_dotenv = None

MB = 1024 * 1024


class ConfigError(RuntimeError):
    pass


def _str(env, key: str, default: str = "") -> str:
    value = (env.get(key) or "").strip()
    # Hosting dashboards keep quotes literally, which silently breaks API keys.
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1].strip()
    return value or default


def _int(env, key: str, default: int, minimum: int = 0) -> int:
    raw = _str(env, key)
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{key} must be a whole number, got {raw!r}") from exc
    if value < minimum:
        raise ConfigError(f"{key} must be at least {minimum}")
    return value


def _bool(env, key: str, default: bool) -> bool:
    raw = _str(env, key).lower()
    return default if not raw else raw in {"1", "true", "yes", "on"}


def _list(env, key: str, default: str = "") -> tuple[str, ...]:
    return tuple(p.strip() for p in _str(env, key, default).split(",") if p.strip())


@dataclass(frozen=True)
class Settings:
    bot_token: str = field(repr=False)
    admin_ids: frozenset[int]
    bot_name: str = "WEBCYBER AI VOICE BOT"
    bot_username: str = ""
    default_mode: str = "private"

    data_dir: Path = Path("data")
    database_url: str = field(default="sqlite:///data/bot.db", repr=False)

    github_backup_repo: str = ""
    github_backup_token: str = field(default="", repr=False)
    github_backup_interval: int = 300

    telegram_api_url: str = ""
    telegram_api_local: bool = False
    telegram_api_id: int = 0
    telegram_api_hash: str = field(default="", repr=False)
    max_download_mb: int = 20
    max_upload_mb: int = 47

    tts_provider: str = "edge"
    tts_fallbacks: tuple[str, ...] = ()
    tts_chunk_chars: int = 2500
    max_tts_chars: int = 200_000
    tts_concurrency: int = 3
    google_tts_api_key: str = field(default="", repr=False)
    openai_tts_api_key: str = field(default="", repr=False)
    openai_tts_base_url: str = "https://api.openai.com/v1"
    openai_tts_model: str = "tts-1"
    gemini_api_key: str = field(default="", repr=False)
    gemini_tts_model: str = "gemini-3.8-flash-tts,gemini-3.8-flash-lite-tts"

    gemini_stt_model: str = "gemini-3.8-flash"
    stt_provider: str = "faster_whisper"
    stt_fallbacks: tuple[str, ...] = ()
    whisper_model: str = "small"
    whisper_device: str = "cpu"
    whisper_compute_type: str = "int8"
    stt_api_key: str = field(default="", repr=False)
    stt_api_base_url: str = "https://api.groq.com/openai/v1"
    stt_api_model: str = "whisper-large-v3"
    stt_chunk_seconds: int = 600
    max_audio_minutes: int = 240

    workers: int = 2
    max_queue_size: int = 100
    max_active_jobs_per_user: int = 2
    job_timeout: int = 7200
    request_timeout: int = 180
    ffmpeg_timeout: int = 1800
    retries: int = 3
    rate_limit_messages: int = 30
    rate_limit_jobs_per_hour: int = 20
    temp_ttl_hours: int = 24
    log_level: str = "INFO"
    health_port: int = 0
    keepalive_url: str = ""

    @property
    def max_download_bytes(self) -> int:
        return self.max_download_mb * MB

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * MB

    @property
    def jobs_dir(self) -> Path:
        return self.data_dir / "jobs"


def load_settings(env: dict | None = None) -> Settings:
    if env is None:
        if load_dotenv:
            load_dotenv()
        env = dict(os.environ)

    token = _str(env, "BOT_TOKEN")
    if not token or ":" not in token:
        raise ConfigError("BOT_TOKEN is missing or invalid. Create a bot with @BotFather and set it in .env")
    try:
        admins = frozenset(int(x) for x in _list(env, "ADMIN_IDS"))
    except ValueError as exc:
        raise ConfigError("ADMIN_IDS must be comma-separated numeric Telegram user IDs") from exc
    if not admins:
        raise ConfigError("ADMIN_IDS is required (your numeric Telegram ID, e.g. from @userinfobot)")

    mode = _str(env, "BOT_MODE", "private").lower()
    if mode not in {"public", "private"}:
        raise ConfigError("BOT_MODE must be 'public' or 'private'")

    api_url = _str(env, "TELEGRAM_API_URL").rstrip("/")
    api_local = _bool(env, "TELEGRAM_API_LOCAL", False)
    # Telegram's cloud Bot API: 20 MB download, 50 MB upload. A local server allows 2000 MB.
    cap_down, cap_up = (2000, 2000) if api_url and api_local else (20, 47)
    api_id = _int(env, "TELEGRAM_API_ID", 0)
    api_hash = _str(env, "TELEGRAM_API_HASH")
    if api_id > 2**31 - 1:   # a wrong value must not break the bot, only large downloads
        logging.getLogger(__name__).warning(
            "TELEGRAM_API_ID is wrong (too big). Copy 'App api_id' from my.telegram.org. "
            "Files over 20 MB are disabled until then.")
        print("WARNING: TELEGRAM_API_ID is wrong (too big): files over 20 MB are disabled", flush=True)
        api_id = 0
    default_down = cap_down
    if api_id and api_hash and not api_url:   # files over 20 MB are fetched with MTProto
        cap_down, default_down = 2000, 500
    data_dir = Path(_str(env, "DATA_DIR", "data")).resolve()

    database_url = _str(env, "DATABASE_URL", f"sqlite:///{data_dir / 'bot.db'}")
    backup_repo = _str(env, "GITHUB_BACKUP_REPO").removeprefix("https://github.com/").strip("/")
    backup_repo = backup_repo.removesuffix(".git")
    backup_token = _str(env, "GITHUB_BACKUP_TOKEN")
    if bool(backup_repo) != bool(backup_token):
        raise ConfigError("Set both GITHUB_BACKUP_REPO and GITHUB_BACKUP_TOKEN, or neither")
    if backup_repo and (backup_repo.count("/") != 1 or not database_url.startswith("sqlite:///")):
        raise ConfigError("GitHub backup needs GITHUB_BACKUP_REPO as owner/name and the default SQLite database")

    s_int = lambda key, default, minimum=1: _int(env, key, default, minimum)  # noqa: E731
    return Settings(
        bot_token=token,
        admin_ids=admins,
        bot_name=_str(env, "BOT_NAME", "WEBCYBER AI VOICE BOT"),
        bot_username=_str(env, "BOT_USERNAME").lstrip("@"),
        default_mode=mode,
        data_dir=data_dir,
        database_url=database_url,
        github_backup_repo=backup_repo,
        github_backup_token=backup_token,
        github_backup_interval=s_int("GITHUB_BACKUP_INTERVAL", 300, 30),
        telegram_api_url=api_url,
        telegram_api_local=api_local,
        telegram_api_id=api_id,
        telegram_api_hash=api_hash,
        max_download_mb=min(s_int("MAX_DOWNLOAD_MB", default_down), cap_down),
        max_upload_mb=min(s_int("MAX_UPLOAD_MB", cap_up), cap_up),
        tts_provider=_str(env, "TTS_PROVIDER", "edge"),
        tts_fallbacks=_list(env, "TTS_FALLBACK_PROVIDERS", "edge"),
        gemini_api_key=_str(env, "GEMINI_API_KEY"),
        gemini_tts_model=_str(env, "GEMINI_TTS_MODEL", "gemini-3.8-flash-tts,gemini-3.8-flash-lite-tts"),
        tts_chunk_chars=s_int("TTS_CHUNK_CHARS", 2500, 100),
        max_tts_chars=s_int("MAX_TTS_CHARS", 200_000),
        tts_concurrency=s_int("TTS_CONCURRENCY", 3),
        google_tts_api_key=_str(env, "GOOGLE_TTS_API_KEY"),
        openai_tts_api_key=_str(env, "OPENAI_TTS_API_KEY"),
        openai_tts_base_url=_str(env, "OPENAI_TTS_BASE_URL", "https://api.openai.com/v1").rstrip("/"),
        openai_tts_model=_str(env, "OPENAI_TTS_MODEL", "tts-1"),
        gemini_stt_model=_str(env, "GEMINI_STT_MODEL", "gemini-3.8-flash"),
        stt_provider=_str(env, "STT_PROVIDER", "openai" if _str(env, "STT_API_KEY") else "faster_whisper"),
        stt_fallbacks=_list(env, "STT_FALLBACK_PROVIDERS"),
        whisper_model=_str(env, "WHISPER_MODEL", "small"),
        whisper_device=_str(env, "WHISPER_DEVICE", "cpu"),
        whisper_compute_type=_str(env, "WHISPER_COMPUTE_TYPE", "int8"),
        stt_api_key=_str(env, "STT_API_KEY"),
        stt_api_base_url=_str(env, "STT_API_BASE_URL", "https://api.groq.com/openai/v1").rstrip("/"),
        stt_api_model=_str(env, "STT_API_MODEL", "whisper-large-v3"),
        stt_chunk_seconds=s_int("STT_CHUNK_SECONDS", 600, 10),
        max_audio_minutes=s_int("MAX_AUDIO_MINUTES", 240),
        workers=s_int("WORKERS", 2),
        max_queue_size=s_int("MAX_QUEUE_SIZE", 100),
        max_active_jobs_per_user=s_int("MAX_ACTIVE_JOBS_PER_USER", 2),
        job_timeout=s_int("JOB_TIMEOUT", 7200, 30),
        request_timeout=s_int("REQUEST_TIMEOUT", 180, 5),
        ffmpeg_timeout=s_int("FFMPEG_TIMEOUT", 1800, 10),
        retries=s_int("RETRIES", 3),
        rate_limit_messages=s_int("RATE_LIMIT_MESSAGES_PER_MINUTE", 30),
        rate_limit_jobs_per_hour=s_int("RATE_LIMIT_JOBS_PER_HOUR", 20),
        temp_ttl_hours=s_int("TEMP_TTL_HOURS", 24),
        log_level=_str(env, "LOG_LEVEL", "INFO").upper(),
        health_port=_int(env, "PORT", 0),
        keepalive_url=_str(env, "KEEPALIVE_URL", _str(env, "RENDER_EXTERNAL_URL")),
    )
