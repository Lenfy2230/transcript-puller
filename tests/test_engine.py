"""Engine tests: skip-before-download, no clutter in Downloads, per-account folders."""
import csv
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from tp import engine as E

PAGE = "http://127.0.0.1:8765/page.html"


def cfg(tmp, **kw):
    c = SimpleNamespace(transcripts_dir=str(tmp / "Downloads" / "Transcripts"),
                        videos_dir=str(tmp / "Downloads" / "TikTok Videos"), keep_videos=False,
                        model="small", language="", formats={"txt", "srt"}, use_existing=True,
                        youtube=True, overwrite=False, recursive=True, browser="none")
    c.__dict__.update(kw)
    return c


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "Downloads").mkdir()
    return tmp_path


def run(c, urls):
    logs = []
    res = E.download_job(c, urls, logs.append, lambda *a: None, threading.Event())
    return res, logs


def test_offline_keys():
    assert E.offline_key("https://www.tiktok.com/@somecreator/video/7433812345678901234?lang=en") \
        == "TikTok:7433812345678901234"
    assert E.offline_key("https://www.youtube.com/watch?v=dQw4w9WgXcQ") == "Youtube:dQw4w9WgXcQ"
    assert E.offline_key("https://www.tiktok.com/@somecreator") is None          # a profile, not one video
    assert E.offline_key("https://www.youtube.com/@somechannel/videos") is None


def test_done_videos_are_skipped_without_network(home):
    c = cfg(home)
    out = Path(c.transcripts_dir) / "somecreator"
    out.mkdir(parents=True)
    t = out / "x.transcript.txt"
    t.write_text("hello")
    with open(Path(c.transcripts_dir) / E.INDEX_NAME, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=E.INDEX_FIELDS)
        w.writeheader()
        w.writerow({"video": "TikTok:7433812345678901234", "transcript": str(t), "uploader": "somecreator"})
    # TikTok itself is unreachable from this test machine, so any network attempt would show up as a failure
    res, logs = run(c, ["https://www.tiktok.com/@somecreator/video/7433812345678901234",
                        "https://www.tiktok.com/@somecreator/photo/7300000000000000000"])
    assert res["skipped"] == 1 and res["failed"] == 0 and res["new"] == 0, logs
    assert any("1 already transcribed (skipped), 0 to do" in l for l in logs)


def test_legacy_done_links_respected_and_folded(home):
    c = cfg(home)
    root = Path(c.transcripts_dir)
    root.mkdir(parents=True)
    (root / "done_links.txt").write_text("TikTok:7433812345678901234\n")
    res, logs = run(c, ["https://www.tiktok.com/@a/video/7433812345678901234"])
    assert res["skipped"] == 1 and res["failed"] == 0


def test_captions_only_no_clutter_and_layout(home):
    c = cfg(home)
    root = Path(c.transcripts_dir)
    root.mkdir(parents=True)
    dl = home / "Downloads"
    (dl / "Unknown").mkdir()                          # empty leftover from the old version
    (dl / "somecreator").mkdir()                     # non-matching account → untouched
    (dl / "keepme").mkdir()
    (dl / "keepme" / "a.txt").write_text("x")
    (root / "Unknown - ALL TRANSCRIPTS.txt").write_text("old top-level combined file")
    res, logs = run(c, [PAGE])
    assert res["new"] == 1 and res["failed"] == 0, logs
    acct = root / "Unknown"
    files = sorted(p.name for p in acct.iterdir())
    assert "Unknown - ALL TRANSCRIPTS.txt" in files
    assert any(f.endswith(".transcript.txt") for f in files) and any(f.endswith(".transcript.srt") for f in files)
    assert "This caption came from the web page" in (acct / "Unknown - ALL TRANSCRIPTS.txt").read_text()
    top = sorted(p.name for p in root.iterdir())
    assert top == ["Unknown", E.INDEX_NAME], top                  # tidy top level
    assert not (Path(c.videos_dir)).exists()                     # nothing downloaded to keep
    assert not (dl / "Unknown").exists()                         # empty leftover removed
    assert (dl / "somecreator").exists() and (dl / "keepme" / "a.txt").exists()
    assert sorted(p.name for p in dl.iterdir()) == ["Transcripts", "keepme", "somecreator"]
    # second run: already done → nothing downloaded again
    res2, logs2 = run(c, [PAGE])
    assert res2["new"] == 0 and res2["skipped"] == 1 and res2["failed"] == 0, logs2


