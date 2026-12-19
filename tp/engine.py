"""Transcript Puller engine: downloads videos with yt-dlp and turns them into transcripts.
No GUI code in here — the window lives in tp/app.py."""
from __future__ import annotations


import csv
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

VIDEO_EXTS = {
    ".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v", ".flv", ".wmv",
    ".mpg", ".mpeg", ".ts", ".mts", ".m2ts", ".3gp", ".ogv",
}
SUB_EXTS = (".srt", ".vtt")
YT_ID_RE = re.compile(r"\[([A-Za-z0-9_-]{11})\]")
OUT_TAG = ".transcript"          # outputs are named "<video name>.transcript.txt/.srt"
INDEX_NAME = "transcripts_index.csv"
INDEX_FIELDS = ["uploader", "upload_date", "title", "url", "words", "source", "language",
                "transcript", "file", "video", "date"]   # "video" = the unique key (e.g. TikTok:7433…)
MODELS = ["tiny", "base", "small", "medium", "large-v3", "turbo"]

NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


class Stopped(Exception):
    pass


# ---------------------------------------------------------------- formatting
def fmt_ts(sec, sep=","):
    ms = max(0, int(round(sec * 1000)))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02}{sep}{ms:03}"


def write_outputs(segments, base: Path, formats, txt_text=None):
    """segments: list of (start, end, text). base: path without extension."""
    base.parent.mkdir(parents=True, exist_ok=True)
    written = []
    if "txt" in formats:
        p = base.with_name(base.name + ".txt")
        body = txt_text if txt_text is not None else "\n".join(t for _, _, t in segments if t)
        p.write_text(body.rstrip() + "\n", encoding="utf-8")
        written.append(p)
    if "srt" in formats:
        p = base.with_name(base.name + ".srt")
        lines = []
        for i, (a, b, t) in enumerate(segments, 1):
            lines += [str(i), f"{fmt_ts(a)} --> {fmt_ts(b)}", t, ""]
        p.write_text("\n".join(lines), encoding="utf-8")
        written.append(p)
    return written


# ---------------------------------------------------------------- subtitle parsing
_TAG_RE = re.compile(r"<[^>]+>|\{\\[^}]*\}")


def _parse_time(s):
    s = s.strip().replace(",", ".")
    parts = s.split(":")
    try:
        parts = [float(x) for x in parts]
    except ValueError:
        return None
    while len(parts) < 3:
        parts.insert(0, 0.0)
    h, m, sec = parts[-3:]
    return h * 3600 + m * 60 + sec


