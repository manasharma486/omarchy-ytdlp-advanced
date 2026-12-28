# Download options

Choose one link and supply options as a JSON object. The same options work with `main.py inspect`, `main.py add` and the preset manager. The inspector simulates the first item only. Enable playlist mode before requesting a range.

```sh
python3 main.py inspect "$URL" --options '{}'
python3 main.py add "$URL" --options '{"quality":"1080","speed":"fast","embed_metadata":true}'
python3 main.py add "$URL" --options '{"mode":"subtitles","languages":"en,hi","sub_format":"srt"}'
python3 main.py add "$URL" --options '{"mode":"transcript","languages":"en","sub_source":"manual"}'
python3 main.py add "$URL" --options '{"mode":"audio","audio_format":"mp3","audio_bitrate":192}'
python3 main.py add "$URL" --options '{"playlist":true,"playlist_items":"1,3-5","organize":"playlist"}'
```

Use HTTP or HTTPS links you can access and have permission to download. URLs and options are retained in local job history. Avoid credentials, secret headers and sensitive query strings. The runner ignores user yt-dlp configuration and plugin directories. It selects Deno or Node when available. Optional features depend on the extractor, media formats, current engine and local programs.

## Transfer

| `speed` | Native fragments | Direct HTTP(S) |
| --- | --- | --- |
| `auto` (default) | 4 | aria2c with 4 connections when available |
| `balanced` | 4 | native |
| `fast` | 8 | native |
| `turbo` | 8 | aria2c with up to 16 connections when available |
| `recovery` | 2 | native, 1M HTTP chunks and 100K throttling threshold |

DASH and HLS use native downloading where supported. Live jobs, time cuts, custom HTTP chunking and throttling thresholds disable automatic aria2c selection. The server determines range support and actual throughput. External downloader progress may be sparse.

- `engine` accepts `system`, `stable`, `nightly`, `master`, `pinned` or `custom`. Select an installed engine.
- `fragments` and `connections` accept 1–16. `retries` accepts 0–100 or `infinite`. Retries use exponential backoff. Unavailable fragments fail the transfer.
- `rate` and `throttled_rate` use bytes per second. `chunk_size` and `max_filesize` use bytes. Optional suffixes include K, M, G and T. File size checks depend on known sizes and apply to individual transfers.
- `browser` accepts `firefox`, `chromium`, `chrome`, `brave`, `edge`, `opera` or `vivaldi`. Add a `profile` name if needed. Alternatively, supply the absolute path of a dedicated Netscape `cookies_file`. yt-dlp can update that file. Browser or file authentication caps fragments at 2, disables aria2c and enables pacing. Browser use can expose session data to the selected engine. Use a trusted engine.
- `proxy` accepts HTTP(S) or SOCKS4/5 URLs without credentials. `referer`, `user_agent` and a small `headers` string map customize requests. Use only non-sensitive headers. Cookie and authorization headers are rejected.
- `sleep` and `sleep_max` are minimum and maximum delays in seconds. Playlist and signed-in jobs default to 5–10 seconds, with additional delays between requests.

## Media

- `mode` accepts `video` (default), `video-only`, `audio`, `subtitles`, `transcript`, `thumbnail` or `metadata`.
- `quality` accepts `best` or a height cap in pixels. Streams of unknown height can still match. `codec` prefers `av1`, `vp9`, `h264` or `h265`. `fps` prefers 1–480. `dynamic_range` prefers `hdr` or `sdr`. `container` requests MP4, MKV, WebM or MOV remuxing with compatible codecs. Pick `auto` or omit for native selection.
- Use an inspected `format_id` or a pair such as `137+140` instead of automatic format selection. In video mode a video-only selection pairs with the best available audio. Alternatively use `audio_language` for a track language prefix.
- Audio mode accepts `audio_format` of `keep`, `mp3`, `m4a`, `aac`, `opus`, `flac`, `wav`, `vorbis` or `alac`. `audio_bitrate` uses kbps. Normalization requires a separate FFmpeg re-encode. The queue rejects `normalize: true` to avoid skipped normalization or incompatible stream copying. WAV cannot embed cover art.
- `languages` accepts a comma-separated list of exact language codes or `all` excluding live chat. Default is `en`. `sub_source` accepts `manual`, `auto` or `both` (manual preferred). `sub_format` accepts `srt` (default), `vtt`, `ass`, `lrc` or `best`. Transcript mode uses VTT. Both standalone modes skip audio and video. Embedded captions default to MKV. WebM requires VTT and cannot embed cover art. WebM and MOV selections constrain available streams to compatible codecs. With video, set `write_subs` or `embed_subs` to true.
- Boolean toggles include `embed_metadata`, `embed_chapters`, `embed_thumbnail` and `split_chapters`. `sponsorblock` accepts `off`, `mark` or `remove`. Enabling it contacts SponsorBlock.
- `section` accepts comma-separated time ranges such as `00:15-01:05,03:10-inf`. Alternatively set `duration` in seconds. Live options include `live`, `live_from_start` (experimental) and `wait_for_video` in seconds. Live from start cannot be combined with a duration or section. Time ranges and duration add a clip suffix to filenames. FFmpeg is required for time ranges, merging and conversion.

## Files and filtering

- `dest` defaults to the Downloads folder in the home directory. Use an absolute path. `organize` accepts `none`, `channel`, `site`, `date` or `playlist`. `overwrite` accepts `default`, `skip` or `replace`.
- `filename` accepts a single yt-dlp filename template ending with `.%(ext)s`. Allowed fields include title, id, channel, uploader, upload_date, playlist_index and playlist_title. Include an ID to avoid collisions.
- `playlist` and `playlist_reverse` are booleans. `playlist_items` accepts positive indices and ranges such as `1,4-8,10:30:2`. `max_downloads` limits the number downloaded. `archive` accepts an absolute download archive path to skip known items. Standalone subtitle, transcript, thumbnail and metadata jobs ignore the video archive. Subscriptions use a private archive per rule and record processed entries even when a requested language is unavailable. To retry when captions appear, queue the individual link in subtitle or transcript mode.
- `dateafter` and `datebefore` accept YYYYMMDD strings. `title_contains` is a case-sensitive literal that must not end in a backslash. `min_duration` and `max_duration` use seconds.
