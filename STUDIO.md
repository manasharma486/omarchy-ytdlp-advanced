# Studio

Studio works on local files. Select **Studio** in the bar panel, choose a tool and browse to a file or enter an absolute path. The Studio button on a completed History job fills the source when the editor has no unsaved changes. The output field suggests a sibling filename. Leave the field empty to accept it or type a new absolute path in an existing folder. The output extension determines its format. Existing files are protected.

## Edit subtitles

1. Select **Subtitles** and load a UTF-8 SRT or WebVTT file.
2. Search by caption text. Use the arrows to step through matches. Edit the line and start or end times in HH:MM:SS.mmm. The preview shows the current text and shifted times. It does not play video.
3. Insert a two-second cue after the current one, adjust its times or delete a cue. Overlaps are allowed. Save a copy before reloading the shell. Unsaved changes are in memory.
4. Shift all captions together with a signed millisecond offset. Cues ending before zero are dropped. **Clean repeats** removes matching words across touching rolling captions. Leave it off for verbatim speech.
5. Export SRT, VTT or plain TXT. Enable **Timestamp text** to include times in TXT. Search filters the editor only. Save exports all cues ordered by start time.

The editor normalizes readable captions to one plain line each and omits comments, styling, regions and unsupported cues. Check the result before sharing. Limit inputs to 4 MiB, 20,000 cues, 2,000 characters per cue and timestamps below 100 hours. Very large edits can exceed the 4 MiB message limit.

## Speech, embedding and normalization

- **Speech** uses FFmpeg and a locally installed whisper-cli with a local whisper.cpp model. Pick the media source and model, then choose an optional language code or use automatic detection. To translate speech to English use a multilingual model. Review the generated SRT because speech recognition is approximate. No model is downloaded automatically.
- **Embed** uses FFmpeg to copy video and audio into MKV or MP4 and add one text track from the specified subtitle file. Source codecs must fit the chosen container.
- **Normalize** re-encodes the first audio track to Opus, MP3, M4A, FLAC or WAV with a loudness target between −35 and −5 LUFS. The default is −16 LUFS.

Keep the shell running while a task is in progress. These local tasks run outside the download queue. Use **Cancel** in Studio to stop active media processing.
