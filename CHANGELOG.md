# Transcript Puller — what's new

## 2.5.3
- Fix: TikTok videos failing with "HTTP Error 403: Forbidden". TikTok now ties each video link to cookies set while reading the page; the download step now reuses them.

## 2.5.2
- Fix: closing the app right after opening it could crash.

## 2.5.1
- ↻ Transcribe again: a video you've done before shows its saved transcript instantly — this button redoes just that one.
- Windows installer build fix.

## 2.5.0
- One-click Windows installer (TranscriptPullerSetup.exe on the Releases page) — no Python needed.
- "Use my graphics card" button: on PCs with an NVIDIA card, downloads the missing support files once so Whisper runs on the card.
- First run picks the speech model that suits the PC (turbo with a usable graphics card, small without).

## 2.4.0
- Reads on-screen text: for creators who put their tips on screen instead of saying them (Options → On-screen text).
- Adds the video description and the creator's pinned comment (pinned comments on TikTok may need Sign-in).
- Music check: when the audio is a song, the lyrics are no longer passed off as the transcript.
- This update installs the on-screen text reader (about 100 MB), so it takes a few minutes.

## 2.3.1
- Fix: transcription could stall on some graphics cards (batched mode). Normal mode is back as the default; batched is now an opt-in under More options.
- Shows "still working… Ns" so you can tell slow from stuck, and how many added links are waiting.
- If a video won't stop, Stop turns into Force stop (restarts the app, keeps everything finished).

## 2.3.0
- Add links while a run is going: the button becomes "+ Add to current run" and new links are done next.
- With "Save files" off, the app still remembers which videos you've done (and their text), so they're never downloaded twice.

## 2.2.0
- Faster: downloads the next 3 videos while the current one is being transcribed.
- Faster speech recognition: Whisper now works on several audio chunks at once (biggest gain with a graphics card).
- Shorter pauses between TikTok requests.

## 2.1.0
- Update button: the app now updates itself (no more downloading zips).
- Transcripts tab with Copy / Copy all, "Copy when finished", and a "Save files" switch.
- Pasting a link you've already done shows its saved transcript instantly.

## 2.0.0
- Proper app window with Start menu / desktop icon, tooltips and a Guide.
- Only new videos are downloaded; saved profiles with "Check for new videos".
- No more empty folders in Downloads; one folder per account in Transcripts.