def parse_subtitles(text):
    """Parse SRT or WebVTT text into segments. Removes the rolling duplicate
    lines that YouTube auto-captions produce."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")
    segments, last_line = [], None
    for block in re.split(r"\n\s*\n", text):
        lines = [l for l in block.split("\n") if l.strip()]
        idx = next((i for i, l in enumerate(lines) if "-->" in l), None)
        if idx is None:
            continue
        left, right = lines[idx].split("-->", 1)
        start, end = _parse_time(left), _parse_time(right.strip().split(" ")[0])
        if start is None or end is None:
            continue
        new = []
        for l in lines[idx + 1:]:
            l = _TAG_RE.sub("", l).replace("&nbsp;", " ").replace("&amp;", "&").strip()
            if l and l != last_line:
                new.append(l)
                last_line = l
        if new:
            segments.append((start, end, " ".join(new)))
    return segments


# ---------------------------------------------------------------- sources
def find_sidecar(video: Path, dir_cache: dict, lang=""):
    d = video.parent
    if d not in dir_cache:
        try:
            dir_cache[d] = os.listdir(d)
        except OSError:
            dir_cache[d] = []
    stem = video.stem
    cands = [
        n for n in dir_cache[d]
        if n.lower().endswith(SUB_EXTS) and OUT_TAG not in n
        and (n.startswith(stem + ".") and n[len(stem):].count(".") <= 2)
    ]
    if not cands:
        return None
    # Prefer English, then manual over auto ("live_chat" is never a transcript)
    cands = [c for c in cands if "live_chat" not in c] or cands
    cands.sort(key=lambda n: (_sub_lang_rank(n.rsplit(".", 2)[-2] if n.count(".") >= 2 else "", lang), len(n)))
    return d / cands[0]


def ffmpeg_exe():
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


LANG3 = {"en": ("eng",), "vi": ("vie",), "zh": ("zho", "chi"), "ja": ("jpn",), "ko": ("kor",),
         "fr": ("fra", "fre"), "es": ("spa",), "de": ("deu", "ger"), "id": ("ind",), "th": ("tha",),
         "tl": ("tgl", "fil"), "pt": ("por",), "ru": ("rus",), "ar": ("ara",), "hi": ("hin",)}
IMAGE_SUBS = {"hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle", "xsub"}
_STREAM_RE = re.compile(r"Stream #0:(\d+)(?:\[\w+\])?(?:\(([\w-]+)\))?: Subtitle: (\w+)")


def subtitle_streams(exe, video: Path):
    """[(stream_index, language, codec)] for text subtitle tracks, via `ffmpeg -i`."""
    try:
        r = subprocess.run([exe, "-hide_banner", "-i", str(video)], capture_output=True,
                           timeout=60, creationflags=NO_WINDOW)
    except Exception:
        return []
    err = r.stderr.decode("utf-8", errors="replace")
    return [(int(i), (lang or "").lower(), codec) for i, lang, codec in _STREAM_RE.findall(err)
            if codec not in IMAGE_SUBS]


def pick_stream(streams, lang):
    """Prefer the chosen language, then English, then the first track."""
    for want in ([lang] if lang else []) + ["en"]:
        codes = (want,) + LANG3.get(want, ())
        for s in streams:
            if s[1] in codes or s[1].split("-")[0] in codes:
                return s
    return streams[0]


def embedded_subs(video: Path, lang=""):
    exe = ffmpeg_exe()
    if not exe:
        return None
    streams = subtitle_streams(exe, video)
    if not streams:
        return None
    idx, track_lang, _ = pick_stream(streams, lang)
    try:
        r = subprocess.run(
            [exe, "-v", "error", "-i", str(video), "-map", f"0:{idx}", "-f", "srt", "-"],
            capture_output=True, timeout=300, creationflags=NO_WINDOW,
        )
    except Exception:
        return None
    embedded_subs.last_lang = track_lang
    if r.returncode != 0 or b"-->" not in r.stdout:
        return None
    segs = parse_subtitles(r.stdout.decode("utf-8", errors="replace"))
    return segs or None


def read_info(video: Path):
    """Metadata from yt-dlp's --write-info-json file, if there is one."""
    p = video.with_name(video.stem + ".info.json")
    if not p.exists():
        return {}
    try:
        import json
        d = json.loads(p.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return {}
    date = d.get("upload_date") or ""
    if len(date) == 8:
        date = f"{date[:4]}-{date[4:6]}-{date[6:]}"
    ek = d.get("extractor_key") or ""
    return {"id": d.get("id", ""), "extractor": (ek or d.get("extractor") or "").lower(),
            "key": f"{ek}:{d.get('id')}" if ek and d.get("id") else "",
            "title": (d.get("title") or "").replace("\n", " ").strip(),
            "description": (d.get("description") or "").strip(),
            "uploader": d.get("uploader") or d.get("channel") or "",
            "upload_date": date, "url": d.get("webpage_url") or ""}


def youtube_captions(video_id, lang):
    try:
        from youtube_transcript_api import YouTubeTranscriptApi
    except ImportError:
        return None
    langs = [lang, "en"] if lang and lang != "en" else ["en"]
    try:
        if hasattr(YouTubeTranscriptApi, "fetch"):          # v1.x API
            api = YouTubeTranscriptApi()
            try:
                fetched = api.fetch(video_id, languages=langs)
            except Exception:
                fetched = next(iter(api.list(video_id))).fetch()
            return [(s.start, s.start + s.duration, s.text.replace("\n", " ").strip())
                    for s in fetched] or None
        data = YouTubeTranscriptApi.get_transcript(video_id, languages=langs)  # old API
        return [(d["start"], d["start"] + d["duration"], d["text"].replace("\n", " ").strip())
                for d in data] or None
    except Exception:
        return None


def _patch_pyav():
    """faster-whisper passes av.open(..., metadata_errors=...), which PyAV 19+ removed.
    Drop that argument when PyAV rejects it, so any PyAV version works."""
    try:
        import av
    except ImportError:
        return
    if getattr(av.open, "_tp_patched", False):
        return
    orig = av.open

    def patched(*args, **kwargs):
        try:
            return orig(*args, **kwargs)
        except TypeError as e:
            if "metadata_errors" in str(e) and "metadata_errors" in kwargs:
                kwargs.pop("metadata_errors")
                return orig(*args, **kwargs)
            raise

    patched._tp_patched = True
    av.open = patched


_GPU_ERR = re.compile(r"cuda|cudnn|cublas|gpu|out of memory|device", re.I)


class Whisper:
    def __init__(self, size, log):
        _patch_pyav()
        try:
            from . import gpu
            gpu.setup_dll_paths()
        except Exception:
            pass
        from faster_whisper import WhisperModel
        self._cls, self.size, self.log = WhisperModel, size, log
        log(f"Loading Whisper '{size}' model (first time downloads it, can take a few minutes)…")
        try:
            self.model = WhisperModel(size, device="cuda", compute_type="float16")
            self.device = "cuda"
        except Exception:
            self._load_cpu()
        log(f"Whisper ready on {'GPU' if self.device == 'cuda' else 'CPU'}.")

    def _load_cpu(self):
        self.model = self._cls(self.size, device="cpu", compute_type="int8")
        self.device = "cpu"
        self._batch = None

    def transcribe(self, path, lang, on_progress, stop_event):
        try:
            return self._run(path, lang, on_progress, stop_event)
        except Stopped:
            raise
        except Exception as e:
            if self.device == "cuda" and _GPU_ERR.search(f"{e.__class__.__name__} {e}"):
                self.log(f"GPU failed ({str(e)[:120]}); switching to CPU.")
                self._load_cpu()
                return self._run(path, lang, on_progress, stop_event)
            raise

    def _batched(self):
        """faster-whisper's batched pipeline transcribes several chunks at once. Opt-in: on graphics cards with
        little memory Windows can silently slow it to a crawl, so the normal mode is the default."""
        if not getattr(self, "use_batch", False):
            return None
        if getattr(self, "_batch", None) is None and not getattr(self, "_no_batch", False):
            try:
                from faster_whisper import BatchedInferencePipeline
                self._batch = BatchedInferencePipeline(model=self.model)
            except Exception:
                self._no_batch = True
        return getattr(self, "_batch", None)

    def _run(self, path, lang, on_progress, stop_event):
        pipe = self._batched()
        if pipe is not None:
            try:
                bs = 8 if self.device == "cuda" else 4
                segs, info = pipe.transcribe(str(path), language=lang or None, vad_filter=True, batch_size=bs)
                return self._collect(segs, info, on_progress, stop_event)
            except Stopped:
                raise
            except Exception as e:
                if _GPU_ERR.search(f"{e.__class__.__name__} {e}"):
                    raise                      # let the GPU → CPU fallback handle it
                self._no_batch, self._batch = True, None
                self.log(f"  (batched mode unavailable: {str(e)[:80]} — using normal mode)")
        segs, info = self.model.transcribe(str(path), language=lang or None, vad_filter=True)
        return self._collect(segs, info, on_progress, stop_event)

    @staticmethod
    def _collect(segs, info, on_progress, stop_event):
        out = []
        for s in segs:
            if stop_event.is_set():
                raise Stopped
            out.append((s.start, s.end, s.text.strip()))
            on_progress(s.end, info.duration)
        return out, info.language



# ================================================================ jobs
import csv as _csv  # noqa: E402
import tempfile  # noqa: E402

PARALLEL_DOWNLOADS = 3                    # videos downloaded ahead while one is being transcribed
DONE_LINKS_LEGACY = "done_links.txt"      # older versions kept a separate list; now the index is the list


def _safe(s, n=50):
    s = re.sub(r"[^\w\-. ]+", "_", s or "", flags=re.ASCII).strip(" ._")
    s = re.sub(r"\s+", "_", s)
    return (s[:n] or "untitled").rstrip("._")


def account_dir(out_root: Path, uploader: str) -> Path:
    return out_root / _safe(uploader or "Unknown", 60)


def find_videos(folder: Path, recursive: bool, skip_dir: Path | None):
    found = []
    skip = skip_dir.resolve() if skip_dir else None
    if recursive:
        for root, dirs, files in os.walk(folder):
            rp = Path(root)
            dirs[:] = [d for d in dirs if not d.startswith(".") and (skip is None or (rp / d).resolve() != skip)]
            found += [rp / f for f in files if Path(f).suffix.lower() in VIDEO_EXTS]
    else:
        found = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXTS]
    return sorted(found, key=lambda p: str(p).lower())


