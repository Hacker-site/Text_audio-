from dataclasses import asdict
from types import SimpleNamespace

import pytest
from conftest import FakeBot, FakeSTT, FakeTTS, make_settings, tone

from database.repo import Preferences
from services.storage.large_files import LargeFileDownloader
from services.storage.tempfiles import JobStorage
from services.stt.manager import STTManager
from services.stt.openai_compatible import _is_noise
from services.stt.transcript import ChunkResult, Segment, to_lyrics
from services.tts.manager import TTSManager
from utils.errors import BotError
from workers.processors import Processor


class FakeMTProto:
    def __init__(self, data: bytes, owner: int):
        self.data, self.owner, self.logins = data, owner, 0

    async def start(self, bot_token):
        self.logins += 1

    async def get_messages(self, entity, ids):
        assert entity is None
        return SimpleNamespace(file=SimpleNamespace(size=len(self.data)),
                               peer_id=SimpleNamespace(user_id=self.owner))

    async def download_media(self, message, file):
        with open(file, "wb") as handle:
            handle.write(self.data)
        return file

    async def disconnect(self):
        pass


async def test_large_download_checks_owner_and_size(tmp_path):
    fake = FakeMTProto(b"x" * 100, owner=5)
    downloader = LargeFileDownloader(1, "h", "t", factory=lambda *_: fake)
    await downloader.download(5, 10, tmp_path / "a", 1000)
    await downloader.download(5, 11, tmp_path / "b", 1000)
    assert (tmp_path / "a").read_bytes() == fake.data and fake.logins == 1
    for chat, limit, code in ((6, 1000, "download"), (5, 10, "file_too_large")):
        with pytest.raises(BotError) as error:
            await downloader.download(chat, 10, tmp_path / "c", limit)
        assert error.value.code == code


def test_api_credentials_raise_the_download_limit(tmp_path):
    assert make_settings(tmp_path).max_download_mb == 20
    settings = make_settings(tmp_path, TELEGRAM_API_ID=1, TELEGRAM_API_HASH="h")
    assert settings.max_download_mb == 500 and settings.max_upload_mb == 47


def test_lyrics_contain_only_words():
    segments = [Segment(0, 2, "♪ पहली पंक्ति ♪"), Segment(2, 3, "[Music]"), Segment(3, 5, "दूसरी पंक्ति। तीसरी पंक्ति"),
                Segment(12, 14, "Fourth line")]
    assert to_lyrics(segments) == "पहली पंक्ति\nदूसरी पंक्ति।\nतीसरी पंक्ति\n\nFourth line"


async def test_big_song_in_song_mode_sends_only_txt(tmp_path, repo):
    settings = make_settings(tmp_path, TELEGRAM_API_ID=1, TELEGRAM_API_HASH="h")
    song = tone(tmp_path / "s.wav", 2).read_bytes()
    bot = FakeBot()                      # has no cloud files: the large path must be used
    fake = FakeMTProto(song, owner=1)
    storage = JobStorage(settings.jobs_dir)
    processor = Processor(bot, settings, repo, storage, TTSManager(settings, {"fake": FakeTTS()}),
                          STTManager(settings, {"fake": FakeSTT()}),
                          LargeFileDownloader(1, "h", "t", factory=lambda *_: fake))
    payload = {"prefs": asdict(Preferences(lyrics=True)), "provider": "fake", "file_id": "big",
               "message_id": 7, "size": 30 * 1024 * 1024, "ext": ".wav", "name": "song"}
    await processor({"id": "ab" * 8, "user_id": 1, "chat_id": 1, "kind": "stt", "payload": payload})
    assert [item for kind, item in bot.sent if kind == "document"] == ["song.txt"]
    assert ("message", "Part 0.") in bot.sent


def test_impossible_api_id_only_disables_large_files(tmp_path):
    settings = make_settings(tmp_path, TELEGRAM_API_ID=999999999999, TELEGRAM_API_HASH="h")
    assert settings.telegram_api_id == 0 and settings.max_download_mb == 20


async def test_song_uses_short_pieces_and_one_language(tmp_path):
    asked = []

    class Song(FakeSTT):
        async def transcribe(self, path, language, duration):
            asked.append((language, duration))
            return ChunkResult([Segment(5.0, 6.0, f"line {path.stem}")], "Urdu")

    manager = STTManager(make_settings(tmp_path), {"fake": Song()})
    result = await manager.transcribe(tone(tmp_path / "s.wav", 130), "auto", "fake", tmp_path, song=True)
    assert len(asked) >= 4 and all(seconds <= 48.1 for _, seconds in asked)
    assert [language for language, _ in asked] == [None] + ["hi"] * (len(asked) - 1)
    assert len(result.lyrics.split("line")) - 1 == len(asked)


def test_invented_text_is_dropped():
    assert _is_noise({"no_speech_prob": 0.95, "avg_logprob": -1.4})
    assert not _is_noise({"no_speech_prob": 0.95, "avg_logprob": -0.3})     # sung but clear
    assert to_lyrics([Segment(0, 1, "Thanks for watching!"), Segment(1, 2, "तुम ही हो")]) == "तुम ही हो"
