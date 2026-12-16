"""Transcript Puller — the app window."""
from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit, urlunsplit

from PySide6.QtCore import QRect, QThread, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QIcon, QImage, QLinearGradient, QPainter, QPainterPath, QPalette,
                           QPixmap)
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar,
                               QPushButton, QSplitter, QTabWidget, QTextBrowser, QVBoxLayout, QWidget)

from . import engine as E
from . import updater as U
from .version import VERSION

APP = "Transcript Puller"
ACCENT = "#22b07d"
HOME = Path.home()


# ------------------------------------------------------------------ settings
def config_dir() -> Path:
    if os.environ.get("TP_HOME"):
        d = Path(os.environ["TP_HOME"])
    elif sys.platform == "win32":
        d = Path(os.environ.get("APPDATA") or HOME / "AppData" / "Roaming") / "TranscriptPuller"
    else:
        d = HOME / ".config" / "TranscriptPuller"
    d.mkdir(parents=True, exist_ok=True)
    return d


DEFAULTS = {
    "transcripts_dir": str(HOME / "Downloads" / "Transcripts"),
    "videos_dir": str(HOME / "Downloads" / "TikTok Videos"),
    "keep_videos": False, "model": "small", "language": "", "browser": "none",
    "formats": ["srt", "txt"], "use_existing": True, "youtube": True, "overwrite": False, "recursive": True,
    "profiles": [], "last_update_check": 0, "geometry": None, "show_more": False,
    "save_files": True, "auto_copy": True, "last_app_check": 0, "batched": False,
    "ocr_mode": "auto", "extras": True,
}


def load_settings() -> dict:
    s = dict(DEFAULTS)
    p = config_dir() / "settings.json"
    old = Path(__file__).resolve().parent.parent / "settings.json"     # from the previous version
    try:
        if p.exists():
            s.update(json.loads(p.read_text(encoding="utf-8")))
        elif old.exists():
            o = json.loads(old.read_text(encoding="utf-8"))
            if o.get("output") == "custom" and o.get("custom_out"):
                s["transcripts_dir"] = o["custom_out"]
            elif o.get("folder"):
                s["transcripts_dir"] = str(Path(o["folder"]) / "Transcripts")
            for k in ("model", "language", "keep_videos", "use_existing", "youtube", "recursive"):
                if k in o:
                    s[k] = o[k]
            if o.get("formats"):
                s["formats"] = list(o["formats"])
    except Exception:
        pass
    if not p.exists() and not old.exists():
        # first run on this PC: the accurate model if the graphics card can run it, otherwise the light one
        from . import gpu
        s["model"] = "turbo" if gpu.gpu_libs_ready() else "small"
    if s.get("model") not in E.MODELS:
        s["model"] = "small"
    return s


def save_settings(s: dict):
    p = config_dir() / "settings.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(s, indent=2), encoding="utf-8")
    os.replace(tmp, p)


def normalize_profile(url: str) -> str:
    u = urlsplit(url.strip())
    return urlunsplit((u.scheme, u.netloc.lower(), u.path.rstrip("/"), "", ""))


# ------------------------------------------------------------------ look
def render_icon(s: int) -> QImage:
    img = QImage(s, s, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(0.5, 0.5, s - 1, s - 1, s * 0.22, s * 0.22)
    g = QLinearGradient(0, 0, s, s)
    g.setColorAt(0, QColor("#2fd39a"))
    g.setColorAt(1, QColor("#1a7fd6"))
    p.fillPath(path, g)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(255, 255, 255, 235))       # play triangle
    tri = QPainterPath()
    tri.moveTo(s * 0.20, s * 0.22)
    tri.lineTo(s * 0.20, s * 0.50)
    tri.lineTo(s * 0.42, s * 0.36)
    tri.closeSubpath()
    p.drawPath(tri)
    for i, w in enumerate((0.30, 0.62, 0.52, 0.40)):   # lines of text
        y = s * (0.22 + i * 0.15) if i == 0 else s * (0.42 + i * 0.13)
        x = s * 0.50 if i == 0 else s * 0.20
        ww = s * w if i else s * 0.30
        p.drawRoundedRect(QRect(int(x), int(y), int(ww), max(2, int(s * 0.07))), s * 0.03, s * 0.03)
    p.end()
    return img


def app_icon() -> QIcon:
    ic = QIcon()
    for s in (16, 24, 32, 48, 64, 128, 256):
        ic.addPixmap(QPixmap.fromImage(render_icon(s)))
    return ic


QSS = f"""
QWidget {{ font-size: 10pt; }}
QMainWindow, QDialog {{ background: #1e2027; }}
QLabel#muted {{ color: #9aa3b2; }}
QLabel#h1 {{ font-size: 15pt; font-weight: 700; }}
QLabel#section {{ font-size: 11pt; font-weight: 700; color: #e8eaf0; }}
QLabel#status {{ font-weight: 600; }}
QFrame#banner {{ background: #1f3a2b; border: 1px solid #2f6b47; border-radius: 8px; }}
QFrame#card {{ background: #23262e; border: 1px solid #30343f; border-radius: 10px; }}
QLineEdit, QComboBox, QPlainTextEdit, QListWidget, QTextBrowser {{
    background: #2a2d36; border: 1px solid #3a3e4a; border-radius: 6px; padding: 4px 6px; color: #e8eaf0;
    selection-background-color: {ACCENT}; }}
QPlainTextEdit#log {{ background: #16181d; font-family: Consolas, monospace; font-size: 9pt; }}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus {{ border-color: {ACCENT}; }}
QLineEdit:disabled {{ color: #6b7180; background: #24262d; }}
QComboBox QAbstractItemView {{ background: #2a2d36; selection-background-color: {ACCENT}; }}
QPushButton {{ background: #2f333e; border: 1px solid #3f4452; border-radius: 6px; padding: 6px 12px; color: #e8eaf0; }}
QPushButton:hover {{ background: #383d4a; }}
QPushButton:disabled {{ color: #6b7180; background: #262830; border-color: #30333c; }}
QPushButton#primary {{ background: {ACCENT}; border: none; color: white; font-weight: 700; padding: 9px 18px; font-size: 11pt; }}
QPushButton#primary:hover {{ background: #2fcf95; }}
QPushButton#primary:disabled {{ background: #24493c; color: #86a99b; }}
QPushButton#danger {{ background: #5a2a2e; border-color: #7a3439; }}
QPushButton#flat {{ background: transparent; border: none; color: #8fd9bd; padding: 2px 4px; }}
QListWidget::item {{ padding: 5px; border-radius: 4px; }}
QListWidget::item:selected {{ background: rgba(34,176,125,0.35); }}
QProgressBar {{ background: #2a2d36; border: 1px solid #3a3e4a; border-radius: 5px; height: 12px; text-align: center; color: #cfd5e1; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 4px; }}
QCheckBox {{ spacing: 7px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid #6b7180; border-radius: 4px; background: #2a2d36; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}
QCheckBox:disabled {{ color: #6b7180; }}
QToolTip {{ background: #2a2d36; color: #e8eaf0; border: 1px solid #3a3e4a; padding: 4px; }}
"""