_LEGACY_BAD = re.compile(r'[<>:"/\\|?*]')


def write_combined(index: dict, out_root: Path, accounts=None):
    """'<account>\\<account> - ALL TRANSCRIPTS.txt' for each account, oldest video first."""
    groups = {}
    for row in index.values():
        groups.setdefault(row.get("uploader") or "Unknown", []).append(row)
    written = []
    for uploader, rows in groups.items():
        if accounts is not None and uploader not in accounts:
            continue
        rows.sort(key=lambda r: (r.get("upload_date") or "", r.get("video") or ""))
        parts, count = [], 0
        for r in rows:
            try:
                text = Path(r["transcript"]).read_text(encoding="utf-8").strip()
            except Exception:
                continue
            count += 1
            head = " | ".join(x for x in (r.get("upload_date"), r.get("title") or Path(r.get("file") or r["transcript"]).stem) if x)
            parts.append(f"\n{'=' * 70}\n{head}\n{r.get('url') or r.get('file') or ''}\n{'-' * 70}\n{text}\n")
        if not count:
            continue
        folder = account_dir(out_root, uploader)
        folder.mkdir(parents=True, exist_ok=True)
        p = folder / f"{_safe(uploader, 60)} - ALL TRANSCRIPTS.txt"
        p.write_text(f"ALL TRANSCRIPTS — {uploader} — {count} videos\n" + "".join(parts), encoding="utf-8")
        written.append(p)
        # older versions put this file at the top of the Transcripts folder — tidy it away
        legacy_name = _LEGACY_BAD.sub("_", uploader)[:80]
        legacy = out_root / (legacy_name + " - ALL TRANSCRIPTS.txt")
        if legacy.exists() and legacy != p:
            try:
                legacy.unlink()
            except OSError:
                pass
    return written


def remove_empty_leftovers(names, bases, log):
    """Older versions left empty '<account>' folders in Downloads. Remove ones that are completely empty."""
    removed = []
    for base in bases:
        if not base or not Path(base).is_dir():
            continue
        for name in names:
            if not name:
                continue
            for cand in {name, _safe(name, 60)}:
                d = Path(base) / cand
                try:
                    if d.is_dir() and not any(d.iterdir()):
                        d.rmdir()
                        removed.append(d)
                except OSError:
                    pass
    for d in removed:
        log(f"Tidied up: removed empty folder {d}")
    return removed


