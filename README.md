# Transcript Puller

Turn TikTok and YouTube videos into text. Paste a profile / channel link and every video gets transcribed — or paste a single video link and copy its transcript straight out of the app.

Free for anyone to use (MIT licence). Windows app, runs on your own PC; nothing is uploaded anywhere.

![Transcript Puller](assets/screenshot.png)

## What it does

- **Paste a profile or channel link** (`https://www.tiktok.com/@name`, `https://www.youtube.com/@name`) → every video on it is transcribed. Paste **single video links** → only those.
- **Only new videos:** videos that already have a transcript are skipped *before* anything is downloaded, so re-checking a 300-video profile only fetches what's new. Profiles you've run are listed under **Saved profiles → Check for new videos**.
- **Add links any time:** while a run is going, paste more links and click **+ Add to current run** — they're done next.
- **Copy & paste:** each transcript appears in the app with **Copy / Copy all**, and can be copied to your clipboard automatically when a run finishes. Turn **Save files** off for quick one-offs: nothing goes into your folders, but the app still remembers what you've done.
- **Not just speech:** reads **on-screen text** (for creators who put their tips on screen), adds the **description** and the creator's **pinned comment**, and **flags music** so song lyrics aren't passed off as a transcript.
- **Uses captions when a video has them** (fast, no download); otherwise transcribes the audio locally with [faster-whisper](https://github.com/SYSTRAN/faster-whisper) (uses an NVIDIA graphics card if you have one).
- **Tidy output:** `Transcripts\<account>\` holds a `.txt` and timestamped `.srt` per video plus `<account> - ALL TRANSCRIPTS.txt` (the whole profile in one file). `transcripts_index.csv` lists every video with title, date, link and word count.
- **Updates itself:** the ⟳ Update button (and a once-a-day check) installs new versions from this repo. The downloader, [yt-dlp](https://github.com/yt-dlp/yt-dlp), also keeps itself current.
- Hover over any button for a short explanation, or click **? Guide** for the full guide.

## Install (Windows)

1. Go to **[Releases](../../releases/latest)** and download **`TranscriptPullerSetup.exe`**.
2. Double-click it. No Python and no admin rights needed. It adds **Transcript Puller** to your Start menu (and desktop if you tick it).

That's it — the app keeps itself up to date (⟳ Update button). If your PC has an NVIDIA graphics card, click **⚡ Use my graphics card** once for much faster transcription.

<details><summary>Install from source instead (for developers)</summary>

Install Python 3.10+, download this repo (Code → Download ZIP), and double-click `Install Transcript Puller.bat`.
</details>

## Notes

- Only download and transcribe content you're allowed to. Respect creators' rights and the platforms' terms.
- If TikTok refuses a profile or shows only some videos, set **Sign-in** to the browser you're logged in with (Firefox works best). Your login is read on your PC only.
- Settings live in `%APPDATA%\TranscriptPuller\settings.json`.

## For developers

`tp/engine.py` (download + transcription), `tp/app.py` (PySide6 window), `tp/updater.py` (self-update), tests in `tests/` (`pytest tests`). Bump `tp/version.py` and add a section to `CHANGELOG.md` to ship an update.
