"""Shared fixtures. Speech providers and Telegram are faked; FFmpeg is real."""
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from config import load_settings  # noqa: E402
from database.db import Database  # noqa: E402
from database.repo import Repo  # noqa: E402
from services.stt.base import STTProvider  # noqa: E402
from services.stt.transcript import ChunkResult, Segment  # noqa: E402
from services.tts.base import TTSProvider, Voice  # noqa: E402

ADMIN = 1000


def make_settings(tmp_path, **env):
    base = {"BOT_TOKEN": "123456:TEST", "ADMIN_IDS": str(ADMIN), "DATA_DIR": str(tmp_path / "data"),
            "TTS_PROVIDER": "fake", "STT_PROVIDER": "fake"}
    base.update({k: str(v) for k, v in env.items()})
    return load_settings(base)


@pytest.fixture
def settings(tmp_path):
    return make_settings(tmp_path)


@pytest_asyncio.fixture
async def repo(tmp_path):
    db = Database(f"sqlite:///{tmp_path / 'test.db'}")
    await db.connect()
    yield Repo(db)
    await db.close()


def tone(path: Path, seconds: float, frequency: int = 440) -> Path:
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    f"sine=frequency={frequency}:duration={seconds}", str(path)], check=True)
    return path


def tones_with_pauses(path: Path, count: int, on: float = 4, off: float = 1) -> Path:
    expr = f"if(lt(mod(t\\,{on + off})\\,{on})\\,0.5*sin(2*PI*440*t)\\,0)"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    f"aevalsrc={expr}:d={count * (on + off)}", str(path)], check=True)
    return path


class FakeTTS(TTSProvider):
    name = "fake"
    max_chars = 200

    def __init__(self, fail_times: int = 0, error: Exception | None = None):
        self.calls: list[str] = []
        self.fail_times, self.error = fail_times, error

    def available(self):
        return True

    def voices(self, lang):
        return [Voice("f", lang, "female", "Fake F"), Voice("m", lang, "male", "Fake M")]

    async def synthesize(self, text, options, target):
        if self.error and self.fail_times > 0:
            self.fail_times -= 1
            raise self.error
        self.calls.append(text)
        tone(target.with_suffix(".wav"), 0.5).replace(target)


class FakeSTT(STTProvider):
    name = "fake"

    def __init__(self):
        self.calls: list[str] = []

    def available(self):
        return True

    async def transcribe(self, path, language, duration):
        self.calls.append(path.name)
        number = int(path.stem)
        return ChunkResult([Segment(3.0, 4.0, f"Part {number}.")], "en")


class FakeBot:
    """Records what would be sent to Telegram."""

    def __init__(self, files: dict[str, bytes] | None = None):
        self.files = files or {}
        self.sent: list[tuple[str, object]] = []
        self.edits: list[str] = []

    async def download(self, file_id, destination, timeout=30):
        Path(destination).write_bytes(self.files[file_id])

    async def edit_message_text(self, text, **kwargs):
        self.edits.append(text)

    async def send_message(self, chat_id, text, **kwargs):
        self.sent.append(("message", text))

    async def _media(self, kind, upload, attribute):
        name = upload.filename
        self.sent.append((kind, name))
        media = SimpleNamespace(file_id=f"id-{name}")
        return SimpleNamespace(**{"audio": None, "voice": None, "document": None, attribute: media})

    async def send_audio(self, chat_id, upload, **kwargs):
        return await self._media("audio", upload, "audio")

    async def send_voice(self, chat_id, upload, **kwargs):
        return await self._media("voice", upload, "voice")

    async def send_document(self, chat_id, upload, **kwargs):
        return await self._media("document", upload, "document")
