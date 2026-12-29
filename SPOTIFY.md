# Spotify Import

Spotify Import turns the track list of your own Spotify playlist into a reviewed list of YouTube Music links. Open **Tools**, choose **Spotify Import**, confirm that the playlist is yours, then import, search, review and export. The same steps work from a terminal with `transfer.py`.

`transfer.py` handles metadata and links only. It reads track titles, artist names, durations and Spotify IDs, searches YouTube Music song metadata and writes a CSV, JSON or link list. It never retrieves recordings, never calls yt-dlp, never adds anything to the download queue and does not bypass DRM.

The panel goes one step further. After a pasted Spotify link, **Import & Download**, **Import** of a file or a picked-up Exportify export, it imports the playlist, searches YouTube Music when the search is available and network lookups are on, and then hands the links of the confidently matched tracks to the download queue through `toolbox.py`, with your current download options. Uncertain, missing and failed rows are never queued on their own: they stay in **Needs review** until you choose a candidate or paste a link, and you queue them yourself. If your download options use a browser sign-in, a cookies file, a proxy, a referer or custom headers, nothing is queued until you confirm it with the button that names the number of tracks. **Cancel** stops the import, the search or the queueing.

## Your own playlists

Import only playlists that you created or own. Every import request must carry `"own": true`, and the panel asks you to confirm this before the import button is enabled. A request without it is refused before any file or network access.

## Setup

Reading a playlist from a Spotify link uses the official Spotify Web API and needs credentials from the environment of the shell or of the command. Offline file import needs none.

- **App credentials** read public playlists and single tracks. Create an app at https://developer.spotify.com/dashboard, then set `SPOTIFY_CLIENT_ID` and `SPOTIFY_CLIENT_SECRET`. The app token is requested per import and kept in memory only.
- **User access token** is needed for private playlists. Set `SPOTIFY_ACCESS_TOKEN` to a token with the `playlist-read-private` scope. It takes precedence over app credentials. These tokens expire after about an hour. An expired token is reported with a hint to set a fresh one.
- Accepted links are `https://open.spotify.com/playlist/<id>`, `https://open.spotify.com/track/<id>` and the matching `spotify:playlist:` and `spotify:track:` URIs. Share parameters are dropped.
- Only `api.spotify.com` and `accounts.spotify.com` are contacted, over HTTPS, without following redirects. Playlists are read from `/v1/playlists/{id}/items`, 50 rows at a time and up to 10,000 tracks, asking only for each track's name, artist names, duration and ID. The older `/tracks` endpoint is the single fallback. Local files, episodes and removed entries are skipped.
- Rate limits are respected. A `Retry-After` of up to 30 seconds is waited out, at most five times. A longer wait stops the import and reports the time to wait. A stopped, cancelled or empty import leaves the previously saved playlist unchanged.
- A URL import also needs `"network": true`. Without it nothing is contacted and the error points to the offline file import.

## Exportify, without Spotify credentials