class Engine:
    """Shared state for one run: Whisper model, the transcript index (= the list of finished videos)."""

    def __init__(self, cfg, log, progress, stop_event, on_result=None):
        self.cfg, self.log, self.progress, self.stop = cfg, log, progress, stop_event
        self.on_result = on_result or (lambda r: None)
        self.save = bool(getattr(cfg, "save_files", True))
        self.out_root = Path(cfg.transcripts_dir).expanduser()
        if self.save:
            self.out_root.mkdir(parents=True, exist_ok=True)
        else:
            log("Save files is off: transcripts only show in the app (nothing is written to disk).")
        self.index_path = self.out_root / INDEX_NAME
        self.whisper = self.whisper_error = None
        self.dir_cache = {}
        self.done = self.skipped = self.failed = 0
        self.touched = set()
        self.index = {}
        if self.index_path.exists():
            try:
                with open(self.index_path, newline="", encoding="utf-8") as f:
                    self.index = {r["video"]: r for r in _csv.DictReader(f) if r.get("video")}
            except Exception as e:
                self.log(f"Couldn't read {self.index_path.name} ({e}); starting a fresh list.")
                self.index = {}
        # transcripts made with "Save files" off are remembered in the app's own data folder
        self.hist_dir = Path(cfg.history_dir) if getattr(cfg, "history_dir", None) else None
        self.history = {}
        if self.hist_dir and (self.hist_dir / "history.csv").exists():
            try:
                with open(self.hist_dir / "history.csv", newline="", encoding="utf-8") as f:
                    self.history = {r["video"]: r for r in _csv.DictReader(f) if r.get("video")}
            except Exception:
                self.history = {}
        self.legacy_done = set()
        legacy = self.out_root / DONE_LINKS_LEGACY
        if legacy.exists():
            self.legacy_done = set(legacy.read_text(encoding="utf-8", errors="replace").split())

    def done_keys(self):
        if self.cfg.overwrite:
            return set()
        keys = {k for k, r in self.index.items() if r.get("transcript") and Path(r["transcript"]).exists()}
        keys |= {k for k, r in self.history.items() if r.get("transcript") and Path(r["transcript"]).exists()}
        return keys | {k for k in self.legacy_done if k not in self.index or k in keys}

    @staticmethod
    def _write_csv(path: Path, rows):
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        with open(tmp, "w", newline="", encoding="utf-8") as f:
            w = _csv.DictWriter(f, fieldnames=INDEX_FIELDS, restval="", extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)
        os.replace(tmp, path)

    def save_index(self):
        self._write_csv(self.index_path, self.index.values())

    def get_whisper(self):
        if self.whisper_error:
            raise RuntimeError(f"no captions, and Whisper is unavailable ({self.whisper_error})")
        if self.whisper is None:
            try:
                self.whisper = Whisper(self.cfg.model, self.log)
                self.whisper.use_batch = bool(getattr(self.cfg, "batched", False))
            except Exception as e:
                self.whisper_error = f"{e.__class__.__name__}: {e}"[:150]
                self.log(f"  Couldn't load Whisper — {self.whisper_error}. Videos without captions are skipped this run.")
                raise
        return self.whisper

    def transcribe(self, media: Path | None, info: dict, on_frac, sidecar: Path | None = None):
        cfg = self.cfg
        segs, source, lang = None, None, cfg.language or ""
        if sidecar is None and cfg.use_existing and media is not None:
            sidecar = find_sidecar(media, self.dir_cache, cfg.language)
        if sidecar is not None:
            segs = parse_subtitles(sidecar.read_text(encoding="utf-8", errors="replace")) or None
            if segs:
                source = f"captions ({sidecar.name.rsplit('.', 2)[-2] if sidecar.name.count('.') >= 2 else 'file'})"
        if not segs and cfg.use_existing and media is not None:
            segs = embedded_subs(media, cfg.language)
            if segs:
                lang = getattr(embedded_subs, "last_lang", "") or lang
                source = f"embedded subtitles ({lang or 'unknown language'})"
        if not segs and cfg.youtube:
            m = YT_ID_RE.search(media.stem) if media is not None else None
            yt_id = info.get("id") if info.get("extractor") == "youtube" else (m.group(1) if m else None)
            if yt_id:
                segs = youtube_captions(yt_id, cfg.language)
                source = "YouTube captions" if segs else None
        if not segs and media is not None:
            self.log(f"  transcribing with Whisper {cfg.model}…")
            t0 = time.time()
            segs, lang = self.get_whisper().transcribe(
                media, cfg.language, lambda pos, dur: on_frac(pos / dur if dur else 0), self.stop)
            source = f"Whisper {cfg.model} ({time.time() - t0:.0f}s)"
        if not segs:
            segs, source = [(0.0, 0.0, "(no speech detected)")], "no speech"
        return segs, source, lang

    def _emit(self, title, uploader, url, text, words, source, existing=False):
        try:
            self.on_result({"title": title, "uploader": uploader, "url": url, "text": text,
                            "words": words, "source": source, "existing": existing})
        except Exception:
            pass

    def emit_existing(self, key):
        """Show an already-done video's saved transcript (no download needed)."""
        r = self.index.get(key) or self.history.get(key)
        if not r:
            return False
        p = Path(r.get("transcript") or "")
        try:
            raw = p.read_text(encoding="utf-8")
        except OSError:
            return False
        text = "\n".join(t for _, _, t in parse_subtitles(raw)) if p.suffix.lower() == ".srt" else raw.strip()
        self._emit(r.get("title") or p.stem, r.get("uploader", ""), r.get("url", ""), text,
                   r.get("words", ""), "already transcribed — shown from earlier", existing=True)
        return True

    def enrich(self, media, info: dict, segs, source: str, description: str = "", pinned: str = ""):
        """Combine speech with on-screen text, description and pinned comment; flag music.
        Returns (text, source_label)."""
        from . import extras as X
        cfg = self.cfg
        mode = getattr(cfg, "ocr_mode", "auto")
        use_extras = getattr(cfg, "extras", True)
        desc = X.clean_description(description) if use_extras else ""
        if desc and X.same_as_title(desc, info.get("title", "")):
            desc = ""
        pin = (pinned or "").strip() if use_extras else ""
        speech = "" if source == "no speech" else "\n".join(t for _, _, t in segs if t).strip()
        music, why = False, []
        if speech and source.startswith("Whisper"):
            music, why = X.looks_like_music(segs, f"{info.get('title', '')} {description or ''}")
            if music:
                self.log(f"  ♪ sounds like music, not speech ({', '.join(why)}) — lyrics aren't used as the transcript")
        ocr = []
        if media is not None and mode != "off" and (mode == "always" or not speech or music):
            if X.ocr_available():
                self.log("  reading on-screen text…")
                try:
                    ocr = X.read_onscreen_text(media, info.get("uploader", ""), self.stop)
                except Exception as e:
                    self.log(f"  (couldn't read on-screen text: {str(e)[:120]})")
            elif not getattr(self, "_ocr_warned", False):
                self._ocr_warned = True
                self.log("  (the on-screen text reader isn't installed — click Update, or run the installer again)")
        sections, label = [], []
        if speech and not music:
            sections.append(("Speech", speech))
            label.append(source)
        if ocr:
            sections.append(("On-screen text", "\n".join(ocr)))
            label.append("on-screen text")
        if desc:
            sections.append(("Description", desc))
            label.append("description")
        if pin:
            sections.append(("Pinned comment", pin))
            label.append("pinned comment")
        if music:
            sections.append(("Audio — sounds like a song, not speech", speech))
            label.insert(0, "♪ music")
        if not sections:
            return "(no speech or on-screen text found)", "nothing found" if source == "no speech" else source
        if len(sections) == 1 and sections[0][0] == "Speech":
            return speech, source                      # plain speech: same format as before
        if music and len(sections) == 1:
            label.append("no other text found")
        text = "\n\n".join(f"[{h}]\n{b}" for h, b in sections)
        return text, " + ".join(label)

    def record(self, key, base: Path, segs, source, lang, info: dict, video_path: str, fallback_uploader="",
               text=None):
        uploader = info.get("uploader") or fallback_uploader or "Unknown"
        if text is None:
            text = "\n".join(t for _, _, t in segs if t)
        words = 0 if source in ("no speech", "nothing found") else \
            len(re.sub(r"^\[[^\]]+\]$", "", text, flags=re.M).split())
        self._emit(info.get("title") or base.name.replace(OUT_TAG, ""), uploader, info.get("url", ""),
                   text, words, source)
        if not self.save:
            if self.hist_dir:               # remember it (and its text) without touching your folders
                try:
                    p = self.hist_dir / "texts" / f"{_safe(key, 90)}.txt"
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_text(text + "\n", encoding="utf-8")
                    self.history[key] = {
                        "video": key, "transcript": str(p), "source": source, "language": lang, "words": words,
                        "date": time.strftime("%Y-%m-%d %H:%M"), "uploader": uploader,
                        "upload_date": info.get("upload_date", ""), "title": info.get("title", ""),
                        "url": info.get("url", "")}
                    self._write_csv(self.hist_dir / "history.csv", self.history.values())
                except OSError as e:
                    self.log(f"  (couldn't remember this one: {e})")
            self.done += 1
            self.log(f"  ✓ {words} words — {source} (shown in the app, not saved to your folder)")
            return
        files = write_outputs(segs, base, self.cfg.formats, txt_text=text)
        self.index[key] = {
            "video": key, "transcript": str(files[0]), "source": source, "language": lang,
            "words": words, "date": time.strftime("%Y-%m-%d %H:%M"), "uploader": uploader,
            "upload_date": info.get("upload_date", ""), "title": info.get("title", ""),
            "url": info.get("url", ""), "file": video_path}
        self.save_index()
        self.touched.add(uploader)
        self.done += 1
        self.log(f"  ✓ {words} words — {source}")

    def finish(self, total, extra_bases=()):
        if self.save and self.index and "txt" in self.cfg.formats:
            for p in write_combined(self.index, self.out_root):
                if p.parent.name in {_safe(t or "Unknown", 60) for t in self.touched}:
                    self.log(f"Updated: {p}")
        if self.save and self.legacy_done:         # fold the old done list into the index for good
            legacy = self.out_root / DONE_LINKS_LEGACY
            try:
                if all(k in self.index for k in self.legacy_done):
                    legacy.unlink()
            except OSError:
                pass
        names = {r.get("uploader") for r in self.index.values()}
        remove_empty_leftovers(names, [Path.home() / "Downloads", *extra_bases], self.log)
        self.progress(total, total, "", 1.0)
        self.log(f"Finished: {self.done} new transcript{'s' if self.done != 1 else ''}, "
                 f"{self.skipped} already done, {self.failed} failed.")
        return {"new": self.done, "skipped": self.skipped, "failed": self.failed}


