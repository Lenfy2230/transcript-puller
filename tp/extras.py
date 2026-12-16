"""Extra sources of text for videos where the content isn't spoken:
on-screen text (OCR on sampled frames), the video description, the creator's pinned comment —
and a check that flags music/lyrics so a song isn't passed off as a transcript."""
from __future__ import annotations

import difflib
import json
import re
import threading

# ---------------------------------------------------------------- description / pinned comment
_HASHTAG = re.compile(r"(?:^|\s)#\S+")


def clean_description(desc: str) -> str:
    """The description without its hashtag pile. Empty if nothing but hashtags/emoji is left."""
    if not desc:
        return ""
    text = _HASHTAG.sub(" ", desc)
    text = re.sub(r"[ \t]+", " ", text).strip()
    return text if len(re.findall(r"[^\W\d_]{2,}", text)) >= 2 else ""


def same_as_title(desc: str, title: str) -> bool:
    """TikTok titles are usually just the description cut short — don't repeat it."""
    d, t = _norm(_HASHTAG.sub(" ", desc or "")), _norm(_HASHTAG.sub(" ", (title or "").rstrip(". …")))
    if not d:
        return True
    return d in t or (t and d.startswith(t[: max(10, len(t) - 3)]) and len(d) < len(t) + 25)


def pinned_comment(ydl, raw: dict, log=None) -> str:
    """The creator's pinned comment (best effort — returns "" when it can't be read)."""
    ek = (raw.get("extractor_key") or "").lower()
    try:
        if ek == "tiktok":
            return _tiktok_pinned(ydl, raw)
        if ek == "youtube":
            return _youtube_pinned(ydl, raw)
    except Exception as e:
        if log:
            log(f"  (couldn't read the pinned comment: {str(e)[:100]})")
    return ""


def _tiktok_pinned(ydl, raw):
    from yt_dlp.networking import Request
    url = ("https://www.tiktok.com/api/comment/list/?aid=1988&count=20&cursor=0&aweme_id="
           f"{raw.get('id')}")
    referer = raw.get("webpage_url") or "https://www.tiktok.com/"
    with ydl.urlopen(Request(url, headers={"Referer": referer})) as r:
        data = json.loads(r.read().decode("utf-8", "replace") or "{}")
    uploader = (raw.get("uploader") or raw.get("uploader_id") or "").lower()
    comments = data.get("comments") or []
    for c in comments:
        if c.get("author_pin") or (c.get("stick_position") or 0) > 0:
            return (c.get("text") or "").strip()
    for c in comments:                    # fallback: the creator's own comment near the top
        if uploader and ((c.get("user") or {}).get("unique_id") or "").lower() == uploader:
            return (c.get("text") or "").strip()
    return ""


def _youtube_pinned(ydl, raw):
    import yt_dlp
    params = dict(ydl.params)
    params.update({"getcomments": True, "skip_download": True, "quiet": True,
                   "extractor_args": {"youtube": {"max_comments": ["20", "0", "0", "0"], "comment_sort": ["top"]}}})
    params.pop("progress_hooks", None)
    with yt_dlp.YoutubeDL(params) as y:
        info = y.extract_info(raw.get("webpage_url") or raw.get("url"), download=False)
    for c in info.get("comments") or []:
        if c.get("is_pinned"):
            return (c.get("text") or "").strip()
    return ""


# ---------------------------------------------------------------- music / lyrics check
_STOP = set("""the a an and or but if then so to of in on at for with from by is are was were be been it its this that
these those you your i me my we our they them their he she his her not no yes do does did just like get got can will
would should could have has had what when where why how all any some more most very really about into out up down
over then than there here also only one two three stop using use make made going want know think""".split())
_LYRIC = set("""love baby heart oh ooh yeah hey la na da lord hallelujah forever tonight dance dancing kiss soul fire
dream dreams sky rain feel night alone cry crying tears""".split())


def _content(text: str):
    words = re.findall(r"[a-z0-9]+(?:[._][a-z0-9]+)*", text.lower())
    out = set()
    for w in words:
        if len(w) >= 4 and w not in _STOP and not w.isdigit():
            out.add(w)
            out.update(p for p in re.split(r"[._]", w) if len(p) >= 4 and p not in _STOP)
    return out


