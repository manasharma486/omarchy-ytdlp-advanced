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

Download a playlist in order, save subtitles without video, or schedule a live recording from the Omarchy bar. Everything starts from one screen: paste a link, choose what to save and press **Download**. The queue keeps working when you close the panel. Studio also edits local captions, transcribes speech and normalizes audio.

![Omarchy bar widget with an active playlist, two waiting jobs and a paused transfer](preview.png)

**[Install](#install) · [Main screen](#the-main-screen) · [Scheduling](#schedule-record-and-subscribe) · [Spotify](#spotify-playlists) · [Batch](#batch--several-links-at-once) · [Options](#options) · [Settings](#settings) · [Studio](#studio) · [Terminal](#queue-from-a-terminal) · [Chromium](#browser-companion) · [Languages](#languages) · [Privacy](#privacy-and-local-data) · [Removal](#update-or-remove)**

## Pick a task

| I want to… | Where to start |
| --- | --- |
| Download the tracks of my own Spotify playlist | [Spotify playlists](#spotify-playlists) |
| Download a playlist as numbered MP3s | [Songs preset](#playlist-presets) |
| Save a private playlist I can access | [Private Songs or Private Videos](#sign-in) using my own Chromium session |
| Get a particular resolution or track | [Formats](#formats--inspect-before-downloading) and [Media](#media) |
| Save an SRT file or plain text without downloading video | [Subtitles or Transcript](#subtitles) |
| Create subtitles when the source has none | [Studio](#studio) with local Whisper |
| Speed up downloads or recover from stalls | [Transfer](#transfer) and [Network](#network) |
| Fetch selected episodes, a time range or new uploads | [Playlists](#playlists), [Clips](#clips--live) or [Subscribe](#subscribe) |
| Download later, or record a stream that has not started | [Schedule, record and subscribe](#schedule-record-and-subscribe) |
| Download many links or send browser tabs | [Batch](#batch--several-links-at-once) or [Browser companion](#browser-companion) |
| Empty the queue and start over | [Clear queue](#clear-queue) |
| Switch to nightly or diagnose a missing program | [Settings → Health](#health) |
| Reuse settings on a website or view completion statistics | [Remembered sites](#remembered-sites) and [Statistics & backup](#statistics--backup) |

> Screenshots show the running widget and browser companion in isolated sessions. Links, titles, folders, playlists, schedules, engine states and reports are demonstration data, and the colours follow your Omarchy theme. The menus behind the **⋮**, **More** and Download-arrow buttons are described in the text. Terminal-only options are documented alongside their commands.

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
| wl-clipboard | The paste button and the optional clipboard read when the panel opens. |
| Deno or Node.js and compatible yt-dlp EJS components | JavaScript challenges on supported sites. Check **Settings → Health** if extraction fails. |
| python-ytmusicapi | The YouTube Music search that Spotify import uses to match tracks. Reading the exported file needs only Python’s standard library. |
| aria2 | Optional multi-connection download of eligible direct files. |
| whisper-cpp and a compatible local model | Optional speech recognition. English translation needs a multilingual model. |
| systemd user services, systemd-inhibit, NetworkManager | Timers and sleep prevention. Only network-restricted schedules need `nmcli`. |
| xdg-utils, desktop notifications, PolicyKit and pacman | File and folder actions, notifications and optional package installation. |
| Chromium, Google Chrome or Brave | Optional browser companion. The panel also supports other browsers for sign-in. |

Install only the extras you want. The plugin includes no speech model. **Settings → Health** checks the programs it supports and can show an Arch package plan.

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

1. Open the bar widget and paste a permitted HTTP or HTTPS link into the field at the top.
2. Choose **Video**, **Audio** or **Subtitles**, or another kind under **More**. Keep **Preset: Defaults** for one video or choose **Videos** for a whole playlist. Check the folder after **Saving to** and any sign-in badge beside **Options**.
3. Press **Download** or **Enter**. Follow progress under **Downloading** and open the result from **Earlier**.

For terminal examples in this guide, open the installed plugin folder first. Replace placeholder URLs, IDs and file paths with your own. Examples using `jq` need that optional JSON viewer.

```sh
cd ~/.config/omarchy/plugins/madn.ytdlp
```

## The main screen

The panel is one screen without tabs. The link field and its choices are at the top, and the list below shows what is downloading, what is scheduled and what finished earlier.

![Main screen with a link, four downloads, two schedules and two earlier downloads](docs/screenshots/main.png)

- The header shows **Downloads** and two icons: [Studio](#studio) and the gear for [Settings](#settings). A dot on the gear means that the selected yt-dlp engine or FFmpeg is missing.
- **Options**, Settings, Studio and the Spotify review each open as a page with **Back** at the top.
- **Esc** goes back one step: it closes an open menu, then a confirmation or the card under the link field, then the page, and finally the panel. Downloads continue while the panel is closed.
- An error appears as a notice under the header. Use **×** beside it to dismiss it.

### The link field

Paste a link into the field, or press the paste button inside it to read the clipboard. Press **Download** or **Enter** to start. What happens next depends on what the field holds:

| In the field | What the panel does |
| --- | --- |
| One HTTP or HTTPS link | An ordinary download with the choices under the field. The source must work with your selected yt-dlp engine and allow you to download the content. |
| Two or more links pasted at once, or the path of a `.txt` file | A [batch](#batch--several-links-at-once). The field reads **n links pasted** and a card lists the links. |
| A Spotify playlist or track link, or the path of a `.csv` file | The [Spotify playlist](#spotify-playlists) card. The choices under the field are hidden and **Download** is switched off, because the card has its own buttons. |

A path is recognised when it is absolute or starts with `~`. Links that you type by hand, separated by spaces, become a batch when you press **Enter** or **Download**. The paste button fills in one link or a batch. If the clipboard holds no HTTP or HTTPS link, the panel says so and the field stays as it was.

The arrow beside **Download** opens a menu with **Download now**, **Schedule…**, **Record live…** and **Subscribe to new uploads…**. The last three open a card for the same link; see [Schedule, record and subscribe](#schedule-record-and-subscribe).

### Choose what to save

The chips under the field are **Video**, **Audio** and **Subtitles**. **More** holds **Video only**, **Transcript**, **Thumbnail** and **Metadata**, and [**Formats**](#formats--inspect-before-downloading). The dropdown below the chips sets the quality for video or the format for audio.

| Mode | Result and controls |
| --- | --- |
| Video | Video with audio. Select **Best** or a height limit of 2160p, 1440p, 1080p, 720p, 480p or 360p. FFmpeg merges separate tracks when needed. Streams of unknown height can still match. |
| Video only | Request a video-only stream. Availability depends on the source. |
| Audio | Keep the original audio where possible or choose MP3, M4A, AAC, Opus, FLAC, WAV, Vorbis or ALAC. Set the bitrate under **Options → Media**. |
| Subtitles | Save standalone caption files without the audio or video. Choose source, language and format in **Options → Subtitles**. |
| Transcript | Download available captions as WebVTT and convert them into readable text. For speech recognition on a local file, use **Studio → Transcribe**. |
| Thumbnail | Save the artwork alone. No media transfer is required. |
| Metadata | Save the extractor’s cleaned `.info.json` document. Check the contents for personal links or identifiers before sharing. |

**Options** on the right opens [every other download setting](#options). Settings carry over from one download to the next: **Options · n** shows how many differ from their defaults, and a badge beside it names the browser, or says **Cookies**, when downloads would sign in. Choose **Preset: Defaults** to start fresh. A [remembered site](#remembered-sites) can also apply its choices when the link changes, and the panel says so under the dropdowns.

### Download folder

**Saving to** shows the download folder, initially your desktop’s Downloads location with `~/Downloads` as the fallback. Press **change** to edit it. Type part of a path to see folder suggestions, press **Tab** to complete the common prefix, or click a suggestion. **Enter** accepts a path. Beside the editor, the check mark closes it and the folder icon opens the selected location.

### Playlist presets

| Preset | Output | Sign-in setting |
| --- | --- | --- |
| **Songs** | MP3 at a target of 320 kbps | Off |
| **Videos** | Best available video with audio | Off |
| **Private Songs** | MP3 at a target of 320 kbps | Local Chromium |
| **Private Videos** | Best available video with audio | Local Chromium |

All four select the entire playlist, use automatic acceleration, embed available metadata and skip files already present. Each playlist gets its own folder. Names start with the playlist index and include the title and source ID. Converting to 320 kbps cannot restore quality missing from the source.

**The private presets contain only a browser choice for authentication.** They ship with no cookies, session, profile path or account. The selected engine reads the current user's local Chromium data when asked to inspect or download. Sign in to the site yourself and select the right profile under **Options → Sign-in**. Switch back to **Defaults**, **Songs** or **Videos** before using a link from an unrelated site.

To create your own preset, set the options you want, open **Options**, press **Save as preset…**, enter a name of up to 64 characters using letters, digits, underscores, spaces, periods or hyphens, and press **Save preset**. Reusing a name replaces its settings. **Reset** at the top of the page restores every option to its default. **Delete** removes the chosen preset, including a built-in preset you want to hide. Existing local presets win name collisions during upgrades. A deleted built-in stays hidden on later launches. Saving a new preset under that name makes your version available again.

### Formats · Inspect before downloading

**More → Formats** checks a link before you download it. It asks the selected engine to simulate the first item, even for a playlist. It contacts the source and uses the current sign-in and network settings. The result includes the title and up to 500 format choices. Look for the ID, extension, resolution or audio-only label, format notes, video-only indicator and estimated size where available.

The result appears in a card under the link field. Keep the automatic selection for most downloads, especially playlists where IDs can vary. To target a specific stream, choose its ID. A chosen format applies to that link only. In **Video** mode, selecting a video-only stream requests matching audio as well. The CLI also accepts a pair such as `"format_id":"137+140"` when those IDs exist. An explicit selection replaces automatic quality selection and cannot be combined with an audio-language preference.

The access hint can show **Public**, **Unlisted**, **Private**, **Sign-in required**, **Members only**, **Premium only**, **DRM detected** or **Access unknown**. Missing or incomplete information is common. Confirmed DRM formats are excluded. A mixed result can still offer unprotected formats. For protected playback, use the official player. A membership label tells you what the site requires and grants no access.

![Format card under the link field with the title, a Public badge and the format list](docs/screenshots/formats.png)

### Downloading

- The **Downloading · n** heading counts running, waiting and paused downloads and shows the summed reported speed in MiB/s while something transfers. Speed and time left are estimates. External downloaders and concurrent fragments can produce incomplete readings.
- Each row shows its title or link and one line of status. During a transfer, look for the progress bar, percentage, current playlist item and total, speed and time left. **Starting** and **Processing** cover work outside the transfer phase. Click a long title or error to see more of it.
- A running row has **Pause** and **Cancel** icons, and a paused row has **Resume** and **Cancel**. Pause holds a job, Resume returns it to the queue, and Cancel stops it and moves it to **Earlier**. Resuming from existing data depends on the source and downloader.
- A waiting row has a grip on the left and a **⋮** menu. Drag the grip to change the waiting order, or use **Move to top**, **Move up** and **Move down** in the menu. The menu also holds **Pause**, **Edit options** and **Remove from queue**. Running and paused jobs keep their positions.
- **Edit options** takes a waiting download out of the queue and puts its link and options back in the link field, so you can change them and press **Download** again. **Remove from queue** takes the download out without leaving a row under **Earlier** and removes its partial files.
- **Settings → General → Downloads at the same time** sets 1–8 regular job slots, initially 2. Live recordings use a separate pool of up to 4 slots. Parallel fragments are a per-transfer setting under **Options → Transfer**.
- The bar tooltip shows active and pending counts. A horizontal bar can show one download’s progress or the pending count.
- A queue longer than 20 downloads gets **Previous page** and **Next page** arrows. The bar shows the full pending count. Up to 500 queued, running and paused jobs share the limit. At capacity, let jobs finish or cancel pending ones before adding or retrying. Existing larger queues remain accessible.

### Clear queue

**Clear queue**, at the right of the **Downloading** heading, asks first: **Clear n downloads from the queue? The one in progress stops.** **Clear** removes every running, waiting and paused download and their partial files, and none of them appears under **Earlier**. **Keep** or **Esc** leaves the queue as it is. Finished downloads and schedules are not touched.

![Clear queue confirmation above the Downloading list with Keep and Clear](docs/screenshots/clear-queue.png)

### Scheduled

The **Scheduled · n** section lists your schedules, recordings and subscriptions. It appears once you have created one; see [Timer and rule controls](#timer-and-rule-controls).

### Earlier

**Earlier** retains up to 200 finished jobs, including failures and cancellations, newest first, 20 to a page. Type in **Search** to filter by title, link, path or status, ignoring case. A completed row shows when it finished, its kind and its size on disk while the files are still there.

| Row | Buttons on the row | **⋮** menu |
| --- | --- | --- |
| Completed | **Open** (the play icon) and **Show in folder** | **Edit subtitles** for an SRT or VTT file, **Transcribe** for a video file, **Transcribe** and **Normalize audio** for an audio file; then **Download again** and **Remove** |
| Failed | **Retry**, or **Retry with browser sign-in** when the site asked for an account | **Retry** when the sign-in button is shown, and **Remove** |
| Cancelled | **Retry** | **Remove** |

**Open** opens the reported file. A playlist can produce several files, so use **Show in folder** to see the rest. The three Studio entries open [Studio](#studio) with that file. A failed row shows the site’s error and, where the site reported one, an access hint such as **Sign-in required**. **Retry with browser sign-in** retries with the browser chosen under **Options → Sign-in**. If none is chosen there, it first asks which browser you are signed in with. Removing a failed or cancelled row also deletes its partial download.

**⋮ → Clear history…** beside the search field removes the finished records after you confirm, while keeping downloaded files. Clearing history does not clear separate download archives. **Settings → Statistics & backup** shows totals and trends by date.

## Schedule, record and subscribe

Paste a link and choose what to save, then press the arrow beside **Download** and pick **Schedule…**, **Record live…** or **Subscribe to new uploads…**. A card opens under the link field with the few choices that kind needs and a sentence that says what will happen. Its button creates the rule, and **Cancel** or **Esc** closes the card and keeps the link. Each rule keeps a copy of the current options. Changing options or a preset later leaves existing rules unchanged. Rules appear under **Scheduled** in the list. A batch of links cannot be scheduled.

### Schedule

Use **Schedule…** to put one job in the queue at a future time. Under **Start**, choose **Today**, **Tomorrow**, one of the next five days or **Other date…**, and enter the local time as `HH:MM`. The card starts with the next full hour, and a line under the fields repeats the moment in words before anything is created. The command line also accepts a full ISO timestamp such as `2030-02-01T19:00+05:30`, which fixes the offset. Use it for a skipped or repeated hour during a daylight saving change. The worker starts the job when a slot is free.

**Only on network…** reveals a field that restricts submission for any rule type. Enter the exact active NetworkManager connection name. Run `nmcli -g NAME connection show --active` to find it. The name can differ from the Wi-Fi SSID. If the name is missing from the active list or `nmcli` is unavailable, the rule waits. Changing networks after submission leaves the job running.

![Schedule card with Start set to tomorrow at 06:00](docs/screenshots/schedule.png)

### Subscribe

Use **Subscribe to new uploads…** with a channel or playlist to check for new items. **Check every** offers an hour, 6 hours, 12 hours, a day, a week or a custom number of minutes (5–525,600, default 6 hours). **Newest items** sets how many entries to check (1–1,000, default 10). Keep **First check** on **Now** to check immediately. The first check can download existing entries, so start with a small limit.

Each check examines the first entries in the site's order, then applies your filters. Prefer a newest-first feed and allow enough entries to cover the uploads between checks. The subscription replaces any manual playlist range with its own window. Its private archive tracks successful downloads so later checks can skip them. A queued, running or paused previous job prevents another submission.

![Subscribe card with First check, Check every and Newest items](docs/screenshots/subscribe.png)

### Record live

Choose **Record live…** for a single stream. **Start** begins with the next full hour, like a schedule. Choose **Now** there to queue the recording at once. By default, yt-dlp checks a supported upcoming stream every 60 seconds. The worker has four separate live slots and a one-hour startup deadline.

- **Stop after** offers 30 minutes to 12 hours or a custom number of minutes (1–525,600). The CLI accepts 1–31,536,000 seconds. FFmpeg requests a media range, so the elapsed time can vary. Keep **Until it ends** to record until the stream ends or you cancel it. When a duration, a clip range or live from start is already set under **Options → Clips & live**, the card says so and uses that.
- **Live from start**, under **Options → Clips & live**, asks a supported provider for earlier material. This experimental option excludes duration and clip ranges. Choose only one of these three controls.
- **If it drops** reconnects an interrupted recording 3, 5 or 10 times, or not at all. The default is 3. The CLI supports 0–10. Checks resume failed recordings while retries remain. A timed retry uses the remaining wall-clock window from the first attempt. Gaps are possible. Successful completion or cancellation stops retries.

![Record live card with Start, Stop after and If it drops](docs/screenshots/record.png)

### Timer and rule controls

Rules run only while the background timer is on. When a rule exists and the timer is off, the **Scheduled** heading says so and offers **Enable**. **Settings → Health → Change engine** shows the timer too: with the stable, nightly or master engine selected it offers **Enable** without any rule, and once the timer is installed it offers **Remove timer**. **Enable** installs two systemd user timers. The scheduler checks due rules every minute while the user manager runs and checks overdue work when it starts again. The second timer checks opted-in engine updates shortly after startup and hourly thereafter, with a daily limit per channel. **Check now** in the **⋮** menu of the **Scheduled** heading runs one pass over due rules. **Remove timer** in the same menu stops both automatic checks and preserves your rules, archives and queued jobs. When the last rule is gone and the timer is still installed, the section stays with a line that says so and a **Remove timer** button. Before moving an older installation, remove its timers and reinstall them from the new location. Timer setup and removal check all four unit files first. If setup reports a conflict, inspect the existing file and move it aside only if you recognize it as your own obsolete unit. Linked files and directories are refused.

The list refreshes every 15 seconds while visible. Each row shows the title or link, the rule type, the next local time or status, the recording length or checking interval, and any error. The rows have no buttons of their own: the **⋮** menu holds **Run now**, **Pause** or **Resume**, and **Remove**. **Run now** requests an immediate submission, even for a previously submitted one-time rule. The network and previous-job checks still apply. **Pause** and **Resume** control future checks. **Remove** deletes the rule but preserves its archive. Cancel an existing download under **Downloading**. If the scheduler reports an interrupted submission, check the queue before resuming to avoid a duplicate.

<details>
<summary>Scheduling commands and examples</summary>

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

## Spotify playlists

A Spotify link cannot be downloaded, and the panel does not open it. Paste a Spotify playlist or track link, or the path of a `.csv` file, into the link field and the **Spotify playlist** card leads you through an import: you export the playlist’s track list as a file, the tracks are matched on YouTube Music, and the matches are downloaded as audio.

**The plugin sends nothing to Spotify.** It makes no request to Spotify, asks for no Spotify sign-in and needs no client ID, secret or token. It only reads a track list file that is already on your computer.

**Exportify is a third-party website.** [Exportify](https://exportify.app/) is not part of this plugin. It runs in your own browser, and you sign in to it with your Spotify account there. That sign-in is between your browser, Exportify and Spotify; decide for yourself whether you want to use it. Any CSV with the right columns works instead, such as a list you wrote yourself. See [Spotify import, file formats and troubleshooting](SPOTIFY.md).

### 1 · Export the track list

![Spotify playlist card with three steps, Open Exportify and I already have the file](docs/screenshots/spotify-intro.png)

**Open Exportify** opens https://exportify.app/ in your browser and the panel starts watching your download folder. Sign in to Spotify on that site and press **Export** beside your playlist. The browser saves a CSV file. **I already have the file** skips the website and shows the exports that are already in the folder.

### 2 · Choose the file

![Spotify playlist card watching the download folder, with one export selected and another found](docs/screenshots/spotify-found.png)

The card shows the newest export with its track count and age, and offers other exports of the last 30 days under **Also found**. While nothing has arrived it says **Waiting for the export…**, with **Stop watching**. Watching also stops after ten minutes and when the card closes.

- **Pick another file…** opens a path field. **Tab** completes folder names. The folder of a file picked this way is looked in next time too; the four most recent folders are kept.
- **Earlier imports…** lists playlists you imported before and reopens one as it was saved, without reading the file or searching again.
- **Nothing is imported until you press Use this file.** Import only playlists that are your own; pressing the button is your confirmation of that.
- Above the button the card says that matching sends each track’s title and artist to YouTube Music. Matching needs the optional `python-ytmusicapi` package. Without it, the card says so and **Open Settings** takes you to [Health](#health), which can install it.

### 3 · Matching

![Spotify playlist card showing Matching 17 of 42 with a progress bar and Cancel](docs/screenshots/spotify-matching.png)

The card counts the tracks as they are searched on YouTube Music. **Cancel** stops the search. If YouTube Music cannot be reached, those tracks are counted as **not searched**, not as not found, and **Search YouTube Music** tries them again.

### 4 · Download

![Spotify playlist card with 39 matched, 2 need review, 1 not found, the audio format and Download 39 tracks](docs/screenshots/spotify-confirm.png)

The card shows how many tracks matched, how many need review and how many were not found. Choose the audio format, check the folder after **Saving to** and press **Download n tracks**. The matched tracks are queued as audio downloads in a folder named after the playlist. A track that repeats in the playlist is downloaded once. If your options use a browser sign-in, a cookies file, a proxy, a referer or custom headers, nothing is queued until you press **Confirm**.

After queueing, the card closes and a notice says how many tracks were queued and how many still need review, with a **Review** button. **Review n first** on the card opens the same page before anything is queued.

### Review matches

![Review matches page with one track open, three candidates with Use and Listen, and Download 1 chosen track](docs/screenshots/spotify-review.png)

The review page lists the tracks that were not matched with confidence. The first one is open and the others are rows that open when you click them.

- Each candidate shows its title, length and a score. **Use** chooses it and **Listen** opens it in your browser. Similar names, live recordings and covers can produce different versions, and the score is only a ranking aid.
- **Or paste a YouTube Music link** takes a link you found yourself. **Skip track** leaves the track out, and **Clear choice** takes back a choice.
- **All tracks** also shows the matched tracks, so a confident match can still be corrected.
- **Search again** repeats the search for tracks that were not found or not searched.
- **Export list…** writes the match list as **CSV**, **JSON** or **Links** to a new file whose path you type.
- **Download n chosen tracks** queues the tracks you chose, and **Done** returns to the main screen.
- The icon beside a track’s status opens that track on open.spotify.com in your browser. That is your browser visiting the page; the plugin still sends nothing to Spotify.

Any other Spotify address, such as an album, artist or episode link or a Spotify link inside a batch, is refused by the downloader. No AI model, background daemon or spotDL installation is needed. Search availability depends on the unofficial YouTube Music client.

## Batch · Several links at once

![Batch card with three pasted links, one marked duplicate, and the Download 2 button](docs/screenshots/batch.png)

1. Paste two or more HTTP or HTTPS links into the link field, separated by spaces or line breaks, or use the paste button. The field then reads **n links pasted** and a card under it lists them. Links that you type by hand become a batch when you press **Enter** or **Download**. Alternatively enter the absolute path of a regular UTF-8 text file ending in `.txt`, with one link per line. Blank lines and lines beginning with `#` are ignored. A batch takes 1–500 links and up to 1 MiB; when more are pasted, the panel keeps the first 500 and says so. The batch importer rejects symbolic links as the file.
2. Choose the kind, quality or format, preset, folder and options as for one link. Each link receives the same current settings. Remembered sites are not looked up separately for every line. Batch jobs suppress the automatic folder-opening action.
3. The card checks the list locally and marks each line that is a **duplicate** or **invalid**. Its summary counts new links, links already downloaded and invalid ones. Exact URLs and options are compared against the list, queued, running or paused jobs, and retained completed jobs. Failed and cancelled jobs can be tried again. When the list has duplicates, **Download duplicates too** appears; turn it on to submit repeats. No job is added during this check, and editing the list or settings runs it again. A changed input file is checked again at submission.
4. The card shows the available GiB on the destination filesystem. **Keep free (MiB)** sets a minimum before the batch is queued. For example, `2048` requires 2 GiB free at that point. The check cannot predict final download sizes or reserve capacity.
5. If browser sign-in, a cookie file, headers, proxy or referer is enabled, nothing is checked or queued until you turn on **Use sign-in or custom network settings for all links**. Review every site in the list first. Each job saves its URL and options locally. Use separate lists for sites that need different accounts or network settings.
6. Press **Download n** to queue the accepted links. The arrow beside it offers only **Download now**: a batch cannot be scheduled. The batch must fit in the remaining queue slots. If it does not fit, no jobs are added. Simultaneous imports can see the same initial queue snapshot. **Esc** closes the card and clears the field.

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

## Options

**Options** under the link field opens every other download setting on one page. Each of the nine groups shows on its header a summary of what is set and a count of the values that differ from their defaults. Click a header to open or close the group. **n changed** and **Reset** are at the top of the page; **Reset** restores every option to its default.

![Options page with the search field, the preset row and nine collapsed groups](docs/screenshots/options.png)

Under the search field, the preset dropdown chooses a [preset](#playlist-presets) and **Save as preset…** names the current options as a new one. **Delete** appears beside the dropdown while a saved preset is chosen.

![Options page with the Media group open](docs/screenshots/options-media.png)

Type in **Search options…** to find a setting by name. Groups without a match are hidden, the matching ones open, and only the matching settings are shown. The **×** in the field clears the search.

![Options page searched for subtitle, showing only the Subtitles group](docs/screenshots/options-search.png)

The groups below are in the order of the page.

### Transfer

**yt-dlp engine** selects the executable for the job. **System** uses the installed executable. **Stable**, **Nightly** and **Master** follow their respective builds. **Pinned version** lets you pick a release channel and version. **Custom** registers an absolute path to a trusted executable with **Use path**. Use **Refresh** to check installed versions, **Install** or **Update** for managed builds and **Roll back** when a previous build is available. The same engine choice is under **Settings → Health → Change engine**. A missing selection stops the job. See [engine management](ENGINE.md) for checks, rollback and update policy.

| Speed | Native fragments | Direct HTTP or HTTPS |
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
- **Recover stalled downloads** allows one extra transfer attempt for eligible single media jobs. The worker watches for 90 seconds without progress or disk writes, allowing for configured delays. A timeout or reset can also trigger it. After a five-second pause it tries conservative settings and may switch downloaders. The retry may restart from the beginning. This excludes playlists, live jobs, clips and standalone captions. Access failures do not trigger recovery. See [worker behavior and partial files](WORKER.md).
- **Keep the computer awake while downloading** requests a system sleep inhibitor during the running job. System policy can override this. **After a file downloads** can do nothing, show a notification or open the containing folder. The worker opens each destination once per session.

### Media

Choose a preferred **Video codec** of H.264, H.265, VP9 or AV1, **Frame rate** of 1–480 fps and **Dynamic range** of SDR or HDR, or leave them automatic. The available source streams determine the result. **Audio language** accepts a language prefix such as `hi` or `en`. **Audio bitrate** offers automatic, 128, 192, 256 or 320 kbps for audio extraction. Studio handles loudness normalization separately.

**Container** can stay automatic or request MP4, MKV, WebM or MOV remuxing. WebM needs compatible VP8, VP9 or AV1 video and Opus or Vorbis audio. MOV requires compatible H.264 or H.265 video. Remuxing changes packaging and can fail if the selected streams are incompatible.

Use **Embed metadata** for tags, **Embed thumbnail** for artwork and **Split chapters** for separate files when chapter data exists. WebM and WAV cannot embed cover art here. **Embed chapters** lives under **Files & timing**. **SponsorBlock** defaults to off. **Mark segments** or **Remove segments** queries the external SponsorBlock service for the sponsor category.

### Subtitles

For a caption file alone, choose the **Subtitles** chip. For text, choose **More → Transcript**. With video, enable **Save subtitles** for a sidecar or **Embed subtitles** to include a track. Automatic container selection favors MKV when embedding captions or cover art. WebM uses WebVTT for embedded captions.

- **Subtitle source** offers human-made, auto-generated or both, with manual captions preferred when both exist.
- **Languages** defaults to `en`. Use exact codes such as `en,hi` or `all` for all available languages except live chat.
- **Subtitle format** offers SRT, VTT, ASS, LRC or the best available source format. Conversion requires FFmpeg. Transcript mode uses VTT internally. [Conversion and file checks](WORKER.md#transcript-completion-and-file-checks) run separately with a five-minute deadline per job. Use a destination without symlinks for transcripts. Missing languages require a different source choice or local transcription in Studio.

### Playlists

Enable **Download playlist** for a collection. Otherwise a playlist-only link is limited to the first item. Use **Reverse order** or enter **Items to download** such as `1,4-8,10:30:2` for single positions, ranges and stepped ranges. Positions start at 1.

**Group files by** can organize output by channel, website, upload date or playlist, or leave files in the destination. **Existing files** offers yt-dlp’s default behavior, skip or replace. To remember downloaded IDs across runs, supply an absolute file path for **Download archive**. Standalone subtitle, transcript, thumbnail and metadata jobs ignore the regular video archive, so completed videos can still receive extra files. Subscriptions maintain their own archives.

### Clips & live

Enter a start and end such as `00:15-01:05`. For multiple clips use `00:15-01:05,03:10-inf`, where `inf` runs to the end. Milliseconds are supported. Alternatively enter **Duration** in seconds to capture the opening portion. FFmpeg handles cuts, and clip filenames include the time range. **Live from start** is experimental and depends on the site. Select only one of a time range, a duration or live from start.

### Sign-in

Select **Off**, Firefox, Chrome, Chromium, Brave, Edge, Opera or Vivaldi. Enter a browser profile if needed. Alternatively, switch browser access off and enter an absolute path to a dedicated Netscape cookies file. yt-dlp may update that file. Browser or file authentication limits native fragments to two, disables aria2c and adds pacing.

Use trusted engines and sites only. The panel keeps browser and profile choices across uses. Its named presets and shell settings exclude proxy, custom headers, cookies file path, referer and user agent. Jobs and automation rules retain their request options locally for retries. Never share a cookie file or a private queue database.

### Network

Set **aria2c connections** from 1–16 for eligible transfers. **HTTP chunk size** such as `1M` and **Throttle threshold** such as `100K` use native downloading. The latter tells yt-dlp when to try extracting the media URL again after a slowdown. Rate and size fields accept K, M, G or T suffixes.

You can supply an HTTP, HTTPS, SOCKS4, SOCKS5 or SOCKS5H **Proxy URL** without credentials, a **Referer URL**, and a **User agent**. For custom HTTP headers, fill in both fields and select **Add header**. Remove an existing name before replacing it. Up to 12 headers are allowed. Clear or add an unfinished pair before submitting. Cookie, authorization and certain transport headers are restricted. Keep secrets out of command lines, URLs and headers.

### Filters

Combine a case-sensitive **Title contains** phrase, inclusive upload dates in `YYYYMMDD`, minimum and maximum lengths in seconds, and a **Download limit** of 1–100000. Leave optional fields empty to remove restrictions. For example, choose `Workshop`, a minimum length of `600` and a limit of `5` to save up to five matching workshops of at least ten minutes each.

### Files & timing

- **Filename template** accepts a single filename ending in `.%(ext)s`. For ordered lessons, try `%(playlist_index)s - %(title)s [%(id)s].%(ext)s`. Other fields include `%(channel)s`, `%(uploader)s`, `%(upload_date)s` and `%(playlist_title)s`. Keep the ID to prevent name collisions.
- **Embed chapters** retains available chapter markers. **Live recording** marks a job for the separate live pool. **Check for stream every** accepts 1–86400 seconds. For a future start time use **Record live…** in the Download menu.
- **Minimum delay** and **Maximum delay** set pacing between downloads in seconds. Playlist and signed-in jobs default to 5–10 seconds with additional request spacing. Authentication enforces at least five seconds.

## Settings

The gear icon in the panel header opens Settings. It has five sections, each with a short summary on its header: **General**, **Remembered sites**, **Health**, **Statistics & backup** and **About**. **About** shows the plugin version and **Open the README** opens this page in your browser.

![Settings page with General open and the other four sections collapsed](docs/screenshots/settings.png)

### General

- **Fill in a link from the clipboard when the panel opens** starts off. When it is on, the panel reads the clipboard once each time it opens and fills an empty link field if the clipboard holds exactly one HTTP or HTTPS link that is not the link you queued last. Nothing watches the clipboard in the background, and nothing is ever submitted for you. With the switch off, use the paste button in the link field.
- **Notify when a download finishes** shows a desktop notification for each completed file. It sets the same option as **Options → Transfer → After a file downloads**.
- **Downloads at the same time** sets 1–8 regular job slots.

### Remembered sites

Paste a link on the main screen, choose media and speed settings, then open **Settings → Remembered sites** and press **Remember current settings for** the displayed host. The panel applies that snapshot when you enter another link from the same host and says so under the link field. For example, a rule for `media.example.org` leaves `example.org` and `www.example.org` separate. Matching ignores case, port and a trailing dot. Use ASCII host names, including the ASCII form of international domains. Each remembered site is a row with a short description. The site in use is marked **Applied**. **Apply now** uses another site’s choices for the current link, and the **×** on a row forgets that site.

Rules can carry media mode, quality, audio format and bitrate, codec, container, frame rate, dynamic range, audio language, subtitle languages, source and format, subtitle writing and embedding, metadata, thumbnail and chapter embedding, speed, fragments, connections, rate and maximum file size.

Sign-in, browser, cookie file, proxy, headers, paths, engine, playlist and automatic actions stay outside the rule. Your independent base settings still apply. Check the sign-in badge beside **Options** before moving from a private download to a different website. The browser companion, scheduled jobs and individual batch lines do not look up these rules.

![Remembered sites with two sites, Apply now and the button to remember the current link's site](docs/screenshots/settings-sites.png)

### Health

**Settings → Health** scans when Settings opens, and **Check again** rescans. Its first line shows the yt-dlp engine in use and its version. The scan asks the system engine for its version, EJS and JavaScript runtime information without sending a media URL. Programs that are present share one line with a check mark. Each missing one gets its own line that says what is not installed. Deno and Node.js are listed separately; when one of them is present, the other is not counted as a problem. While something is missing, the section opens by itself with a warning-coloured border and **n things need attention** on its header. The dot on the gear is reserved for a missing engine or FFmpeg, which stop downloads.

| Program | Arch package | What it enables |
| --- | --- | --- |
| `yt-dlp` | `yt-dlp` | System downloader |
| `ffmpeg`, `ffprobe` | `ffmpeg` | Merging, conversion, media probing and Studio processing |
| `aria2c` | `aria2` | Optional multi-connection HTTP transfers |
| `node`, `deno` | `nodejs`, `deno` | JavaScript runtime options for supported extractors |
| `whisper-cli` | `whisper-cpp` | Offline speech recognition with a separate local model |
| `wl-paste` | `wl-clipboard` | Wayland clipboard access |
| `ytmusicapi` | `python-ytmusicapi` | YouTube Music search for Spotify import |

Select **Install** beside a missing program to preview package names, versions, dependencies and the proposed command. Choose **Cancel** to leave the system unchanged or **Continue to authorization** to request system-wide installation. Only pacman receives administrator privileges through PolicyKit. It runs with `--needed --noconfirm`, so review the transaction before authorizing. Enter credentials only in the system dialog. Health scans again after a successful install.

![Health section with YouTube Music search missing and the package plan before authorization](docs/screenshots/settings-health.png)

#### Change engine

**Change engine**, on the first line of Health, lists the system engine and the stable, nightly and master channels. **Options → Transfer → yt-dlp engine** sets the same choice and also offers pinned and custom engines. **Refresh** there checks local installation status and shows the current version or path. A missing or damaged selected build stops the job. Install the build or switch to a working engine before retrying.

| Choice | When to use it | How to set it up |
| --- | --- | --- |
| System | Use the default executable on the worker’s PATH | Maintain it through your package manager. |
| Stable | Follow official stable releases independently of the system package | Choose **Install**, then **Update** for later builds. |
| Nightly | Try a recent extractor fix | Install the nightly channel and retry the link. |
| Master | Test development changes that may break existing workflows | Install the master channel and keep a known working alternative. |
| Pinned | Keep a specific release | Select stable, nightly or master as its source, enter an actual release version with embedded channel metadata and choose **Install**. |
| Custom | Use an executable you maintain | Enter its absolute path and choose **Use path**. Registration checks executability. Only select code you trust. |

Under **Change engine**, select stable, nightly or master. **Install** fetches the channel’s build and **Use this engine** selects it. **Check for updates** compares the installed and upstream release digests. **Release notes** opens the upstream page. These controls update yt-dlp itself. They leave the Omarchy plugin version unchanged.

For daily updates, install the channel first, toggle **Auto-update** on for that channel and press **Enable** on the timer line below it. The timer is shared with scheduled downloads. Each enabled channel checks at most once per 24 hours, including failed attempts. Manual checks and installs remain available. Turn the channel toggle off to stop its updates while keeping scheduled downloads active.

If a build causes problems, choose **Roll back**. This verifies and switches to the previous distinct managed build and disables automatic updating for that channel. One prior build per channel is available, including for pins. The system and custom executables stay under your control.

![Change engine open on the stable channel with Update, Check for updates, Roll back, Auto-update and the timer line](docs/screenshots/settings-engine.png)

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

Managed builds live in `${XDG_STATE_HOME:-$HOME/.local/state}/madn.ytdlp/engines/`. The updater verifies the checksum list with the bundled yt-dlp signing key before trusting it. It then checks the executable’s SHA-256 digest, channel and version. If an older managed build needs verification, reinstall it from **Change engine** or select **System**. Supply an independently verified digest with `--sha256` and 64 lowercase hexadecimal characters for an extra check. Managed builds are verified again when selected for use. Later installs prune unreferenced verified builds older than seven days. See [Engine details](ENGINE.md).

</details>

### Statistics & backup

Open **Settings → Statistics & backup** and choose **7 days**, **30 days** or **90 days**. The **All time** line above the report counts everything that is retained. The report is recalculated each time Settings opens. It reads up to the 200 most recently finished jobs, grouped by local finish date through today. Active downloads stay outside the totals. A long date range can therefore cover only part of a busy month.

- **Completed, failed and cancelled** show separate counts. Success rate divides completions by completions plus failures. Cancellations stay outside that percentage.
- **Average minutes** covers completed attempts with known start times. **MiB on disk** counts retained outputs once per path. Moved or deleted files may be absent.
- **Daily bars** show completions in date order, scaled to the busiest day. The caption gives the date range and peak count. The mode breakdown lists completed jobs by type.
- **Clear history…** on the main screen also removes the underlying report data. The report says so when no finished jobs fall inside the selected period.

![Statistics and backup with the 7-day report, daily bars and the Backup field](docs/screenshots/settings-stats.png)

Under **Backup** in the same section, enter an absolute path ending in `.json` and choose **Export** to create a new private file. The export includes portable fields from user-saved presets and website rules. Empty entries are skipped and counted. Built-in defaults are supplied with the plugin. Export excludes account data, download history, schedules, executable paths and desktop settings. **Review visible preset names and host names before sharing the file.**

On the other machine, enter the file path and choose **Preview import**. Review the counts of new presets, websites and skipped entries, then choose **Import**. Existing names and hosts win. A changed file requires another preview. Invalid or disallowed fields reject the whole import. Limits are 512 KiB per file, 128 named presets and 128 website rules.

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

Set `DIGEST` to the fingerprint returned by the preview. Reopen Settings to see command-line changes. See [Website presets and history](PREFERENCES.md).

</details>

## Studio

Use Studio to work on local files, including media you already have. Open it with the Studio icon in the panel header, then enter an absolute path, or one starting with `~`, in the file field. The field suggests files and folders as you type, **Tab** completes the common prefix, and the folder icon in the field opens a file chooser. The **⋮** menu of a completed download under **Earlier** opens its file here with the fitting tool: **Edit subtitles** for SRT and VTT files, **Transcribe** for video files, and **Transcribe** or **Normalize audio** for audio files. The four chips under the file field change the tool.

Leave the **Save as** field blank to accept a suggested copy beside the source, such as `lesson.edited.srt`. Alternatively, enter a new absolute path in an existing folder. Its extension determines the output format. Existing files are protected. Studio displays the saved path when processing finishes. The original file is kept.

Studio runs separately from the queue. Keep the shell running until the task finishes. **Cancel** stops active speech, embedding or normalization work. Save caption edits before reloading the shell. When replacing unsaved edits, the panel asks you to confirm the discard.

### Edit subtitles · Edit, retime and export

1. Choose **Edit subtitles**, select a UTF-8 SRT or WebVTT file and press **Load**. Each timed passage is called a cue.
2. Type in **Find a caption** to search without matching case. The counter shows the current match and total. Use the two arrows beside the field to cycle through matches or press Enter for the next match. Clear the search to navigate all cues.
3. Edit the text, start and end times. Use `HH:MM:SS.mmm` with the end after the start. **Add cue** creates a two-second cue starting at the current cue’s end. Fill in its text, then adjust the timing. **Remove cue** removes the selected cue while keeping at least one. Overlapping cues are allowed.
4. Use **Shift all (ms)** if the whole track is out of sync. Enter `500` to delay every cue by half a second or `-1000` to move them one second earlier. A line under the cue shows the times it will be saved with. Nothing is played. Start times clamp to zero. Cues ending at or before zero disappear on export.
5. Enable **Clean repeats** for rolling captions that repeat words across neighboring cues. It checks overlapping cues and gaps up to 300 ms. Leave it off to preserve intentional repetition.
6. In the dropdown beside **Save copy**, choose **SRT** or **VTT** for subtitles, or **TXT** for a transcript. With TXT, **Timestamp text** appears and prefixes each line with its start time. **Save copy** exports all cues in start-time order, even during a search. Save an SRT or VTT copy to keep editable timing after exporting TXT.

The editor flattens line breaks and styling, and skips comments, regions and unsupported cues. Review the result before replacing a styled original. Limits are 4 MiB per input or editor request, 20,000 cues, 2,000 characters per cue, timestamps below 100 hours and shifts up to 24 hours in either direction. A very large edit can exceed the request limit even if the input file fits.

![Studio editing cue 2 of 3 with a 350 ms shift and Save copy](docs/screenshots/studio-editor.png)

### Transcribe · Generate subtitles or translate to English

Choose **Transcribe** when a recording has no usable subtitle track. Select a local video or audio file and a compatible whisper.cpp `.bin` model. Leave the language blank for automatic detection, use `auto`, or enter a supported lowercase two- or three-letter code such as `en` or `hi`. Enable **Translate to English** for English subtitles from another language. Translation requires a multilingual model. English-only `.en.bin` models are suitable for English transcription.

Press **Transcribe**. FFmpeg prepares mono 16 kHz audio, then `whisper-cli` runs on your device and writes SRT. Supply your own model file. Installing the executable does not download a model. Review the generated text and timing in **Edit subtitles**, especially names and numbers. If Studio reports no speech, check the recording and language selection.

**[Speech limits](STUDIO.md#runtime-and-file-limits)** apply in Studio and the CLI. Audio preparation has 30 minutes and 512 MiB of temporary WAV space. Whisper has two hours and 32 MiB of subtitle output. Split longer recordings into shorter clips.

![Studio Transcribe with a local model, the language field and Translate to English](docs/screenshots/studio-transcribe.png)

### Embed · Add a selectable subtitle track

Choose **Embed**, select the video and a separate SRT or VTT file, then choose **MKV** or **MP4** and press **Embed**. FFmpeg copies the first video stream and available audio streams, then adds a selectable text track using SubRip in MKV or MOV text in MP4. The new file omits the original subtitle streams. The video stays free of burned-in text. Try MKV if MP4 rejects an existing audio or video codec.

![Studio Embed with a video, a subtitle file and the MKV format](docs/screenshots/studio-embed.png)

### Normalize audio · Match listening levels

Choose **Normalize audio** and select a local audio or video file. Enter a whole-number loudness target from −35 to −5 LUFS or leave the default of −16 LUFS. Press **Normalize** to process the first audio track with FFmpeg’s loudness filter and save an audio-only copy at 48 kHz.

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

![Studio Normalize audio with the loudness target, the Opus format and a saved copy](docs/screenshots/studio-normalize.png)

## Queue from a terminal

Everything the panel queues can be queued from a terminal. Run these commands in the plugin directory. Set `URL` to a permitted link and use the job ID returned by `add` or `list` for `JOB_ID`. The CLI emits JSON. Choose only the commands needed.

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

Use `python3 main.py list --offset 20` for the next page and `python3 main.py stats` for queue counts and `python3 main.py settings` to see the slot limit. Use `move` with `up`, `down` or a zero-based waiting position. The commands `cancel`, `retry`, `open`, `folder`, `remove` and `take` also take a job ID. `take` removes a waiting or paused job and prints its link and options. `clear` removes finished history and `clear-queue` removes every pending job, both without the panel’s confirmation step. Use `default-dest` to print the default destination or `folders` with a path prefix for suggestions. See the [download option reference](DOWNLOAD.md) for JSON keys, values and additional examples.

![Queue settings, built-in presets and speed monitor](docs/screenshots/terminal.png)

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

The widget follows the Omarchy language setting. Catalogs are included for English, Hindi, French, German, Mexican Spanish and Brazilian Portuguese. Text that has no translation yet appears in English. Preset names, filenames, site responses, diagnostic output and the Chromium companion can remain in their original language.

## Privacy and local data

- **Private playlist authentication is local to each installation.** The distributed setting is `"browser": "chromium"`. A browser name tells yt-dlp where to look on the current computer. No account, login database or session cookie accompanies the plugin. Sign in yourself, choose the appropriate profile and check the sign-in badge beside **Options** before you press **Download**.
- **Only use trusted sites and engines.** A selected engine can access your session and send applicable cookies to the matching website. Choose **Defaults** to clear sign-in settings before moving to another site. A scheduled job or retry uses its saved choices. Changing the panel does not edit existing jobs.
- **Protect local state.** The default directory is `~/.local/state/madn.ytdlp` under the XDG state directory. It can contain the job database, URLs, filenames, profile names, request options, automation rules, archives and managed engines. Keep it out of shared folders and bug reports. Metadata sidecars, signed URLs and terminal output may also contain sensitive information.
- **Check external connections.** **Formats** and downloads contact the source. Managed engine updates use GitHub. SponsorBlock queries an external service when you choose it. Studio processes local files on the computer. The plugin sends nothing to Spotify. **Open Exportify** opens that third-party website in your browser, and what you sign in to there is between your browser, Exportify and Spotify. Matching a Spotify import sends track titles and artists to YouTube Music. The companion uses native messaging. The clipboard is read only when you press the paste button or, if you turned that setting on, once when the panel opens.
- **Respect access limits.** A private preset uses existing access. It does not grant a subscription or decrypt protected streams. Never share a cookies file to help someone reproduce an issue.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| The panel opens with an empty link | Press the paste button in the link field. To have a copied link filled in when the panel opens, turn that on under **Settings → General**. It applies to one new link and an empty field. |
| A playlist only fetched one entry | Select a playlist preset or enable **Download playlist** under **Options → Playlists**. Check ranges, filters, download limits and archives. |
| The wrong account is used | Confirm the browser shown beside **Options**, choose the correct local profile and check that the browser can open the item. A locked keyring or browser can prevent cookie access. |
| An extractor fails or returns no formats | Check the system version, EJS and JavaScript runtime in **Settings → Health**. Try an updated compatible engine. Check the access hint. |
| A transfer slows down or stalls | Try Recovery or fewer fragments. Respect service limits. The displayed speed is an estimate. A downloader switch may restart the transfer. |
| A partial file remains | Check **Downloading** first. Pause and cancel preserve resumable files in a hidden `.madn-*` folder inside the destination. See [recovery and partial files](WORKER.md) before removing anything. |
| No subtitle matches | Check the source, language code and manual versus automatic selection. Use **Studio → Transcribe** for media without captions. |
| Jobs never start on schedule | Check the timer notice under **Scheduled**, active network name, start time, previous job and available slots. A powered-off machine cannot download. |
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

[Download options](DOWNLOAD.md) · [Worker](WORKER.md) · [Batch](BATCH.md) · [Spotify import](SPOTIFY.md) · [Engine management](ENGINE.md) · [Scheduling](EXTRAS.md) · [Studio](STUDIO.md) · [Preferences](PREFERENCES.md) · [Browser setup](browser/README.md)

Based on [Alexander Zeitler’s Omarchy yt-dlp plugin](https://github.com/AlexZeitler/omarchy-yt-dlp-plugin). Distributed under the [MIT license](LICENSE). External programs and models use their own licenses.
