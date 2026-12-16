"""Graphics-card (NVIDIA) support for Whisper.

Whisper's engine (CTranslate2) needs NVIDIA's cuBLAS and cuDNN libraries. Many PCs with an NVIDIA card don't
have them installed, so the app can fetch them once (~1 GB, as pip packages inside the app's own Python) and
point Windows at them. Everything here is optional: without it Whisper simply runs on the processor."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
GPU_PACKAGES = ["nvidia-cublas-cu12", "nvidia-cudnn-cu12==9.*"]
_dll_handles = []


def _nvidia_dirs():
    out = []
    for sp in {p for p in sys.path if p.lower().endswith("site-packages")}:
        base = Path(sp) / "nvidia"
        if base.is_dir():
            out += [d for d in base.glob("*/bin") if d.is_dir()]
    return out


def setup_dll_paths():
    """Make pip-installed NVIDIA libraries findable. Call before Whisper is loaded. Safe to call anywhere."""
    if sys.platform != "win32":
        return
    for d in _nvidia_dirs():
        try:
            _dll_handles.append(os.add_dll_directory(str(d)))
        except (OSError, AttributeError):
            pass
        if str(d) not in os.environ.get("PATH", ""):
            os.environ["PATH"] = str(d) + os.pathsep + os.environ.get("PATH", "")


def has_nvidia_card() -> bool:
    if sys.platform != "win32":
        return False
    if shutil.which("nvidia-smi"):
        return True
    return Path(os.environ.get("WINDIR", r"C:\Windows"), "System32", "nvcuda.dll").exists()


def gpu_libs_ready() -> bool:
    """True when Whisper can actually use the card (driver + cuBLAS + cuDNN all loadable)."""
    if sys.platform != "win32":
        return False
    setup_dll_paths()
    try:
        import ctypes
        ctypes.WinDLL("cublas64_12.dll")
        ctypes.WinDLL("cudnn_ops64_9.dll")
        import ctranslate2
        return ctranslate2.get_cuda_device_count() > 0
    except Exception:
        return False


def install_gpu_libs(log=print) -> bool:
    """Download NVIDIA's libraries into the app's own Python (no admin rights, ~1 GB)."""
    exe = Path(sys.executable)
    py = exe.with_name("python.exe") if exe.name.lower() == "pythonw.exe" else exe
    log("Downloading graphics-card support (about 1 GB, one time only)…")
    r = subprocess.run([str(py), "-m", "pip", "install", "--disable-pip-version-check", "--no-warn-script-location",
                        *GPU_PACKAGES], capture_output=True, text=True, timeout=3600, creationflags=NO_WINDOW)
    if r.returncode != 0:
        log("Couldn't install graphics-card support: " + (r.stderr or r.stdout).strip()[-400:])
        return False
    setup_dll_paths()
    ok = gpu_libs_ready()
    log("Graphics-card speed-up is ready." if ok else
        "Installed, but the card still isn't usable — your NVIDIA driver may need updating.")
    return ok
