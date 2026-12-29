# Studio

Studio works on local files. Open **Studio** with the icon in the panel header, choose a tool and browse to a file or enter a path (file and folder names complete as you type). The ⋮ menu of a finished download under **Earlier** offers **Edit subtitles**, **Transcribe** or **Normalize audio** for file types where that makes sense and opens Studio with that file; unsaved edits are only replaced after you confirm. The output field suggests a sibling filename. Leave the field empty to accept it or type a new absolute path in an existing folder. The output extension determines its format. Existing files are protected.

## Edit subtitles

1. Select **Edit subtitles** and load a UTF-8 SRT or WebVTT file.
2. Search by caption text. Use the arrows to step through matches. Edit the line and start or end times in HH:MM:SS.mmm. The preview shows the current text and shifted times. It does not play video.
3. Insert a two-second cue after the current one, adjust its times or delete a cue. Overlaps are allowed. Save a copy before reloading the shell. Unsaved changes are in memory.
4. Shift all captions together with a signed millisecond offset. Cues ending before zero are dropped. **Clean repeats** removes matching words across touching rolling captions. Leave it off for verbatim speech.
5. Export SRT, VTT or plain TXT. Enable **Timestamp text** to include times in TXT. Search filters the editor only. Save exports all cues ordered by start time.

The editor normalizes readable captions to one plain line each and omits comments, styling, regions and unsupported cues. Check the result before sharing. Limit inputs to 4 MiB, 20,000 cues, 2,000 characters per cue and timestamps below 100 hours. Very large edits can exceed the 4 MiB message limit.

## Speech, embedding and normalization

- **Transcribe** uses FFmpeg and a locally installed whisper-cli with a local whisper.cpp model. Pick the media source and model, then choose an optional language code or use automatic detection. To translate speech to English use a multilingual model. Review the generated SRT because speech recognition is approximate. No model is downloaded automatically.
- **Embed** uses FFmpeg to copy video and audio into MKV or MP4 and add one text track from the specified subtitle file. Source codecs must fit the chosen container.
- **Normalize audio** re-encodes the first audio track to Opus, MP3, M4A, FLAC or WAV with a loudness target between −35 and −5 LUFS. The default is −16 LUFS.

Keep the shell running while a task is in progress. These local tasks run outside the download queue. Use **Cancel** in Studio to stop active media processing.

## Runtime and file limits

| Stage | Time allowed | Maximum file size |
| --- | --- | --- |
| Speech audio preparation with FFmpeg | 30 minutes | 512 MiB of temporary WAV audio |
| Local transcription or translation with whisper-cli | 2 hours | 32 MiB of SRT subtitles |
| Audio normalization or subtitle embedding | 2 hours | 32 GiB of media output |

The same speech limits apply to the panel and `captions.py --model`. At 16 kHz mono, the audio budget accommodates about 4 hours and 39 minutes of decoded speech. Slow hardware may reach the runtime limit sooner. Split longer recordings into shorter clips.

Each tool runs in its own process group. Timeout and cancellation stop that group. File-size limits apply during writing. The plugin checks the actual temporary file before passing it on and reads at most 32 MiB plus one overflow byte from a regular subtitle file. Use a real destination directory without symbolic links for speech output. A conflicting file is preserved.
