## v4.2.0 · Spotify Import and ZIP export

Use Tools to import your own playlist's track list, match the tracks against YouTube Music, correct candidates and export links, CSV or JSON. The optional online search needs ytmusicapi. Reading a Spotify link needs Spotify API credentials. Without them, **Open Exportify** opens the Exportify site in your browser and the panel picks up the CSV it saves from the top level of your download folder; exports from the last seven days are listed for import as well. Local imports work offline.

After a pasted Spotify link, an imported file or a picked-up export, the panel searches for the tracks and adds the confidently matched ones to the download queue with your current options. Uncertain and missing tracks wait for your review, and signed-in or custom network options must be confirmed before anything is queued. The metadata tool itself (`transfer.py`) reads and writes track lists and links only: it never downloads recordings and never queues anything.

ZIP export packages authorized local media and optional companion files while preserving the originals. Preview the contents before saving to a new path.

See the illustrated README for setup, privacy details and examples.
