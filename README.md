# Omarchy yt-dlp Advanced

[![Verify](https://github.com/manasharma486/omarchy-ytdlp-advanced/actions/workflows/ci.yml/badge.svg)](https://github.com/manasharma486/omarchy-ytdlp-advanced/actions/workflows/ci.yml)

Add media, subtitles or text transcripts to a persistent download queue from the Omarchy bar. The widget uses the shell theme and a Python worker that keeps running when the panel closes.

## v4.1.0 · Playlist presets

Open the Preset menu and choose **Songs** for 320 kbps MP3 output or **Videos** for the best available video with audio. **Private Songs** and **Private Videos** use your signed-in Chromium session for playlists you can access. Select a public preset or Defaults to clear browser authentication before switching to an unrelated site.

All four presets download the full playlist into a folder named for the playlist, number tracks in playlist order, embed metadata and skip existing files. Installing the plugin starts no downloads and reads no cookies.

New installations and upgrades include these presets. Your saved presets take priority when names match. Deleting a preset hides it across upgrades. Portable exports omit the built-in entries, and imports skip names already in use.

## New in v4

- **Queue** lets you drag the grip on a waiting item to another waiting position. Up and down controls remain available.
- **Advanced → Transfer** offers one recovery attempt when a single media transfer stalls, optional sleep inhibition and a choice of completion notification or folder reveal. [Queue and access checks](WORKER.md)
- **Inspect** shows membership, login and DRM hints when the extractor supplies evidence. These labels are best-effort. The picker excludes confirmed protected formats.
- **Preferences** stores exact-host rules for media and speed, previews portable settings before importing, and charts the last 7, 30 or 90 days of retained history. The queue keeps up to 200 finished jobs. [Site rules and portable settings](PREFERENCES.md)
- **Watch clipboard for links** is off by default. The watcher skips selections flagged sensitive and fills an empty field without submitting it. With monitoring off, use Paste. An unwatched clipboard is no longer read when opening the panel.
- **Tools → Diagnostics** lets you request an Arch package for a missing executable. Choose Install to preview affected packages and the exact command. Continue to authorization invokes PolicyKit for a system-wide transaction. The panel asks for confirmation before pacman runs with its own prompts disabled. The plugin never asks for a password. No packages install on startup or when checking availability.
- The panel follows Omarchy's language setting. English, German, French, Hindi, Mexican Spanish and Brazilian Portuguese have complete widget catalogs. Other languages use English fallback. Tool diagnostics and source-provided text may remain in the original language.

## Install

Use Omarchy with Quickshell plugins, Python 3.11+, current yt-dlp, FFmpeg and wl-clipboard. Deno or Node helps with YouTube extraction. Install aria2 for optional multi-connection transfers. The plugin uses no third-party Python packages.

~~~sh
omarchy plugin add https://github.com/manasharma486/omarchy-ytdlp-advanced.git --enable
~~~

Alternatively, download the tarball and matching checksum from the [releases](https://github.com/manasharma486/omarchy-ytdlp-advanced/releases). In a clean directory containing those two files, verify the archive and install into an unused plugin folder.

~~~sh
sha256sum -c madn.ytdlp-v*.tar.gz.sha256 &&
tar -xzf madn.ytdlp-v*.tar.gz &&
omarchy plugin validate ./madn.ytdlp &&
mkdir -p ~/.config/omarchy/plugins &&
test ! -e ~/.config/omarchy/plugins/madn.ytdlp &&
cp -r madn.ytdlp ~/.config/omarchy/plugins/ &&
omarchy bar put madn.ytdlp --section right
~~~

The original widget has a separate ID, settings and queue. To hide this widget, run `omarchy plugin disable madn.ytdlp`. Remove any enabled scheduler first with `python3 extras.py timer remove` from the plugin directory.

## First download

1. Copy a link you have permission to download. Open the download icon in the bar. Choose Paste, or enable clipboard monitoring in Preferences.
2. Choose video, video only, audio, subtitles, transcript, thumbnail or metadata. Inspect a link to pick a specific format. For subtitles, choose languages and source under Advanced.
3. Select a destination and add the job. Pause keeps partial data where supported. Resume requeues the job. History shows the last 200 terminal jobs. Clearing history leaves media on disk.

Start with Auto. Try Fast for segmented streams or Recovery on an unreliable connection. Turbo depends on the server and aria2. Higher concurrency can slow downloads or trigger rate limits. Reported speeds are estimates. Available formats, live streams and captions depend on the source.

## Working in the panel

- **Studio** opens local subtitles or media. Search and edit individual cues, preview timing, or export a new subtitle or transcript. Speech, embedding and normalization also run here. [Studio guide](STUDIO.md)
- **Tools → Batch** previews pasted links or an absolute text file path. It uses the current download options. Review the destination, duplicate count and site names before queuing. If the source or settings change, preview again. A minimum disk threshold checks available space before submission, without reserving capacity.
- **Tools → Updates** checks a managed channel or switches automatic updates on and off. Install the build in Advanced first. The Automation timer must also be enabled for unattended updates.
- **Tools → Diagnostics** checks the system engine, EJS, JavaScript and optional programs. Engine availability and browser access can vary by source.
- **Advanced** includes filtering, filenames, playlist delays, connection count, chunk size, throttling threshold, cookies, proxy and request headers. Only use nonsecret header values. A shared computer may expose command-line arguments to other processes.

## Guides
- [Bulk imports and monitoring](BATCH.md) covers text files, duplicate checks, history search and speed reporting.

- [Download options](DOWNLOAD.md) covers media formats, signed-in sessions, acceleration and file organization.
- [Engine management](ENGINE.md) covers system, stable, nightly, master, pinned and custom builds. Automatic updates are off by default.
- [Automation](EXTRAS.md) covers presets, scheduled jobs, recordings and subscription checks. The user timer is opt-in.

## Subtitle tools

From the installed plugin folder, use these commands with your own WebVTT or SubRip file. Preview and search print text to the terminal. Output files are created exclusively. Keep repeated speech with `--keep-repeats`.

~~~sh
python3 captions.py lesson.en.vtt --timestamps --search "example"
python3 captions.py lesson.en.vtt -o lesson.txt
python3 captions.py lesson.en.srt --srt --offset 350 --keep-repeats -o delayed.srt
~~~

## Privacy and limits

Anonymous downloads are the default. Browser authentication gives the selected engine access to browser sessions. Use only trusted engines and sites. Signed-in accounts may be rate limited. This plugin does not provide memberships, decrypt DRM, or guarantee access. Jobs and automation settings can contain complete URLs, filenames and profile names. Local state is under `$XDG_STATE_HOME/madn.ytdlp` or `~/.local/state/madn.ytdlp`. Omarchy and the panel’s named presets exclude proxy, headers, cookie file, referer and user agent. The private queue and scheduled rules retain those options for retries and later execution. Keep secrets out of presets, headers and shared logs.

## Development

~~~sh
python3 -m unittest discover -s tests -v
python3 tools/smoke.py
omarchy plugin validate .
omarchy agent look plugin .
python3 tools/package.py
~~~

The smoke test runs real yt-dlp and FFmpeg on local generated media. Packaging reads committed files. CI tests two Python versions and checks the archive before publishing matching version tags.

Based on [Alexander Zeitler’s Omarchy yt-dlp plugin](https://github.com/AlexZeitler/omarchy-yt-dlp-plugin). MIT licensed.

## Browser and offline processing

The optional [Chromium companion](browser/README.md) sends current pages, right-clicked links or selected tabs through native messaging. It requires a separate setup step. The queue is anonymous by default.

For speech without supplied subtitles, use a local whisper.cpp model and the whisper-cli executable. On Arch the package is whisper-cpp. Provide a multilingual model for translation to English. A model is not included. Speech recognition is approximate, so review its output. You can also run the same operations from Studio.

~~~sh
python3 captions.py lecture.mp4 --model /path/to/ggml-base.bin --language auto -o lecture.srt
python3 captions.py lecture.mp4 --model /path/to/ggml-base.bin --translate -o english.srt
python3 media.py embed lecture.mp4 captioned.mkv --subtitles lecture.srt
python3 media.py normalize lecture.mp4 lecture.opus --target -16
~~~

Embedding copies the first video stream and the audio streams and adds one text track. Use compatible streams for MP4. Audio normalization is a separate FFmpeg encode. The tools refuse to replace an existing output.
