pragma ComponentBehavior: Bound
import QtQuick
import Quickshell.Io
import qs.Commons as Commons

// Controller for the Spotify import (Exportify file → YouTube Music matches →
// queue). Not visual: the panel owns one instance; SpotifyCard shows its phases
// under the composer and ReviewPage shows its tracks. No request is ever made
// to Spotify: a link only opens the Exportify instructions, and the import is
// always a file the user pointed at with "Use this file".
//
// INTERFACE
//   in   catalog               the panel's Translations
//        options: object       the composer's current options (audio_format, dest, sign-in keys)
//        home: string          $HOME
//        defaultDest: string   the default download folder, used when options.dest is empty
//                              (optional: the folder reported by the export listing stands in)
//        folders: [string]     extra absolute folders to scan for exports besides the download
//                              folder (the panel keeps them in the plugin settings)
//        ready: bool           false while an option is invalid: nothing is queued
//   out  phase: string         "" (idle) | "intro" | "found" | "matching" | "confirm"
//        source: string        what start() was given: a Spotify link or a .csv path
//        shown: bool           the card is on screen (set through present()); nothing is listed
//                              or watched while it is false
//        watching: bool        the download folder is being watched for a new export
//        watchFolder: string   the folder being watched, for "Watching ~/Downloads"
//        watchNote: string     why watching ended without a file ("" otherwise)
//        candidates: [file]    exports found, newest first; file = {path, name, folder, tracks: int,
//                              modified: epoch seconds}
//        now: int              epoch seconds of the last listing, for "saved 8 seconds ago"
//        selectedFile: string  path of the file that "Use this file" would import ("" = none)
//        searchAvailable: bool YouTube Music search (python-ytmusicapi) is installed
//        matchDone, matchTotal: int        progress of a running match
//        matching: bool        a match is running (also "Search again" from the review page)
//        queueing: bool        downloads are being handed to the queue
//        playlistName: string              name of the imported playlist
//        trackCount, matchedCount, reviewCount, missingCount, unsearchedCount: int
//                              counts of the imported playlist, in rows: matchedCount = rows with a
//                              match, reviewCount = uncertain matches, missingCount = searched and not
//                              found, unsearchedCount = not searched or the search failed (the last
//                              three are listed on the review page)
//        downloadCount: int    what "Download n tracks" would queue: the distinct matches (a track
//                              that repeats in the playlist is downloaded once)
//        chosenCount: int      distinct matches chosen on the review page and not queued yet
//        sessions: [object]    earlier imports, newest first, after listSessions() = {id, name,
//                              count, matched}
//        exported: object|null the match list written by the last exportList() = {path, rows, skipped}
//        destination: string   the folder the tracks are saved to (<dest>/<playlist name>)
//        needsAuthConfirm: bool the options carry sign-in or network settings (browser, cookies, proxy,
//                              headers): queueing needs authConfirmed first
//        authConfirmed: bool   the user agreed to queue with those options (assign true from the
//                              explicit confirm control only)
//        session: object|null  the backend session of the current or last import = {id, name}; it
//                              stays after queueing so the review page can still open
//        tracks: [track]       every track of the session; track = {index, title, artist, duration:
//                              seconds, outcome: "matched" | "uncertain" | "missing" | "error" | "none",
//                              score: 0..1, selected: candidate id or "", chosen: candidate id or "",
//                              corrected: bool (the match is the user's own choice, also from an earlier
//                              import), skipped: bool, queued: bool, spotifyId, error, candidates: [{id, title,
//                              artist, duration, score: 0..1, url}]}
//        reviewTracks: [track] the tracks that still need a decision
//        busy: bool            a helper process is running
//        working: bool         an import, match, selection or queueing is running (controls that
//                              would start another one are disabled meanwhile)
//   fn   present(bool)         the card tells whether it is on screen
//        start(linkOrPath)     begin: a link → "intro"; a .csv path → "found" with that file selected
//        openExportify()       open https://exportify.app/ in the browser and watch → "found"
//        showFiles()           "I already have the file": → "found" without opening the browser
//        stopWatching()
//        selectFile(path)      make a listed candidate the selected file
//        pickFile(path)        select a file typed by the user ("~" allowed) and remember its folder
//        addFolder(path)       remember a folder typed by the user and list the exports in it
//        useFile(path)         the user's consent that the playlist is theirs and that its tracks are
//                              searched on YouTube Music: import the file and match it → "matching" →
//                              "confirm"
//        listSessions()        read the earlier imports into `sessions` (local, no network)
//        openSession(id)       reopen an earlier import as it was saved → "confirm"; nothing is searched
//        cancel()              stop watching/matching and drop an import that was not confirmed →
//                              ""; the session of an import that was already queued stays
//        stopWork()            stop a running match or queueing without leaving the phase
//        confirm()             queue the matched tracks → "" and queued(added, reviewCount)
//        choose(index, candidateId)   review: use that candidate for track `index`
//        chooseLink(index, url)       review: use a pasted YouTube Music link
//        clearChoice(index)           review: drop the user's own choice for that track
//        skip(index)                  review: leave the track out (again: put it back)
//        listen(index, candidateId)   review: open the candidate in the browser
//        openTrack(index)             review: open the track on open.spotify.com
//        retryMissing()               search YouTube Music again for the tracks that were not found
//                                     or not searched
//        exportList(format, path)     review: write the match list ("csv" | "json" | "links") to a new
//                                     file → `exported`
//        queueChosen()                review: queue the chosen tracks → queued(added, reviewCount)
//   sig  queued(int added, int reviewCount)   downloads were queued; reviewCount tracks still need review
//        failure(string message)
//        foldersEdited(var folders)           the remembered folders changed; the panel saves them
Item {
  id: flow
  visible: false

  required property var catalog
  property var options: ({})
  property string home: ""
  property string defaultDest: ""
  property var folders: []
  property bool ready: true

  property string phase: ""
  property string source: ""
  property bool shown: false
  property bool watching: false
  property string watchFolder: ""
  property string watchNote: ""
  property var candidates: []
  property int now: 0
  property string selectedFile: ""
  property bool searchAvailable: true
  property int matchDone: 0
  property int matchTotal: 0
  property string playlistName: ""
  property int trackCount: 0
  property int matchedCount: 0
  property int reviewCount: 0
  property int missingCount: 0
  property int unsearchedCount: 0
  property int downloadCount: 0
  readonly property int chosenCount: new Set(tracks.filter(track => track.chosen && !track.skipped && !track.queued)
    .map(track => track.chosen)).size
  property var sessions: []
  property var exported: null
  readonly property bool needsAuthConfirm: !!(options?.browser || options?.cookies_file || options?.proxy
    || options?.referer || Object.keys(options?.headers || {}).length)
  property bool authConfirmed: false
  property var session: null
  property var tracks: []
  readonly property var reviewTracks: tracks.filter(track => !track.chosen && !track.skipped && !track.queued
    && ["uncertain", "missing", "error", "none"].includes(track.outcome))
  readonly property string destination: {
    const base = String(options?.dest || defaultDest || watchFolder || "").replace(/\/+$/, "")
    if (base.charAt(0) !== "/" || !session) return base
    const stem = String(playlistName).replace(/[\/\\$\x00-\x1f\x7f]/g, " ").replace(/^[.\s-]+/, "").trim().slice(0, 80)
    return stem ? base + "/" + stem : base
  }

  readonly property bool busy: transfer.running || queuer.running || scanner.running || settling || pending.length > 0
  readonly property bool working: (transfer.running && operation !== "status") || queuer.running || settling
    || queuePhase !== "" || pending.some(request => request.action !== "status")
  readonly property bool matching: operation === "match" || pending.some(request => request.action === "match")
  readonly property bool queueing: queuer.running || queuePhase !== ""

  signal queued(int added, int reviewCount)
  signal failure(string message)
  signal foldersEdited(var folders)

  // The session as the backend returned it: [{index, track, match}]. Changed in
  // place while results arrive; `tracks` is rebuilt from it by publish().
  property var rows: []
  property var picked: ({})    // row index → true: chosen on the review page
  property var omitted: ({})      // row index → true: skipped
  property var sent: ({})      // row index → true: handed to the download queue
  property bool anyQueued: false

  // One transfer request runs at a time. `token` names the running one, so
  // output that belongs to an earlier request is dropped.
  property var pending: []
  property var incoming: []
  property int token: 0
  property string operation: ""
  property bool settling: false
  property bool pipeline: false   // import → show → match → "confirm"
  property bool reopening: false  // show of an earlier import → "confirm"

  // Chunked toolbox.py preview → enqueue (at most 500 links per call).
  property var queueChunks: []
  property var queueIndices: []
  property var queueOptions: ({})
  property bool queueAllowAuth: false
  property bool queueCloses: false
  property string queuePhase: ""
  property string queueCurrentLinks: ""
  property string queueSignature: ""
  property int queueAdded: 0
  property int queueToken: 0

  // Exportify pickup. Nothing here runs unless the card is on screen in the
  // "found" phase: one listing when it appears, then one every two seconds
  // while `watching`, for at most ten minutes after the click.
  property double watchSince: 0   // epoch seconds of the click on "Open Exportify"
  property double watchUntil: 0   // epoch milliseconds; watching gives up here
  property var watchSeen: ({})    // new exports of the last poll: path → "modified:tracks"
  property bool autoPicked: false // the selected file was selected by a listing, not by the user
  property int scanToken: 0
  property bool plainScan: false  // the backend refused the remembered folders: list the download folder alone

  onFoldersChanged: plainScan = false
  onOptionsChanged: authConfirmed = false

  function expand(path) {
    const text = String(path || "").trim()
    return text === "~" || text.startsWith("~/") ? home + text.slice(1) : text
  }
  function names(list) {
    return Array.isArray(list) ? list.filter(name => typeof name === "string").join(", ") : ""
  }
  function outcomeOf(match) {
    return match && ["matched", "uncertain", "missing", "error"].includes(match.status) ? match.status : "none"
  }
  function videoId(value) {
    const id = String(value || "")
    return /^[A-Za-z0-9_-]{11}$/.test(id) ? id : ""
  }
  // Links are built here from a checked id; a link that came with the data is never opened or queued.
  function watchUrl(id) { return videoId(id) ? "https://music.youtube.com/watch?v=" + videoId(id) : "" }
  function selectedId(match) {
    if (!match || match.status !== "matched" || typeof match.selected !== "number" || !Array.isArray(match.candidates))
      return ""
    return videoId(match.candidates[match.selected]?.video_id)
  }
  function view(item) {
    const track = item.track || {}, match = item.match
    const chosen = selectedId(match)
    return {
      index: item.index, title: String(track.title || ""), artist: names(track.artists),
      duration: Math.max(0, Math.round(Number(track.duration_ms || 0) / 1000)),
      outcome: outcomeOf(match), score: Math.max(0, Math.min(1, Number(match?.confidence) || 0)),
      selected: chosen, chosen: picked[item.index] ? chosen : "", corrected: chosen !== "" && match.corrected === true,
      skipped: !!omitted[item.index], queued: !!sent[item.index],
      spotifyId: /^[A-Za-z0-9]{22}$/.test(String(track.spotify_id || "")) ? String(track.spotify_id) : "",
      error: match?.status === "error" ? String(match.error || "").slice(0, 400) : "",
      candidates: (Array.isArray(match?.candidates) ? match.candidates.slice(0, 3) : []).map(candidate => ({
        id: videoId(candidate?.video_id), title: String(candidate?.title || candidate?.video_id || ""),
        artist: names(candidate?.artists), duration: Math.max(0, Number(candidate?.duration_s) || 0),
        score: Math.max(0, Math.min(1, Number(candidate?.score) || 0)), url: watchUrl(candidate?.video_id)}))
    }
  }
  function publish() {
    const list = rows.map(item => view(item))
    // A failed or missing search is not "not found": those rows are counted apart.
    let matched = 0, review = 0, missing = 0, unsearched = 0
    const distinct = new Set()
    for (const track of list) {
      if (track.skipped || track.queued) continue
      if (track.selected) { matched += 1; distinct.add(track.selected) }
      else if (track.outcome === "uncertain") review += 1
      else if (track.outcome === "missing") missing += 1
      else unsearched += 1
    }
    tracks = list
    trackCount = list.length
    matchedCount = matched
    reviewCount = review
    missingCount = missing
    unsearchedCount = unsearched
    downloadCount = distinct.size
  }
  function dropSession() {
    rows = []
    picked = ({})
    omitted = ({})
    sent = ({})
    anyQueued = false
    session = null
    playlistName = ""
    exported = null
    publish()
  }

  function present(on) {
    shown = !!on
    if (!shown || phase === "") return
    if (!transfer.running && !pending.length) queue({action: "status", sessions: false})
    if (phase === "found") { watchExpired(); scanExports() }
  }
  function start(linkOrPath) {
    cancel()
    source = String(linkOrPath || "").trim()
    if (source === "") return
    if (/\.csv$/i.test(source) && /^(?:\/|~\/)/.test(source)) {
      selectedFile = expand(source)
      phase = "found"
    } else phase = "intro"
    if (shown) present(true)
  }
  function openExportify() {
    Qt.openUrlExternally("https://exportify.app/")
    watchSince = Math.floor(Date.now() / 1000)
    watchUntil = Date.now() + 600000
    watchSeen = ({})
    watchNote = ""
    if (selectedFile === "") autoPicked = true
    watching = true
    phase = "found"
    scanExports()
  }
  function showFiles() {
    if (phase !== "intro") return
    if (selectedFile === "") autoPicked = true
    phase = "found"
    scanExports()
  }
  function stopWatching() {
    watching = false
    watchSeen = ({})
    watchNote = ""
    scanExports()
  }
  // Ends the watch once the ten minutes are over. True when it ended.
  function watchExpired() {
    if (!watching || Date.now() <= watchUntil) return false
    watching = false
    watchSeen = ({})
    if (!candidates.some(file => file.modified >= watchSince)) watchNote = catalog.t("spotify.exportifyTimeout")
    return true
  }
  function watchTick() {
    watchExpired()
    scanExports()
  }
  function usableFolder(path) {
    const text = String(path || "")
    // The same shape the backend accepts: one folder it refuses would fail the whole listing.
    return text.charAt(0) === "/" && text.length <= 4096 && text === text.trim() && !/[\x00-\x1f\x7f]/.test(text)
      && !text.split("/").includes("..")
  }
  // One listing of the download folder and the remembered folders: the
  // playlist exports of the last thirty days. Listing reads; it imports nothing.
  function scanExports() {
    if (scanner.running || !shown || phase !== "found") return
    watchExpired()
    scanToken += 1
    scanner.token = scanToken
    scanner.output = ""
    scanner.gotOutput = false
    scanner.exited = false
    const extra = plainScan ? [] : folders.filter(usableFolder).slice(-4)
    scanner.extras = extra.length
    const request = {action: "exports", since: Math.floor(Date.now() / 1000) - 2592000, folders: extra, panel: true}
    scanner.payload = JSON.stringify(request)
    scanner.stdinEnabled = true
    scanner.running = true
  }
  function scanned(finished) {
    if (finished !== scanToken || !scanner.exited || !scanner.gotOutput) return
    const raw = scanner.output
    scanner.output = ""
    scanner.gotOutput = false
    if (!shown || phase !== "found") return
    let data = null
    if (raw.length > 0 && raw.length < 65536) {
      try { data = JSON.parse(raw) }
      catch (e) { data = null }
    }
    if (data && data.event === "error") {
      if (scanner.extras === 0) return
      // A remembered folder that is gone (an unplugged drive) is forgotten, then the rest is listed.
      // The message is cut at 400 characters, so a long path arrives as its beginning.
      const message = String(data.error || "")
      const gone = /^Not an existing folder: (.+)$/.exec(message)
      const lost = gone ? folders.filter(folder => folder === gone[1] || (message.length >= 400 && folder.startsWith(gone[1]))) : []
      if (lost.length === 1) foldersEdited(folders.filter(folder => folder !== lost[0]))
      // Refused for any other reason: the download folder is still listed, without the remembered ones.
      else plainScan = true
      Qt.callLater(flow.scanExports)
      return
    }
    if (!data || data.event !== "done" || !Array.isArray(data.exports)) return
    const found = []
    for (const item of data.exports.slice(0, 5)) {
      const path = String(item?.path || ""), name = String(item?.name || ""), folder = String(item?.folder || "")
      if (path.charAt(0) !== "/" || path.length > 4096 || name === "" || name.length > 255
          || name.includes("/") || path !== folder + "/" + name) continue
      found.push({path: path, name: name, folder: folder, modified: Number(item.modified) || 0, tracks: Number(item.tracks) || 0})
    }
    if (typeof data.folder === "string" && data.folder.charAt(0) === "/" && data.folder.length <= 4096) watchFolder = data.folder
    now = Math.floor(Date.now() / 1000)
    watchExpired()
    let listed = found
    if (watching) {
      // An export that appeared after the click is shown once two polls in a
      // row saw it unchanged: the browser has finished writing it.
      const seen = {}
      listed = []
      for (const file of found) {
        if (file.modified >= watchSince) {
          const mark = file.modified + ":" + file.tracks
          seen[file.path] = mark
          if (watchSeen[file.path] !== mark) continue
        }
        listed.push(file)
      }
      watchSeen = seen
      const fresh = listed.filter(file => file.modified >= watchSince)
      if (fresh.length && (selectedFile === "" || autoPicked)) {
        selectedFile = fresh[0].path
        autoPicked = true
      }
    } else if (listed.length && selectedFile === "" && autoPicked) {
      selectedFile = listed[0].path
    }
    candidates = listed
  }
  // Selecting is not importing: only useFile() sends a file to the backend.
  function selectFile(path) {
    const file = String(path || "")
    if (!candidates.some(item => item.path === file)) return
    selectedFile = file
    autoPicked = false
  }
  function remember(folder) {
    if (!usableFolder(folder)) return
    // Newest last, and no more than one listing looks at: a folder picked again moves to the end.
    const next = folders.filter(item => item !== folder).concat([folder]).slice(-4)
    if (next.length === folders.length && next.every((item, at) => item === folders[at])) return
    foldersEdited(next)
  }
  function pickFile(path) {
    const file = expand(path)
    if (!usableFolder(file) || !/\.(?:csv|json)$/i.test(file)) return
    selectedFile = file
    autoPicked = false
    remember(file.slice(0, file.lastIndexOf("/")) || "/")
    Qt.callLater(flow.scanExports)
  }
  function addFolder(path) {
    const folder = expand(path).replace(/(.)\/+$/, "$1")
    if (!usableFolder(folder)) return
    remember(folder)
    Qt.callLater(flow.scanExports)
  }
  // Earlier imports are read on request only: listing them reads every saved playlist.
  function listSessions() {
    if (working || pending.length) return
    queue({action: "status", sessions: true})
  }
  // Shows a saved import again. It was imported with the user's consent then; nothing is searched now.
  function openSession(id) {
    const name = String(id || "")
    if (working || phase !== "found" || !/^[0-9a-f]{16}$/.test(name)) return
    watching = false
    watchSeen = ({})
    watchNote = ""
    dropSession()
    reopening = true
    queue({action: "show", session: name})
  }
  // The one place that tells the backend the playlist is the user's own. It is
  // called from the "Use this file" button only.
  function useFile(path) {
    const file = String(path || selectedFile)
    if (working || phase !== "found" || !usableFolder(file)) return
    if (!searchAvailable) { fail(catalog.t("spotify.searchMissing")); return }
    watching = false
    watchSeen = ({})
    watchNote = ""
    selectedFile = file
    dropSession()
    matchDone = 0
    matchTotal = 0
    pipeline = true
    phase = "matching"
    queue({action: "import", source: {kind: "file", value: file}, own: true})
  }
  function stopWork() {
    if (!transfer.running && !queuer.running && !pending.length) return
    pending = []
    pipeline = false
    reopening = false
    if (transfer.running) {
      transfer.ended = true
      transfer.running = false
    }
    resetQueueState()
    if (queuer.running) queuer.running = false
    publish()
  }
  function cancel() {
    stopWork()
    watching = false
    watchSeen = ({})
    watchNote = ""
    autoPicked = false
    authConfirmed = false
    candidates = []
    sessions = []
    selectedFile = ""
    source = ""
    matchDone = 0
    matchTotal = 0
    phase = ""
    if (!anyQueued) dropSession()
  }

  function readyItems(only) {
    const items = []
    for (const item of rows) {
      if (omitted[item.index] || sent[item.index] || (only && !picked[item.index])) continue
      const url = watchUrl(selectedId(item.match))
      if (url !== "") items.push({index: item.index, url: url})
    }
    return items
  }
  function confirm() {
    if (phase !== "confirm") return
    beginQueue(readyItems(false), true)
  }
  function queueChosen() {
    beginQueue(readyItems(true), false)
  }
  function choose(index, candidateId) {
    const candidates = rows[index]?.match?.candidates
    const at = Array.isArray(candidates) && videoId(candidateId)
      ? candidates.findIndex(candidate => candidate?.video_id === candidateId) : -1
    if (at < 0) return
    select(index, at)
  }
  function chooseLink(index, url) {
    const link = String(url || "").trim()
    if (link === "" || link.length > 2048) return
    select(index, {link: link})
  }
  function select(index, choice) {
    if (working || !session || !rows[index]) return
    queue({action: "select", session: session.id, index: index, choice: choice})
  }
  function clearChoice(index) {
    if (!selectedId(rows[index]?.match) || rows[index].match.corrected !== true || sent[index]) return
    select(index, null)
  }
  function skip(index) {
    if (!rows[index] || sent[index]) return
    const next = Object.assign({}, omitted)
    if (next[index]) delete next[index]
    else next[index] = true
    omitted = next
    publish()
  }
  function listen(index, candidateId) {
    const candidates = rows[index]?.match?.candidates
    if (!Array.isArray(candidates) || !candidates.some(candidate => candidate?.video_id === candidateId)) return
    const url = watchUrl(candidateId)
    if (url !== "") Qt.openUrlExternally(url)
  }
  function openTrack(index) {
    const id = String(rows[index]?.track?.spotify_id || "")
    if (/^[A-Za-z0-9]{22}$/.test(id)) Qt.openUrlExternally("https://open.spotify.com/track/" + id)
  }
  function retryMissing() {
    if (working || !session || !searchAvailable) return
    matchDone = 0
    matchTotal = 0
    queue({action: "match", session: session.id, network: true, retry: true})
  }
  function exportList(format, path) {
    const dest = expand(path)
    if (working || !session || !["csv", "json", "links"].includes(format) || !usableFolder(dest)) return
    exported = null
    queue({action: "export", session: session.id, format: format, dest: dest})
  }

  function queue(request) {
    if (pending.length >= 8) { fail(catalog.t("spotify.working")); return }
    pending = pending.concat([request])
    pump()
  }
  function pump() {
    if (transfer.running || settling || !pending.length) return
    const next = pending[0]
    pending = pending.slice(1)
    token += 1
    operation = next.action
    next.panel = true
    incoming = []
    transfer.token = token
    transfer.ended = false
    transfer.payload = JSON.stringify(next)
    transfer.stdinEnabled = true
    transfer.running = true
  }
  function fail(message) {
    failure(String(message || catalog.t("spotify.invalid")).slice(0, 600))
  }
  // A request of the import pipeline failed: back to where the user can act.
  function fallBack() {
    pending = []
    if (reopening) {
      reopening = false
      dropSession()
      return
    }
    if (!pipeline) { publish(); return }
    pipeline = false
    if (operation === "match" && rows.length) {
      publish()
      phase = "confirm"
    } else {
      dropSession()
      if (phase === "matching") phase = "found"
    }
  }
  function apply(index, match) {
    const item = rows[index]
    if (item) item.match = match && typeof match === "object" ? match : null
  }
  function handle(line) {
    if (transfer.token !== token || transfer.ended) return
    let data
    try { data = JSON.parse(line) }
    catch (e) { return }
    if (!data || typeof data !== "object") return
    if (data.event === "rows") {
      if (operation !== "show" || !Array.isArray(data.rows) || data.rows.length > 100
          || incoming.length + data.rows.length > 10000) {
        transfer.ended = true
        transfer.running = false
        fallBack()
        fail("")
        return
      }
      for (const row of data.rows) incoming.push(row)
    } else if (data.event === "progress") {
      matchDone = Number(data.done) || 0
      matchTotal = Number(data.total) || 0
    } else if (data.event === "match") {
      if (operation === "match") apply(data.index, data.match)
    } else if (data.event === "error" || data.event === "cancelled") {
      transfer.ended = true
      fallBack()
      if (data.event === "error") fail(data.error)
    } else if (data.event === "done") {
      transfer.ended = true
      finish(data)
    }
  }
  function finish(data) {
    if (operation === "status") {
      searchAvailable = data.ytmusicapi === true
      if (Array.isArray(data.sessions)) {
        const list = []
        for (const item of data.sessions.slice(0, 6)) {
          const id = String(item?.id || "")
          if (/^[0-9a-f]{16}$/.test(id))
            list.push({id: id, name: String(item.name || id).slice(0, 200), count: Number(item.count) || 0,
              matched: Number(item.matched) || 0})
        }
        sessions = list
      }
    } else if (operation === "import") {
      const id = String(data.session || "")
      if (!/^[0-9a-f]{16}$/.test(id)) { fallBack(); fail(""); return }
      queue({action: "show", session: id})
      queue({action: "match", session: id, network: true})
    } else if (operation === "show") {
      if (data.count !== incoming.length) { fallBack(); fail(""); return }
      rows = incoming.map((row, index) => ({index: index, track: row?.track || {}, match: row?.match || null}))
      picked = ({})
      omitted = ({})
      sent = ({})
      anyQueued = false
      session = {id: String(data.session || ""), name: String(data.name || "").slice(0, 200)}
      playlistName = session.name
      publish()
      if (reopening) {
        reopening = false
        phase = "confirm"
      }
    } else if (operation === "match") {
      publish()
      if (pipeline) {
        pipeline = false
        phase = "confirm"
      }
      // A search that could not be made is said so; those tracks are not "not found".
      const failed = tracks.filter(track => !track.skipped && !track.queued && track.outcome === "error").length
      if (failed === 1) fail(catalog.t("spotify.searchFailedOne"))
      else if (failed > 1) fail(catalog.t("spotify.searchFailed").arg(Commons.I18n.formatNumber(failed)))
    } else if (operation === "export") {
      exported = {path: String(data.path || "").slice(0, 4096), rows: Number(data.rows) || 0,
        skipped: Number(data.skipped) || 0}
    } else if (operation === "select") {
      // The correction is stored per track, so repeats of that track follow it.
      const indices = Array.isArray(data.indices) ? data.indices : [data.index]
      const next = Object.assign({}, picked)
      for (const index of indices) {
        apply(index, data.match)
        if (selectedId(data.match) && data.match.corrected === true) next[index] = true
        else delete next[index]
      }
      picked = next
      publish()
    }
  }
  function settle(finished) {
    if (finished === token && !transfer.ended) {
      // No final line: the helper failed. Report it once and stay idle;
      // nothing is retried without the user asking.
      fallBack()
      fail("")
    }
    incoming = []
    settling = false
    operation = ""
    pump()
  }

  function resetQueueState() {
    queueChunks = []
    queueIndices = []
    queuePhase = ""
    queueCurrentLinks = ""
    queueSignature = ""
    queueAdded = 0
    queueAllowAuth = false
    queueCloses = false
    queueOptions = ({})
  }
  // Sign-in and network options go along only after the explicit confirmation.
  function beginQueue(items, closes) {
    if (working || !ready || !items.length) return
    if (needsAuthConfirm && !authConfirmed) return
    const links = []
    for (const item of items) if (!links.includes(item.url)) links.push(item.url)
    const chunks = []
    for (let at = 0; at < links.length; at += 500) chunks.push(links.slice(at, at + 500))
    const values = Object.assign({}, options || {}, {mode: "audio"})
    if (destination.charAt(0) === "/") values.dest = destination
    queueChunks = chunks
    queueIndices = items.map(item => item.index)
    queueAllowAuth = needsAuthConfirm && authConfirmed
    queueCloses = !!closes
    queueOptions = values
    queueAdded = 0
    queueSignature = ""
    queueCurrentLinks = ""
    queuePhase = "preview"
    pumpQueue()
  }
  function pumpQueue() {
    if (queuer.running || queuePhase === "") return
    if (queueChunks.length === 0) { finishQueue(); return }
    queueToken += 1
    queuer.token = queueToken
    queuer.output = ""
    queuer.gotOutput = false
    queuer.exited = false
    queuer.settled = false
    if (queuePhase === "preview") {
      queueCurrentLinks = queueChunks[0].join("\n")
      const payload = {action: "preview", file: "", links: queueCurrentLinks, options: queueOptions, minimum: 0,
        allowAuth: queueAllowAuth, duplicates: false}
      queuer.operation = "preview"
      queuer.payload = JSON.stringify(payload)
    } else {
      const payload = {action: "enqueue", file: "", links: queueCurrentLinks, options: queueOptions, minimum: 0,
        allowAuth: queueAllowAuth, duplicates: false, signature: queueSignature}
      queuer.operation = "enqueue"
      queuer.payload = JSON.stringify(payload)
    }
    queuer.stdinEnabled = true
    queuer.running = true
  }
  function settleQueue(finished) {
    if (finished !== queueToken || queuer.settled) return
    queuer.settled = true
    const op = queuer.operation
    const raw = queuer.gotOutput ? queuer.output : ""
    queuer.operation = ""
    queuer.output = ""
    if (queuePhase === "") return   // stopped meanwhile
    let data = null
    if (raw !== "" && raw.length < 2097152) {
      try { data = JSON.parse(raw) }
      catch (e) { data = null }
    }
    if (!data || typeof data !== "object" || data.error) {
      resetQueueState()
      failure(String(data?.error || catalog.t("spotify.queueInvalid")).slice(0, 600))
      return
    }
    if (op === "preview" && Number(data.accepted) > 0 && data.signature) {
      // Only what was previewed is queued: the signature ties the two calls together.
      queueSignature = String(data.signature)
      queuePhase = "enqueue"
    } else {
      if (op === "enqueue") queueAdded += Number(data.accepted) || 0
      queueChunks = queueChunks.slice(1)
      queueCurrentLinks = ""
      queueSignature = ""
      queuePhase = "preview"
    }
    pumpQueue()
  }
  function finishQueue() {
    const added = queueAdded, closes = queueCloses
    const next = Object.assign({}, sent), chosen = Object.assign({}, picked)
    for (const index of queueIndices) {
      next[index] = true
      delete chosen[index]
    }
    resetQueueState()
    sent = next
    picked = chosen
    anyQueued = true
    authConfirmed = false
    publish()
    if (closes) {
      watching = false
      candidates = []
      selectedFile = ""
      source = ""
      phase = ""
    }
    if (added === 0 && reviewTracks.length === 0) failure(catalog.t("spotify.nothingNew"))
    queued(added, reviewTracks.length)
  }

  Component.onDestruction: {
    transfer.running = false
    queuer.running = false
    scanner.running = false
  }

  Timer {
    interval: 2000
    repeat: true
    running: flow.watching && flow.shown && flow.phase === "found"
    onTriggered: flow.watchTick()
  }

  Process {
    id: transfer
    property string payload
    property int token
    property bool ended
    command: ["python3", decodeURIComponent(String(Qt.resolvedUrl("../transfer.py")).replace(/^file:\/\//, ""))]
    onStarted: { write(payload); payload = ""; stdinEnabled = false }
    stdout: SplitParser { onRead: line => flow.handle(line) }
    onExited: {
      // Let output that is still queued behind the exit arrive first.
      flow.settling = true
      const finished = transfer.token
      Qt.callLater(() => flow.settle(finished))
    }
  }

  Process {
    id: queuer
    property string payload
    property string operation
    property string output
    property int token
    property bool gotOutput
    property bool exited
    property bool settled
    command: ["python3", decodeURIComponent(String(Qt.resolvedUrl("../toolbox.py")).replace(/^file:\/\//, ""))]
    onStarted: { write(payload); payload = ""; stdinEnabled = false }
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: {
        if (queuer.token !== flow.queueToken) return
        queuer.output = text
        queuer.gotOutput = true
        if (queuer.exited) {
          const finished = queuer.token
          Qt.callLater(() => flow.settleQueue(finished))
        }
      }
    }
    onExited: {
      queuer.exited = true
      const finished = queuer.token
      Qt.callLater(() => flow.settleQueue(finished))
    }
  }

  // Lists playlist CSV exports in the download folder and the remembered
  // folders; one short run per listing.
  Process {
    id: scanner
    property string payload
    property string output
    property int token
    property int extras   // remembered folders named in the request
    property bool gotOutput
    property bool exited
    command: ["python3", decodeURIComponent(String(Qt.resolvedUrl("../transfer.py")).replace(/^file:\/\//, ""))]
    onStarted: { write(payload); payload = ""; stdinEnabled = false }
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: {
        scanner.output = text
        scanner.gotOutput = true
        const finished = scanner.token
        Qt.callLater(() => flow.scanned(finished))
      }
    }
    onExited: {
      scanner.exited = true
      const finished = scanner.token
      Qt.callLater(() => flow.scanned(finished))
    }
  }
}
