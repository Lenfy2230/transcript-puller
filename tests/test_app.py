import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])
from tp import app as A  # noqa: E402


def test_old_settings_migrate(tmp_path, monkeypatch):
    monkeypatch.setenv("TP_HOME", str(tmp_path / "cfg"))
    old = A.Path(A.__file__).resolve().parent.parent / "settings.json"
    existed = old.exists()
    assert not existed
    old.write_text(json.dumps({"folder": "C:/Users/snale/Downloads", "output": "folder", "model": "turbo",
                               "keep_videos": False, "formats": ["txt", "srt"]}))
    try:
        s = A.load_settings()
    finally:
        old.unlink()
    assert s["transcripts_dir"].replace("\\", "/") == "C:/Users/snale/Downloads/Transcripts"
    assert s["model"] == "turbo" and s["keep_videos"] is False


def test_profiles_remembered(tmp_path, monkeypatch):
    monkeypatch.setenv("TP_HOME", str(tmp_path / "cfg"))
    w = A.MainWindow(A.load_settings())
    w.upsert_profiles([{"url": "https://www.tiktok.com/@somecreator?lang=en", "name": "somecreator", "videos": 307}])
    w.upsert_profiles([{"url": "https://www.tiktok.com/@somecreator", "name": "somecreator", "videos": 309}])
    s = A.load_settings()
    assert len(s["profiles"]) == 1 and s["profiles"][0]["videos"] == 309
    assert w.check_btn.text() == "⟳ Check for new videos" and w.check_btn.isEnabled()
    w.close()


def test_window_shows_and_copies_transcript(tmp_path, monkeypatch):
    import time
    monkeypatch.setenv("TP_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("HOME", str(tmp_path))
    s = A.load_settings()
    s["transcripts_dir"] = str(tmp_path / "Transcripts")
    w = A.MainWindow(s)
    w.save_files.setChecked(False)
    w.links.setPlainText("http://127.0.0.1:8765/page.html")
    w.start_links()
    t = time.time()
    while w.worker is not None and time.time() - t < 60:
        app.processEvents()
        time.sleep(0.02)
    assert w.results.count() == 1
    assert "This caption came from the web page" in w.viewer.toPlainText()
    assert "This caption came from the web page" in QApplication.clipboard().text()   # auto-copied
    assert "copied to clipboard" in w.status.text()
    assert not (tmp_path / "Transcripts").exists()
    QApplication.clipboard().setText("")
    w.copy_btn.click()
    assert "second caption line" in QApplication.clipboard().text()
    w.close()


def test_add_links_while_running(tmp_path, monkeypatch):
    import time
    monkeypatch.setenv("TP_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("HOME", str(tmp_path))
    s = A.load_settings()
    s["transcripts_dir"] = str(tmp_path / "Transcripts")
    w = A.MainWindow(s)
    w.links.setPlainText("\n".join(f"http://127.0.0.1:8765/page{i}.html" for i in range(2, 7)))
    w.start_links()
    app.processEvents()
    w.links.setPlainText("http://127.0.0.1:8765/page.html")
    app.processEvents()
    assert w.go.text().strip().startswith("＋") and w.go.isEnabled()
    w.go.click()
    assert w.links.toPlainText() == ""
    t = time.time()
    while w.worker is not None and time.time() - t < 90:
        app.processEvents()
        time.sleep(0.02)
    assert w.results.count() == 6, [w.results.item(i).text() for i in range(w.results.count())]
    assert w.go.text().strip().startswith("⬇")
    w.close()


def test_batched_off_by_default_and_waiting_counter(tmp_path, monkeypatch):
    monkeypatch.setenv("TP_HOME", str(tmp_path / "cfg"))
    w = A.MainWindow(A.load_settings())
    assert w.batched.isChecked() is False and w._collect().batched is False

    class FakeWorker:
        mode = "links"

        def __init__(self):
            import queue
            self.inbox = queue.Queue()
    w.worker = FakeWorker()
    w.links.setPlainText("https://www.tiktok.com/@a/video/1111111111111111111\nhttps://www.tiktok.com/@a/video/2222222222222222222")
    w.start_links()
    assert w.waiting_added == 2 and "2 added links waiting" in w.status.text()
    w.append_log("＋ 2 link(s) added — doing them next.")
    assert w.waiting_added == 0
    w.worker = None
    w.close()


def test_transcribe_again_button_only_for_done_videos(tmp_path, monkeypatch):
    monkeypatch.setenv("TP_HOME", str(tmp_path / "cfg"))
    w = A.MainWindow(A.load_settings())
    w.show()
    w.add_result({"title": "new one", "uploader": "a", "url": "https://x/1", "text": "hi", "words": 1,
                  "source": "captions", "existing": False})
    w.results.setCurrentRow(0)
    assert not w.again_btn.isVisible()
    w.add_result({"title": "old one", "uploader": "a", "url": "https://x/2", "text": "hey", "words": 1,
                  "source": "already transcribed", "existing": True})
    w.results.setCurrentRow(1)
    assert w.again_btn.isVisible()
    started = []
    w.start = lambda mode, payload, status, fresh=True: started.append(payload)
    w.again_btn.click()
    assert started == [[A.E.FORCE_PREFIX + "https://x/2"]]
    w.close()