# ---------------------------------------------------------------- transcribe a folder on this PC
def run_job(cfg, folder, log, progress, stop_event, on_result=None):
    folder = Path(folder).expanduser()
    if not folder.is_dir():
        log(f"Folder not found: {folder}")
        return None
    eng = Engine(cfg, log, progress, stop_event, on_result)
    done = eng.done_keys()
    videos = find_videos(folder, cfg.recursive, eng.out_root)
    log(f"Found {len(videos)} video(s) in {folder}")
    first_ext = "txt" if "txt" in cfg.formats else "srt"
    for i, video in enumerate(videos):
        if stop_event.is_set():
            log("Stopped.")
            break
        info = read_info(video)
        key = info.get("key") or str(video)
        uploader = info.get("uploader") or (video.parent.name if video.parent != folder else folder.name)
        base = account_dir(eng.out_root, uploader) / (video.stem + OUT_TAG)
        if not cfg.overwrite and (key in done or base.with_name(f"{base.name}.{first_ext}").exists()):
            eng.skipped += 1
            continue
        progress(i, len(videos), video.name, 0.0)
        log(f"[{i + 1}/{len(videos)}] {video.name}")
        try:
            segs, source, lang = eng.transcribe(video, info, lambda f, i=i, n=video.name: progress(i, len(videos), n, f))
            text, source = eng.enrich(video, info, segs, source, info.get("description", ""))
            eng.record(key, base, segs, source, lang, info, str(video), uploader, text=text)
        except Stopped:
            log("Stopped.")
            break
        except Exception as e:
            eng.failed += 1
            log(f"  ✗ failed: {e}")
    return eng.finish(len(videos))


