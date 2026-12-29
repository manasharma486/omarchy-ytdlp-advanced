# Bulk downloads and history

In the panel, paste several links at once into the link field, or type the path of a `.txt` file of links. A card lists the links, marks duplicates and invalid lines, shows the free space, and the Download button queues the new ones. Signed-in or custom network options must be confirmed in the card before anything is previewed or queued.

Run from the plugin directory. Put one HTTP or HTTPS URL on each line in a UTF-8 text file. Blank lines and lines beginning with `#` are ignored. A batch accepts up to 500 links and 1 MiB of text.

```sh
python3 batch.py import links.txt --dry-run
python3 batch.py import links.txt --options '{"mode":"audio","audio_format":"opus"}' --min-free-mib 2048
printf '%s\n' 'https://example.org/clip.mp4' | python3 batch.py import - --dry-run
python3 batch.py disk ~/Downloads
python3 batch.py search 'documentary' --status completed
python3 batch.py watch --interval 2 --count 10
```

The import validates every URL and the shared [download options](DOWNLOAD.md) locally before adding anything. Dry runs skip all additions. They report available space, accepted count and duplicate line numbers. The free-space threshold checks current capacity on the destination filesystem before import. It cannot predict remote media sizes or reserve space.

The importer compares exact URLs and JSON options against the batch, active or paused jobs and retained successful history. Object key order is ignored. Failed and cancelled jobs can be tried again. Use `--duplicates` to allow repeated entries. The queue admits up to 500 pending jobs, including paused and running jobs. Accepted entries are added in one transaction. If the entire selection cannot fit, no entries are added. Wait for existing jobs to finish, cancel pending jobs, or submit fewer links. Simultaneous imports can share the same initial history snapshot.

Search matches title, path, job ID or URL in retained history, ignoring case. Results omit source URLs and authentication options. Use `--status failed` or `--status cancelled` to narrow the results.

Watch sums speed samples reported by running jobs and displays the latest 40 samples relative to their peak. These numbers may omit external transfers that do not report progress. Leave out `--count` to continue until Ctrl+C. All queue reads use the regular queue API, which can restart a worker for existing unfinished jobs.
