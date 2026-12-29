# Remembered sites and statistics

Paste a link, select the media and transfer settings you want, then open Settings (the gear in the panel header) → **Remembered sites** and choose **Remember current settings for** the displayed host. The panel will apply these options when you paste another link from that exact host. Subdomains are separate. The host name ignores case, port and a trailing dot. Only HTTP(S) addresses with plain ASCII host names participate. Use the ASCII form of international domain names. Remove the site entry there to stop applying it; **Apply now** applies a remembered site to the current options by hand.

A website preset is a snapshot of media, subtitle and transfer settings. The application never adds login details, browser choices, headers, proxies, file paths, engine selections, automatic actions or playlist settings from website rules. Your independent base settings still apply. The browser companion, batch importer and scheduled jobs do not use the panel's website rules.

## Portable settings

In Settings → **Statistics & backup**, enter an absolute path ending in .json. Export creates a new private file containing named presets and site rules. It strips non-portable fields, skips empty presets and reports the number omitted. Site names and preset names remain visible in the file. Check these before sharing it. The backup excludes account data, schedules, history, engines and desktop settings.

Preview an import, then confirm to add new entries. Existing names and hosts win. Import checks the file against the preview fingerprint before saving. Invalid or unsafe fields reject the whole import. Limits are 512 KiB per file, 128 site rules and 128 named presets. Reduce the number of saved entries if a section exceeds that limit.

## Statistics

In Settings → **Statistics & backup**, choose the past 7, 30 or 90 days. The chart counts completions by local finish date, including today. The report covers the most recent 200 finished queue jobs. It excludes active downloads. Success rate divides completed jobs by successes plus failures. Duration averages completed attempts with known start times. File size uses the history page's calculation over retained outputs, counting each path once. Moved or deleted files may be absent. Clearing queue history removes its data from this report.

## Terminal commands

Run from the installed plugin directory.

~~~sh
python3 preferences.py sites
python3 preferences.py set example.org '{"mode":"audio","audio_format":"opus"}'
python3 preferences.py forget example.org
python3 preferences.py export "$HOME/download-presets.json"
python3 preferences.py preview "$HOME/download-presets.json"
python3 preferences.py import "$HOME/download-presets.json" --expected "$DIGEST"
python3 preferences.py report 30
~~~

Use the digest from the preview for the optional --expected argument. The panel reads the site list again each time Settings is opened.