# ---------------------------------------------------------------- download links
URL_RE = re.compile(r"https?://[^\s\"'<>,;]+")


def extract_links(text: str):
    """Every URL in pasted text / a CSV export. Drops TikTok photo posts and duplicates."""
    seen, out = set(), []
    for u in URL_RE.findall(text or ""):
        u = u.rstrip(").]")
        if "/photo/" in u or u in seen:
            continue
        seen.add(u)
        out.append(u)
    return out


_IE_CACHE = []


def offline_key(url: str):
    """'TikTok:7433…' for a single-video link, worked out from the URL alone (no network).
    None for profiles/playlists or links yt-dlp can't identify offline."""
    try:
        if not _IE_CACHE:
            from yt_dlp.extractor import gen_extractor_classes
            _IE_CACHE.extend(gen_extractor_classes())
        for ie in _IE_CACHE:
            if ie.ie_key() == "Generic":
                continue
            if ie.suitable(url):
                if "user" in ie.ie_key().lower() or "playlist" in ie.ie_key().lower() or "tab" in ie.ie_key().lower():
                    return None
                vid = ie.get_temp_id(url)
                return f"{ie.ie_key()}:{vid}" if vid else None
    except Exception:
        return None
    return None


def _is_list_entry(e) -> bool:
    """A YouTube channel gives tabs (Videos / Shorts / Live) — lists, not videos."""
    if e.get("_type") == "playlist":
        return True
    ie = (e.get("ie_key") or "").lower()
    return any(w in ie for w in ("tab", "playlist", "user", "channel"))


def expand_entries(ydl, result, log, depth=0):
    """Yield (video_url, key) for every video in a profile/playlist, opening tabs/sub-lists as needed."""
    for e in result.get("entries") or []:
        if not e:
            continue
        eu = e.get("url") or e.get("webpage_url")
        if not eu or "/photo/" in eu:
            continue
        if _is_list_entry(e) and depth < 2:
            try:
                sub = e if e.get("entries") is not None else ydl.extract_info(eu, download=False, process=False)
            except Exception as ex:
                log(f"  couldn't open {eu}: {_clean(ex)[:150]}")
                continue
            if sub:
                yield from expand_entries(ydl, sub, log, depth + 1)
            continue
        yield eu, (f"{e.get('ie_key')}:{e.get('id')}" if e.get("id") and e.get("ie_key") else offline_key(eu))


FORCE_PREFIX = "again:"          # a link marked this way is transcribed again even if it was done before


def _split_force(url_list, done, forced=None):
    """Strip the 'again:' marker and forget those videos' done status for this run."""
    out = []
    for u in url_list:
        if u.startswith(FORCE_PREFIX):
            u = u[len(FORCE_PREFIX):]
            k = offline_key(u)
            done.discard(k)
            done.discard(u)
            if forced is not None:
                forced.add(u)
        out.append(u)
    return out


def _sub_lang_rank(key: str, lang: str):
    k = key.lower()
    for rank, want in enumerate(([lang] if lang else []) + ["en"]):
        codes = (want,) + LANG3.get(want, ())
        if k in codes or re.split(r"[-_]", k)[0] in codes:
            return rank
    return 9


def _downloaded_path(res, ydl):
    for d in (res or {}).get("requested_downloads") or []:
        p = d.get("filepath") or d.get("_filename")
        if p and Path(p).exists():
            return Path(p)
    try:
        p = Path(ydl.prepare_filename(res))
        for cand in [p] + [p.with_suffix(e) for e in (".mp4", ".m4a", ".webm", ".mkv", ".mp3")]:
            if cand.exists():
                return cand
    except Exception:
        pass
    return None


def _clean(msg):
    return re.sub(r"\x1b\[[0-9;]*m", "", str(msg)).replace("ERROR: ", "")


