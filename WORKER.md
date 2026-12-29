# Queue controls and access checks

The worker keeps existing jobs compatible. Each of these options defaults to off. You can also add a job from the plugin folder.

~~~sh
python3 main.py add "$URL" --options '{"speed":"fast","auto_recover":true,"inhibit_sleep":true,"completion":"notify"}'
python3 main.py inspect "$URL" --options '{}'
python3 main.py move "$JOB_ID" 0
python3 main.py take "$JOB_ID"
python3 main.py retry "$JOB_ID" --options '{"browser":"chromium"}'
python3 main.py clear-queue
~~~

- `take` removes a queued or paused job and prints it (`url`, `options`, …). The panel uses it for **Edit options**, which puts the link and options back in the link field, and for **Remove from queue**. Nothing goes to history.
- `retry --options` merges the patch into the job's stored options and validates the result like `add`; a `null` value removes an option and `"dest": ""` means the default folder. The panel's **Retry with browser sign-in** sends `{"browser": …, "cookies_file": null}`.
- `clear-queue` stops running jobs and deletes every queued, running and paused job, printing `{"removed": n}`. Finished history is untouched and the removed jobs do not appear in it.
- `python3 json_command.py --paste` prints 1 to 501 validated http(s) links from the clipboard, one per line (one more than a batch takes, so the panel can say that links were left out), and nothing if any entry is invalid or the clipboard exceeds 64 KiB.

## Queue capacity and paging

New submissions and retries share 500 slots across queued, running and paused jobs. Resuming an existing job needs no extra slot. Existing larger queues stay accessible. A batch must fit as a whole after duplicate filtering. Finished history retains up to 200 jobs.

`python3 main.py list` returns up to 20 jobs. Advance with `--offset 20`, `--offset 40` and so on. Use `--limit` from 1 to 20. Individual records over 128 KiB return a summary with `summary` set to true. File actions use the original stored job ID. Each job retains up to 2,000 output paths for reports and transcript conversion. Open uses the last reported valid file.

`python3 main.py list --section queue` and `--section history` return a page of summaries and global counters. Add `--search "term"` to filter history before paging. The panel uses these summaries to keep large playlists out of the shell response.

## When a transfer stalls

Every attempt has a watchdog, even when automatic recovery is off. Ordinary startup and transfer time out after 10 inactive minutes. Playlist startup and postprocessing allow an hour. A live or scheduled stream gets an hour to start, extended when the requested wait interval plus 10 minutes is longer. Startup and transfer allowances include the configured maximum sleep. Each attempt also has a seven-day runtime limit plus the startup allowance and requested recording duration. Queue waiting time does not count.

When a timeout ends a job, the worker stops its process group and releases the slot. A failed job remains available for manual retry under **Earlier**.

Enable `auto_recover` to give a single video or audio job one extra attempt after 90 seconds without progress or disk writes. The worker adds the configured maximum sleep interval to this timeout to allow for pauses between video and audio streams. It can also switch after a reported read timeout or connection reset during transfer. Only eligible transfers get this early retry. The general watchdog still applies to every phase. The detector is an estimate. Sparse downloader progress and filesystems that do not report write counts can cause a slow transfer to look stalled.

The worker stops the stalled process group, waits five seconds, then tries alternate settings. During this wait you can pause or cancel. Direct HTTP(S) jobs can switch from native downloading to aria2c if installed. Signed-in jobs and jobs with explicit chunk or throttling settings stay on the native path. Jobs already using aria2c and segmented streams fall back to conservative native settings. The retry uses one concurrent fragment, up to two aria2c connections and up to three internal yt-dlp retries. A second stall ends the job. Explicit access failures are never a reason to retry. Manual Retry resets the recovery allowance.

Every video or audio job downloads into a hidden temporary folder under the destination, named `.madn-<job-id>-<downloader>-<random suffix>`, and the finished file is moved into place from there. This applies with or without `auto_recover`. Live recordings and wait-for-video jobs are the exception: they write their visible `.part` file directly in the destination. Subtitle, transcript, thumbnail and metadata jobs are unchanged. If the folder cannot be made private, for example on a FAT or exFAT volume, an ordinary job downloads beside its target as before. Only `auto_recover` jobs fail there.

Each downloader has its own folder to keep sparse aria2c files apart from native partials. Switching can require downloading from the beginning. When a job completes, the worker removes the other downloader's recorded folder after any change of downloader, along with empty organize and playlist subfolders. A failed or cancelled attempt that wrote nothing gives its empty folder back.

Cancel and pause keep a job's partial files so that a retry or resume can continue. The job's recorded folders are removed in the background when the job can no longer use them: by `clear-queue`, `take`, `remove` and `clear`, by the 200-row history cap, and by a retry that changes the destination. Removing a failed or cancelled row from **Earlier** therefore also deletes its partial download. Check the queue before removing other partial files by hand.

Before a download into a private folder starts, the launcher waits up to 30 seconds for the worker to commit the folder identity to SQLite. If the launcher is stopped, is not acknowledged or fails before the downloader starts, it removes the unused folder it just created. Only a forced kill during setup can leave a hidden folder containing at most an empty ownership marker. Retry creates a fresh folder and leaves unrecorded folders untouched. After a commit, retry can resume partial downloads in the recorded private folder if its device, inode and marker still match. Older jobs can resume from their previously recorded device and inode pair.

## Transcript completion and file checks

After the downloader exits, a separate process converts transcripts or checks standalone subtitle, metadata and thumbnail outputs. Other queue slots keep running. The worker limits this phase to five minutes per job, including all files in a playlist, or the remaining attempt time if shorter. A timeout fails the job and frees the slot. Pause or cancel stops conversion. Resume or retry can reuse an identical TXT file already written before interruption.

Use regular subtitle files in real directories under the selected destination. Linked files and linked directories, named pipes and other special files are refused. Each subtitle and each rendered transcript is limited to 32 MiB. A single subtitle block can contain up to 262,144 characters. The converter has a 512 MiB address-space limit. For particularly large playlists, split the job into smaller ranges.

TXT files appear only after a complete write. A differing existing file is preserved. On filesystems without unnamed temporary files, a forced stop may leave a private hidden `.transcript-*` staging file. The subtitle source remains available.

## Desktop actions

- `inhibit_sleep` asks systemd-logind to block sleep while the worker runs that job. The request ends on completion, cancellation, pause or worker exit. It cannot override system policy. If the inhibitor is unavailable the download continues.
- `completion` accepts `none`, `notify` or `folder`. A successful job with a reported file can send a generic desktop notification or reveal its containing directory under the chosen destination. Folder requests are coalesced once per destination while the queue drains. A missing desktop session can prevent either action. No command strings or downloaded files are executed.

## Inspection and ordering

Inspection reports `access` from the first item's availability and `drm` when the extractor flags protected streams. A result may contain both protected and available formats. Protected formats are omitted from the picker. Recognizable membership, premium, private, login and DRM errors are classified on failed jobs as well. Results depend on extractor metadata and wording. An unknown result gives no assurance of access. Only use media you are permitted to download.

Drag within queued items to change their order. The CLI accepts `up`, `down` or the new zero-based position among queued items. Other statuses keep their positions. If the job has started or a position is out of range the move is rejected.

## Slow filesystems

The launcher revalidates the job, prepares recovery folders and resolves the engine under the startup watchdog. The downloader inherits the same supervised process ID. Producers validate input before reserving queue capacity. Recovery cleanup runs separately with a 15-second deadline. A cleanup failure can leave partial files but keeps the completed download.
