"""Run inside the bundled Python on the build machine: every part of the app must load and the window must open."""
import os
import sys
import tempfile

app_dir = sys.argv[1]
sys.path.insert(0, app_dir)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["TP_HOME"] = tempfile.mkdtemp()

import av  # noqa: E402,F401
import ctranslate2  # noqa: E402,F401
import cv2  # noqa: E402
import faster_whisper  # noqa: E402,F401
import imageio_ffmpeg  # noqa: E402
import numpy as np  # noqa: E402
import yt_dlp  # noqa: E402,F401
from PySide6.QtWidgets import QApplication  # noqa: E402

from tp import app as A, engine as E, extras as X, gpu, updater  # noqa: E402,F401

print("ffmpeg:", imageio_ffmpeg.get_ffmpeg_exe())
print("yt-dlp:", yt_dlp.version.__version__, "| ctranslate2:", ctranslate2.__version__)

# on-screen text reader works offline with its bundled models
img = np.full((200, 900, 3), 30, np.uint8)
cv2.putText(img, "Use attributes instead", (20, 120), cv2.FONT_HERSHEY_SIMPLEX, 1.6, (255, 255, 255), 3)
res = X._engine()(img)
print("OCR:", res.txts)
assert res.txts and "attributes" in " ".join(res.txts).lower(), "OCR failed"

# music check + link parsing
assert X.looks_like_music([(0, 4, "Hallelujah, you are with me, Lord"), (4, 8, "The sky opens, I feel your hand"),
                           (8, 12, "Even in the rain, I am saved by you")], "What is task.delay in roblox studio")[0]
assert E.offline_key("https://www.tiktok.com/@a/video/7433812345678901234") == "TikTok:7433812345678901234"

# the window opens
qapp = QApplication([])
A.apply_theme(qapp)
w = A.MainWindow(A.load_settings())
w.show()
qapp.processEvents()
assert w.windowTitle() == "Transcript Puller"
w.close()
print("SMOKE TEST OK")
