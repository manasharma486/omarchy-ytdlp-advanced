## v4.3.0 · One screen, and Spotify playlists without credentials

The panel is redesigned around a single screen. The link field, the download list and everything you schedule are in one place; Options, Settings, Studio and match review open as sub-pages with a Back button.

- **One list.** Downloading, Scheduled and Earlier replace the separate queue, history and automation tabs. Row actions are icons, with the rest behind a menu.
- **The link field recognises what you paste.** Several links at once, or the path of a `.txt` file, become a batch. A Spotify link or the path of a `.csv` file starts the playlist import. Schedule, Record live and Subscribe are on the Download button's menu.
- **Clear queue** removes every queued, running and paused download after one confirmation. Finished downloads stay in Earlier.
- **Spotify playlists come from a file.** **Open Exportify** opens the Exportify site in your browser, and the panel picks up the CSV it saves in your download folder. You choose the file, the tracks are matched on YouTube Music, and the matched ones are queued. Your own CSV or JSON file works the same way. See [SPOTIFY.md](SPOTIFY.md).

### Removed

- **Spotify sign-in and credentials.** The plugin no longer reads a playlist from a Spotify link and no longer accepts a client ID, client secret or access token. The `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET` and `SPOTIFY_ACCESS_TOKEN` variables are ignored and can be unset. It makes no request to Spotify at all. Track lists imported earlier, with their matches and corrections, are kept on disk.
- **ZIP export.**

### Fixed

- **Damaged queue rows.** A stored download with unreadable options, an absurd speed or a title that is not valid text no longer stops the queue and history lists from loading.
- **Temporary folders.** A download whose start was rolled back takes its empty hidden folder back, and a damaged folder record gets a fresh folder instead of failing every retry.
- **Playlist files.** CSV files with classic Mac line endings are read, paths that are not valid UTF-8 give a plain error, and very large files stop at 100,000 rows.
- **Recordings and schedules.** A reconnecting timed recording never runs longer than asked, and a schedule with a damaged interval is reported instead of being submitted on every check.
- **Engine updates** continue after the clock was set back.
- **Links.** Spotify hosts written with full-width characters are recognised, and pasting over a selected batch keeps every link whole.
- **Studio** refuses translation with every English-only model name, such as `.en-q5_1.bin`.
