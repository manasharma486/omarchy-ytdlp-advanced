# ZIP export

Packs media that is already on your disk into one new `.zip` file, for example a downloaded playlist folder you want to hand to someone. Use it only for files that are yours or that you are allowed to share. Originals are only ever opened for reading: nothing is moved, renamed, changed or deleted, and no existing file is replaced.

## In the panel

Open **Tools → ZIP**.

1. Enter the absolute path of a folder or of one media file.
2. Turn on **Include subtitles, covers and info files** if you want the sidecars described below.
3. Press **Scan**. The page shows the number of files, the total size, the first names in archive order and what was skipped with the reason. Nothing is written yet.
4. Check the destination. The scan suggests `<source name>.zip`. It must be an absolute path ending in `.zip` that does not exist yet.
5. Tick **These are my files or I am allowed to share them**. Without it the helper refuses to write.
6. Press **Create ZIP**. Progress shows files and MiB done. **Cancel** stops the run and leaves no archive behind.
7. When it is finished, **Open folder** shows where the archive is. Files that could not be read are listed as left out.

## What goes in

Media files, by extension, case ignored:

- Audio: `mp3 m4a m4b aac flac opus ogg oga wav wma aiff aif alac mka ac3 eac3 ape wv`
- Video: `mp4 mkv webm mov avi m4v flv wmv mpg mpeg ts m2ts 3gp ogv`

With sidecars off, that is all. With sidecars on, a file is added only when it belongs to media in the same directory:

| File | Included when |
| --- | --- |
| `Song.srt`, `.vtt`, `.ass`, `.lrc` | `Song.<media>` is beside it. One language tag is allowed: `Song.en.srt`, `Song.pt-BR.vtt` |
| `Song.jpg`, `.jpeg`, `.png`, `.webp`, `Song.txt`, `Song.nfo`, `Song.description` | `Song.<media>` is beside it |
| `Song.info.json` | `Song.<media>` is beside it. No other JSON is ever taken |
| `cover`, `folder`, `front`, `poster` or `thumb` with `.jpg .jpeg .png .webp` | the directory itself holds media |
| `.m3u`, `.m3u8`, `.cue` | the directory or one of its subfolders holds media |

Stems must match exactly. `notes.txt`, `settings.json`, `secret.txt`, `01.backup.txt` or an `other.srt` without `other.mp3` stay out and are reported as `unrelated`.

For a single media file as source, only sidecars with that file's exact stem are added. Cover art and playlist files of the folder are not, and neither are neighbouring tracks. A second media file with the same stem (`Song.mp3` next to `Song.mp4`) does not get in the way. `Song.live.srt` goes with `Song.live.mp3` when that exists, not with `Song.mp3`.

## What is skipped

Skipped items are counted in `skipped_total`. The first 50 are listed with one of these reasons:

| Reason | Meaning |
| --- | --- |
| `symbolic link` | links to files or folders are never followed or stored |
| `hidden` | the name starts with a dot. Hidden folders are not entered |
| `not a regular file` | FIFO, socket or device |
| `unsupported type` | neither media nor a known sidecar type |
| `unrelated` | a sidecar type that does not belong to any media beside it |
| `unsafe name`, `name is not valid UTF-8` | control characters, a backslash, or bytes that cannot be stored as UTF-8 |
| `nested too deeply` | more than 64 folder levels |
| `unreadable` | no permission, or the entry could not be examined |
| `vanished`, `changed during export`, `replaced during export`, `unreadable (…)` | the file was different from what the scan saw when it was copied. The rest of the archive is still written |
| `is the archive itself` | the output file turned up among the inputs |

With sidecars off, non-media files of a sidecar type are left out without being listed.

## Order and layout

A folder source becomes one top-level folder of the same name, with the nesting below it preserved. Equal file names in different subfolders stay apart. Within each directory, entries are in natural order, so `2 - b.mp3` comes before `10 - a.mp3` and `Disc 2` before `Disc 10`. A subfolder's files appear at the subfolder's position in that order. A single-file source puts the file and its sidecars at the top of the archive.

Names are stored as UTF-8. Media and images are stored without compression, text sidecars are deflated. Entries keep the modification time (within the ZIP range 1980–2107) and are marked as plain `0644` files. Files of 2 GiB and more get ZIP64 headers.

## Safety

