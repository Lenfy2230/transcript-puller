"""On-screen text, description/pinned comment and the music check — using real examples."""
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from tp import engine as E
from tp import extras as X

LYRICS = [(0.0, 3.5, "In this beautiful"), (3.5, 7.8, "The sky opens, I feel your hand"),
          (7.8, 12.0, "Even in the rain, I am saved by you"), (12.0, 16.5, "Hallelujah, you are with me, Lord"),
          (16.5, 21.0, "Hallelujah, greatness is infinite")]
TUTORIAL = [(0.0, 3.0, "Stop cluttering your parts and folders with dozens of int value, string value, and bool value objects."),
            (3.0, 4.2, "Use attributes instead."),
            (4.2, 7.5, "Think of attributes like built-in sticky notes attached directly to any instance in studio."),
            (7.5, 10.5, "You can read and change them from scripts without creating extra objects in the Explorer."),
            (10.5, 11.5, "That's it for today.")]
CHAT = [(0.0, 2.0, "okay so what do I even type here chat"), (2.0, 4.5, "bro just tell it what you want, be specific"),
        (4.5, 7.0, "nah you gotta give it the whole context first"), (7.0, 9.0, "alright let's see what it does")]


def test_lyrics_are_flagged():
    music, why = X.looks_like_music(LYRICS, "What is task.delay in roblox studio!? #roblox #robloxstudio #tutorial")
    assert music, why


def test_real_speech_is_not_flagged():
    assert not X.looks_like_music(TUTORIAL, "STOP Using Value Instances in Roblox Studio! #roblox #robloxstudio")[0]
    assert not X.looks_like_music(CHAT, "xQc get help from Potato to prompt better #xqc #game #claude")[0]
    assert not X.looks_like_music(CHAT, "")[0]                       # no title to compare with
    assert X.looks_like_music([(0, 5, "♪ la la la ♪")], "")[0]


def test_description_cleaning():
    assert X.clean_description("#roblox #robloxstudio #devzoozle") == ""
    d = X.clean_description("Script in the comments! Use attributes for configs #roblox #fyp")
    assert d == "Script in the comments! Use attributes for configs"
    assert X.same_as_title("STOP Using Value Instances in Roblox Studio! ❌ #roblox",
                           "STOP Using Value Instances in Roblox Studio! ❌ #roblox #robloxstudio ...")
    assert not X.same_as_title("Full code: local x = part:GetAttribute('Locked')", "STOP using value instances")


@pytest.mark.skipif(not X.ocr_available(), reason="OCR not installed")
def test_onscreen_text_read_in_order_without_watermarks():
    blocks = X.read_onscreen_text(Path("/tmp/site/ocr.mp4"), "devzoozle")
    joined = " | ".join(blocks).lower()
    assert "stop using value instances" in joined
    assert "use attributes instead" in joined
    assert "getattribute" in joined.replace(" ", "")
    assert joined.index("stop using") < joined.index("use attributes") < joined.replace(" ", "").index("getattribute")
    assert "tiktok" not in joined and "devzoozle" not in joined
    assert len(blocks) == 3                                     # repeated screens collapsed


@pytest.mark.skipif(not X.ocr_available(), reason="OCR not installed")
def test_song_video_gives_onscreen_text_not_lyrics(tmp_path, monkeypatch):
    class FakeWhisper:
        device = "cpu"

        def __init__(self, *a, **k):
            pass

        def transcribe(self, path, lang, on_progress, stop_event):
            return list(LYRICS), "en"
    monkeypatch.setattr(E, "Whisper", FakeWhisper)
    c = SimpleNamespace(transcripts_dir=str(tmp_path / "T"), videos_dir=str(tmp_path / "V"), keep_videos=False,
                        model="turbo", language="", formats={"txt", "srt"}, use_existing=True, youtube=True,
                        overwrite=False, recursive=True, browser="none", save_files=True, ocr_mode="auto", extras=True)
    got = []
    res = E.download_job(c, ["http://127.0.0.1:8765/page_ocr.html"], print, lambda *a: None,
                         threading.Event(), got.append)
    assert res["new"] == 1 and res["failed"] == 0
    text = got[0]["text"]
    assert text.startswith("[On-screen text]")
    assert "Use attributes instead" in text
    assert "[Audio — sounds like a song, not speech]" in text and text.index("Hallelujah") > text.index("Use attributes")
    assert got[0]["source"].startswith("♪ music")
    saved = list((tmp_path / "T").rglob("*.transcript.txt"))[0].read_text()
    assert saved.startswith("[On-screen text]")
