# Spotify Import

Spotify Import turns the track list of your own Spotify playlist into a reviewed list of YouTube Music links, and the panel can then download the matched tracks.

It works from a file. You export the playlist's track list as a CSV (with Exportify) or bring your own CSV or JSON, and the plugin reads that file. **The plugin never contacts Spotify and never asks for a Spotify sign-in, client ID, client secret or access token.** There is nothing to set up.

`transfer.py` handles metadata and links only. It reads track titles, artist names, durations and Spotify IDs from the file, searches YouTube Music song metadata when a request allows it and writes a CSV, JSON or link list. It never retrieves recordings, never calls yt-dlp, never adds anything to the download queue and does not bypass DRM.

## In the panel

Paste a Spotify playlist or track link, or the path of a `.csv` file, into the link field. A Spotify link is not opened: it only brings up the **Spotify playlist** card, which leads through the export.

Only a single playlist or track link, or a `.csv` path, brings up that card. The downloader refuses every other Spotify address: any `spotify.com` or `spotify.link` link and any `spotify:` URI, including album, artist and episode links and Spotify links inside a batch or a schedule. Such a link is reported as an error and nothing is queued or requested.

1. **Open Exportify** opens https://exportify.app/ in your browser and the panel starts watching your download folder. **I already have the file** skips this and shows the exports that are already there.
2. In Exportify, sign in through Spotify there, then click **Export** beside your playlist. The browser saves a CSV to your download folder. If you used **Export All**, extract the ZIP first.
3. The panel shows the file it found, with its track count and age. Other exports of the last 30 days are offered under **Also found**, and **Pick another file…** takes any path. Nothing is imported until you press **Use this file**. The card says above that button that matching sends each track's title and artist to YouTube Music; pressing it starts the import and that search.
4. The tracks are matched on YouTube Music. You then see how many matched, how many need review and how many were not found, choose the audio format and folder, and press **Download n tracks**. A track that repeats in the playlist is downloaded once, so that number can be smaller than the number of matched rows. Tracks are saved as audio in a folder named after the playlist inside the chosen folder. A CSV carries no playlist name, so the playlist is called after the file: `evening_mix.csv` becomes "Evening mix". **Review** opens the remaining tracks so you can pick a candidate, paste a link, clear your own choice or skip them.

If YouTube Music cannot be reached, the panel says so and counts those tracks as **not searched**, not as not found. **Search YouTube Music** on the card, or **Search again** on the review page, searches them again.

**Earlier imports…** on the card lists the newest saved playlists. Choosing one shows it as it was saved, without reading the file again and without searching. The icon beside a track's status on the review page opens that track on open.spotify.com in your browser when you click it; the plugin itself sends nothing there. On the review page, **Export list…** writes the match list as CSV, JSON or links to a new file whose path you type; see *Export*.

Only confidently matched tracks, and the ones you chose yourself, are queued. They are handed to the download queue through `toolbox.py` with your current download options. If those options use a browser sign-in, a cookies file, a proxy, a referer or custom headers, nothing is queued until you confirm it. **Cancel** stops the import, the search or the queueing.

## Your own playlists

Import only playlists that you created or own. Every import request must carry `"own": true`. In the panel, pressing **Use this file** is that confirmation. A request without it is refused before any file is read.

## Exportify