def apply_theme(app):
    app.setStyle("Fusion")
    pal = QPalette()
    for role, col in {QPalette.Window: "#1e2027", QPalette.WindowText: "#e8eaf0", QPalette.Base: "#2a2d36",
                      QPalette.Text: "#e8eaf0", QPalette.Button: "#2f333e", QPalette.ButtonText: "#e8eaf0",
                      QPalette.Highlight: ACCENT, QPalette.HighlightedText: "#ffffff",
                      QPalette.ToolTipBase: "#2a2d36", QPalette.ToolTipText: "#e8eaf0",
                      QPalette.PlaceholderText: "#7c8494", QPalette.Link: "#8fd9bd"}.items():
        pal.setColor(role, QColor(col))
    app.setPalette(pal)
    app.setStyleSheet(QSS)


# ------------------------------------------------------------------ guide
GUIDE = f"""
<h2>How to use {APP}</h2>
<p><b>The usual way:</b> paste a TikTok profile link (or video links) into the box, click
<b>Download + transcribe</b>, wait. Your transcripts appear in the <b>Transcripts folder</b>, one folder per
account. Videos that already have a transcript are always skipped, so running it again on the same
profile only does the <i>new</i> videos.</p>

<h3>1 · Paste links</h3>
<ul>
<li><b>The big box</b> takes anything with links in it: one link per line, a whole Link Klipper CSV, or just a
profile link like <code>https://www.tiktok.com/@username</code> (that pulls every video on the profile).
Photo posts and duplicates are ignored. The counter underneath shows how many links it found.</li>
<li><b>Load .txt / .csv…</b> puts the links from a file (e.g. your <code>input_list.txt</code>) into the box.</li>
<li><b>Clear</b> empties the box.</li>
</ul>

<h3>Saved profiles</h3>
<ul>
<li>Every profile link you run is remembered here, with how many videos it had and when you last checked.</li>
<li><b>Check for new videos</b> runs the selected profiles again (or all of them if none is selected). Only
videos posted since your last run get downloaded and transcribed.</li>
<li><b>Remove</b> takes a profile off this list. Its transcripts stay where they are.</li>
</ul>

<h3>2 · Options</h3>
<ul>
<li><b>Keep videos</b> — <i>off</i> (recommended if you only want text): it grabs only TikTok's captions when a
video has them; otherwise it grabs the audio, transcribes it and deletes it straight away. Nothing is left in
your Downloads. <i>On</i>: the videos are saved in the <b>Videos folder</b> (one folder per account) as well.</li>
<li><b>⚡ Use my graphics card</b> (top right, only shows when it can help) — your PC has an NVIDIA card but
Whisper can't use it yet. One click downloads NVIDIA's support files (about 1 GB, once) and makes transcription
many times faster.</li>
<li><b>Speech model</b> — used for videos without captions. <b>small</b> is fine on any PC; <b>turbo</b> is
more accurate and fast if you have an NVIDIA graphics card; <b>tiny/base</b> are quickest but rough;
<b>medium/large-v3</b> are the most accurate but slow without a graphics card. Each model downloads once
the first time you use it.</li>
<li><b>Language</b> — <i>auto</i> detects it for each video. Pick one (e.g. <i>en</i>) if auto guesses wrong, or to
prefer captions in that language.</li>
<li><b>Sign-in</b> — leave on <b>None</b>. Only if TikTok refuses a profile or shows only some videos, pick the
browser you're logged in to TikTok with (Firefox works best; Chrome's login often can't be read on Windows).
Your login stays on your PC.</li>
<li><b>On-screen text</b> — reads the text shown in the video, for creators who put their tips on screen instead of
saying them. <i>When there's no speech</i> (default): only for videos with no talking, or where the audio is just
a song. <i>Always</i>: every video (slower). <i>Off</i>: speech only.</li>
<li><b>Description &amp; pinned comment</b> — also includes the video's description and the creator's pinned comment.
Pinned comments on TikTok may need <b>Sign-in</b> set to your browser.</li>
<li><b>Music check</b> (always on) — if the audio sounds like a song rather than someone talking, the lyrics aren't
used as the transcript; you get the on-screen text instead, and the lyrics are kept at the bottom, labelled.</li>
<li><b>Save .txt / .srt</b> — .txt is plain text; .srt has timestamps (opens in any video player or editor).</li>
<li><b>Save files</b> — <i>on</i>: transcripts are saved in the Transcripts folder and count as done next time.
<i>off</i>: nothing goes into your Transcripts folder — transcripts appear in the <b>Transcripts</b> tab for you to
copy. The app still remembers which videos you've done (and their text) in its own data folder, so they're never
downloaded twice, and pasting one again shows its text instantly.</li>
<li><b>More options</b>:
  <ul>
  <li><b>Use captions first</b> — use captions that come with a video before trying Whisper. Leave on.</li>
  <li><b>Try YouTube captions</b> — for YouTube links, fetch YouTube's own transcript. Leave on.</li>
  <li><b>Redo videos already done</b> — ignore the done list and transcribe everything again (e.g. with a
  better model). Off normally.</li>
  <li><b>Batched mode (big GPUs)</b> — transcribes several chunks at once. Faster on graphics cards with lots of
  memory (8 GB+); on smaller cards it can slow right down, so it's off by default.</li>
  <li><b>Include subfolders</b> — for <i>Transcribe videos on my PC</i>: also look inside folders within the
  folder you pick.</li>
  </ul></li>
</ul>

<h3>3 · Folders</h3>
<ul>
<li><b>Transcripts folder</b> — where everything is saved: one folder per account containing a
<code>.txt</code>/<code>.srt</code> per video and <code>&lt;account&gt; - ALL TRANSCRIPTS.txt</code> (the
whole profile in one file, oldest first, with date, title and link). <code>transcripts_index.csv</code> at the
top is a spreadsheet of every video — it's also the app's list of what's already done, so leave it there.</li>
<li><b>Videos folder</b> — only used when <i>Keep videos</i> is on.</li>
</ul>

<h3>Transcripts tab (bottom)</h3>
<ul>
<li>Each video appears in the list as it finishes. Click one to read it on the right.</li>
<li><b>📋 Copy</b> copies the transcript you're looking at. <b>Copy all</b> copies every transcript from this
run, each with its title and link on top. You can also select part of the text and press Ctrl+C.</li>
<li><b>Copy when finished</b> copies the result to your clipboard automatically when a run ends — so for a
single video you can just paste straight into Claude.</li>
<li>If you paste a link to a video you've already transcribed, its saved transcript is shown right away
(nothing is downloaded again). Want a fresh one anyway? Select it and click <b>↻ Transcribe again</b> — only that
video is redone. (Whole profiles still skip what's done; to redo a whole profile use <i>More options → Redo videos
already done</i>.)</li>
<li><b>Log</b> tab: what the app is doing, step by step.</li>
</ul>

<h3>Buttons at the bottom</h3>
<ul>
<li><b>Download + transcribe</b> — runs the links in the box. While a run is going, the button turns into
<b>＋ Add to current run</b>: paste more links and click it — they're done next (a single video jumps ahead of
the rest of a big profile).</li>
<li><b>Transcribe videos on my PC…</b> — pick a folder of videos you already downloaded (e.g. with your yt-dlp
.bat); it transcribes the ones not done yet.</li>
<li><b>Stop</b> — stops after the current step. Finished videos are kept; run again to continue. If a video
won't let go, the button turns into <b>Force stop</b>, which restarts the app.</li>
<li><b>Open transcripts folder</b> — opens it in File Explorer.</li>
</ul>

<h3>Good to know</h3>
<ul>
<li>If some videos fail (TikTok sometimes refuses at random), just click <b>Download + transcribe</b> again —
done ones are skipped and only the failed ones are retried.</li>
<li>yt-dlp (the downloader) updates itself in the background once a day, because TikTok changes often.</li>
<li><b>⟳ Update</b> (top right) checks for a new version of Transcript Puller and installs it in one click.
The app also checks by itself once a day and shows a green bar when an update is ready. Your settings,
transcripts and saved profiles are never touched by an update.</li>
<li>The log at the bottom shows what's happening. If something goes wrong, copy it — it explains what happened.</li>
</ul>
"""


class GuideDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(f"{APP} — Guide")
        self.resize(760, 760)
        lay = QVBoxLayout(self)
        tb = QTextBrowser()
        tb.setOpenExternalLinks(False)
        tb.setHtml(GUIDE)
        tb.document().setDefaultStyleSheet("h2,h3{color:#8fd9bd} code{color:#ffd28a}")
        tb.setHtml(GUIDE)
        lay.addWidget(tb)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)


# ------------------------------------------------------------------ worker
class Worker(QThread):
    log = Signal(str)
    prog = Signal(int, int, str, float)
    result = Signal(object)
    done = Signal(object)

    def __init__(self, mode, cfg, payload):
        super().__init__()
        self.mode, self.cfg, self.payload = mode, cfg, payload
        self.stop_event = threading.Event()
        import queue
        self.inbox = queue.Queue()          # links added while this job runs

    def run(self):
        res = None
        try:
            if self.mode == "links":
                res = E.download_job(self.cfg, self.payload, self.log.emit, self._p, self.stop_event, self.result.emit,
                                     self.inbox)
            elif self.mode == "folder":
                res = E.run_job(self.cfg, self.payload, self.log.emit, self._p, self.stop_event, self.result.emit)
            elif self.mode == "update":
                ok = E.update_ytdlp(self.log.emit)
                res = {"updated": ok}
            elif self.mode == "gpu_check":
                from . import gpu
                res = {"card": gpu.has_nvidia_card(), "ready": gpu.gpu_libs_ready()}
            elif self.mode == "gpu_install":
                from . import gpu
                res = {"ready": gpu.install_gpu_libs(self.log.emit)}
            elif self.mode == "check_app":
                latest, notes = U.check()
                res = {"latest": latest, "notes": notes}
            elif self.mode == "apply_app":
                res = {"installed": U.apply_update(self.log.emit)}
        except Exception as e:
            if self.mode in ("check_app", "apply_app"):
                res = {"error": str(e)}
            else:
                self.log.emit(f"Error: {e}")
        self.done.emit(res)

    def _p(self, i, n, name, frac):
        self.prog.emit(int(i), int(n), str(name), float(frac or 0))


# ------------------------------------------------------------------ main window
def card(title=None):
    f = QFrame()
    f.setObjectName("card")
    lay = QVBoxLayout(f)
    lay.setContentsMargins(12, 10, 12, 12)
    lay.setSpacing(8)
    if title:
        t = QLabel(title)
        t.setObjectName("section")
        lay.addWidget(t)
    return f, lay


def tip(w, text):
    w.setToolTip(text)
    return w


