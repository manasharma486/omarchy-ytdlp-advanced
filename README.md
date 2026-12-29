# Omarchy yt-dlp Advanced

**Includes a [Chrome and Chromium extension](#browser-companion) · Send to Omarchy Downloads**

Send the current page, a link or selected tabs straight to your desktop queue.

**Default extension folder**

```text
~/.config/omarchy/plugins/madn.ytdlp/browser
```

After [installing the plugin](#install), run **one** command for your browser. This prepares the extension folder and registers its connection to the desktop queue.

| Browser | Run in a terminal |
| --- | --- |
| Chromium | `python3 ~/.config/omarchy/plugins/madn.ytdlp/browser/host.py install chromium` |
| Google Chrome | `python3 ~/.config/omarchy/plugins/madn.ytdlp/browser/host.py install chrome` |
| Brave | `python3 ~/.config/omarchy/plugins/madn.ytdlp/browser/host.py install brave` |

Open `chrome://extensions`, turn on **Developer mode** and choose **Load unpacked**. Press **Ctrl + L**, paste the folder path above and press **Enter**. Select the **browser** folder. If the picker needs an absolute path, run `realpath ~/.config/omarchy/plugins/madn.ytdlp/browser` and paste its output.

[Setup screenshots and troubleshooting](#browser-companion) · [Install the desktop plugin](#install)

[![Verify](https://github.com/manasharma486/omarchy-ytdlp-advanced/actions/workflows/ci.yml/badge.svg)](https://github.com/manasharma486/omarchy-ytdlp-advanced/actions/workflows/ci.yml) · [Latest release](https://github.com/manasharma486/omarchy-ytdlp-advanced/releases/latest) · [MIT license](LICENSE)

Download a playlist in order, save subtitles without video, or schedule a live recording from the Omarchy bar. The queue keeps working when you close the panel. Studio also edits local captions, transcribes speech and normalizes audio.

![Omarchy bar widget with an active playlist, two waiting jobs and a paused transfer](preview.png)

**[Install](#install) · [Queue](#queue-and-inspection) · [Presets](#playlist-presets) · [Advanced](#advanced-download-controls) · [Automation](#automation) · [Studio](#studio) · [Tools](#tools) · [Spotify](#spotify-import) · [ZIP](#zip-export) · [Preferences](#preferences) · [Chromium](#browser-companion) · [Languages](#languages) · [Privacy](#privacy-and-local-data) · [Removal](#update-or-remove)**

## Pick a task

| I want to… | Where to start |
| --- | --- |
| Match my own Spotify playlist to YouTube Music links | [Spotify Import](#spotify-import) |
| Put an existing media folder into one ZIP | [ZIP export](#zip-export) |
| Download a playlist as numbered MP3s | [Songs preset](#playlist-presets) |
| Save a private playlist I can access | [Private Songs or Private Videos](#sign-in) using my own Chromium session |
| Get a particular resolution or track | [Inspect](#inspect-before-downloading) and [Media](#media) |
| Save an SRT file or plain text without downloading video | [Subtitles or Transcript](#subtitles) |
| Create subtitles when the source has none | [Studio](#studio) with local Whisper |
| Speed up downloads or recover from stalls | [Transfer](#transfer) and [Network](#network) |
| Fetch selected episodes, a time range or new uploads | [Playlists](#playlists), [Clips](#clips--live) or [Subscribe](#subscribe) |
| Switch to nightly or diagnose a missing program | [Tools](#tools) |
| Import many links or send browser tabs | [Batch](#tools) or [Browser companion](#browser-companion) |
| Reuse settings on a website or view completion statistics | [Preferences](#preferences) |

> Screenshots show the running widget and browser companion in isolated sessions. Example URLs, jobs, captions, schedules, engine states and reports are demonstration data. Expand the galleries and select an image for a full-size view. Some controls share one screen. Terminal-only options are documented alongside their commands.

## Install

Use an Omarchy installation with Quickshell plugin support. Review third-party plugins before enabling them. A plugin runs with your user account’s permissions. Use only content you have permission to download. Availability depends on the site, your access and the selected yt-dlp build.

```sh
omarchy pkg add python yt-dlp ffmpeg wl-clipboard
omarchy plugin add https://github.com/manasharma486/omarchy-ytdlp-advanced.git --enable
```

Look for the download arrow on the right of the bar. If the plugin is installed but hidden, run `omarchy plugin enable madn.ytdlp`. The original yt-dlp widget uses a separate ID, settings and queue.

![Download arrow on the Omarchy bar](docs/screenshots/bar.png)

| Component | When you need it |
| --- | --- |
| Python 3.11+ with SQLite, yt-dlp | Queue, format inspection and downloads. Core downloads need no extra Python packages. |
| FFmpeg and FFprobe | Merge, remux, cut, extract audio, process subtitles and run Studio media operations. |
| GnuPG (gnupg) | Supplies `gpgv` for signed yt-dlp update checks and managed engine installs. The system engine works without it. |
| wl-clipboard | Paste and optional clipboard monitoring. |
| Deno or Node.js and compatible yt-dlp EJS components | JavaScript challenges on supported sites. Check Diagnostics if extraction fails. |
| python-ytmusicapi | Optional metadata search in Spotify Import. The Spotify API also requires separate authorization for URL imports. Local file preview and ZIP creation use Python’s standard library. |
| aria2 | Optional multi-connection download of eligible direct files. |
| whisper-cpp and a compatible local model | Optional speech recognition. English translation needs a multilingual model. |
| systemd user services, systemd-inhibit, NetworkManager | Timers and sleep prevention. Only network-restricted schedules need `nmcli`. |
| xdg-utils, desktop notifications, PolicyKit and pacman | File and folder actions, notifications and optional package installation. |
| Chromium, Google Chrome or Brave | Optional browser companion. The panel also supports other browsers for sign-in. |

Install only the extras you want. The plugin includes no speech model. **Tools → Diagnostics** checks the programs it supports and can show an Arch package plan.

<details>
<summary>Install from a release archive and check its SHA-256 checksum</summary>

Download the matching plugin tarball and checksum from [Releases](https://github.com/manasharma486/omarchy-ytdlp-advanced/releases) into an empty directory. Run these commands there for a first installation. They stop if the target already exists.

~~~sh
sha256sum -c madn.ytdlp-v*.tar.gz.sha256 &&
tar -xzf madn.ytdlp-v*.tar.gz &&
omarchy plugin validate ./madn.ytdlp &&
mkdir -p ~/.config/omarchy/plugins &&
test ! -e ~/.config/omarchy/plugins/madn.ytdlp &&
cp -r madn.ytdlp ~/.config/omarchy/plugins/ &&
omarchy bar put madn.ytdlp --section right
~~~

</details>

## First download

1. Open the bar widget and paste a permitted HTTP or HTTPS URL.
2. Choose **Defaults** for one video or **Videos** for a whole playlist. Check the folder and any sign-in indicator.
3. Use **Inspect** if you want a specific format. Press **Add**. Follow progress in Queue and open the result from History.

For terminal examples in this guide, open the installed plugin folder first. Replace placeholder URLs, IDs and file paths with your own. Examples using `jq` need that optional JSON viewer.

```sh
cd ~/.config/omarchy/plugins/madn.ytdlp
```

## Queue and inspection

1. Open the **download arrow** on your Omarchy bar. Paste an HTTP or HTTPS link into the link field or use **Paste** to read it from the clipboard. Use **Tools → Batch** for multiple links. The source must work with your selected yt-dlp engine and allow you to download the content.
2. Choose a preset first if you want one. Check the **engine**, **acceleration** and any **browser** shown at the top. Settings can carry over from an earlier download. Choose **Defaults** to start fresh. An exact-host rule in Preferences can also apply when the link changes.
3. Pick a **Mode** and, where applicable, a **Quality** or **Audio format**. Set an absolute download folder or keep your desktop’s Downloads location. The fallback is `~/Downloads`. Type part of a path to see folder suggestions, press **Tab** to complete the common prefix, or click a suggestion. **Enter** accepts a path. **Folder** in the header opens the selected location.
4. Optionally click **Inspect** to check available formats. Click **Add** or press **Enter** in the link field to submit. You can close the panel with **Esc** while the worker continues. Use **×** beside an error to dismiss it.

### Inspect before downloading

**Inspect** asks the selected engine to simulate the first item, even for a playlist. It contacts the source and uses the current sign-in and network settings. The result includes the title and up to 500 format choices. Look for the ID, extension, resolution or audio-only label, format notes, video-only indicator and estimated size where available.

Keep **Automatic format selection** for most downloads, especially playlists where IDs can vary. To target a specific stream, choose its ID. In **Video + audio**, selecting a video-only stream requests matching audio as well. The CLI also accepts a pair such as `"format_id":"137+140"` when those IDs exist. An explicit selection replaces automatic quality selection and cannot be combined with an audio-language preference.

The access hint can show **Public**, **Unlisted**, **Private**, **Sign-in required**, **Members only**, **Premium only**, **DRM detected** or **Access unknown**. Missing or incomplete information is common. Confirmed DRM formats are excluded. A mixed result can still offer unprotected formats. For protected playback, use the official player. A membership label tells you what the site requires and grants no access.

<details>
<summary>View Inspect before downloading · 3 screenshots</summary>

![Inspect](docs/screenshots/inspect.png)

![Members](docs/screenshots/members.png)

![Drm](docs/screenshots/drm.png)

</details>

### Choose what to save

| Mode | Result and controls |
| --- | --- |
| Video + audio | Select **Best available** or a height limit of 2160p, 1440p, 1080p, 720p, 480p or 360p. FFmpeg merges separate tracks when needed. Streams of unknown height can still match. |
| Video only | Request a video-only stream. Availability depends on the source. |
| Audio only | Keep the original audio where possible or choose MP3, M4A, AAC, Opus, FLAC, WAV, Vorbis or ALAC. Set the bitrate under **Advanced → Media**. |
| Subtitles | Save standalone caption files without the audio or video. Choose source, language and format in **Advanced → Subtitles**. |
| Transcript | Download available captions as WebVTT and convert them into readable text. For speech recognition on a local file, use **Studio → Speech**. |
| Thumbnail | Save the artwork alone. No media transfer is required. |
| Metadata | Save the extractor’s cleaned `.info.json` document. Check the contents for personal links or identifiers before sharing. |

<details>
<summary>View Choose what to save · 6 screenshots</summary>

![Video only](docs/screenshots/video-only.png)

![Audio](docs/screenshots/audio.png)

![Subtitles](docs/screenshots/subtitles.png)

![Transcript](docs/screenshots/transcript.png)

![Thumbnail](docs/screenshots/thumbnail.png)

![Metadata](docs/screenshots/metadata.png)

</details>

### Playlist presets

| Preset | Output | Sign-in setting |
| --- | --- | --- |
| **Songs** | MP3 at a target of 320 kbps | Off |
| **Videos** | Best available video with audio | Off |
| **Private Songs** | MP3 at a target of 320 kbps | Local Chromium |
| **Private Videos** | Best available video with audio | Local Chromium |

All four select the entire playlist, use automatic acceleration, embed available metadata and skip files already present. Each playlist gets its own folder. Names start with the playlist index and include the title and source ID. Converting to 320 kbps cannot restore quality missing from the source.

**The private presets contain only a browser choice for authentication.** They ship with no cookies, session, profile path or account. The selected engine reads the current user's local Chromium data when asked to inspect or download. Sign in to the site yourself and select the right profile under **Advanced → Sign-in**. Switch back to **Defaults**, **Songs** or **Videos** before inspecting an unrelated site.

To create your own preset, set the base options, open **Advanced**, enter a name of up to 64 characters using letters, digits, underscores, spaces, periods or hyphens, and click **Save preset**. Reusing a name replaces its settings. **Reset** restores the current controls to defaults. **Delete** removes the named entry, including a built-in preset you want to hide. Existing local presets win name collisions during upgrades. A deleted built-in stays hidden on later launches. Saving a new preset under that name makes your version available again.

<details>
<summary>View Playlist presets · 4 screenshots</summary>

![Songs](docs/screenshots/songs.png)

![Videos](docs/screenshots/videos.png)

![Private songs](docs/screenshots/private-songs.png)

![Private videos](docs/screenshots/private-videos.png)

</details>

### Manage active jobs

- **Parallel downloads** sets 1–8 regular job slots, initially 2. Live recordings use a separate pool of up to 4 slots. Parallel fragments are a per-transfer setting under **Advanced**.
- The bar tooltip shows active and pending counts. A horizontal bar can show one download’s progress or the pending count. The panel shows slot usage, aggregate reported speed in MiB/s and a rolling 40-sample chart. Speed and ETA are estimates. External downloaders and concurrent fragments can produce incomplete readings.
- Each row shows its title or link and status. During a transfer, look for the progress bar, current playlist item and total, speed and ETA. **Starting** and **Processing** cover work outside the transfer phase. Click a long title or message to expand it.
- Drag a waiting job by its grip or use **↑** and **↓** to change waiting order. Running and paused jobs keep their positions. **Pause** holds a job, **Resume** returns it to the queue, and **Cancel** stops it. Resuming from existing data depends on the source and downloader.
- Use **←** and **→** to move between pages of 20 jobs in Queue or History. The bar shows the full pending count. Up to 500 queued, running and paused jobs share the limit. At capacity, let jobs finish or cancel pending ones before adding or retrying. Existing larger queues remain accessible.

<details>
<summary>View Manage active jobs · 1 screenshot</summary>

![Queue with live progress, drag handles and paused jobs](docs/screenshots/queue.png)

</details>

### History and finished files

**History** retains up to 200 finished jobs, including failures and cancellations. Search by title, link, path or status, ignoring case. The summary reports completions, failures and the size of retained files on disk. **Preferences → Download history** shows trends by date.

Use **Open** for the reported file, **Folder** for its location, or **Studio** to pass that file into the local editor. A playlist can produce several files, so use **Folder** to see the rest. Failed jobs can show the site’s error and an access hint. **Retry** queues the saved request again. **×** removes a finished entry. **Clear history → Confirm clear** removes finished records while keeping downloaded files. Clearing history does not clear separate download archives.

![History](docs/screenshots/history.png)

## Advanced download controls

### Transfer

**yt-dlp engine** selects the executable for the job. **System** uses the installed executable. **Stable**, **Nightly** and **Master** follow their respective builds. **Pinned version** lets you pick a release channel and version. **Custom** registers an absolute path to a trusted executable with **Use path**. Use **Refresh** to check installed versions, **Install** or **Update** for managed builds and **Roll back** when a previous build is available. A missing selection stops the job. See [engine management](ENGINE.md) for checks, rollback and update policy.

| Acceleration | Native fragments | Direct HTTP or HTTPS |
| --- | ---: | --- |
| Automatic | 4 | Up to 4 aria2c connections where available |
| Balanced | 4 | Native downloader |
| Fast | 8 | Native downloader |
| Turbo | 8 | Up to 16 aria2c connections where available |
| Recovery | 2 | Native downloader with 1M chunks and a 100K throttling threshold |

DASH and HLS use native downloading where supported. Actual speed depends on the source, range support and rate limits. Start with **Automatic**. Try **Fast** for segmented streams or **Recovery** for repeated stalls. Live jobs, clips, sign-in and explicit chunk or throttle settings disable automatic aria2c selection.

- **Parallel fragments** accepts 1–16. **Retries** accepts 0–100 or `infinite` and applies to both regular and fragment retries with increasing delays. The default is 10. A missing fragment can fail a job.
- **Rate limit** caps transfer speed in bytes per second, for example `5M`. **File size limit** skips individual transfers over a known size, for example `2G`. Unknown sizes can escape the check.
- Every job has a stall timeout during startup, transfer and postprocessing. See [timeout values](WORKER.md#when-a-transfer-stalls).
- **Recover stalls** allows one extra transfer attempt for eligible single media jobs. The worker watches for 90 seconds without progress or disk writes, allowing for configured delays. A timeout or reset can also trigger it. After a five-second pause it tries conservative settings and may switch downloaders. The retry may restart from the beginning. This excludes playlists, live jobs, clips and standalone captions. Access failures do not trigger recovery. See [worker behavior and partial files](WORKER.md).
- **Prevent sleep** requests a system sleep inhibitor during the running job. System policy can override this. **After a file downloads** can do nothing, show a notification or open the containing folder. The worker opens each destination once per session.

<details>
<summary>View Transfer · 3 screenshots</summary>

![Transfer](docs/screenshots/transfer.png)

![Transfer limits, fragments and retries](docs/screenshots/transfer-more.png)

![Recovery](docs/screenshots/recovery.png)

</details>

### Media

Choose a preferred **Video codec** of H.264, H.265, VP9 or AV1, **Frame rate** of 1–480 fps and **Dynamic range** of SDR or HDR, or leave them automatic. The available source streams determine the result. **Audio language** accepts a language prefix such as `hi` or `en`. **Audio bitrate** offers automatic, 128, 192, 256 or 320 kbps for audio extraction. Studio handles loudness normalization separately.

**Container** can stay automatic or request MP4, MKV, WebM or MOV remuxing. WebM needs compatible VP8, VP9 or AV1 video and Opus or Vorbis audio. MOV requires compatible H.264 or H.265 video. Remuxing changes packaging and can fail if the selected streams are incompatible.

Use **Embed metadata** for tags, **Embed thumbnail** for artwork and **Split chapters** for separate files when chapter data exists. WebM and WAV cannot embed cover art here. **Embed chapters** lives under **Files & timing**. **SponsorBlock** defaults to off. **Mark segments** or **Remove segments** queries the external SponsorBlock service for the sponsor category.

<details>
<summary>View Media · 2 screenshots</summary>

![Media](docs/screenshots/media.png)

![Media audio](docs/screenshots/media-audio.png)

</details>

### Subtitles

For a caption file alone, set **Mode → Subtitles**. For text, select **Transcript**. With video, enable **Save subtitles** for a sidecar or **Embed subtitles** to include a track. Automatic container selection favors MKV when embedding captions or cover art. WebM uses WebVTT for embedded captions.

- **Subtitle source** offers human-made, auto-generated or both, with manual captions preferred when both exist.
- **Languages** defaults to `en`. Use exact codes such as `en,hi` or `all` for all available languages except live chat.
- **Subtitle format** offers SRT, VTT, ASS, LRC or the best available source format. Conversion requires FFmpeg. Transcript mode uses VTT internally. [Conversion and file checks](WORKER.md#transcript-completion-and-file-checks) run separately with a five-minute deadline per job. Use a destination without symlinks for transcripts. Missing languages require a different source choice or local transcription in Studio.

<details>
<summary>View Subtitles · 2 screenshots</summary>

![Captions](docs/screenshots/captions.png)

![Standalone language and format controls](docs/screenshots/subtitle-settings.png)

</details>

### Playlists

Enable **Download playlist** for a collection. Otherwise a playlist-only link is limited to the first item. Use **Reverse order** or enter **Items to download** such as `1,4-8,10:30:2` for single positions, ranges and stepped ranges. Positions start at 1.

**Group files by** can organize output by channel, website, upload date or playlist, or leave files in the destination. **Existing files** offers yt-dlp’s default behavior, skip or replace. To remember downloaded IDs across runs, supply an absolute file path for **Download archive**. Standalone subtitle, transcript, thumbnail and metadata jobs ignore the regular video archive, so completed videos can still receive extra files. Subscriptions maintain their own archives.

<details>
<summary>View Playlists · 2 screenshots</summary>

![Playlists](docs/screenshots/playlists.png)

![Songs preset and file organization](docs/screenshots/audio-settings.png)

</details>

### Filters

Combine a case-sensitive **Title contains** phrase, inclusive upload dates in `YYYYMMDD`, minimum and maximum lengths in seconds, and a **Download limit** of 1–100000. Leave optional fields empty to remove restrictions. For example, choose `Workshop`, a minimum length of `600` and a limit of `5` to save up to five matching workshops of at least ten minutes each.

<details>
<summary>View Filters · 1 screenshot</summary>

![Filters](docs/screenshots/filters.png)

</details>

### Clips & live

Enter a start and end such as `00:15-01:05`. For multiple clips use `00:15-01:05,03:10-inf`, where `inf` runs to the end. Milliseconds are supported. Alternatively enter **Duration** in seconds to capture the opening portion. FFmpeg handles cuts, and clip filenames include the time range. **Live from start** is experimental and depends on the site. Select only one of a time range, a duration or live from start.

<details>
<summary>View Clips &amp; live · 1 screenshot</summary>

![Clips](docs/screenshots/clips.png)

</details>

### Files & timing

- **Filename template** accepts a single filename ending in `.%(ext)s`. For ordered lessons, try `%(playlist_index)s - %(title)s [%(id)s].%(ext)s`. Other fields include `%(channel)s`, `%(uploader)s`, `%(upload_date)s` and `%(playlist_title)s`. Keep the ID to prevent name collisions.
- **Embed chapters** retains available chapter markers. **Live recording** marks a job for the separate live pool. **Check for stream every** accepts 1–86400 seconds. For a future start time use **Automation**.
- **Minimum delay** and **Maximum delay** set pacing between downloads in seconds. Playlist and signed-in jobs default to 5–10 seconds with additional request spacing. Authentication enforces at least five seconds.

<details>
<summary>View Files &amp; timing · 1 screenshot</summary>

![Files](docs/screenshots/files.png)

</details>

### Network

Set **aria2c connections** from 1–16 for eligible transfers. **HTTP chunk size** such as `1M` and **Throttle threshold** such as `100K` use native downloading. The latter tells yt-dlp when to try extracting the media URL again after a slowdown. Rate and size fields accept K, M, G or T suffixes.

You can supply an HTTP, HTTPS, SOCKS4, SOCKS5 or SOCKS5H **Proxy URL** without credentials, a **Referer URL**, and a **User agent**. For custom HTTP headers, fill in both fields and select **Add header**. Remove an existing name before replacing it. Up to 12 headers are allowed. Clear or add an unfinished pair before submitting. Cookie, authorization and certain transport headers are restricted. Keep secrets out of command lines, URLs and headers.

<details>
<summary>View Network · 1 screenshot</summary>

![Network](docs/screenshots/network.png)

</details>

### Sign-in

Select **Off**, Firefox, Chrome, Chromium, Brave, Edge, Opera or Vivaldi. Enter a browser profile if needed. Alternatively, switch browser access off and enter an absolute path to a dedicated Netscape cookies file. yt-dlp may update that file. Browser or file authentication limits native fragments to two, disables aria2c and adds pacing.

Use trusted engines and sites only. The panel keeps browser and profile choices across uses. Its named presets and shell settings exclude proxy, custom headers, cookies file path, referer and user agent. Jobs and automation rules retain their request options locally for retries. Never share a cookie file or a private queue database.

<details>
<summary>View Sign-in · 2 screenshots</summary>

![Chromium profile selection](docs/screenshots/access.png)

![Cookie file](docs/screenshots/cookie-file.png)

</details>

### Queue from a terminal

Run these commands in the plugin directory. Set `URL` to a permitted link and use the job ID returned by **Add** or **list** for `JOB_ID`. The CLI emits JSON. Choose only the commands needed.

~~~sh
python3 main.py inspect "$URL" --options '{}'
python3 extras.py presets
python3 extras.py add "$URL" --preset "Videos" --options '{"playlist_items":"1-3"}'
python3 main.py add "$URL" --options '{"mode":"subtitles","languages":"en,hi","sub_format":"srt"}'
python3 main.py add "$URL" --options '{"mode":"transcript","sub_source":"manual"}'
python3 main.py add "$URL" --options '{"quality":"1080","speed":"fast","auto_recover":true}'
python3 main.py settings --options '{"concurrency":2}'
python3 main.py list
python3 main.py move "$JOB_ID" 0
python3 main.py pause "$JOB_ID"
python3 main.py resume "$JOB_ID"
~~~

Use `python3 main.py list --offset 20` for the next page and `python3 main.py stats` for queue counts and `python3 main.py settings` to see the slot limit. Use `move` with `up`, `down` or a zero-based waiting position. The commands `cancel`, `retry`, `open`, `folder` and `remove` also take a job ID. `clear` removes finished history without the panel’s confirmation step. Use `default-dest` to print the default destination or `folders` with a path prefix for suggestions. See the [download option reference](DOWNLOAD.md) for JSON keys, values and additional examples.

![Queue settings, built-in presets and speed monitor](docs/screenshots/terminal.png)

## Automation

Paste a link, choose the media and transfer settings, then open **Automation**. Pick a rule type and press **Create**. Each rule keeps a copy of its options. Editing the preset later leaves existing rules unchanged. **Subscribe** and **Record live** can submit immediately, so fill in a future time before pressing **Create** if you want to wait.

### Schedule

Use **Schedule** to put one job in the queue at a future time. Enter a local date and time such as `2030-02-01T19:00`. A full ISO timestamp such as `2030-02-01T19:00+05:30` fixes the offset. For a skipped or repeated hour during a daylight saving change, specify the offset explicitly. The worker starts the job when a slot is free.

**Network (optional)** restricts submission for any rule type. Enter the exact active NetworkManager connection name. Run `nmcli -g NAME connection show --active` to find it. The name can differ from the Wi-Fi SSID. If the name is missing from the active list or `nmcli` is unavailable, the rule waits. Changing networks after submission leaves the job running.

![Schedule](docs/screenshots/schedule.png)

### Subscribe

Use **Subscribe** with a channel or playlist to check for new items. Set the interval in minutes (5–525,600, default 360) and how many entries to check (1–1,000, default 10). Leave the start time empty to check immediately. The first check can download existing entries, so start with a small limit.

Each check examines the first entries in the site's order, then applies your filters. Prefer a newest-first feed and allow enough entries to cover the uploads between checks. The subscription replaces any manual playlist range with its own window. Its private archive tracks successful downloads so later checks can skip them. A queued, running or paused previous job prevents another submission.

<details>
<summary>View Subscribe · 1 screenshot</summary>

![Subscribe](docs/screenshots/subscribe.png)

</details>

### Record live

Choose **Record live** for a single stream. Leave the time empty to queue it now. By default, yt-dlp checks a supported upcoming stream every 60 seconds. The worker has four separate live slots and a one-hour startup deadline.

- **Duration in seconds** accepts 1–31,536,000. FFmpeg requests a media range, so the elapsed time can vary. Leave duration and clip range empty to record until the stream ends or you cancel it.
- **Live from start** asks a supported provider for earlier material. This experimental option excludes duration and clip ranges. Choose only one of these three controls.
- **Retry interrupted recordings** allows three retries from the panel. The CLI supports 0–10. Checks resume failed recordings while retries remain. A timed retry uses the remaining wall-clock window from the first attempt. Gaps are possible. Successful completion or cancellation stops retries.

<details>
<summary>View Record live · 1 screenshot</summary>

![Record](docs/screenshots/record.png)

</details>

### Timer and rule controls

**Enable timer** installs two systemd user timers. The scheduler checks due rules every minute while the user manager runs and checks overdue work when it starts again. The second timer checks opted-in engine updates shortly after startup and hourly thereafter, with a daily limit per channel. **Check now** runs one pass over due rules. **Remove timer** stops both automatic checks and preserves your rules, archives and queued jobs. Before moving an older installation, remove its timers and reinstall them from the new location. Timer setup and removal check all four unit files first. If setup reports a conflict, inspect the existing file and move it aside only if you recognize it as your own obsolete unit. Linked files and directories are refused.

The list refreshes every 15 seconds while visible. Each row shows the rule type, URL, next local time or status, and any error. **Run now** requests an immediate submission, even for a previously submitted one-time rule. The network and previous-job checks still apply. **Pause** and **Resume** control future checks. **Remove** deletes the rule but preserves its archive. Cancel an existing download in **Queue**. If the scheduler reports an interrupted submission, check the queue before resuming to avoid a duplicate.

<details>
<summary>Automation commands and examples</summary>

Run from the installed plugin folder. Set the URL variables and choose a future timestamp before running the examples. Each command returns JSON. Explicit `--options` override a named preset.

```sh
python3 extras.py schedule "$URL" --at 2030-02-01T19:00+05:30 --network "Home Wi-Fi"
python3 extras.py subscribe "$PLAYLIST_URL" --preset Videos --minutes 360 --limit 10 \
  --options '{"title_contains":"Lecture","min_duration":60,"organize":"channel"}'
python3 extras.py record "$STREAM_URL" --duration 3600 --reconnect 2
python3 extras.py record "$STREAM_URL" --at 2030-02-01T19:00 --options '{"live_from_start":true}'

python3 extras.py timer install
python3 extras.py timer status
python3 extras.py tick
python3 extras.py list
python3 extras.py pause "$RULE_ID"
python3 extras.py resume "$RULE_ID"
python3 extras.py run "$RULE_ID"
python3 extras.py remove "$RULE_ID"
python3 extras.py timer remove
```

Copy the rule's `id` from `list` for rule commands. Its `last_job` is the queue ID for `python3 main.py cancel "$JOB_ID"`. Inspect `error` if a submission does not appear. Rules and per-subscription archives live under `$XDG_STATE_HOME/madn.ytdlp`, normally `~/.local/state/madn.ytdlp`. Keep this directory and diagnostic output private because URLs, network settings and profile names can be sensitive.

</details>

## Studio

Use Studio to work on local files, including media you already have. Choose **Browse** or enter an absolute path. The **Studio** button on a completed History item opens SRT and VTT files in the subtitle editor, sends common audio files to Normalize and selects Speech for other media. You can change the tool after opening the file.

Leave the output field blank to accept a suggested copy beside the source, such as `lesson.edited.srt`. Alternatively, enter a new absolute path in an existing folder. Its extension determines the output format. Existing files are protected. Studio displays the saved path when processing finishes.

Studio runs separately from the queue. Keep the shell running until the task finishes. **Cancel** stops active speech, embedding or normalization work. Save caption edits before reloading the shell. When replacing unsaved edits, the panel asks you to confirm the discard.

### Subtitles · Edit, retime and export

1. Choose **Subtitles**, select a UTF-8 SRT or WebVTT file and press **Load**. Each timed passage is called a cue.
2. Type in **Find a caption** to search without matching case. The counter shows the current match and total. Use **‹** and **›** to cycle through matches or press Enter for the next match. Clear the search to navigate all cues.
3. Edit the text, start and end times. Use `HH:MM:SS.mmm` with the end after the start. **Insert** creates a two-second cue starting at the current cue’s end. Fill in its text, then adjust the timing. **Delete cue** removes the selected cue while keeping at least one. Overlapping cues are allowed.
4. Use **Shift all cues (ms)** if the whole track is out of sync. Enter `500` to delay every cue by half a second or `-1000` to move them one second earlier. The preview shows caption text and shifted times without playing video. Start times clamp to zero. Cues ending at or before zero disappear on export.
5. Enable **Clean repeats** for rolling captions that repeat words across neighboring cues. It checks overlapping cues and gaps up to 300 ms. Leave it off to preserve intentional repetition.
6. Choose **SRT** or **VTT** for subtitles, or **TXT** for a transcript. **Timestamp text** prefixes each TXT line with its start time. **Save copy** exports all cues in start-time order, even during a search. Save an SRT or VTT copy to keep editable timing after exporting TXT.

The editor flattens line breaks and styling, and skips comments, regions and unsupported cues. Review the result before replacing a styled original. Limits are 4 MiB per input or editor request, 20,000 cues, 2,000 characters per cue, timestamps below 100 hours and shifts up to 24 hours in either direction. A very large edit can exceed the request limit even if the input file fits.

<details>
<summary>View Subtitles · Edit, retime and export · 2 screenshots</summary>

![Editor](docs/screenshots/editor.png)

![Timestamped text export](docs/screenshots/editor-text.png)

</details>

### Speech · Generate subtitles or translate to English

Choose **Speech** when a recording has no usable subtitle track. Select a local video or audio file and a compatible whisper.cpp `.bin` model. Leave the language blank for automatic detection, use `auto`, or enter a supported lowercase two- or three-letter code such as `en` or `hi`. Enable **Translate to English** for English subtitles from another language. Translation requires a multilingual model. English-only `.en.bin` models are suitable for English transcription.

Press **Transcribe**. FFmpeg prepares mono 16 kHz audio, then `whisper-cli` runs on your device and writes SRT. Supply your own model file. Installing the executable does not download a model. Review the generated text and timing in **Subtitles**, especially names and numbers. If Studio reports no speech, check the recording and language selection.

**[Speech limits](STUDIO.md#runtime-and-file-limits)** apply in Studio and the CLI. Audio preparation has 30 minutes and 512 MiB of temporary WAV space. Whisper has two hours and 32 MiB of subtitle output. Split longer recordings into shorter clips.

![Speech](docs/screenshots/speech.png)

### Embed · Add a selectable subtitle track

Choose **Embed**, select the video and a separate SRT or VTT file, then choose **MKV** or **MP4** and press **Embed**. FFmpeg copies the first video stream and available audio streams, then adds a selectable text track using SubRip in MKV or MOV text in MP4. The new file omits the original subtitle streams. The video stays free of burned-in text. Try MKV if MP4 rejects an existing audio or video codec.

<details>
<summary>View Embed · Add a selectable subtitle track · 1 screenshot</summary>

![Embed](docs/screenshots/embed.png)

</details>

### Normalize · Match listening levels

Choose **Normalize** and select a local audio or video file. Enter a whole-number loudness target from −35 to −5 LUFS or leave the default of −16 LUFS. Press **Normalize** to process the first audio track with FFmpeg’s loudness filter and save an audio-only copy at 48 kHz.

| Output | Encoding |
| --- | --- |
| Opus | 128 kbps |
| MP3 | 192 kbps |
| M4A | AAC at 192 kbps |
| FLAC | Lossless compression |
| WAV | 16-bit PCM |

<details>
<summary>Studio command-line examples</summary>

Run from the installed plugin directory. Replace the sample paths with your own files. The terminal caption tool cleans repeats by default. Use `--keep-repeats` to preserve them. Its `--search` filters output lines, whereas the editor’s search only changes navigation. Omit `-o` when converting captions to print the result.

```sh
python3 captions.py lesson.vtt --timestamps --search 'chapter'
python3 captions.py lesson.vtt --srt --offset 500 --keep-repeats -o shifted.srt
python3 captions.py lesson.mp4 --model /path/to/model.bin --language hi --translate -o english.srt
python3 media.py embed lesson.mp4 captioned.mkv --subtitles english.srt
python3 media.py normalize lesson.mp4 lesson.opus --target -16
```

</details>

<details>
<summary>View Normalize · Match listening levels · 1 screenshot</summary>

![Normalize](docs/screenshots/normalize.png)

</details>

## Tools

### Spotify Import

Use **Tools → Spotify** to match a track or transfer the metadata of your own playlist. Start with an offline CSV if you want to explore the interface without connecting an account. [Spotify setup, formats and troubleshooting](SPOTIFY.md)

1. Choose a local file or paste a Spotify URL. Confirm that you have permission to transfer the metadata. Review titles, artist names and durations before searching.
2. Choose whether to search YouTube Music. Searching shares track queries with a third-party service. The optional Python package is available on Arch as `python-ytmusicapi`. Spotify credentials stay separate from YouTube Music requests.
3. Review proposed matches. Similar names, live recordings and covers can produce different versions. A confidence score is a ranking aid. Check alternatives or enter a corrected link where needed.
4. Export the ordered results to a new JSON, CSV or links file. Repeated songs retain their positions. Keep exports private if they reveal personal listening preferences.

The importer works with metadata and links only. It never starts media downloads. No AI model, background daemon or spotDL installation is needed. Search availability depends on the unofficial YouTube Music client. Offline import and ZIP creation work without it.

For a Spotify link, select **Allow network lookups** and supply your own Spotify app credentials. A private playlist needs a user access token with playlist read permission. See [Spotify’s playlist endpoint](https://developer.spotify.com/personal/documentation/web-api/reference/get-playlists-items). To try the interface without an account, save these example rows as a UTF-8 CSV, select **CSV / JSON file**, and enter its absolute path.

```csv
title,artist,duration_ms
Beyond the Bay,Demo Ensemble,160000
Walking North,Demo Ensemble,161000
```

<details>
<summary>View import setup, candidate review and export controls</summary>

![The Spotify tab with optional network access and offline file selection](docs/screenshots/spotify.png)

![Example matches, manual selection, corrections and export formats](docs/screenshots/spotify-review.png)

These views use a demonstration playlist and simulated search results.

</details>

### ZIP export

Use **Tools → ZIP** to share or back up local media you are authorized to copy. For an existing playlist, choose the playlist folder in the destination shown in History. Review what will be included before creating the archive. [ZIP details and limits](ZIP.md)

1. Choose a local media file or folder. Optionally include related files such as subtitles.
2. Preview the list and check for skipped files. Review sidecars for metadata that should stay private.
3. Choose a new ZIP filename outside the source folder. Confirm that you can archive the files and start the operation.
4. Open the ZIP to check the results. The original files remain in place. A ZIP is a convenient package for multiple files. Already compressed audio and video usually see little size reduction.

![Preview of an authorized workshop folder with a subtitle, metadata and nested video](docs/screenshots/zip.png)

### Batch · Import a list of links

1. Set the destination, media mode, format and transfer options you want for the whole batch. Each link receives the same current settings. Website rules are not looked up separately for every line. Batch jobs suppress the automatic folder-opening action.
2. Choose **Paste links** or **Text file**. Enter one HTTP or HTTPS link per line or supply the absolute path to a regular UTF-8 text file. Blank lines and lines beginning with `#` are ignored. A list accepts 1–500 links and up to 1 MiB. The batch importer rejects symbolic links in the file field.
3. Keep **Skip duplicates** to compare exact URLs and options against the list, queued, running or paused jobs, and retained completed jobs. Failed and cancelled jobs can be tried again. Choose **Allow duplicates** to submit repeats.
4. Press **Check space** to see available GiB on the destination filesystem. **Keep free (MiB)** sets a minimum before import. For example, `2048` requires 2 GiB free at that point. The check cannot predict final download sizes or reserve capacity.
5. If browser sign-in, a cookie file, headers, proxy or referer is enabled, review every destination before allowing those settings for all links. Each job saves its URL and options locally. Use separate lists for sites that need different accounts or network settings.
6. Press **Preview** to validate links and options locally. Check the site list, accepted and skipped counts, and available space. No new job is added during preview. Editing the list or settings requires another preview. A changed input file is checked again at submission.
7. Press **Queue batch** to submit accepted links. The accepted batch must fit in the remaining queue slots. If it does not fit, no jobs are added. Simultaneous imports can see the same initial queue snapshot.

<details>
<summary>Batch import, free space, history search and live speed in a terminal</summary>

```sh
python3 batch.py import links.txt --dry-run
python3 batch.py import links.txt --options '{"mode":"audio","audio_format":"opus"}' --min-free-mib 2048
printf '%s\n' 'https://example.org/clip.mp4' | python3 batch.py import - --dry-run
python3 batch.py disk "$HOME/Downloads"
python3 batch.py search 'lesson' --status completed
python3 batch.py watch --interval 2 --count 10
```

Dry runs report skipped line numbers. Add `--duplicates` to permit repeats. Search matches retained titles, paths, IDs and URLs without matching case. Results omit source URLs and authentication options. Use `--status completed`, `failed` or `cancelled` to narrow results.

`watch` displays an active count, summed reported speed in MiB/s and a chart of the latest 40 samples relative to their peak. Use an interval of 0.5–60 seconds. Omit `--count` to continue until Ctrl+C. Unreported external transfers can make the displayed total incomplete. Reading the queue can restart a worker for existing unfinished jobs.

</details>

<details>
<summary>View Batch · Import a list of links · 2 screenshots</summary>

![Batch](docs/screenshots/batch.png)

![Text file and sign-in confirmation](docs/screenshots/batch-file.png)

</details>

### Updates · Choose and maintain a yt-dlp engine

**Advanced → yt-dlp engine** sets the downloader used for a job. **Refresh** checks local installation status and shows the current version or path. A missing or damaged selected build stops the job. Install the build or switch to a working engine before retrying.

| Choice | When to use it | How to set it up |
| --- | --- | --- |
| System | Use the default executable on the worker’s PATH | Maintain it through your package manager. |
| Stable | Follow official stable releases independently of the system package | Choose **Install**, then **Update** for later builds. |
| Nightly | Try a recent extractor fix | Install the nightly channel and retry the link. |
| Master | Test development changes that may break existing workflows | Install the master channel and keep a known working alternative. |
| Pinned | Keep a specific release | Select stable, nightly or master as its source, enter an actual release version with embedded channel metadata and choose **Install**. |
| Custom | Use an executable you maintain | Enter its absolute path and choose **Use path**. Registration checks executability. Only select code you trust. |

In **Tools → Updates**, select stable, nightly or master. **Check for updates** compares the installed and upstream release digests. **Release notes** opens the upstream page. To install the available build, return to **Advanced**. These controls update yt-dlp itself. They leave the Omarchy plugin version unchanged.

For daily updates, install the channel first, toggle **Auto-update** on for that channel and enable the shared timer in **Automation**. Each enabled channel checks at most once per 24 hours, including failed attempts. Manual checks and installs remain available. Turn the channel toggle off to stop its updates while keeping scheduled downloads active.

If a build causes problems, choose **Roll back** in Advanced. This verifies and switches to the previous distinct managed build and disables automatic updating for that channel. One prior build per channel is available, including for pins. The system and custom executables stay under your control.

<details>
<summary>Engine commands, checksums and storage</summary>

```sh
python3 engine.py status
python3 engine.py doctor
python3 engine.py install nightly
python3 engine.py check nightly
python3 engine.py auto nightly on
python3 extras.py timer install
python3 engine.py update-all
python3 engine.py auto nightly off
```

Use the following commands individually as needed. Replace the variable with an existing upstream tag. Rollback requires a previous build.

```sh
python3 engine.py rollback nightly
python3 engine.py install pinned --source stable --version "$RELEASE_TAG"
python3 engine.py custom "$HOME/.local/bin/yt-dlp"
```

Managed builds live in `${XDG_STATE_HOME:-$HOME/.local/state}/madn.ytdlp/engines/`. The updater verifies the checksum list with the bundled yt-dlp signing key before trusting it. It then checks the executable’s SHA-256 digest, channel and version. If an older managed build needs verification, reinstall it from **Advanced** or select **System**. Supply an independently verified digest with `--sha256` and 64 lowercase hexadecimal characters for an extra check. Managed builds are verified again when selected for use. Later installs prune unreferenced verified builds older than seven days. See [Engine details](ENGINE.md).

</details>

<details>
<summary>View Updates · Choose and maintain a yt-dlp engine · 5 screenshots</summary>

![Nightly update check and release notes](docs/screenshots/engines.png)

![Nightly](docs/screenshots/nightly.png)

![Pinned](docs/screenshots/pinned.png)

![Custom](docs/screenshots/custom.png)

![Restore an earlier build](docs/screenshots/rollback.png)

</details>

### Diagnostics · Check and install dependencies

Open **Tools → Diagnostics** and press **Check dependencies** to rescan. The system engine probe reports the yt-dlp version, EJS and JavaScript runtime information without sending a media URL. Each program is marked **Available** or **Missing**.

| Program | Arch package | What it enables |
| --- | --- | --- |
| `yt-dlp` | `yt-dlp` | System downloader |
| `ffmpeg`, `ffprobe` | `ffmpeg` | Merging, conversion, media probing and Studio processing |
| `aria2c` | `aria2` | Optional multi-connection HTTP transfers |
| `node`, `deno` | `nodejs`, `deno` | JavaScript runtime options for supported extractors |
| `whisper-cli` | `whisper-cpp` | Offline speech recognition with a separate local model |
| `wl-paste` | `wl-clipboard` | Wayland clipboard access |

Select **Install** beside a missing program to preview package names, versions, dependencies and the proposed command. Choose **Cancel** to leave the system unchanged or **Continue to authorization** to request system-wide installation. Only pacman receives administrator privileges through PolicyKit. It runs with `--needed --noconfirm`, so review the transaction before authorizing. Enter credentials only in the system dialog. Diagnostics refreshes after a successful install.

<details>
<summary>View Diagnostics · Check and install dependencies · 2 screenshots</summary>

![Doctor](docs/screenshots/doctor.png)

![Review the package plan before authorization](docs/screenshots/packages.png)

</details>

## Preferences

### Watch clipboard for links

This switch starts off. Leave it off and use **Paste** for manual entry, or enable it to fill an empty link field when you copy a single HTTP or HTTPS URL. The watcher can populate the field while the panel is closed. It avoids overwriting an existing link or an actively focused field, ignores selections marked sensitive, rejects embedded URL credentials and multiline lists, and suppresses repeated links and the last link added. Review the URL and settings, then choose **Add** yourself. Clipboard monitoring never submits a job.

### Website presets

Paste a link, choose media and transfer settings, then press **Use for** beside the displayed host. The panel applies that snapshot when you enter another link from the same host. For example, a rule for `media.example.org` leaves `example.org` and `www.example.org` separate. Matching ignores case, port and a trailing dot. Use ASCII host names, including the ASCII form of international domains. The active rule appears in bold. Choose **Delete** to remove it or **Refresh** to pick up external changes.

Rules can carry media mode, quality, audio format and bitrate, codec, container, frame rate, dynamic range, audio language, subtitle languages, source and format, subtitle writing and embedding, metadata, thumbnail and chapter embedding, speed, fragments, connections, rate and maximum file size.

Sign-in, browser, cookie file, proxy, headers, paths, engine, playlist and automatic actions stay outside the rule. Your independent base settings still apply. Check the browser indicator before moving from a private download to a different website. The browser companion, scheduled jobs and individual batch lines do not look up these panel rules.

![Clipboard monitoring and exact host rules](docs/screenshots/preferences.png)

### Transfer settings

Enter an absolute path ending in `.json` and choose **Export** to create a new private file. The export includes portable fields from user-saved presets and website rules. Empty entries are skipped and counted. Built-in defaults are supplied with the plugin. Export excludes account data, download history, schedules, executable paths and desktop settings. **Review visible preset names and host names before sharing the file.**

On the other machine, enter the file path and choose **Preview import**. Review the counts of new presets, websites and skipped entries, then choose **Import**. Existing names and hosts win. A changed file requires another preview. Invalid or disallowed fields reject the whole import. Limits are 512 KiB per file, 128 named presets and 128 website rules.

<details>
<summary>View Transfer settings · 1 screenshot</summary>

![Review settings before import](docs/screenshots/import.png)

</details>

### Download history dashboard

Choose **7 days**, **30 days** or **90 days** and use **Refresh** to recalculate. The report reads up to the 200 most recently finished jobs, grouped by local finish date through today. Active downloads stay outside the totals. A long date range can therefore cover only part of a busy month.

- **Completed, failed and cancelled** show separate counts. Success rate divides completions by completions plus failures. Cancellations stay outside that percentage.
- **Average minutes** covers completed attempts with known start times. **MiB on disk** counts retained outputs once per path. Moved or deleted files may be absent.
- **Daily bars** show completions in date order, scaled to the busiest day. The caption gives the date range and peak count. The mode breakdown lists completed jobs by type.
- **Clear history** also removes the underlying report data. The dashboard shows an empty state when no retained jobs fall inside the selected period.

<details>
<summary>Website rules, settings and reports in a terminal</summary>

```sh
python3 preferences.py sites
python3 preferences.py set example.org '{"mode":"audio","audio_format":"opus"}'
python3 preferences.py forget example.org
python3 preferences.py export "$HOME/download-presets.json"
python3 preferences.py preview "$HOME/download-presets.json"
python3 preferences.py import "$HOME/download-presets.json" --expected "$DIGEST"
python3 preferences.py report 30
```

Set `DIGEST` to the fingerprint returned by the preview. **Refresh** updates the panel after command-line changes. See [Website presets and history](PREFERENCES.md).

</details>

![Daily counts and mode breakdown](docs/screenshots/dashboard.png)

## Browser companion

The optional **Send to Omarchy Downloads** extension lets you send a page, selected tabs or a link to the desktop queue. These screenshots show the actual Chromium extension in a temporary profile, using a local example page and a test queue. No personal browsing session or media download was needed.

### Connect Chromium to the desktop queue

1. Run the [setup command for your browser](#omarchy-yt-dlp-advanced). It prepares `browser/manifest.json` and prints the separate native host registration path. Keep that printed path for removal.
2. Open `chrome://extensions`, enable **Developer mode**, choose **Load unpacked** and select `~/.config/omarchy/plugins/madn.ytdlp/browser`. If you installed elsewhere, select the `browser` folder inside your permanent plugin directory. Pin the extension if you want a toolbar shortcut.
3. Visit a supported HTTP or HTTPS page, then click **Send to Omarchy**. Check the page title and choose a mode.

| Current page | Download menu |
| --- | --- |
| ![Video and audio for the active page](docs/screenshots/browser-video.png) | ![All five output options in Chromium](docs/screenshots/browser-menu.png) |

### Queue the current tab

**Video + audio** requests the best available combined output. **Audio** extracts the audio in its available format. **Thumbnail** saves the cover image. **Subtitles** requests caption files in SRT format. **Transcript** converts available captions to plain text. For caption modes, enter language codes such as `en` or `en,hi` without spaces, up to 64 characters. Use `all` for all available languages except live chat. Manual and automatic captions depend on the provider. For missing captions, use Studio with your local recording and speech model.

Press **Queue current tab**. The count tracks accepted submissions. Follow each download in the Omarchy panel.

| Audio | One tab accepted |
| --- | --- |
| ![Audio mode](docs/screenshots/browser-audio.png) | ![Current tab accepted by the queue](docs/screenshots/browser-sent.png) |
| **Subtitles in English and Hindi** | **Text transcript** |
| ![Subtitle language field](docs/screenshots/browser-subtitles.png) | ![Transcript mode](docs/screenshots/browser-transcript.png) |
| **Thumbnail** | **Two tabs accepted** |
| ![Thumbnail mode](docs/screenshots/browser-thumbnail.png) | ![Selected tabs accepted](docs/screenshots/browser-multi.png) |

### Queue several tabs

Ctrl-click individual tabs or Shift-click a range in one window. Choose one mode for all selected pages and press **Queue selected tabs**. Chromium prompts for optional **tabs** access, which can reveal browsing history. Grant it only if you want this feature. You can keep using the current-tab command without granting that additional permission.

![Chromium permission dialog for selected tabs](docs/screenshots/browser-permission.png)

The limit is 30 highlighted tabs per request. The extension submits them one at a time and updates the count. If some fail, check the desktop queue before retrying to avoid duplicate submissions.

### Send a link from the context menu

Right-click a link, page, video or audio element and choose **Download with Omarchy**. This shortcut always uses video mode. It tries the first HTTP or HTTPS address among the link target, media source and page. For a blob stream it can fall back to the page address. Use the popup for other modes.

| Right-click shortcut | Toolbar feedback |
| --- | --- |
| ![Download with Omarchy in Chromium's link menu](docs/screenshots/browser-context.png) | ![OK badge for accepted URL](docs/screenshots/browser-badge.png)<br>**OK** means accepted.<br><br>![Exclamation badge for submission error](docs/screenshots/browser-badgefail.png)<br>**!** means submission failed. |

### Native messaging, privacy and troubleshooting

The extension sends only the URL, mode and language choices through Chromium's local native messaging channel. The host restricts messages to the bundled extension ID and rejects unexpected keys, unsupported modes, malformed URLs and messages larger than 16 KiB. It calls the local queue with a 20-second submission timeout. There is no listening server or script injected into pages.

Browser submissions use the system engine without a browser login. The extension does not request cookie access. Use the desktop panel for authenticated sources or playlist presets. A signed URL can contain a token and can appear in local history. Keep those links private.

![Chromium reports a missing native host](docs/screenshots/browser-error.png)

If the popup asks you to check the native host, verify the installed plugin path and executable permission on `browser/host.py`. Setup refuses linked paths and never replaces a conflicting manifest. After moving the plugin, inspect the registration path from the original setup. If the file points to your old copy of this plugin, move that file to a backup location and repeat setup. Leave unrelated registrations in place. A sandboxed browser or a nonstandard configuration directory may require extra integration. Chromium is the tested browser. To disconnect, remove the extension and the exact `madn.ytdlp.json` manifest printed by the installer. For an isolated test from a source checkout, run `python3 tools/check_browser.py` with Chromium and a compatible ChromeDriver installed.

## Languages

The widget follows the Omarchy language setting. Choose English, Hindi, French, German, Mexican Spanish or Brazilian Portuguese. Missing translations fall back to English. Preset names, filenames, site responses, diagnostic output and the Chromium companion can remain in their original language.

<details>
<summary>View Languages · 5 screenshots</summary>

![Hindi](docs/screenshots/language-hi.png)

![French](docs/screenshots/language-fr.png)

![German](docs/screenshots/language-de.png)

![Mexican Spanish](docs/screenshots/language-es-MX.png)

![Brazilian Portuguese](docs/screenshots/language-pt-BR.png)

</details>

## Privacy and local data

- **Private playlist authentication is local to each installation.** The distributed setting is `"browser": "chromium"`. A browser name tells yt-dlp where to look on the current computer. No account, login database or session cookie accompanies the plugin. Sign in yourself, choose the appropriate profile and check the browser indicator before **Inspect** or **Add**.
- **Only use trusted sites and engines.** A selected engine can access your session and send applicable cookies to the matching website. Choose **Defaults** to clear sign-in settings before moving to another site. A scheduled job or retry uses its saved choices. Changing the panel does not edit existing jobs.
- **Protect local state.** The default directory is `~/.local/state/madn.ytdlp` under the XDG state directory. It can contain the job database, URLs, filenames, profile names, request options, automation rules, archives and managed engines. Keep it out of shared folders and bug reports. Metadata sidecars, signed URLs and terminal output may also contain sensitive information.
- **Check external connections.** Inspect and download contact the source. Managed engine updates use GitHub. SponsorBlock queries an external service when you choose it. Studio processes local files on the computer. Spotify URL imports contact Spotify. Opting into online matching sends track queries to YouTube Music. The companion uses native messaging, and clipboard watching is opt-in.
- **Respect access limits.** A private preset uses existing access. It does not grant a subscription or decrypt protected streams. Never share a cookies file to help someone reproduce an issue.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| The panel opens with an empty link | Press **Paste**. If watching the clipboard, copy a new link while the field is empty and unfocused. |
| A playlist only fetched one entry | Select a playlist preset or enable **Playlist**. Check ranges, filters, download limits and archives. |
| The wrong account is used | Confirm the browser shown in the header, choose the correct local profile and check that the browser can open the item. A locked keyring or browser can prevent cookie access. |
| An extractor fails or returns no formats | Check the system version, EJS and JavaScript runtime in Diagnostics. Try an updated compatible engine. Check the access hint. |
| A transfer slows down or stalls | Try Recovery or fewer fragments. Respect service limits. The chart is an estimate. A downloader switch may restart the transfer. |
| A partial file remains | Check Queue first. Pause preserves resumable files. See [recovery and partial files](WORKER.md) before removing anything. |
| No subtitle matches | Check the source, language code and manual versus automatic selection. Use local Speech for media without captions. |
| Jobs never start on schedule | Check the timer, active network name, start time, previous job and available slots. A powered-off machine cannot download. |
| The browser cannot send a link | Check that the host registration still points to the installed folder and that the host is executable. See [registration conflicts and moved installations](#native-messaging-privacy-and-troubleshooting). |

## Update or remove

For an installation managed by Git, run `omarchy plugin update madn.ytdlp`. Archive users should verify the new release in a separate directory and keep a backup of the old plugin before replacing it. The desktop plugin, yt-dlp engines, optional system packages and browser companion have separate update paths.

To hide the widget temporarily, run `omarchy plugin disable madn.ytdlp`. To uninstall it, finish or cancel active jobs, save Studio edits and remove any browser companion and native host registration you installed. If you enabled automatic checks, run the first command before removing the plugin.

```sh
python3 ~/.config/omarchy/plugins/madn.ytdlp/extras.py timer remove
omarchy plugin remove madn.ytdlp
```

Downloaded files, separately installed packages and local state can remain. Review retained state before deleting it, especially if you want to reuse your presets, subscription archives or history.

## Development and references

Run the tests from a source checkout. The smoke test uses yt-dlp and FFmpeg with locally generated media. The browser check needs Chromium and compatible ChromeDriver. Package generation reads committed files.

```sh
python3 -m unittest discover -s tests -v
python3 tools/smoke.py
python3 tools/check_automation.py
python3 tools/check_browser.py
omarchy plugin validate .
omarchy agent look plugin .
python3 tools/package.py
```

[Download options](DOWNLOAD.md) · [Worker](WORKER.md) · [Batch](BATCH.md) · [Engine management](ENGINE.md) · [Scheduling](EXTRAS.md) · [Studio](STUDIO.md) · [Preferences](PREFERENCES.md) · [Browser setup](browser/README.md)

Based on [Alexander Zeitler’s Omarchy yt-dlp plugin](https://github.com/AlexZeitler/omarchy-yt-dlp-plugin). Distributed under the [MIT license](LICENSE). External programs and models use their own licenses.