- **No overwrite.** An existing destination, including a dangling symbolic link, gives `File exists`. The archive is written to a hidden `.<name>.<random>.part` file in the destination folder and published with a hard link, which cannot replace anything, so a file that appears during the run is kept. On a filesystem without hard links the export stops with an error instead of risking a replacement.
- **No symbolic links.** The source, the destination, and every folder on the way to either must be real. The paths are walked from `/` one folder at a time without following links, and files are opened below the scanned folder the same way, so swapping a folder for a link during the run cannot pull in files from elsewhere.
- **No traversal.** Paths containing `..` are refused. Every archive name is relative, uses `/`, and stays under the top folder.
- **No self-inclusion.** A destination inside the source is allowed. The archive and its temporary file are left out of the scan and checked again by identity while copying.
- **Private output.** The temporary file and the published archive have mode `0600`.
- **Consistent copies.** A file is copied only if it is still the same regular file with the same size and modification time as in the scan. Otherwise it is left out and reported.
- **Cancellation.** Cancel, SIGTERM or SIGINT are honoured during the scan, between 1 MiB blocks and once more after the data is synced. The temporary file is removed and the destination never appears. The same cleanup follows any error.
- **Free space.** Before writing, the destination filesystem must have room for all input bytes plus 512 bytes per file plus 1 MiB.

## Limits

| | |
| --- | --- |
| Files in one archive | 100,000 |
| Directory entries examined | 500,000 |
| Folder depth | 64 |
| Names shown by a scan | 200 |
| Skipped items listed | 50 (all are counted) |
| Request size | 1 MiB |
| Paths | absolute, at most 4096 characters, destination file name at most 255 bytes |

The filesystem root cannot be a source. A file source must have a media extension.

## Helper protocol

`archive.py` reads one JSON object from standard input and writes one JSON event per line. The last line is always `done`, `cancelled` or `error`. The exit code is 1 after `error` and 0 otherwise.

Scan needs no confirmation and writes nothing:

```sh
printf '%s' '{"action":"scan","source":"/home/me/Music/Road Trip","sidecars":true}' | python3 archive.py
```

```json
{"event": "done", "kind": "folder", "suggested": "Road Trip.zip", "files": 3, "bytes": 9120344, "entries": ["Road Trip/01.mp4", "Road Trip/01.srt", "Road Trip/02.mp4"], "skipped": [{"path": "secret.txt", "reason": "unrelated"}], "skipped_total": 1}
```

`kind` is `folder` or `file`. `sidecars` defaults to `false` and must be a boolean.

Create the archive:

```sh
printf '%s' '{"action":"zip","source":"/home/me/Music/Road Trip","dest":"/home/me/Road Trip.zip","sidecars":true,"authorized":true}' | python3 archive.py
```

```json
{"event": "progress", "files": 0, "total_files": 3, "bytes": 0, "total_bytes": 9120344, "name": "Road Trip/01.mp4"}
{"event": "progress", "files": 3, "total_files": 3, "bytes": 9120344, "total_bytes": 9120344, "name": "Road Trip/02.mp4"}
{"event": "done", "path": "/home/me/Road Trip.zip", "files": 3, "bytes": 9120344, "skipped": [{"path": "secret.txt", "reason": "unrelated"}], "skipped_total": 1}
```

Progress is sent at most every 0.2 seconds, plus once at the start and once at the end. `files` and `bytes` never go down. In `done`, `files` and `bytes` count what was actually packed, so they are lower than the progress totals when a file was left out during the copy. Those files are listed in `skipped` under their archive name.

Other endings:

```json
{"event": "cancelled"}
{"event": "error", "error": "File exists"}
```

Error texts never contain the path of the failing file. `authorized` must be exactly `true`.

## Troubleshooting

| Message | What to do |
| --- | --- |
| `File exists` | Choose another destination name. Nothing is ever replaced |
| `…use an absolute path` | Start the path with `/`. `~` and relative paths are not expanded |
| `…use a path without '..'` | Write the path out in full |
| `Destination must be a file name ending in .zip` | Add `.zip` |
| `…every folder in the path must be a real folder, not a symbolic link` / `Source is a symbolic link` | Enter the real location the link points to |
| `Choose a folder or one media file` | The chosen file has no media extension |
| `No media files found to export` | The folder holds no supported media outside hidden or linked folders |
| `Confirm that these files are yours…` | Tick the confirmation |
| `Not enough free space` | Free the stated amount or pick another disk |
| `This folder cannot take a new file without the risk of replacing one (no hard links)` | The destination filesystem has no hard links (some USB and network drives). Write to a local disk and copy the archive afterwards |
| `Too many files` / `The folder is too large to scan` | Export subfolders separately |
| `No file could be read. Nothing was exported.` | Every file changed or became unreadable during the run. Check permissions and try again |
| A sidecar is missing | Its name must start with the media file's exact stem and sit in the same folder. See the scan's skipped list |
| The recipient cannot open a large archive | Archives with entries of 2 GiB or more need a ZIP64-capable tool |