class MainWindow(QMainWindow):
    def __init__(self, settings: dict):
        super().__init__()
        self.s = settings
        self.worker = None
        self.updater = None
        self.queued_links = []
        self.waiting_added = 0
        self._status_base = "Ready."
        self._last_prog = time.time()
        self._stop_asked = 0.0
        self.beat = QTimer(self)
        self.beat.setInterval(1000)
        self.beat.timeout.connect(self._heartbeat)
        self.beat.start()
        self.setWindowTitle(APP)
        self.setWindowIcon(app_icon())
        self.resize(1080, 900)
        self.setMinimumSize(820, 680)
        self._build()
        self._load_into_ui()
        if self.s.get("geometry"):
            try:
                from PySide6.QtCore import QByteArray
                self.restoreGeometry(QByteArray.fromHex(self.s["geometry"].encode()))
            except Exception:
                pass
        QTimer.singleShot(1500, self.maybe_update_ytdlp)
        self.app_checker = None
        self.updating = None
        QTimer.singleShot(2500, self.check_app_update)
        self.gpu_worker = None
        QTimer.singleShot(1200, self.check_gpu)

    # ---------------- layout
    def _build(self):
        root = QWidget()
        outer = QVBoxLayout(root)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(10)

        head = QHBoxLayout()
        h1 = QLabel(APP)
        h1.setObjectName("h1")
        head.addWidget(h1)
        sub = QLabel(f"v{VERSION}  ·  TikTok / YouTube videos → text. Already-done videos are always skipped.")
        sub.setObjectName("muted")
        head.addWidget(sub)
        head.addStretch(1)
        self.guide_btn = tip(QPushButton("?  Guide"), "What every button and option does.")
        self.guide_btn.clicked.connect(lambda: GuideDialog(self).exec())
        self.open_btn = tip(QPushButton("📂 Open transcripts folder"), "Open your Transcripts folder in File Explorer.")
        self.open_btn.clicked.connect(self.open_transcripts)
        self.gpu_btn = tip(QPushButton("⚡ Use my graphics card"),
                           "Your PC has an NVIDIA graphics card, but Whisper can't use it yet.\n"
                           "Click to download NVIDIA's support files once (about 1 GB) —\n"
                           "videos without captions then transcribe many times faster.")
        self.gpu_btn.clicked.connect(self.install_gpu)
        self.gpu_btn.hide()
        head.addWidget(self.gpu_btn)
        self.update_btn = tip(QPushButton("⟳ Update"), f"You have v{VERSION}. Check for a newer version and install it.")
        self.update_btn.clicked.connect(lambda: self.check_app_update(manual=True))
        head.addWidget(self.update_btn)
        head.addWidget(self.guide_btn)
        head.addWidget(self.open_btn)
        outer.addLayout(head)

        self.banner = QFrame()
        self.banner.setObjectName("banner")
        bl = QHBoxLayout(self.banner)
        bl.setContentsMargins(12, 8, 8, 8)
        self.banner_text = QLabel()
        self.banner_text.setWordWrap(True)
        self.banner_go = QPushButton("Update now")
        self.banner_go.setObjectName("primary")
        self.banner_go.clicked.connect(self.apply_app_update)
        later = QPushButton("Later")
        later.clicked.connect(self.banner.hide)
        bl.addWidget(self.banner_text, 1)
        bl.addWidget(self.banner_go)
        bl.addWidget(later)
        self.banner.hide()
        outer.addWidget(self.banner)

        # links + saved profiles side by side
        split = QSplitter(Qt.Horizontal)
        c1, l1 = card("1 · Paste links")
        self.links = QPlainTextEdit()
        self.links.setPlaceholderText(
            "Paste a TikTok profile or YouTube channel link (…/@name) to get every video on it,\n"
            "or single video links (one per line) to get just those — or a whole Link Klipper CSV.")
        self.links.setToolTip("Paste links here. A profile link pulls every video on that profile.\n"
                              "Anything that isn't a link is ignored, so you can paste a whole CSV.")
        self.links.textChanged.connect(self._count_links)
        l1.addWidget(self.links, 1)
        r = QHBoxLayout()
        b = tip(QPushButton("Load .txt / .csv…"), "Put the links from a file (e.g. input_list.txt) into the box.")
        b.clicked.connect(self.load_links)
        r.addWidget(b)
        b = tip(QPushButton("Clear"), "Empty the box.")
        b.clicked.connect(self.links.clear)
        r.addWidget(b)
        self.link_count = QLabel("0 links")
        self.link_count.setObjectName("muted")
        r.addWidget(self.link_count, 1)
        l1.addLayout(r)
        split.addWidget(c1)

        c2, l2 = card("Saved profiles")
        hint = QLabel("Profiles you've run. Check them again to grab only new videos.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        l2.addWidget(hint)
        self.profiles = QListWidget()
        self.profiles.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.profiles.setToolTip("Select one or more (Ctrl-click), then Check for new videos.\n"
                                 "With nothing selected, all profiles are checked.")
        self.profiles.itemSelectionChanged.connect(self._update_buttons)
        self.profiles.itemDoubleClicked.connect(lambda it: self.check_profiles([it]))
        l2.addWidget(self.profiles, 1)
        r = QHBoxLayout()
        self.check_btn = tip(QPushButton("⟳ Check for new videos"),
                             "Run the selected profiles again (all of them if none is selected).\n"
                             "Only videos without a transcript yet are downloaded.")
        self.check_btn.clicked.connect(lambda: self.check_profiles(self.profiles.selectedItems()))
        self.rm_profile_btn = tip(QPushButton("Remove"), "Take the selected profiles off this list.\n"
                                                         "Their transcripts are not deleted.")
        self.rm_profile_btn.clicked.connect(self.remove_profiles)
        r.addWidget(self.check_btn, 1)
        r.addWidget(self.rm_profile_btn)
        l2.addLayout(r)
        split.addWidget(c2)
        split.setSizes([640, 400])
        outer.addWidget(split, 3)

        # options + folders
        c3, l3 = card("2 · Options")
        g = QGridLayout()
        g.setHorizontalSpacing(14)
        g.setVerticalSpacing(8)
        self.keep = tip(QCheckBox("Keep videos"),
                        "Off: only captions/audio are fetched and nothing is left behind — just the transcripts.\n"
                        "On: the videos are also saved in the Videos folder below.")
        self.keep.toggled.connect(self._keep_toggled)
        g.addWidget(self.keep, 0, 0)
        g.addWidget(QLabel("Speech model:"), 0, 1)
        self.model = QComboBox()
        self.model.addItems(E.MODELS)
        tip(self.model, "Whisper turns speech into text for videos without captions.\n"
                        "small: good on any PC · turbo: accurate and fast with an NVIDIA graphics card\n"
                        "tiny/base: fastest, rough · medium/large-v3: most accurate, slow without a graphics card")
        g.addWidget(self.model, 0, 2)
        g.addWidget(QLabel("Language:"), 0, 3)
        self.lang = QComboBox()
        self.lang.setEditable(True)
        self.lang.addItems(["auto", "en", "vi", "zh", "ja", "ko", "es", "fr", "de", "id", "tl", "th"])
        tip(self.lang, "auto detects each video's language. Pick one if auto gets it wrong,\n"
                       "or to prefer captions in that language.")
        g.addWidget(self.lang, 0, 4)
        g.addWidget(QLabel("Sign-in:"), 0, 5)
        self.browser = QComboBox()
        for label, val in (("None", "none"), ("Firefox", "firefox"), ("Edge", "edge"), ("Chrome", "chrome"),
                           ("Brave", "brave"), ("Opera", "opera")):
            self.browser.addItem(label, val)
        tip(self.browser, "Leave on None. Only if TikTok refuses a profile or shows just a few videos,\n"
                          "pick the browser you're logged in to TikTok with (Firefox works best).\n"
                          "Your login is read on this PC only.")
        g.addWidget(self.browser, 0, 6)
        fm = QHBoxLayout()
        fm.addWidget(QLabel("Save:"))
        self.f_txt = tip(QCheckBox(".txt"), "Plain text transcript.")
        self.f_srt = tip(QCheckBox(".srt"), "Transcript with timestamps (subtitle file).")
        fm.addSpacing(4)
        fm.addWidget(self.f_txt)
        fm.addSpacing(10)
        fm.addWidget(self.f_srt)
        fm.addStretch(1)
        g.addLayout(fm, 0, 7)
        g.setColumnStretch(8, 1)
        self.save_files = tip(QCheckBox("Save files"),
                              "On: transcripts are saved in the Transcripts folder (and count as done next time).\n"
                              "Off: transcripts only show in the app below for you to copy — nothing goes in your\n"
                              "folders, but the app still remembers what you've done so nothing is downloaded twice.")
        self.save_files.toggled.connect(self._save_toggled)
        g.addWidget(self.save_files, 1, 0)
        g.addWidget(QLabel("On-screen text:"), 1, 1)
        self.ocr = QComboBox()
        for label, val in (("When there's no speech", "auto"), ("Always", "always"), ("Off", "off")):
            self.ocr.addItem(label, val)
        tip(self.ocr, "Reads the text shown in the video (many creators put their tips on screen instead of saying them).\n"
                      "When there's no speech: only for videos with no talking, or where the audio is just a song.\n"
                      "Always: for every video (slower — the video itself has to be downloaded).\n"
                      "Off: speech only.")
        g.addWidget(self.ocr, 1, 2, 1, 2)
        self.extras = tip(QCheckBox("Description && pinned comment"),
                          "Also include the video's description and the creator's pinned comment\n"
                          "(where creators often put the code, links or the actual explanation).\n"
                          "Pinned comments on TikTok may need Sign-in set to your browser.")
        g.addWidget(self.extras, 1, 4, 1, 3)
        l3.addLayout(g)

        self.more_btn = QPushButton("▸ More options")
        self.more_btn.setObjectName("flat")
        self.more_btn.clicked.connect(lambda: self._show_more(not self.more.isVisible()))
        l3.addWidget(self.more_btn, 0, Qt.AlignLeft)
        self.more = QWidget()
        m = QHBoxLayout(self.more)
        m.setContentsMargins(0, 0, 0, 0)
        self.use_existing = tip(QCheckBox("Use captions first"),
                                "Use captions that come with a video before running Whisper. Leave on.")
        self.youtube = tip(QCheckBox("Try YouTube captions"), "For YouTube links, fetch YouTube's own transcript. Leave on.")
        self.overwrite = tip(QCheckBox("Redo videos already done"),
                             "Ignore the done list and transcribe everything again (e.g. with a better model).")
        self.recursive = tip(QCheckBox("Include subfolders"),
                             "For 'Transcribe videos on my PC': also look inside folders within the folder you pick.")
        self.batched = tip(QCheckBox("Batched mode (big GPUs)"),
                           "Transcribes several chunks at once — faster on graphics cards with lots of memory (8 GB+).\n"
                           "On smaller cards it can make Windows slow the card right down, so it's off by default.")
        for w in (self.use_existing, self.youtube, self.overwrite, self.recursive, self.batched):
            m.addWidget(w)
        m.addStretch(1)
        l3.addWidget(self.more)

        fg = QGridLayout()
        fg.setHorizontalSpacing(8)
        fg.addWidget(QLabel("Transcripts folder:"), 0, 0)
        self.tdir = tip(QLineEdit(), "Where transcripts are saved: one folder per account,\n"
                                     "plus transcripts_index.csv (the list of every video — and what's already done).")
        fg.addWidget(self.tdir, 0, 1)
        b = tip(QPushButton("Browse…"), "Choose the Transcripts folder.")
        b.clicked.connect(lambda: self._browse(self.tdir, "Choose Transcripts folder"))
        fg.addWidget(b, 0, 2)
        self.vlabel = QLabel("Videos folder:")
        fg.addWidget(self.vlabel, 1, 0)
        self.vdir = tip(QLineEdit(), "Where videos are saved — only used when 'Keep videos' is on.")
        fg.addWidget(self.vdir, 1, 1)
        self.vbrowse = tip(QPushButton("Browse…"), "Choose the Videos folder.")
        self.vbrowse.clicked.connect(lambda: self._browse(self.vdir, "Choose Videos folder"))
        fg.addWidget(self.vbrowse, 1, 2)
        fg.setColumnStretch(1, 1)
        l3.addLayout(fg)
        outer.addWidget(c3)

        # actions
        act = QHBoxLayout()
        self.go = tip(QPushButton("⬇  Download + transcribe"),
                      "Run the links in the box. Videos that already have a transcript are skipped.")
        self.go.setObjectName("primary")
        self.go.clicked.connect(self.start_links)
        self.local_btn = tip(QPushButton("🎞 Transcribe videos on my PC…"),
                             "Pick a folder of videos you already downloaded; transcribes the ones not done yet.")
        self.local_btn.clicked.connect(self.start_folder)
        self.stop_btn = tip(QPushButton("■ Stop"), "Stop after the current step. Finished videos are kept.")
        self.stop_btn.setObjectName("danger")
        self.stop_btn.clicked.connect(self.stop)
        act.addWidget(self.go)
        act.addWidget(self.local_btn)
        act.addWidget(self.stop_btn)
        act.addStretch(1)
        outer.addLayout(act)

        # progress + log
        c4, l4 = card()
        self.status = QLabel("Ready.")
        self.status.setObjectName("status")
        l4.addWidget(self.status)
        self.bar_all = tip(QProgressBar(), "Overall progress.")
        self.bar_one = tip(QProgressBar(), "Current video (downloading / transcribing).")
        for bar in (self.bar_all, self.bar_one):
            bar.setRange(0, 1000)
            bar.setTextVisible(False)
            bar.setFixedHeight(12)
            l4.addWidget(bar)
        self.tabs = QTabWidget()
        # --- transcripts tab
        tw = QWidget()
        tl = QVBoxLayout(tw)
        tl.setContentsMargins(0, 6, 0, 0)
        tsplit = QSplitter(Qt.Horizontal)
        self.results = QListWidget()
        self.results.setToolTip("Transcripts from this run. Click one to read it on the right.")
        self.results.currentRowChanged.connect(self._show_result)
        self.viewer = QPlainTextEdit()
        self.viewer.setReadOnly(True)
        self.viewer.setPlaceholderText("Transcripts appear here as each video finishes.\n"
                                       "Select text to copy part of it, or use the Copy buttons.")
        self.viewer.setToolTip("Select any part and press Ctrl+C, or use Copy below.")
        tsplit.addWidget(self.results)
        tsplit.addWidget(self.viewer)
        tsplit.setSizes([300, 700])
        tl.addWidget(tsplit, 1)
        rb = QHBoxLayout()
        self.copy_btn = tip(QPushButton("📋 Copy"), "Copy the transcript shown above.")
        self.copy_btn.setObjectName("primary")
        self.copy_btn.clicked.connect(self.copy_current)
        self.copy_all_btn = tip(QPushButton("Copy all"),
                                "Copy every transcript from this run, each with its title and link on top.")
        self.copy_all_btn.clicked.connect(self.copy_all)
        self.again_btn = tip(QPushButton("↻ Transcribe again"),
                             "This video was done before, so its saved transcript is shown.\n"
                             "Click to download and transcribe it again from scratch (e.g. with on-screen text\n"
                             "or a better speech model).")
        self.again_btn.clicked.connect(self.transcribe_again)
        self.again_btn.hide()
        self.auto_copy = tip(QCheckBox("Copy when finished"),
                             "When a run finishes, copy its transcript(s) to the clipboard automatically,\n"
                             "so you can paste straight away.")
        self.auto_copy.toggled.connect(lambda on: (self.s.__setitem__("auto_copy", on), self._save()))
        self.copied = QLabel("")
        self.copied.setObjectName("muted")
        rb.addWidget(self.copy_btn)
        rb.addWidget(self.copy_all_btn)
        rb.addWidget(self.again_btn)
        rb.addWidget(self.auto_copy)
        rb.addWidget(self.copied, 1)
        tl.addLayout(rb)
        self.tabs.addTab(tw, "📝 Transcripts")
        # --- log tab
        self.log_box = QPlainTextEdit()
        self.log_box.setObjectName("log")
        self.log_box.setReadOnly(True)
        self.log_box.setMaximumBlockCount(5000)
        self.log_box.setToolTip("What's happening, step by step. If something goes wrong, the reason is shown here.")
        self.tabs.addTab(self.log_box, "Log")
        l4.addWidget(self.tabs, 1)
        self.result_data = []
        outer.addWidget(c4, 4)
        self.setCentralWidget(root)

    # ---------------- settings <-> ui
    def _load_into_ui(self):
        s = self.s
        self.keep.setChecked(bool(s["keep_videos"]))
        self.model.setCurrentText(s["model"])
        self.lang.setCurrentText(s["language"] or "auto")
        i = self.browser.findData(s.get("browser", "none"))
        self.browser.setCurrentIndex(max(0, i))
        self.f_txt.setChecked("txt" in s["formats"])
        self.f_srt.setChecked("srt" in s["formats"])
        self.use_existing.setChecked(bool(s["use_existing"]))
        self.youtube.setChecked(bool(s["youtube"]))
        self.overwrite.setChecked(bool(s["overwrite"]))
        self.recursive.setChecked(bool(s["recursive"]))
        self.batched.setChecked(bool(s.get("batched", False)))
        self.ocr.setCurrentIndex(max(0, self.ocr.findData(s.get("ocr_mode", "auto"))))
        self.extras.setChecked(bool(s.get("extras", True)))
        self.save_files.setChecked(bool(s.get("save_files", True)))
        self.auto_copy.setChecked(bool(s.get("auto_copy", True)))
        self._save_toggled(self.save_files.isChecked())
        self.tdir.setText(s["transcripts_dir"])
        self.vdir.setText(s["videos_dir"])
        self._show_more(bool(s.get("show_more")))
        self._keep_toggled(self.keep.isChecked())
        self.refresh_profiles()
        self._update_buttons()

    def _collect(self) -> SimpleNamespace:
        s = self.s
        lang = self.lang.currentText().strip().lower()
        s.update({
            "keep_videos": self.keep.isChecked(), "model": self.model.currentText(),
            "language": "" if lang in ("", "auto") else lang, "browser": self.browser.currentData(),
            "formats": [f for f, w in (("txt", self.f_txt), ("srt", self.f_srt)) if w.isChecked()] or ["txt"],
            "use_existing": self.use_existing.isChecked(), "youtube": self.youtube.isChecked(),
            "overwrite": self.overwrite.isChecked(), "recursive": self.recursive.isChecked(),
            "transcripts_dir": self.tdir.text().strip() or DEFAULTS["transcripts_dir"],
            "videos_dir": self.vdir.text().strip() or DEFAULTS["videos_dir"],
            "show_more": self.more.isVisible(), "save_files": self.save_files.isChecked(),
            "auto_copy": self.auto_copy.isChecked(), "batched": self.batched.isChecked(),
            "ocr_mode": self.ocr.currentData(), "extras": self.extras.isChecked(),
        })
        self._save()
        return SimpleNamespace(transcripts_dir=s["transcripts_dir"], videos_dir=s["videos_dir"],
                               keep_videos=s["keep_videos"], model=s["model"], language=s["language"],
                               formats=set(s["formats"]), use_existing=s["use_existing"], youtube=s["youtube"],
                               overwrite=s["overwrite"], recursive=s["recursive"], browser=s["browser"],
                               save_files=s["save_files"], history_dir=str(config_dir() / "history"),
                               batched=s["batched"], ocr_mode=s["ocr_mode"], extras=s["extras"])

    def _save(self):
        try:
            save_settings(self.s)
        except OSError as e:
            self.append_log(f"Couldn't save settings: {e}")

    def _show_more(self, on):
        self.more.setVisible(on)
        self.more_btn.setText(("▾ " if on else "▸ ") + "More options")

    def _save_toggled(self, on):
        for w in (self.f_txt, self.f_srt):
            w.setEnabled(on)

    def _keep_toggled(self, on):
        for w in (self.vdir, self.vbrowse, self.vlabel):
            w.setEnabled(on)

    def _browse(self, edit, title):
        d = QFileDialog.getExistingDirectory(self, title, edit.text() or str(HOME))
        if d:
            edit.setText(str(Path(d)))
            self._collect()

    def _count_links(self):
        n = len(E.extract_links(self.links.toPlainText()))
        self.link_count.setText(f"{n} link{'s' if n != 1 else ''}  (photo posts and duplicates ignored)")
        self._update_buttons()

    def _update_buttons(self):
        busy = self.worker is not None
        n = len(E.extract_links(self.links.toPlainText()))
        self.go.setEnabled(n > 0)
        if busy and self.worker.mode == "links":
            self.go.setText("＋  Add to current run")
            self.go.setToolTip("Add these links to the run that's going now — they're done next.")
        elif busy:
            self.go.setText("＋  Queue for after this")
            self.go.setToolTip("These links start as soon as the current job finishes.")
        else:
            self.go.setText("⬇  Download + transcribe")
            self.go.setToolTip("Run the links in the box. Videos that already have a transcript are skipped.")
        self.local_btn.setEnabled(not busy)
        self.stop_btn.setEnabled(busy)
        k = len(self.profiles.selectedItems())
        total = self.profiles.count()
        self.check_btn.setEnabled(total > 0)
        self.check_btn.setText(f"⟳ Check {k} selected for new videos" if k else
                               (f"⟳ Check all {total} for new videos" if total > 1 else "⟳ Check for new videos"))
        self.rm_profile_btn.setEnabled(not busy and k > 0)

    # ---------------- profiles
    def refresh_profiles(self):
        self.profiles.clear()
        for p in self.s.get("profiles", []):
            when = time.strftime("%d %b %H:%M", time.localtime(p.get("last_checked", 0))) if p.get("last_checked") else "never"
            it = QListWidgetItem(f"{p.get('name') or p['url']}\n   {p.get('videos', '?')} videos · checked {when}")
            it.setData(Qt.UserRole, p["url"])
            it.setToolTip(p["url"])
            self.profiles.addItem(it)
        self._update_buttons()

    def upsert_profiles(self, found):
        profiles = self.s.setdefault("profiles", [])
        for a in found or []:
            url = normalize_profile(a["url"])
            hit = next((p for p in profiles if normalize_profile(p["url"]) == url), None)
            if hit is None:
                hit = {"url": url}
                profiles.append(hit)
            hit.update({"name": a.get("name") or hit.get("name"), "videos": a.get("videos"), "last_checked": time.time()})
        self._save()
        self.refresh_profiles()

    def remove_profiles(self):
        urls = {it.data(Qt.UserRole) for it in self.profiles.selectedItems()}
        self.s["profiles"] = [p for p in self.s.get("profiles", []) if p["url"] not in urls]
        self._save()
        self.refresh_profiles()

    def check_profiles(self, items):
        items = items or [self.profiles.item(i) for i in range(self.profiles.count())]
        urls = [it.data(Qt.UserRole) for it in items]
        if urls and not self._add_to_running(urls):
            self.start("links", urls, f"Checking {len(urls)} profile{'s' if len(urls) != 1 else ''} for new videos…")

    def _add_to_running(self, urls) -> bool:
        """If a job is running, hand the links to it (or queue them). Returns True if handled."""
        if self.worker is None:
            return False
        if self.worker.mode == "links":
            self.worker.inbox.put(list(urls))
            self.waiting_added += len(urls)
            self.append_log(f"＋ Added {len(urls)} link{'s' if len(urls) != 1 else ''} — they start as soon as the "
                            "current video is finished.")
            self._show_status()
        else:
            self.queued_links.extend(urls)
            self.append_log(f"＋ Queued {len(urls)} link{'s' if len(urls) != 1 else ''} for after this job.")
        self.links.clear()
        return True

    # ---------------- run
    def load_links(self):
        f, _ = QFileDialog.getOpenFileName(self, "Load links", str(HOME / "Downloads"),
                                           "Link lists (*.txt *.csv);;All files (*.*)")
        if f:
            try:
                text = Path(f).read_text(encoding="utf-8", errors="replace")
            except OSError as e:
                QMessageBox.warning(self, APP, f"Couldn't read that file:\n{e}")
                return
            cur = self.links.toPlainText().strip()
            self.links.setPlainText((cur + "\n" if cur else "") + text)

    def start_links(self):
        urls = E.extract_links(self.links.toPlainText())
        if urls and not self._add_to_running(urls):
            self.start("links", urls, f"Working on {len(urls)} link{'s' if len(urls) != 1 else ''}…")

    def start_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Choose a folder of videos to transcribe",
                                             self.s.get("videos_dir") or str(HOME / "Downloads"))
        if d:
            self.start("folder", d, f"Transcribing videos in {d}…")

    def start(self, mode, payload, status, fresh=True):
        if self.worker is not None:
            return
        cfg = self._collect()
        if fresh:
            self.log_box.clear()
            self.results.clear()
            self.viewer.clear()
            self.result_data = []
            self.copied.setText("")
        self.append_log(f"Transcripts go to: {cfg.transcripts_dir}" if cfg.save_files
                        else "Save files is off — transcripts will only show in the Transcripts tab.")
        self._status_base = status
        self._last_prog = time.time()
        self.status.setText(status)
        self.bar_all.setValue(0)
        self.bar_one.setValue(0)
        self.worker = Worker(mode, cfg, payload)
        self.worker.log.connect(self.append_log)
        self.worker.prog.connect(self.on_progress)
        self.worker.result.connect(self.add_result)
        self.worker.done.connect(self.on_done)
        self.worker.start()
        self._update_buttons()

    def stop(self):
        if self.worker is None:
            return
        if self._stop_asked and time.time() - self._stop_asked > 8:
            if QMessageBox.question(self, APP, "Force stop? The app restarts; everything already finished is kept.") \
                    == QMessageBox.Yes:
                self._collect()
                self._save()
                U.restart()
                os._exit(0)
            return
        self.worker.stop_event.set()
        self._stop_asked = time.time()
        self.status.setText("Stopping after the current step…")

    def append_log(self, text):
        self.log_box.appendPlainText(text)
        if text.startswith("＋ ") and "doing them next" in text:     # the run has picked up the added links
            self.waiting_added = 0
            self._show_status()

    def on_progress(self, i, n, name, frac):
        frac = min(max(frac, 0.0), 1.0)
        self.bar_all.setValue(int(1000 * (i + frac) / max(n, 1)))
        self.bar_one.setValue(int(1000 * frac))
        self._last_prog = time.time()
        if name and not self._stop_asked:
            self._status_base = f"{min(i + 1, n)} / {n}   {name}"
            self._show_status()

    def _show_status(self, extra=""):
        waiting = f"   ·   ⏳ {self.waiting_added} added link{'s' if self.waiting_added != 1 else ''} waiting" \
            if self.waiting_added else ""
        self.status.setText(self._status_base + extra + waiting)

    def _heartbeat(self):
        if self.worker is None:
            return
        if self._stop_asked:
            waited = time.time() - self._stop_asked
            if waited > 8:
                self.stop_btn.setText("■ Force stop")
                self.stop_btn.setToolTip("The current video won't let go. Force stop restarts the app;\n"
                                         "everything already finished is kept.")
            return
        quiet = time.time() - self._last_prog
        if quiet > 3:
            self._show_status(f"   (still working… {int(quiet)}s)")

    def on_done(self, res):
        w, self.worker = self.worker, None
        self._stop_asked = 0.0
        self.waiting_added = 0
        self.stop_btn.setText("■ Stop")
        self.stop_btn.setToolTip("Stop after the current step. Finished videos are kept.")
        if w is not None:
            w.wait(2000)
        self.bar_one.setValue(0)
        if res:
            if res.get("accounts"):
                self.upsert_profiles(res["accounts"])
            self.bar_all.setValue(1000)
            msg = f"Done — {res.get('new', 0)} new transcript{'s' if res.get('new', 0) != 1 else ''}"
            if res.get("skipped"):
                msg += f", {res['skipped']} already done"
            if res.get("failed"):
                msg += f", {res['failed']} failed (click again to retry those)"
            if self.result_data and self.auto_copy.isChecked():
                self.copy_all() if len(self.result_data) > 1 else self.copy_current(0)
                msg += " — copied to clipboard"
            self.status.setText(msg + ".")
        else:
            self.status.setText("Finished with problems — see the log below.")
        more = list((res or {}).get("leftover") or []) + self.queued_links
        self.queued_links = []
        if more:                       # links added at the last moment / queued behind a folder job
            self.start("links", more, f"Working on {len(more)} more link{'s' if len(more) != 1 else ''}…", fresh=False)
            return
        self._update_buttons()

    # ---------------- results / copy
    def add_result(self, r):
        self.result_data.append(r)
        words = f"{r['words']} words" if str(r.get("words", "")) not in ("", "0") else r.get("source", "")
        it = QListWidgetItem(f"{r['title'] or r['url'] or 'video'}\n   {words}" + ("  · saved earlier" if r.get("existing") else ""))
        it.setToolTip(f"{r.get('uploader', '')}\n{r.get('url', '')}\n{r.get('source', '')}")
        self.results.addItem(it)
        if self.results.count() == 1 or self.results.currentRow() == self.results.count() - 2:
            self.results.setCurrentRow(self.results.count() - 1)
        self.tabs.setCurrentIndex(0)

    def _show_result(self, row):
        if 0 <= row < len(self.result_data):
            r = self.result_data[row]
            self.viewer.setPlainText(r["text"])
            self.again_btn.setVisible(bool(r.get("existing") and r.get("url")))
        else:
            self.again_btn.hide()

    def transcribe_again(self):
        row = self.results.currentRow()
        if not (0 <= row < len(self.result_data)) or not self.result_data[row].get("url"):
            return
        url = E.FORCE_PREFIX + self.result_data[row]["url"]
        self.again_btn.hide()
        if not self._add_to_running([url]):
            self.start("links", [url], "Transcribing it again…", fresh=False)

    @staticmethod
    def _header(r):
        bits = [b for b in (r.get("title"), r.get("uploader"), r.get("url")) if b]
        return " | ".join(bits)

    def copy_current(self, row=None):
        row = self.results.currentRow() if row is None or row is False else row
        if 0 <= row < len(self.result_data):
            QApplication.clipboard().setText(self.result_data[row]["text"])
            self.copied.setText("Copied ✓")
            QTimer.singleShot(3000, lambda: self.copied.setText(""))

    def copy_all(self):
        if not self.result_data:
            return
        parts = [f"{self._header(r)}\n{r['text']}" for r in self.result_data]
        QApplication.clipboard().setText(("\n\n" + "-" * 40 + "\n\n").join(parts))
        self.copied.setText(f"Copied {len(parts)} transcript{'s' if len(parts) != 1 else ''} ✓")
        QTimer.singleShot(3000, lambda: self.copied.setText(""))

    def open_transcripts(self):
        p = Path(self.tdir.text().strip() or DEFAULTS["transcripts_dir"])
        p.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(str(p))
        else:
            import subprocess
            subprocess.Popen(["xdg-open", str(p)])

    # ---------------- yt-dlp updates
    def maybe_update_ytdlp(self):
        if time.time() - float(self.s.get("last_update_check") or 0) < 20 * 3600 or getattr(sys, "frozen", False):
            return
        self.updater = Worker("update", None, None)
        self.updater.log.connect(self.append_log)
        self.updater.done.connect(self._update_done)
        self.updater.start()

    def _update_done(self, res):
        self.s["last_update_check"] = time.time()
        self._save()
        if self.updater is not None:
            self.updater.wait(1000)
        self.updater = None

    # ---------------- graphics card
    def check_gpu(self):
        if sys.platform != "win32" or self.gpu_worker is not None:
            return
        self.gpu_worker = Worker("gpu_check", None, None)
        self.gpu_worker.done.connect(self._gpu_checked)
        self.gpu_worker.start()

    def _gpu_checked(self, res):
        w, self.gpu_worker = self.gpu_worker, None
        if w is not None:
            w.wait(1000)
        res = res or {}
        self.gpu_btn.setVisible(bool(res.get("card")) and not res.get("ready"))

    def install_gpu(self):
        if self.gpu_worker is not None:
            return
        if QMessageBox.question(self, APP, "Download NVIDIA's graphics-card support for Whisper?\n\n"
                                "About 1 GB, one time only. You can keep using the app while it downloads.") \
                != QMessageBox.Yes:
            return
        self.gpu_btn.setEnabled(False)
        self.gpu_btn.setText("⚡ Downloading…")
        self.tabs.setCurrentIndex(1)
        self.gpu_worker = Worker("gpu_install", None, None)
        self.gpu_worker.log.connect(self.append_log)
        self.gpu_worker.done.connect(self._gpu_installed)
        self.gpu_worker.start()

    def _gpu_installed(self, res):
        w, self.gpu_worker = self.gpu_worker, None
        if w is not None:
            w.wait(1000)
        self.gpu_btn.setEnabled(True)
        self.gpu_btn.setText("⚡ Use my graphics card")
        if (res or {}).get("ready"):
            self.gpu_btn.hide()
            if self.model.currentText() in ("tiny", "base", "small"):
                self.model.setCurrentText("turbo")
                self._collect()
            QMessageBox.information(self, APP, "Your graphics card is ready. Speech model set to turbo "
                                               "(accurate and fast). Restart the app if a job was running.")
        else:
            QMessageBox.warning(self, APP, "Graphics-card support didn't finish installing — see the Log tab.")

    # ---------------- app updates
    def check_app_update(self, manual=False):
        if self.app_checker is not None:
            return
        if not manual and time.time() - float(self.s.get("last_app_check") or 0) < 20 * 3600:
            return
        self.update_btn.setEnabled(False)
        self.update_btn.setText("Checking…")
        self.app_checker = Worker("check_app", None, None)
        self.app_checker.done.connect(lambda res: self._app_checked(res, manual))
        self.app_checker.start()

    def _app_checked(self, res, manual):
        w, self.app_checker = self.app_checker, None
        if w is not None:
            w.wait(1000)
        self.update_btn.setEnabled(True)
        self.update_btn.setText("⟳ Update")
        res = res or {}
        if res.get("error"):
            if manual:
                QMessageBox.warning(self, APP, f"Couldn't check for updates (are you online?).\n\n{res['error']}")
            return
        self.s["last_app_check"] = time.time()
        self._save()
        latest = res.get("latest", "")
        if latest and U.is_newer(latest):
            notes = res.get("notes") or ""
            self.banner_text.setText(f"<b>Update available: v{latest}</b> (you have v{VERSION})"
                                     + (f"<br><span style='color:#b9e6cf'>{notes.replace(chr(10), '<br>')}</span>" if notes else ""))
            self.banner.show()
        elif manual:
            QMessageBox.information(self, APP, f"You're up to date (v{VERSION}).")

    def apply_app_update(self):
        if self.worker is not None:
            QMessageBox.information(self, APP, "Wait for the current job to finish (or Stop it), then update.")
            return
        self.banner_go.setEnabled(False)
        self.banner_go.setText("Updating…")
        self.tabs.setCurrentIndex(1)
        self.updating = Worker("apply_app", None, None)
        self.updating.log.connect(self.append_log)
        self.updating.done.connect(self._app_updated)
        self.updating.start()

    def _app_updated(self, res):
        w, self.updating = self.updating, None
        if w is not None:
            w.wait(1000)
        res = res or {}
        self.banner_go.setEnabled(True)
        self.banner_go.setText("Update now")
        if res.get("error"):
            QMessageBox.warning(self, APP, f"The update didn't install, nothing was changed.\n\n{res['error']}")
            return
        self.banner.hide()
        if QMessageBox.question(self, APP, f"Updated to v{res.get('installed')}. Restart Transcript Puller now?") \
                == QMessageBox.Yes:
            self._collect()
            self._save()
            U.restart()
            QApplication.instance().quit()

    def closeEvent(self, e):
        if self.worker is not None:
            if QMessageBox.question(self, APP, "A job is still running. Stop it and close?") != QMessageBox.Yes:
                e.ignore()
                return
            self.worker.stop_event.set()
            self.worker.wait(15000)
        self._collect()
        self.s["geometry"] = bytes(self.saveGeometry().toHex()).decode()
        self._save()
        self._wait_background()
        e.accept()

    def _wait_background(self):
        """Let quick background checks (updates, graphics card) finish so closing never crashes."""
        for name in ("app_checker", "gpu_worker", "updater", "updating"):
            w = getattr(self, name, None)
            if w is not None and w.isRunning():
                w.wait(5000)


def main():
    from . import gpu
    gpu.setup_dll_paths()
    from PySide6.QtGui import QGuiApplication
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("TranscriptPuller.App")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setApplicationName(APP)

    def hook(etype, value, tb):          # no console window, so log crashes and show them
        import traceback
        text = "".join(traceback.format_exception(etype, value, tb))
        try:
            with open(config_dir() / "error.log", "a", encoding="utf-8") as f:
                f.write(f"\n--- {time.strftime('%Y-%m-%d %H:%M:%S')}\n{text}")
        except OSError:
            pass
        QMessageBox.warning(None, APP, f"Something went wrong:\n{value}\n\nDetails: {config_dir() / 'error.log'}")
    sys.excepthook = hook
    apply_theme(app)
    app.setWindowIcon(app_icon())
    win = MainWindow(load_settings())
    win.show()
    return app.exec()