def test_keep_videos_go_to_videos_folder(home):
    c = cfg(home, keep_videos=True)
    res, logs = run(c, [PAGE])
    assert res["new"] == 1, logs
    vids = list(Path(c.videos_dir).rglob("*.mp4"))
    assert len(vids) == 1
    assert not any(p.suffix == ".mp4" for p in (home / "Downloads").iterdir())


def test_folder_scan_uses_infojson_key(home, tmp_path):
    import json
    c = cfg(home)
    src = tmp_path / "incoming" / "somecreator"
    src.mkdir(parents=True)
    (src / "v.mp4").write_bytes((Path("/tmp/site/clip.mp4")).read_bytes())
    (src / "v.en.vtt").write_text((Path("/tmp/site/clip.en.vtt")).read_text())
    (src / "v.info.json").write_text(json.dumps({"id": "7433812345678901234", "extractor_key": "TikTok",
                                                  "uploader": "somecreator", "title": "Pho"}))
    logs = []
    r = E.run_job(c, tmp_path / "incoming", logs.append, lambda *a: None, threading.Event())
    assert r["new"] == 1, logs
    # now a link to the same TikTok is recognised as done, with no download
    res, logs = run(c, ["https://www.tiktok.com/@somecreator/video/7433812345678901234"])
    assert res["skipped"] == 1 and res["failed"] == 0
    assert (Path(c.transcripts_dir) / "somecreator" / "somecreator - ALL TRANSCRIPTS.txt").exists()


def test_no_save_mode_writes_nothing_but_returns_text(home):
    c = cfg(home, save_files=False)
    got = []
    res = E.download_job(c, [PAGE], lambda m: None, lambda *a: None, threading.Event(), got.append)
    assert res["new"] == 1
    assert got and "This caption came from the web page" in got[0]["text"] and not got[0]["existing"]
    assert sorted(p.name for p in (home / "Downloads").iterdir()) == []      # nothing written at all


def test_done_single_link_shows_saved_text_instantly(home):
    c = cfg(home)
    out = Path(c.transcripts_dir) / "somecreator"
    out.mkdir(parents=True)
    t = out / "x.transcript.txt"
    t.write_text("saved words here")
    with open(Path(c.transcripts_dir) / E.INDEX_NAME, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=E.INDEX_FIELDS)
        w.writeheader()
        w.writerow({"video": "TikTok:7433812345678901234", "transcript": str(t), "uploader": "somecreator",
                    "title": "Pho"})
    got = []
    res = E.download_job(c, ["https://www.tiktok.com/@somecreator/video/7433812345678901234"],
                         lambda m: None, lambda *a: None, threading.Event(), got.append)
    assert res["failed"] == 0 and got[0]["text"] == "saved words here" and got[0]["existing"]


def test_youtube_channel_tabs_are_opened():
    """A channel link gives Videos/Shorts tabs; each must be opened, not treated as a video."""
    tabs = {
        "https://www.youtube.com/@chan/videos": {"_type": "playlist", "entries": [
            {"url": "https://www.youtube.com/watch?v=aaaaaaaaaaa", "id": "aaaaaaaaaaa", "ie_key": "Youtube"},
            {"url": "https://www.youtube.com/watch?v=bbbbbbbbbbb", "id": "bbbbbbbbbbb", "ie_key": "Youtube"}]},
        "https://www.youtube.com/@chan/shorts": {"_type": "playlist", "entries": [
            {"url": "https://www.youtube.com/shorts/ccccccccccc", "id": "ccccccccccc", "ie_key": "Youtube"}]},
    }

    class FakeYDL:
        def extract_info(self, url, download=False, process=False):
            return tabs[url]
    channel = {"_type": "playlist", "entries": [
        {"_type": "url", "url": "https://www.youtube.com/@chan/videos", "ie_key": "YoutubeTab"},
        {"_type": "url", "url": "https://www.youtube.com/@chan/shorts", "ie_key": "YoutubeTab"}]}
    got = list(E.expand_entries(FakeYDL(), channel, print))
    assert [k for _, k in got] == ["Youtube:aaaaaaaaaaa", "Youtube:bbbbbbbbbbb", "Youtube:ccccccccccc"]


