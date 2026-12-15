TRANSCRIPT PULLER
=================

INSTALL (once)
  1. Unzip anywhere (or over an existing TranscriptPuller folder - say "Replace").
  2. Double-click "Install Transcript Puller.bat". It adds a "Transcript Puller" icon to your
     Start menu and desktop, then opens the app. (Needs Python 3.10+ from python.org.)
  From then on, open it from that icon - no black window.

USING IT
  Paste a TikTok profile link (or video links / a Link Klipper CSV) -> Download + transcribe.
  Videos that already have a transcript are always skipped, so re-running a profile only does new ones.
  Profiles you've run appear under "Saved profiles" -> "Check for new videos" later.
  Click "? Guide" in the app for what every button does (or hover over any button).

COPY & PASTE WITHOUT FILES
  Each transcript appears in the "Transcripts" tab at the bottom -> click "Copy" (or "Copy all").
  "Copy when finished" puts it on your clipboard automatically when the run ends.
  Untick "Save files" for quick one-offs: nothing is written to disk at all.
  Pasting a link you've already done shows its saved transcript instantly (no download).

WHERE THINGS GO
  Transcripts folder (default Downloads\Transcripts):
    <account>\<video>.transcript.txt / .srt
    <account>\<account> - ALL TRANSCRIPTS.txt   <- whole profile in one file
    transcripts_index.csv                       <- every video; also the app's "already done" list
  With "Keep videos" off nothing else is created - no folders in Downloads.

UPGRADING FROM THE OLD VERSION
  Your settings and finished transcripts carry over. On the first run the app also:
    - moves each "<account> - ALL TRANSCRIPTS.txt" into that account's folder
    - folds done_links.txt into transcripts_index.csv and removes it
    - deletes the EMPTY <account> folders the old version left in Downloads (folders with files are left alone)