def download_job(cfg, urls, log, progress, stop_event, on_result=None, inbox=None):
    """Download each link with yt-dlp and transcribe it — skipping, without any network request,
    every video that already has a transcript. Returns a summary dict incl. profiles found."""
    try:
        import yt_dlp
    except ImportError:
        log("yt-dlp isn't installed. Run 'Install Transcript Puller.bat' again.")
        return None
    eng = Engine(cfg, log, progress, stop_event, on_result)
    done = eng.done_keys()
    keep = bool(cfg.keep_videos)
    videos_root = Path(cfg.videos_dir).expanduser() if keep else None
    work = Path(tempfile.mkdtemp(prefix="TranscriptPuller-"))
    ff = ffmpeg_exe()
    cur = {"i": 0, "n": 0, "name": ""}
    accounts = []

    def hook(d):
        if stop_event.is_set():
            raise Stopped
        if d.get("status") == "downloading":
            tot = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            if tot:
                progress(cur["i"], cur["n"], cur["name"] + "  (downloading)", d.get("downloaded_bytes", 0) / tot)

    class _Log:
        def debug(self, msg): pass
        def info(self, msg): pass
        def warning(self, msg): pass
        def error(self, msg): log("  " + _clean(msg)[:220])

    base_opts = {
        "quiet": True, "no_warnings": True, "noprogress": True, "logger": _Log(),
        "progress_hooks": [hook], "retries": 10, "fragment_retries": 10, "extractor_retries": 3,
        "sleep_interval_requests": 0.3, "restrictfilenames": True, "windowsfilenames": True,
        "merge_output_format": "mp4",
    }
    if ff:
        base_opts["ffmpeg_location"] = ff
    if getattr(cfg, "browser", "none") not in ("", "none", None):
        base_opts["cookiesfrombrowser"] = (cfg.browser,)

    seen, forced = set(), set()
    flat_opts = {**base_opts, "extract_flat": "in_playlist", "progress_hooks": []}

    def resolve(url_list):
        """Work out which videos the links point to. Returns [(url, key)] not done yet; shows done single links."""
        found, direct = [], set()

        def add(url, key, is_direct=False):
            ident = key or url
            if is_direct:
                direct.add(ident)
            if ident not in seen:
                seen.add(ident)
                found.append((url, key))
        with yt_dlp.YoutubeDL(flat_opts) as ydl:
            for u in url_list:
                if stop_event.is_set():
                    break
                if "/photo/" in u:                      # TikTok photo posts can't be transcribed
                    continue
                k = offline_key(u)
                if k:                                   # a single video: known without asking TikTok
                    add(u, k, True)
                    continue
                try:
                    r = ydl.extract_info(u, download=False, process=False)
                except Exception as e:
                    log(f"✗ couldn't read {u}: {_clean(e)[:180]}")
                    if "cookie" in str(e).lower():
                        log("  Tip: your browser's sign-in couldn't be read. Try Firefox, or set Sign-in to None.")
                    eng.failed += 1
                    continue
                if r and r.get("_type") in ("playlist", "multi_video"):
                    name = r.get("uploader") or r.get("channel") or r.get("title") or u
                    vids = 0
                    for eu, key in expand_entries(ydl, r, log):
                        vids += 1
                        add(eu, key)
                    accounts.append({"url": u, "name": name, "videos": vids})
                    log(f"{name}: {vids} videos on the profile")
                elif r:
                    add(u, f"{r.get('extractor_key') or r.get('ie_key') or ''}:{r.get('id')}" if r.get("id") else None, True)
        todo_ = [(u, k) for u, k in found if u in forced or not (k and k in done)]
        eng.skipped += len(found) - len(todo_)
        for u, k in found:
            if k and k in done and k in direct:
                eng.emit_existing(k)
        log(f"{len(found)} video(s): {len(found) - len(todo_)} already transcribed (skipped), {len(todo_)} to do.")
        return todo_

    def drain_inbox():
        got = []
        while inbox is not None:
            try:
                got.extend(inbox.get_nowait())
            except Exception:
                break
        return got

    try:
        urls = _split_force(urls, done, forced)
        todo = resolve(urls)
        cur["n"] = len(todo)

        # 2) download the next few videos in parallel while the current one is transcribed
        from collections import deque
        from concurrent.futures import ThreadPoolExecutor

        def fetch(seq, url, k):
            """Runs in a download thread: reads the video's details and downloads captions / audio / video."""
            if stop_event.is_set():
                raise Stopped

            def hook(d):
                if stop_event.is_set():
                    raise Stopped
                if seq == cur.get("seq") and d.get("status") == "downloading":
                    tot = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                    if tot:
                        progress(cur["i"], cur["n"], cur["name"] + "  (downloading)", d.get("downloaded_bytes", 0) / tot)
            opts0 = {**base_opts, "progress_hooks": [hook]}
            vwork = work / str(seq)
            vwork.mkdir(parents=True, exist_ok=True)
            with yt_dlp.YoutubeDL(opts0) as ydl:
                raw = ydl.extract_info(url, download=False, process=False)
                jar = list(ydl.cookiejar)   # TikTok ties the video link to cookies set while reading the page

            def YDL(o):
                y = yt_dlp.YoutubeDL(o)
                for c in jar:
                    y.cookiejar.set_cookie(c)
                return y
            key = f"{raw.get('extractor_key') or raw.get('ie_key') or ''}:{raw.get('id')}" if raw.get("id") else (k or url)
            if key in done and url not in forced:
                return {"skip": key}
            subs = {kk: v for kk, v in {**(raw.get("automatic_captions") or {}), **(raw.get("subtitles") or {})}.items()
                    if kk != "live_chat" and v}
            ocr_mode = getattr(cfg, "ocr_mode", "auto")
            pinned = ""
            if getattr(cfg, "extras", True):
                from .extras import pinned_comment
                with YDL(opts0) as ydl:
                    pinned = pinned_comment(ydl, raw, log)
            media = sidecar = None
            if keep:
                opts = {**opts0, "format": "bestvideo*+bestaudio/best" if ff else "best",
                        "writesubtitles": True, "writeautomaticsub": True, "subtitleslangs": ["all", "-live_chat"],
                        "writeinfojson": True, "writedescription": True,
                        "outtmpl": {"default": str(videos_root / "%(uploader)s" /
                                                   "%(upload_date)s - %(uploader)s - %(title).50s (%(id)s).%(ext)s")}}
                with YDL(opts) as ydl:
                    res = ydl.process_ie_result(raw, download=True)
                media = _downloaded_path(res, ydl)
            else:
                work_tmpl = {"default": str(vwork / "%(id)s.%(ext)s")}
                if subs:          # captions only — no video download at all
                    best = min(subs, key=lambda x: (_sub_lang_rank(x, cfg.language), len(x)))
                    opts = {**opts0, "skip_download": True, "writesubtitles": True, "writeautomaticsub": True,
                            "subtitleslangs": [re.escape(best)], "subtitlesformat": "vtt/srt/best",
                            "outtmpl": work_tmpl}
                    with YDL(opts) as ydl:
                        res = ydl.process_ie_result(raw, download=True)
                    for sd in (res.get("requested_subtitles") or {}).values():
                        if sd.get("filepath") and Path(sd["filepath"]).exists():
                            sidecar = Path(sd["filepath"])
                            break
                want_frames = ocr_mode == "always" or (ocr_mode == "auto" and sidecar is None)
                if sidecar is None or ocr_mode == "always":
                    # no captions → audio for Whisper; with on-screen text reading on, a small video instead
                    fmt = ("best[height<=720][vcodec^=h264]/best[height<=720][vcodec!=none]/best"
                           if want_frames else "bestaudio/best")
                    opts = {**opts0, "format": fmt, "outtmpl": work_tmpl}
                    with YDL(opts) as ydl:
                        res = ydl.process_ie_result(raw, download=True)
                    media = _downloaded_path(res, ydl)
            return {"key": key, "raw": raw, "media": media, "sidecar": sidecar,
                    "description": raw.get("description") or "", "pinned": pinned}

        pool = ThreadPoolExecutor(max_workers=PARALLEL_DOWNLOADS)
        futures = {}
        counter = [0]

        def make(items_):
            out = []
            for u, k in items_:
                counter[0] += 1
                out.append((counter[0], u, k))
            return out
        queue_ = deque(make(todo))
        i = 0
        try:
            while True:
                if stop_event.is_set():
                    log("Stopped.")
                    break
                added = drain_inbox()
                if added:                        # links added while running → do them next
                    log(f"＋ {len(added)} link(s) added — doing them next.")
                    extra = resolve(_split_force(added, done, forced))
                    cur["n"] += len(extra)
                    for item in reversed(make(extra)):
                        queue_.appendleft(item)
                if not queue_:
                    break
                for seq_, u_, k_ in list(queue_)[:PARALLEL_DOWNLOADS + 1]:
                    if seq_ not in futures:
                        futures[seq_] = pool.submit(fetch, seq_, u_, k_)
                seq, url, k = queue_.popleft()
                cur["i"], cur["seq"], cur["name"] = i, seq, url
                progress(i, cur["n"], url + "  (downloading)", 0.0)
                try:
                    r = futures.pop(seq).result()
                    if "skip" in r:
                        eng.skipped += 1
                        eng.emit_existing(r["skip"])
                        continue
                    raw, key, media, sidecar = r["raw"], r["key"], r["media"], r["sidecar"]
                    title = (raw.get("title") or raw.get("description") or raw.get("id") or "")[:60].replace("\n", " ")
                    cur["name"] = title or url
                    log(f"[{i + 1}/{cur['n']}] {raw.get('uploader') or ''} — {title}")
                    date = raw.get("upload_date") or ""
                    info = {"id": raw.get("id"), "extractor": (raw.get("extractor_key") or "").lower(),
                            "title": (raw.get("title") or "").strip(),
                            "uploader": raw.get("uploader") or raw.get("channel") or "",
                            "upload_date": f"{date[:4]}-{date[4:6]}-{date[6:]}" if len(date) == 8 else date,
                            "url": raw.get("webpage_url") or url}
                    progress(i, cur["n"], cur["name"], 0.0)
                    ii = i
                    segs, source, lang = eng.transcribe(media, info, lambda f: progress(ii, cur["n"], cur["name"], f),
                                                        sidecar=sidecar)
                    text, source = eng.enrich(media, info, segs, source, r.get("description", ""), r.get("pinned", ""))
                    parts = [p for p in (date, _safe(info["uploader"], 40) if info["uploader"] else "",
                                         _safe(info["title"]) if info["title"] else "") if p]
                    stem = (media.stem if (keep and media is not None) else
                            " - ".join(parts + [f"({info['id']})"]) if parts else str(info["id"]))
                    base = account_dir(eng.out_root, info["uploader"] or "Unknown") / (stem + OUT_TAG)
                    eng.record(key, base, segs, source, lang, info, str(media) if (keep and media) else "",
                               info["uploader"], text=text)
                    done.add(key)
                except Stopped:
                    log("Stopped.")
                    break
                except Exception as e:
                    if stop_event.is_set():
                        log("Stopped.")
                        break
                    eng.failed += 1
                    log(f"  ✗ failed ({url}): {_clean(e)[:200]}")
                finally:
                    i += 1
                    shutil.rmtree(work / str(seq), ignore_errors=True)   # nothing piles up between videos
        finally:
            for f in futures.values():
                f.cancel()
            pool.shutdown(wait=True, cancel_futures=True)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    leftover = [] if stop_event.is_set() else drain_inbox()
    summary = eng.finish(cur["n"], [videos_root] if videos_root else [])
    summary["accounts"] = accounts
    summary["leftover"] = leftover                 # links added at the very last moment → GUI runs them next
    if eng.failed:
        log("Tip: click Download again — finished videos are skipped and only the failed ones are retried.")
    return summary


# ---------------------------------------------------------------- yt-dlp self-update
def update_ytdlp(log=print):
    """TikTok changes often; keep yt-dlp current (only when running from the installed Python)."""
    if getattr(sys, "frozen", False):
        return False
    exe = Path(sys.executable)
    py = exe.with_name("python.exe") if exe.name.lower() == "pythonw.exe" else exe
    try:
        r = subprocess.run([str(py), "-m", "pip", "install", "-q", "--disable-pip-version-check", "-U", "yt-dlp"],
                           capture_output=True, text=True, timeout=240, creationflags=NO_WINDOW)
        if r.returncode == 0:
            return True
        log(f"Couldn't update yt-dlp: {(r.stderr or r.stdout).strip()[:200]}")
    except Exception as e:
        log(f"Couldn't update yt-dlp: {e}")
    return False