def _norm(line: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", line.lower()).strip()


def looks_like_music(segs, context: str):
    """(True, reasons) when Whisper's text looks like song lyrics rather than someone talking."""
    text = " ".join(t for _, _, t in segs if t).strip()
    words = text.split()
    if "♪" in text or re.search(r"\[(music|singing|song)\]", text, re.I):
        return True, ["music marks in the audio"]
    if len(words) < 8:
        return False, []
    reasons = []
    lines = [_norm(t) for _, _, t in segs if _norm(t)]
    if lines and 1 - len(set(lines)) / len(lines) >= 0.25:
        reasons.append("repeated lines")
    dur = sum(max(0.0, e - s) for s, e, _ in segs)
    if dur > 0 and len(words) / dur < 2.0:
        reasons.append("slow, sung pace")
    lyric = sum(1 for w in words if re.sub(r"[^a-z]", "", w.lower()) in _LYRIC)
    if lyric / len(words) >= 0.06:
        reasons.append("song-like words")
    ctx, said = _content(context), _content(text)
    if len(ctx) >= 2 and said and not (ctx & said):
        reasons.append("nothing in common with the title/description")
    return len(reasons) >= 2, reasons


# ---------------------------------------------------------------- on-screen text (OCR)
_ENGINE = None
_ENGINE_LOCK = threading.Lock()


def _engine():
    global _ENGINE
    with _ENGINE_LOCK:
        if _ENGINE is None:
            import logging
            from rapidocr import RapidOCR
            for name in ("RapidOCR", "rapidocr"):
                logging.getLogger(name).setLevel(logging.WARNING)
            _ENGINE = RapidOCR()
        return _ENGINE


def ocr_available() -> bool:
    import importlib.util
    try:
        return all(importlib.util.find_spec(m) is not None for m in ("cv2", "rapidocr"))
    except Exception:
        return False


def _frames(path, max_frames=80, min_gap=1.0):
    """Yield (seconds, BGR frame) sampled through the video, at most `max_frames`, at least `min_gap` s apart."""
    import cv2
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        return
    try:
        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        dur = total / fps if total and fps else 0
        gap = max(min_gap, dur / max_frames) if dur else min_gap
        step = max(1, int(round(gap * fps)))
        i = 0
        while True:
            if not cap.grab():
                break
            if i % step == 0:
                ok, frame = cap.retrieve()
                if ok and frame is not None:
                    yield i / fps, frame
            i += 1
    finally:
        cap.release()


def _is_noise(line: str, handles) -> bool:
    low = line.lower().strip()
    if len(re.sub(r"[^a-z0-9]", "", low)) < 3:
        return True
    if "tiktok" in low and len(low) < 20:
        return True                                   # watermark
    if low.startswith("@") or any(h and h in low.replace(" ", "") for h in handles):
        return True                                   # creator handle watermark
    if re.fullmatch(r"[\d:.,/ ]+", low):
        return True                                   # timestamps / counters
    return False


def read_onscreen_text(path, uploader="", stop_event=None, min_score=0.7):
    """Return the distinct on-screen text blocks of a video, in order of appearance."""
    import cv2
    import numpy as np
    eng = _engine()
    handles = {re.sub(r"[^a-z0-9._]", "", (uploader or "").lower())} - {""}
    kept, last_small, last_t = [], None, -99.0
    for t, frame in _frames(path):
        if stop_event is not None and stop_event.is_set():
            break
        h, w = frame.shape[:2]
        if w > 720:
            frame = cv2.resize(frame, (720, int(h * 720 / w)))
        small = cv2.cvtColor(cv2.resize(frame, (90, 160), interpolation=cv2.INTER_AREA),
                             cv2.COLOR_BGR2GRAY).astype(np.int16)
        if last_small is not None and t - last_t < 4.0 and (np.abs(small - last_small) > 25).mean() < 0.004:
            continue                                  # same screen as a moment ago — skip the OCR work
        last_small, last_t = small, t
        res = eng(frame)
        if not res or not getattr(res, "txts", None):
            continue
        items = []
        for box, txt, score in zip(res.boxes, res.txts, res.scores):
            if score < min_score or _is_noise(txt, handles):
                continue
            top = float(min(p[1] for p in box))
            left = float(min(p[0] for p in box))
            items.append((round(top / 20), left, txt.strip()))
        if not items:
            continue
        block = " ".join(t for _, _, t in sorted(items))
        norm = _norm(block)
        if not norm:
            continue
        dup = False
        for prev in kept[-4:]:
            pn = _norm(prev)
            if norm in pn or difflib.SequenceMatcher(None, norm, pn).ratio() > 0.8:
                dup = True
                break
            if pn in norm:                             # text grew (word-by-word captions) → keep the longer one
                kept.remove(prev)
                break
        if not dup:
            kept.append(block)
    return kept