def test_tiktok_profile_entries_are_videos():
    prof = {"_type": "playlist", "entries": [
        {"_type": "url", "url": "https://www.tiktok.com/@a/video/1111111111111111111", "id": "1111111111111111111", "ie_key": "TikTok"},
        {"_type": "url", "url": "https://www.tiktok.com/@a/photo/2222222222222222222", "id": "2222222222222222222", "ie_key": "TikTok"}]}
    got = list(E.expand_entries(None, prof, print))
    assert got == [("https://www.tiktok.com/@a/video/1111111111111111111", "TikTok:1111111111111111111")]


def test_parallel_downloads_keep_order_and_clean_up(home):
    import tempfile
    c = cfg(home)
    pages = [PAGE] + [f"http://127.0.0.1:8765/page{i}.html" for i in range(2, 7)]
    got = []
    before = set(Path(tempfile.gettempdir()).glob("TranscriptPuller-*"))
    res = E.download_job(c, pages, lambda m: None, lambda *a: None, threading.Event(), got.append)
    assert res["new"] == 6 and res["failed"] == 0
    titles = [r["title"].replace(" (1)", "") for r in got]
    assert titles == ["Test Page Video"] + [f"Test Page Video {i}" for i in range(2, 7)]
    assert set(Path(tempfile.gettempdir()).glob("TranscriptPuller-*")) == before      # temp work folder gone


def test_stop_midway(home):
    c = cfg(home)
    pages = [PAGE] + [f"http://127.0.0.1:8765/page{i}.html" for i in range(2, 7)]
    stop = threading.Event()
    n = []

    def on_result(r):
        n.append(r)
        stop.set()                      # stop right after the first video finishes
    res = E.download_job(c, pages, lambda m: None, lambda *a: None, stop, on_result)
    assert res["new"] == 1 and len(n) == 1


def test_links_added_mid_run_are_done_next(home):
    import queue
    c = cfg(home)
    first = [f"http://127.0.0.1:8765/page{i}.html" for i in range(2, 7)]
    inbox = queue.Queue()
    got = []

    def on_result(r):
        got.append(r["title"].replace(" (1)", ""))
        if len(got) == 1:
            inbox.put([PAGE])               # user pastes a new link while the run is going
    res = E.download_job(c, first, lambda m: None, lambda *a: None, threading.Event(), on_result, inbox)
    assert res["new"] == 6 and res["failed"] == 0
    assert got[0] == "Test Page Video 2" and got[1] == "Test Page Video"      # jumped the queue
    assert sorted(got[2:]) == [f"Test Page Video {i}" for i in range(3, 7)]


def test_unsaved_transcripts_are_remembered(home, tmp_path):
    hist = tmp_path / "apphistory"
    c = cfg(home, save_files=False, history_dir=str(hist))
    got = []
    r1 = E.download_job(c, [PAGE], lambda m: None, lambda *a: None, threading.Event(), got.append)
    assert r1["new"] == 1
    assert not (home / "Downloads" / "Transcripts").exists()          # nothing in your folders
    got2 = []
    r2 = E.download_job(c, [PAGE], lambda m: None, lambda *a: None, threading.Event(), got2.append)
    assert r2["new"] == 0 and r2["skipped"] == 1                       # not downloaded again
    assert got2 and got2[0]["existing"] and "This caption came from the web page" in got2[0]["text"]


def test_transcribe_again_redoes_one_done_video(home):
    c = cfg(home)
    r1, _ = run(c, [PAGE])
    assert r1["new"] == 1
    r2, _ = run(c, [PAGE])
    assert r2["new"] == 0 and r2["skipped"] == 1               # normally skipped
    r3, logs = run(c, [E.FORCE_PREFIX + PAGE])
    assert r3["new"] == 1 and r3["failed"] == 0, logs          # "Transcribe again" redoes it


def test_transcribe_again_with_offline_key_link(home):
    c = cfg(home)
    done = {"TikTok:7433812345678901234"}
    out = E._split_force([E.FORCE_PREFIX + "https://www.tiktok.com/@a/video/7433812345678901234"], done, set())
    assert out == ["https://www.tiktok.com/@a/video/7433812345678901234"] and not done