[Exportify](https://exportify.app/) is a third-party web app that runs in your browser, signs in to Spotify there and saves a playlist as a CSV file. That sign-in happens between your browser and Spotify. The plugin takes no part in it, sees none of it and needs no Spotify Premium.

What the plugin reads to find the export, and when:

- Only the top level of your download folder, the one `xdg-user-dir DOWNLOAD` names (`XDG_DOWNLOAD_DIR` in `~/.config/user-dirs.dirs`, else `~/Downloads`), and of up to four more folders. The panel remembers the folder of a file you picked by hand, so it is looked at next time too: the four most recently used folders are kept, and one that no longer exists is forgotten. Subfolders are not entered.
- Only regular files whose name ends in `.csv` and that are at most 8 MiB. Symbolic links, hidden files and anything else are skipped. In each folder, the 50 most recently modified are examined, newest first.
- Of each examined file, only the first 64 KiB, to see whether the header row names a title column and a Spotify ID column such as `Track Name` and `Track URI`. Other CSV files are closed at that point. A file with such a header is read in full to count its tracks, and is listed only if at least one row carries a Spotify track ID. One listing reads at most 32 MiB in full per folder; recognised files beyond that are left out.
- The five newest exports over all folders are listed. Each listing asks for files modified in the last 30 days; while the panel watches, only files modified after you clicked **Open Exportify** are treated as the new export. Watching runs only while the card is open and ends after ten minutes, when you stop it or when you close the card.
- Nothing is uploaded and nothing is contacted for the listing. File names, modification times and track counts are shown in the panel and not stored. A file is imported, and its track list saved as described under *Stored data and privacy*, only after **Use this file**.

## Your own CSV or JSON

Any file with the right columns works: an export from another tool, a list you wrote yourself, or one playlist converted from Spotify's account data archive (the archive holds several playlists and needs splitting into one file each). In the panel, use **Pick another file…** or paste the path of a `.csv` file into the link field. From a terminal, import any CSV or JSON file by absolute path.

Files are UTF-8, up to 8 MiB and 10,000 tracks. Symbolic links are not followed.

- **CSV** needs a header row with a title column. Recognized names, ignoring case and punctuation: `Track Name`, `title`, `name`, `track`, `song` for the title, `Artist Name(s)`, `artists`, `artist` for artists separated by `;` or `,`, `Duration (ms)` or `duration` as seconds or `m:ss`, and `Track URI`, `Spotify ID`, `id` or `uri` for the Spotify ID. Comma, semicolon and tab delimiters are detected.
- **JSON** is a list of tracks or an object with a `tracks` list and an optional `name`. Each track has `title` or `name`, `artists` as names or `{"name": ...}` objects, `duration_ms` and `spotify_id`, `id` or `uri`. Rows that wrap the track in a nested `track` or `item` object are accepted.

```csv
Track Name,Artist Name(s),Duration (ms),Track URI
Paper Lanterns,The Quiet Harbors,201000,spotify:track:Zx00000000000000000001
```

The Spotify ID is taken from a bare ID, a `spotify:track:` URI or an `open.spotify.com/track/` link in that column. It is used to recognise the same track again and to write the Spotify link in exports. Every other column or key, such as album, ISRC, artwork or explicit flags, is ignored and never stored. Importing the same path again keeps the playlist: rows follow the new order, repeats stay, and unchanged tracks keep their matches. The result reports how many rows were kept and added. A failed, cancelled or empty import leaves the previously saved playlist unchanged.

## Matching and review

Searching is the only step that uses the network, and it contacts YouTube Music, never Spotify. It needs the optional `ytmusicapi` package (`sudo pacman -S python-ytmusicapi`) and `"network": true` in the request. Import, review of stored matches, manual links and export work without it. The search is unauthenticated, runs at most three lookups at a time, asks once for each distinct track, requests three song results and backs off when YouTube Music limits requests.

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

The Spotify link is built locally from the Spotify ID in the imported file; it is never opened. Exports contain no local paths.

## Command line

Run from the plugin directory. `transfer.py` reads one JSON request of up to 2 MiB from standard input and prints one JSON event per line. The last line is `done`, `error` with exit status 1, or `cancelled` after SIGINT or SIGTERM, which first saves the state. Error messages are limited to 400 characters.

```sh
printf '%s' '{"action":"status"}' | python3 transfer.py
printf '%s' '{"action":"exports","since":1798540000,"folders":["/home/me/lists"]}' | python3 transfer.py
printf '%s' '{"action":"import","own":true,"source":{"kind":"file","value":"/home/me/Downloads/evening.csv"}}' | python3 transfer.py
printf '%s' '{"action":"match","session":"0123456789abcdef","network":true}' | python3 transfer.py
printf '%s' '{"action":"select","session":"0123456789abcdef","index":4,"choice":{"link":"https://music.youtube.com/watch?v=<id>"}}' | python3 transfer.py
printf '%s' '{"action":"export","session":"0123456789abcdef","format":"links","dest":"/home/me/lists/evening.txt"}' | python3 transfer.py
```

| Action | Request fields | Events |
|---|---|---|
| `status` | optional `sessions` | `done` with `ytmusicapi` (whether the search package is installed) and `sessions` with `id`, `name`, `count`, `matched`, `updated`; with `"sessions": false` the saved playlists are not read and `sessions` is left out |
| `import` | `own`, `source` with `kind` `file` and `value` as an absolute path | `done` with `session`, `name`, `count`, `added`, `kept` |
| `show` | `session` | `done` with `session`, `name`, `rows` of `index`, `track`, `match` |
| `match` | `session`, `network`, optional `retry` | `match` with `index`, `match` for each result; `progress` with `done`, `total`; `done` with `matched`, `uncertain`, `missing`, `errors` |
| `select` | `session`, `index`, `choice` as `0` to `2`, `{"link": ...}` or `null` | `done` with `index`, `match` and `indices` of all updated rows |
| `export` | `session`, `format`, `dest` as an absolute path | `done` with `path`, `format`, `rows`, `skipped` |
| `exports` | optional `since` as a time in epoch seconds, optional `folders` as a list of up to four absolute paths | `done` with `folder`, `folders` and `exports`, newest first and at most five, each with `path`, `name`, `folder`, `modified` in epoch seconds and `tracks` |

`import` reads files only. A source of kind `url` is refused with a message that asks for a CSV export instead; no link is ever opened. `network` is read by `match` alone, where it allows the YouTube Music search.

`exports` lists the playlist CSV exports as described under *Exportify*. `folder` is the download folder and `folders` every folder that was looked at, the download folder first; each entry names the `folder` it is in. With `since`, only files modified at or after that time are listed. Each path in the request's `folders` must be absolute, without `..`, and an existing directory, otherwise the request fails before anything is listed. A path given twice, or one that resolves to a folder already on the list, is looked at once. A missing download folder contributes nothing. The action reads local files only and writes nothing.

```json
{"event":"match","index":0,"match":{"key":"sp:Zx00000000000000000001","status":"matched","confidence":0.97,"candidates":[{"video_id":"<id>","title":"Paper Lanterns","artists":["The Quiet Harbors"],"duration_s":201,"score":0.97,"url":"https://music.youtube.com/watch?v=<id>"}],"selected":0,"corrected":false}}
{"event":"progress","done":1,"total":12}
{"event":"done","matched":10,"uncertain":1,"missing":1,"errors":0}
```

## Stored data and privacy

Everything is kept under `$XDG_STATE_HOME/madn.ytdlp/transfer/`, or `~/.local/state/madn.ytdlp/transfer/` when that variable is unset or relative. Folders have mode 0700 and files 0600. Files are replaced atomically.

- `<session>.json` holds one imported playlist: its name, the path of the imported file, and for each row the track and its match. The session ID is derived from the file path. A playlist saved by v4.2 from a Spotify link stays readable and names that link as its source.
- `matches/ytmusic.sqlite3` holds the search cache and your corrections, by track identity.

A track is stored as `title`, `artists`, `duration_ms` and `spotify_id`; anything else in a file is discarded on read. A candidate is stored as `video_id`, `title`, `artists`, `duration_s`, `score` and `url`. No account names, albums, artwork or listening data are stored, and the plugin holds no Spotify sign-in of any kind. The only requests this feature makes are the song searches sent to YouTube Music, which contain the first artist and the title. Delete the folder to remove all imported playlists, cached results and corrections.

## Saved session limits

Each session can hold up to 10,000 tracks and 64 MiB of JSON. An oversized update leaves the previous checkpoint intact. `status` lists the 200 most recently saved sessions and reads each of them to count its matches, so the panel asks for `status` with `"sessions": false` when it only needs to know whether the search is installed, and for the list only after **Earlier imports…**, of which it shows the six newest. The panel receives track details in batches of at most 100 rows.
