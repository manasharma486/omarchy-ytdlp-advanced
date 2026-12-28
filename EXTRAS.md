# Presets, scheduling and recording

Run these commands from the installed plugin directory. Use URLs you have permission to download. Each command returns JSON. Keep its output private because it can include URLs and browser profile names.

## Save and reuse options

```sh
python3 extras.py save Captions --options '{"mode":"subtitles","languages":"en,hi","sub_format":"srt"}'
python3 extras.py presets
python3 extras.py add "$URL" --preset Captions --options '{"languages":"hi"}'
python3 extras.py forget Captions
```

The explicit options override the saved ones. Each new rule gets its own copy. Later edits to the preset leave existing rules unchanged. Option names and ranges are in [DOWNLOAD.md](DOWNLOAD.md).

## Start the optional timer

```sh
python3 extras.py timer install
python3 extras.py timer status
python3 extras.py tick
python3 extras.py timer remove
```

Install once to enable scheduled work. The systemd user timer checks every minute while your user manager is running. It checks overdue rules on your next login. A separate hourly timer runs `engine.py update-all`, which only contacts upstream for channels you opted into, at most once a day per channel. The timer points at the current installation. Reinstall it after moving the plugin or changing Python installations. Removing the timer leaves rules and queue jobs intact. The manual `tick` command checks due rules once and skips engine updates.

## Schedule a download

```sh
python3 extras.py schedule "$URL" --at 2027-02-01T19:00:00+05:30 --network "Home Wi-Fi"
python3 extras.py list
```

Times use ISO 8601 and default to local time when the offset is omitted. Due times control when a job enters the queue. Actual start depends on available worker slots. The scheduler rejects past times. Include an explicit UTC offset during daylight saving transitions to avoid missing or ambiguous local times.

Optional `--network` checks a NetworkManager connection name via `nmcli` at submission time. The rule waits if the connection or tool is unavailable. Switching networks after submission does not stop a job.

## Subscribe to a playlist or channel

```sh
python3 extras.py subscribe "$PLAYLIST_URL" --minutes 360 --limit 10 \
  --options '{"min_duration":60,"max_duration":7200,"title_contains":"Lecture","dateafter":"20261201","organize":"channel"}'
```

The first check immediately queues the first ten playlist entries in site order, subject to the filters. Use `--at` to delay it. On each subsequent check yt-dlp skips successful downloads using a separate archive for this rule. The window covers the first 1–1000 entries. Use a newest-first feed and choose a window large enough to include uploads between checks. The interval accepts 5–525600 minutes. An active or paused previous job blocks the next submission until it finishes or is cancelled.

## Record a stream

```sh
python3 extras.py record "$STREAM_URL" --at 2027-02-01T19:00 --duration 3600 --reconnect 2
python3 extras.py record "$STREAM_URL" --options '{"live_from_start":true}'
```

Without `--at`, the job enters the queue immediately. yt-dlp polls supported upcoming streams every 60 seconds by default. Recordings use four separate worker slots with a one-hour startup deadline. A duration requests a media time range via FFmpeg, which depends on the stream and can differ from wall-clock time. Without a duration the worker records until the stream ends or the job is cancelled. Recording from the beginning is experimental and limited to supported providers.

The optional `--reconnect` setting lets the timer retry a failed recording up to ten times. Recovery depends on what the source still serves. A retry can have gaps or start a new range. Timed retries use the remaining wall-clock duration from the first attempt. Cancellation and successful completion stop retries. Use `python3 main.py cancel JOB_ID` to stop a waiting or active job.

## Manage rules and check usage

```sh
python3 extras.py list
python3 extras.py pause "$RULE_ID"
python3 extras.py resume "$RULE_ID"
python3 extras.py run "$RULE_ID"
python3 extras.py remove "$RULE_ID"
python3 extras.py stats
```

Rule controls only affect future submissions. Use `run` to trigger a check immediately, including another run of a submitted one-shot rule. Check `error` and `last_job` in the returned rule for submission status. Subscriptions reconcile interrupted submissions by matching the private archive on the next check. For one-shot rules the scheduler writes a disabled checkpoint before calling the queue. If interrupted during submission, check the queue before resuming the rule to avoid duplicates.

Statistics cover retained jobs. The speed estimate sums reported rates from running jobs. Output size sums distinct available files reported by completed jobs. The worker retains up to 2,000 paths per playlist. Older jobs may report only the final file.

Rules, presets and per-subscription archives are local under `$XDG_STATE_HOME/madn.ytdlp`, normally `~/.local/state/madn.ytdlp`. Removing a rule preserves its archive. Do not store secrets in URLs or headers. Use browser access only for sources you trust.