[Exportify](https://exportify.app/) is a third-party web app that runs in your browser, signs in to Spotify there and saves a playlist as a CSV file. The plugin does not sign in to Spotify for this route and needs no credentials and no Spotify Premium.

1. In **Tools → Spotify**, select **This is my playlist** and click **Open Exportify**. The site opens in your browser. Review the permissions it asks for and sign in through Spotify.
2. Click **Export** beside your playlist. The browser saves the CSV to your download folder.
3. The panel shows **Watching your download folder for a new export…**, picks up the new file and imports it. It then continues exactly as after a pasted link: search, queue the matched tracks, keep the rest for review, with the same confirmations.

An export you made earlier appears under **Recent exports** (the three newest from the last seven days) with its own **Import** button. If you used **Export All**, extract the ZIP into the download folder first.

What is read, and when:

- Only the top level of your download folder, the one `xdg-user-dir DOWNLOAD` names (`XDG_DOWNLOAD_DIR` in `~/.config/user-dirs.dirs`, else `~/Downloads`). Subfolders are not entered.
- Only regular files whose name ends in `.csv` and that are at most 8 MiB. Symbolic links, hidden files and anything else are skipped. Of these, the 50 most recently modified are examined, newest first.
- Of each examined file, only the first 64 KiB, to see whether the header row names a title column and a Spotify ID column such as `Track Name` and `Track URI`. Other CSV files are closed at that point. A file with such a header is read in full to count its tracks, and is listed only if at least one row carries a Spotify track ID. One listing reads at most 32 MiB in full; recognised files beyond that are left out.
- The folder is listed once when the Spotify page opens and, after **Open Exportify**, every two seconds for files modified since the click. Watching runs only while the page is visible and the panel is open, and ends when an export is found, when you click **Stop watching**, when a Spotify link is handed over from the Downloads page, or 10 minutes after the click, whether or not the page was visible in between. A new file is taken once two listings in a row show it unchanged, so a download in progress is not imported half-written. Nothing is polled otherwise.
- Nothing is uploaded and nothing is contacted for the listing. File names, modification times and track counts are shown in the panel and not stored. A file is imported, and its track list saved as described under *Stored data and privacy*, only after you confirmed that the playlist is yours: if **This is my playlist** is off when the export is found, the panel waits for it for up to 10 minutes and then drops the found file, which stays available under **Recent exports**.

## Offline files

To import a file from another place, choose **More**, then **CSV / JSON file**, paste the full path, select **This is my playlist** and click **Import**. Network lookups can stay off for this step; the import then stops after reading the file. Spotify’s full account data archive can contain multiple playlists and needs conversion to the single-playlist format below.

Export the playlist with any tool that produces CSV or JSON and import the file by absolute path. Files are UTF-8, up to 8 MiB and 10,000 tracks. Symbolic links are not followed.

- **CSV** needs a header row with a title column. Recognized names, ignoring case and punctuation: `Track Name`, `title`, `name`, `track`, `song` for the title, `Artist Name(s)`, `artists`, `artist` for artists separated by `;` or `,`, `Duration (ms)` or `duration` as seconds or `m:ss`, and `Track URI`, `Spotify ID`, `id` or `uri` for the Spotify ID. Comma, semicolon and tab delimiters are detected.
- **JSON** is a list of tracks or an object with a `tracks` list and an optional `name`. Each track has `title` or `name`, `artists` as names or `{"name": ...}` objects, `duration_ms` and `spotify_id`, `id` or `uri`. Spotify API item shapes with a nested `track` or `item` are accepted.

```csv
Track Name,Artist Name(s),Duration (ms),Track URI
Paper Lanterns,The Quiet Harbors,201000,spotify:track:Zx00000000000000000001
```

Every other column or key, such as album, ISRC, artwork or explicit flags, is ignored and never stored. Importing the same path again keeps the playlist: rows follow the new order, repeats stay, and unchanged tracks keep their matches. The result reports how many rows were kept and added.

## Matching and review

Searching needs the optional `ytmusicapi` package (`sudo pacman -S python-ytmusicapi`) and `"network": true`. Import, review of stored matches, manual links and export work without it. The search is unauthenticated, runs at most three lookups at a time, asks once for each distinct track, requests three song results and backs off when YouTube Music limits requests.

Each track shows the best three candidates, best first, scored from 0 to 1 on title similarity, artist overlap and duration closeness. Live, cover, remix, karaoke and similar versions are penalized unless the Spotify title asks for them.

| Status | Meaning | Exported link |
|---|---|---|
| `matched` | The best candidate scores at least 0.88 and clearly leads, or you chose one | Yes |
| `uncertain` | Candidates exist but none is a confident match | After you select one |
| `missing` | The search found no usable candidate | After you paste a link |
| `error` | The search failed, for example by rate limiting | After a retry or a pasted link |

Review uncertain rows before exporting. For any row you can pick one of its candidates, paste a `music.youtube.com`, `youtube.com` or `youtu.be` watch link, or clear the selection. A choice has `corrected: true`, takes the confidence of the chosen candidate (1.0 for a pasted link) and applies to every repeat of that track.

Choices are stored as corrections by track identity, which is the Spotify ID or, without one, artists, title and duration. A correction applies to every playlist that contains the track, now and on later imports, and wins over automatic matches. Clearing a selection removes the correction: the row goes back to review, and other playlists return to their cached automatic result or to no selection the next time they are shown, imported or searched. Search results are cached: candidates for 30 days, no result for one hour, errors for five minutes. Progress is saved every 20 results or few seconds and when a search is cancelled, so the next search continues with the remaining rows only. **Retry** searches missing and failed rows again.

## Export

Exports are written once to a new file with mode 0600. An existing file is never overwritten, the folder must exist and no part of the path may be a symbolic link. Rows keep playlist order, including repeats.

- **csv** has the columns `position`, `title`, `artists`, `duration`, `spotify_link`, `status`, `confidence`, `match_title`, `match_artists`, `match_link`. Artists are joined with `; `. Cells that a spreadsheet could read as a formula are prefixed with `'` and control characters are removed.
- **json** is a list with the same fields. `artists` and `match_artists` are lists and text is unmodified.
- **links** has one selected match link per line. Rows without a selection are skipped and counted in `skipped`.

The Spotify link is built locally from the Spotify ID. Exports contain no credentials and no local paths.

## Command line

Run from the plugin directory. `transfer.py` reads one JSON request of up to 2 MiB from standard input and prints one JSON event per line. The last line is `done`, `error` with exit status 1, or `cancelled` after SIGINT or SIGTERM, which first saves the state.

```sh
printf '%s' '{"action":"status"}' | python3 transfer.py
printf '%s' '{"action":"exports","since":1798540000}' | python3 transfer.py
printf '%s' '{"action":"import","own":true,"source":{"kind":"file","value":"/home/me/lists/evening.csv"}}' | python3 transfer.py
export SPOTIFY_CLIENT_ID=... SPOTIFY_CLIENT_SECRET=...
printf '%s' '{"action":"import","own":true,"network":true,"source":{"kind":"url","value":"https://open.spotify.com/playlist/<id>"}}' | python3 transfer.py
printf '%s' '{"action":"match","session":"0123456789abcdef","network":true}' | python3 transfer.py
printf '%s' '{"action":"select","session":"0123456789abcdef","index":4,"choice":{"link":"https://music.youtube.com/watch?v=<id>"}}' | python3 transfer.py
printf '%s' '{"action":"export","session":"0123456789abcdef","format":"links","dest":"/home/me/lists/evening.txt"}' | python3 transfer.py
```

| Action | Request fields | Events |
|---|---|---|
| `status` | none | `done` with `ytmusicapi`, `credentials` as `token`, `client` or `none`, and `sessions` with `id`, `name`, `count`, `matched`, `updated` |
| `import` | `source` with `kind` `url` or `file` and `value`, `own`, `network` for a URL, optional `credentials` | `progress` with `done`, `total`; `done` with `session`, `name`, `count`, `added`, `kept` |
| `show` | `session` | `done` with `session`, `name`, `rows` of `index`, `track`, `match` |
| `match` | `session`, `network`, optional `retry` | `match` with `index`, `match` for each result; `progress`; `done` with `matched`, `uncertain`, `missing`, `errors` |
| `select` | `session`, `index`, `choice` as `0` to `2`, `{"link": ...}` or `null` | `done` with `index`, `match` and `indices` of all updated rows |
| `export` | `session`, `format`, `dest` as an absolute path | `done` with `path`, `format`, `rows`, `skipped` |
| `exports` | optional `since` as a time in epoch seconds | `done` with `folder` and `exports`, newest first and at most five, each with `path`, `name`, `modified` in epoch seconds and `tracks` |

`exports` lists the playlist CSV exports in the download folder as described under *Exportify*. With `since`, only files modified at or after that time are listed. A missing folder gives an empty list. It reads local files only and writes nothing.

```json
{"event":"match","index":0,"match":{"key":"sp:Zx00000000000000000001","status":"matched","confidence":0.97,"candidates":[{"video_id":"<id>","title":"Paper Lanterns","artists":["The Quiet Harbors"],"duration_s":201,"score":0.97,"url":"https://music.youtube.com/watch?v=<id>"}],"selected":0,"corrected":false}}
{"event":"progress","done":1,"total":12}
{"event":"done","matched":10,"uncertain":1,"missing":1,"errors":0}
```

Pass secrets through the environment or inside the request on standard input as `"credentials": {"token": ...}` or `{"client_id": ..., "client_secret": ...}`. Never put them on the command line, where other processes can read them. Credentials in a request are used for that import only. They are never written to disk and are removed from error messages, which are limited to 400 characters.

## Stored data and privacy

Everything is kept under `$XDG_STATE_HOME/madn.ytdlp/transfer/`, or `~/.local/state/madn.ytdlp/transfer/` when that variable is unset or relative. Folders have mode 0700 and files 0600. Files are replaced atomically.

- `<session>.json` holds one imported playlist: its name, the source as a file path or a canonical Spotify link, and for each row the track and its match. The session ID is derived from the file path or from the Spotify kind and ID.
- `matches/ytmusic.sqlite3` holds the search cache and your corrections, by track identity.

A track is stored as `title`, `artists`, `duration_ms` and `spotify_id`. Playlist requests ask Spotify for exactly these fields, and anything else in a response or file is discarded on read. A candidate is stored as `video_id`, `title`, `artists`, `duration_s`, `score` and `url`. No credentials, tokens, account names, albums, artwork or listening data are stored. Search queries sent to YouTube Music contain the first artist and the title. Delete the folder to remove all imported playlists, cached results and corrections.

## Saved session limits

Each session can hold up to 10,000 tracks and 64 MiB of JSON. An oversized update leaves the previous checkpoint intact. The panel lists up to 200 recent sessions and receives track details in batches of at most 100 rows.
