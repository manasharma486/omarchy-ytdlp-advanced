# Download engines

Run these commands from the plugin directory. The panel's Engine choice applies to an individual job. A missing or damaged selection stops the job, so you can install the selected engine or switch back to System.

| Channel | How it works |
| --- | --- |
| System | Uses the first `yt-dlp` on the worker's PATH. This is the default. Your package manager owns its updates. |
| Stable | Uses the latest official stable release. |
| Nightly | Tracks the project's frequent [nightly releases](https://github.com/yt-dlp/yt-dlp-nightly-builds/releases). |
| Master | Tracks [development builds](https://github.com/yt-dlp/yt-dlp-master-builds/releases). Changes here can break existing workflows. |
| Pinned | Keeps a specific release until you explicitly change it. |
| Custom | Runs the executable you explicitly register. Choose only trusted local code. |

## Check dependencies

```sh
python3 engine.py status
python3 engine.py doctor
```

Both commands work offline. Status reports installed engines, versions, rollback availability and dependency paths. Doctor also probes the system engine for bundled EJS and JavaScript runtime support. This probe supplies no media URL. A working runtime does not guarantee access to every site.

## Install, check and recover

```sh
python3 engine.py install nightly
python3 engine.py check nightly
python3 engine.py install nightly
python3 engine.py rollback nightly
```

`check` compares the upstream release digest with the installed one. It returns a release notes link and an `available` flag. Repeat `install` to update. Rollback requires a previous **different** build and turns off automatic updates for the channel. It checks the earlier file before switching. Stable and master use the same commands.

```sh
python3 engine.py install pinned --source stable --version 2026.12.12
python3 engine.py custom "$HOME/.local/bin/yt-dlp"
python3 main.py add 'https://example.org/clip.mp4' --options '{"engine":"pinned"}'
```

Use an actual release tag for the selected source. Installing a pin requires a build with embedded channel metadata. Custom registration checks the absolute path and execute permission. It never downloads, hashes or replaces that executable.

## Optional automatic updates

```sh
python3 engine.py auto nightly on
python3 extras.py timer install
python3 engine.py auto nightly off
```

Enable updates only for installed channels you want to follow. The shared user timer also processes scheduled recordings and subscriptions. Its `engine.py update-all` step checks enabled channels at most once per 24 hours, including failed attempts. You can invoke `check` and `install` manually at any time. To stop **all** scheduled work use `python3 extras.py timer remove`.

## Integrity and storage

Managed engines use the [official yt-dlp Unix zip executable](https://github.com/yt-dlp/yt-dlp#release-files). For checks and installs, the updater downloads `SHA2-256SUMS` and its detached signature over HTTPS. GnuPG’s `gpgv` verifies the signature against the [yt-dlp public key](https://github.com/yt-dlp/yt-dlp/blob/master/public.key) bundled in `engine.py` (fingerprint `AC0C BBE6 848D 6A87 3464 AF4E 57CF 6593 3B5A 7581`). Missing verification tools, invalid signatures and unknown signing keys stop the update. Key rotation requires a reviewed plugin update. An independent digest can be supplied with `--sha256` followed by 64 lowercase hexadecimal characters. The extra digest cannot override a failed signature check. Reinstall managed builds created before signature verification to use them again, or select the system engine.

The installer verifies the digest and reads the version and channel from the archive before atomically changing the channel pointer. Each managed engine is verified again on resolution. Changing channels retains previous files so an existing job can keep using its selected executable. Only one previous build per channel is exposed for rollback. Unreferenced verified builds older than seven days are pruned during subsequent installs. Managed files live under `${XDG_STATE_HOME:-$HOME/.local/state}/madn.ytdlp/engines/`. The system package and registered custom executable stay untouched.
