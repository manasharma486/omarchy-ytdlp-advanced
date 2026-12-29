pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as Controls
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// Spotify Import: reads track metadata from the user's own playlist, finds
// matching YouTube Music songs, and hands matched links to the download queue
// via toolbox.py. Flagged rows stay available for review and manual selection.
// A playlist exported as CSV with Exportify is picked up from the download
// folder: transfer.py lists it, and the import is the ordinary file import.
ColumnLayout {
  id: root
  required property var catalog
  // Optional absolute folder used as fallback destination and export suggestion.
  property string folder: ""
  property var options: ({})

  signal failure(string message)
  signal queued(int added, int skipped, int reviewCount)
  signal reviewNeeded(string sessionName, int queuedCount, int reviewCount)

  spacing: Style.space(8)

  property bool own: false
  property bool network: true
  property bool fromFile: false
  property bool showMore: false
  property var status: null
  property string session: ""
  property string sessionName: ""
  // Source of truth for the review list: [{index, track, match}]. Changed in
  // place and never bound, so one result costs one model row, not a relayout.
  property var tracks: []
  property var slots: ({})
  property var counts: ({total: 0, matched: 0, uncertain: 0, missing: 0, error: 0, none: 0})
  property int readyCount: 0
  property string filter: "review"
  property int expanded: -1
  property string format: "csv"
  property string autoDest: ""
  property var exported: null

  // One transfer request runs at a time. `token` names the running one, so
  // output that belongs to an earlier request is dropped.
  property var pending: []
  property var incoming: []
  property int token: 0
  property string operation: ""
  property bool cancelling: false
  property bool settling: false
  property int done: 0
  property int total: 0
  property string notice: ""
  property string lastError: ""
  property string setupError: ""

  // Automatic pipeline state (import -> match -> preview -> enqueue).
  property bool autoPipeline: false
  property bool pendingStartUrl: false

  // Chunked toolbox.py preview -> enqueue state (max 500 URLs per call).
  property var pendingAuthUrls: []
  property var queueChunks: []
  property var queueOptions: ({})
  property bool queueAllowAuth: false
  property string queuePhase: ""
  property string queueCurrentLinks: ""
  property string queueSignature: ""
  property int queueAdded: 0
  property int queueSkipped: 0
  property int queueToken: 0

  // Exportify pickup. Nothing here runs unless the pane is visible, and the
  // download folder is listed only once when the pane opens and then every
  // two seconds while `watching`.
  property bool watching: false
  property double watchSince: 0   // epoch seconds of the click on "Open Exportify"
  property double watchUntil: 0   // epoch milliseconds; watching gives up here
  property var watchSeen: null    // newest export of the last poll; taken once it stops changing
  property var foundExport: null  // {path, name}: waiting for the ownership confirmation or for running work
  property string watchNote: ""
  property var recentExports: []
  property int scanToken: 0
  readonly property string watchText: {
    if (foundExport) return root.own ? root.catalog.t("spotify.exportifyQueued").arg(foundExport.name)
      : root.catalog.t("spotify.exportifyFound").arg(foundExport.name)
    return watching ? root.catalog.t("spotify.exportifyWatching") : watchNote
  }

  readonly property int reviewCount: counts.uncertain + counts.missing + counts.error
  readonly property bool busy: transfer.running || queuer.running || settling || pending.length > 0
  readonly property bool activeWork: (transfer.running && operation !== "status")
    || queuer.running || settling || queuePhase !== ""
    || pending.some(req => req.action !== "status")
  readonly property bool lengthy: transfer.running && (operation === "import" || operation === "match")
  readonly property bool queueing: queuer.running || queuePhase !== ""
  readonly property bool canSearch: network && !!status?.ytmusicapi
  readonly property bool hasCredentials: !status || status.credentials !== "none"
    || (clientId.text.trim() !== "" && clientSecret.text !== "")
  readonly property bool signedInOptions: !!(options?.browser || options?.cookies_file
    || options?.proxy || options?.referer || Object.keys(options?.headers || {}).length)
  readonly property string source: (fromFile ? file.text : link.text).trim()
  readonly property string stepText: {
    if (queueing) return root.catalog.t("spotify.stepQueueing")
    if (operation === "import") return root.catalog.t("spotify.stepImporting")
    if (operation === "match") return root.catalog.t("spotify.stepMatching")
    return root.catalog.t("spotify.working")
  }

  function startFromUrl(url) {
    if (activeWork) {
      lastError = root.catalog.t("spotify.working")
      return
    }
    const target = String(url || "").trim()
    // A link from the composer is its own request: it must not confirm an export that is waiting.
    watching = false
    watchSeen = null
    foundExport = null
    watchNote = ""
    fromFile = false
    link.text = target
    lastError = ""
    setupError = ""
    notice = ""
    exported = null
    pendingAuthUrls = []
    resetQueueState()
    own = true
    network = true
    if (target === "") return
    autoPipeline = true
    if (!status) {
      pendingStartUrl = true
      if (!transfer.running && !pending.some(req => req.action === "status"))
        queue({action: "status"})
      return
    }
    if (hasCredentials) {
      send({action: "import", source: {kind: "url", value: target}, own: true, network: true})
    } else {
      autoPipeline = false
      pendingStartUrl = false
      setupError = root.catalog.t("spotify.credentialsHint")
    }
  }

  function openExportify() {
    Qt.openUrlExternally("https://exportify.app/")
    watchSince = Math.floor(Date.now() / 1000)
    watchUntil = Date.now() + 600000
    watchSeen = null
    foundExport = null
    watchNote = ""
    watching = true
    scanExports()
  }
  function stopWatching() {
    watching = false
    watchSeen = null
    foundExport = null
    watchNote = ""
    scanExports()
  }
  // Ends the watch, or drops an export still waiting for its confirmation,
  // once the ten minutes are over. True when something ended.
  function watchExpired() {
    if (Date.now() <= watchUntil || (!watching && !foundExport)) return false
    if (watching) watchNote = root.catalog.t("spotify.exportifyTimeout")
    watching = false
    watchSeen = null
    foundExport = null
    return true
  }
  function watchTick() {
    watchExpired()
    scanExports()
  }
  // One listing of the download folder: exports since the click while
  // watching, otherwise those of the last seven days.
  function scanExports() {
    if (scanner.running || !visible) return
    watchExpired()
    scanToken += 1
    scanner.token = scanToken
    scanner.watched = watching
    scanner.output = ""
    scanner.gotOutput = false
    scanner.exited = false
    const request = {action: "exports", since: watching ? watchSince : Math.floor(Date.now() / 1000) - 604800, panel: true}
    scanner.payload = JSON.stringify(request)
    scanner.stdinEnabled = true
    scanner.running = true
  }
  function scanned(finished) {
    if (finished !== scanToken || !scanner.exited || !scanner.gotOutput) return
    const raw = scanner.output
    scanner.output = ""
    scanner.gotOutput = false
    let data = null
    if (raw.length > 0 && raw.length < 65536) {
      try { data = JSON.parse(raw) }
      catch (e) { data = null }
    }
    const found = []
    for (const item of (data && data.event === "done" && Array.isArray(data.exports) ? data.exports.slice(0, 5) : [])) {
      const path = String(item?.path || ""), name = String(item?.name || "")
      if (path.charAt(0) !== "/" || path.length > 4096 || name === "" || name.length > 255
          || name.includes("/") || !path.endsWith("/" + name)) continue
      found.push({path: path, name: name, modified: Number(item.modified) || 0, tracks: Number(item.tracks) || 0})
    }
    if (watchExpired() || scanner.watched !== watching) {
      // Watching started, stopped or ran out while this listing ran: list again for the current mode.
      scanExports()
    } else if (!watching) {
      recentExports = found.slice(0, 3)
    } else if (found.length === 0) {
      watchSeen = null
    } else if (watchSeen && watchSeen.path === found[0].path && watchSeen.modified === found[0].modified
        && watchSeen.tracks === found[0].tracks) {
      // Seen twice and unchanged: the browser has finished writing it.
      watching = false
      watchSeen = null
      foundExport = found[0]
      watchUntil = Date.now() + 600000  // the found export waits this long for the confirmation
      takeExport()
    } else {
      watchSeen = found[0]
    }
  }
  // Imports the export found by watching as soon as the playlist is confirmed
  // as the user's own and no other request is running.
  function takeExport() {
    if (watchExpired()) { scanExports(); return }
    if (!foundExport || !own || busy) return
    const path = foundExport.path
    foundExport = null
    importExport(path)
  }
  // The same request, checks and automatic steps as the Import button.
  function importExport(path) {
    if (busy || !own || String(path).charAt(0) !== "/") return
    fromFile = true
    file.text = String(path)
    startPrimary()
  }
  onOwnChanged: takeExport()
  onBusyChanged: if (!busy && foundExport) Qt.callLater(root.takeExport)

  function showReview() {
    if (filter !== "review") {
      filter = "review"
    } else {
      expanded = -1
      rebuild()
    }
    for (const item of tracks) {
      if (needsReview(outcomeOf(item.match))) {
        expanded = item.index
        break
      }
    }
  }

  function clock(ms) {
    const seconds = Math.max(0, Math.round(Number(ms || 0) / 1000))
    return Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0")
  }
  function names(list) {
    return Array.isArray(list) ? list.filter(name => typeof name === "string").join(", ") : ""
  }
  function percent(value) { return Math.max(0, Math.min(100, Math.round(Number(value || 0) * 100))) }
  function outcomeOf(match) {
    return match && ["matched", "uncertain", "missing", "error"].includes(match.status) ? match.status : "none"
  }
  function needsReview(outcome) { return outcome === "uncertain" || outcome === "missing" || outcome === "error" }
  function outcomeText(outcome) {
    switch (outcome) {
    case "matched": return root.catalog.t("spotify.statusMatched")
    case "uncertain": return root.catalog.t("spotify.statusUncertain")
    case "missing": return root.catalog.t("spotify.statusMissing")
    case "error": return root.catalog.t("spotify.statusError")
    }
    return root.catalog.t("spotify.statusNone")
  }
  function outcomeColor(outcome) {
    if (outcome === "error" || outcome === "missing") return Commons.Color.urgent
    if (outcome === "uncertain") return Commons.Color.warning
    return Commons.Color.popups.text
  }
  function when(updated) {
    const date = typeof updated === "number" ? new Date(updated * 1000) : new Date(String(updated || ""))
    return isNaN(date.getTime()) ? "" : Qt.formatDateTime(date, "yyyy-MM-dd HH:mm")
  }
  function candidateUrl(item) {
    const match = item?.match
    if (!match || match.status !== "matched") return ""
    const sel = match.selected
    if (typeof sel !== "number" || sel < 0 || !Array.isArray(match.candidates)) return ""
    const url = String(match.candidates[sel]?.url || "")
    return playable(url) ? url : ""
  }
  function readyUrls() {
    const urls = []
    for (const item of tracks) {
      const url = candidateUrl(item)
      if (url !== "") urls.push(url)
    }
    return urls
  }
  function sanitizedOptions() {
    const opts = Object.assign({}, root.options || {})
    if (!opts.dest && root.folder) opts.dest = root.folder
    return opts
  }
  function record(item) {
    const track = item.track || {}
    return {row: item.index, title: String(track.title || ""), artists: names(track.artists),
      duration: clock(track.duration_ms), spotifyId: String(track.spotify_id || ""),
      outcome: outcomeOf(item.match), confidence: percent(item.match?.confidence), rev: 0}
  }
  function rebuild() {
    const records = [], map = {}
    const tally = {total: tracks.length, matched: 0, uncertain: 0, missing: 0, error: 0, none: 0}
    let ready = 0
    for (const item of tracks) {
      const outcome = outcomeOf(item.match)
      tally[outcome] += 1
      if (candidateUrl(item) !== "") ready += 1
      if (filter === "review" && !needsReview(outcome)) continue
      map[item.index] = records.length
      records.push(record(item))
    }
    slots = map
    counts = tally
    readyCount = ready
    rowsModel.clear()
    if (records.length) rowsModel.append(records)
  }
  function apply(index, match) {
    const item = tracks[index]
    if (!item) return
    const before = outcomeOf(item.match)
    const hadUrl = candidateUrl(item) !== ""
    item.match = match && typeof match === "object" ? match : null
    const after = outcomeOf(item.match)
    const hasUrl = candidateUrl(item) !== ""
    if (hadUrl !== hasUrl) readyCount = Math.max(0, readyCount + (hasUrl ? 1 : -1))
    if (before !== after) {
      const tally = Object.assign({}, counts)
      tally[before] -= 1
      tally[after] += 1
      counts = tally
    }
    const slot = slots[index]
    if (slot === undefined) return
    rowsModel.set(slot, {outcome: after, confidence: percent(item.match?.confidence), rev: rowsModel.get(slot).rev + 1})
  }
  function load(data) {
    const rows = Array.isArray(data.rows) ? data.rows : []
    if (session !== "" && session === data.session && rows.length === tracks.length) {
      // Same list again: refresh the rows that changed and keep the place.
      for (let index = 0; index < rows.length; index++) {
        const match = rows[index]?.match || null
        if (JSON.stringify(match) !== JSON.stringify(tracks[index].match)) apply(index, match)
      }
      return
    }
    session = String(data.session || "")
    sessionName = String(data.name || "")
    tracks = rows.map((row, index) => ({index: index, track: row?.track || {}, match: row?.match || null}))
    expanded = -1
    exported = null
    rebuild()
    suggest()
  }
  function suggest() {
    if (!session || folder.charAt(0) !== "/") return
    if (dest.text !== "" && dest.text !== autoDest) return
    const stem = sessionName.replace(/[\/\\\x00-\x1f]/g, " ").replace(/^[.\s]+/, "").trim().slice(0, 80) || "playlist"
    autoDest = folder.replace(/\/+$/, "") + "/" + stem + "." + ({csv: "csv", json: "json", links: "txt"})[format]
    dest.text = autoDest
  }
  onFormatChanged: suggest()
  onFilterChanged: { expanded = -1; rebuild() }
  onOptionsChanged: pendingAuthUrls = []

  function openTrack(id) {
    if (/^[A-Za-z0-9]{22}$/.test(id)) Qt.openUrlExternally("https://open.spotify.com/track/" + id)
  }
  function playable(url) {
    const text = String(url || "")
    return text.length < 256 && !/[\s"'<>\\]/.test(text)
      && (text.startsWith("https://music.youtube.com/watch?v=") || text.startsWith("https://www.youtube.com/watch?v="))
  }
  function openCandidate(url) { if (playable(url)) Qt.openUrlExternally(String(url)) }

  function startPrimary() {
    if (root.busy || !root.own || root.source === "") return
    if (root.fromFile ? root.source.charAt(0) !== "/" : !root.hasCredentials) return
    autoPipeline = true
    pendingAuthUrls = []
    pendingStartUrl = false
    resetQueueState()
    if (!root.fromFile) network = true
    send({action: "import", source: {kind: root.fromFile ? "file" : "url", value: root.source},
      own: root.own, network: root.fromFile ? root.network : true})
  }

  // A request from a control: clears the previous outcome, then queues.
  function send(request) {
    lastError = ""
    notice = ""
    exported = null
    if (request.action === "import" || request.action === "status") setupError = ""
    queue(request)
  }
  function queue(request) {
    if (pending.length >= 8) { fail(root.catalog.t("spotify.working")); return }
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
    cancelling = false
    done = 0
    total = 0
    const online = next.action === "import" && next.source.kind === "url"
    // Session-only credentials go straight from the fields into this one request.
    if (online && clientId.text.trim() !== "" && clientSecret.text !== "")
      next.credentials = {client_id: clientId.text.trim(), client_secret: clientSecret.text}
    transfer.token = token
    transfer.ended = false
    transfer.setup = online || next.action === "status"
    transfer.payload = JSON.stringify(next)
    if (online) { clientId.text = ""; clientSecret.text = "" }
    transfer.stdinEnabled = true
    transfer.running = true
  }
  function resetQueueState() {
    queueChunks = []
    queuePhase = ""
    queueCurrentLinks = ""
    queueSignature = ""
    queueAdded = 0
    queueSkipped = 0
    queueAllowAuth = false
    queueOptions = ({})
  }
  function beginQueue(urls, allowAuth) {
    const clean = (urls || []).filter(u => playable(u))
    if (clean.length === 0) {
      autoPipeline = false
      return
    }
    if (root.signedInOptions && !allowAuth) {
      pendingAuthUrls = clean
      autoPipeline = false
      if (reviewCount > 0) filter = "review"
      return
    }
    pendingAuthUrls = []
    lastError = ""
    const chunks = []
    for (let i = 0; i < clean.length; i += 500) chunks.push(clean.slice(i, i + 500))
    queueChunks = chunks
    queueAllowAuth = !!allowAuth
    queueOptions = sanitizedOptions()
    queueAdded = 0
    queueSkipped = 0
    queueSignature = ""
    queueCurrentLinks = ""
    queuePhase = "preview"
    pumpQueue()
  }
  function pumpQueue() {
    if (queuer.running || queuePhase === "") return
    if (queueChunks.length === 0) {
      finishQueue()
      return
    }
    queueToken += 1
    queuer.token = queueToken
    queuer.output = ""
    queuer.gotOutput = false
    queuer.exited = false
    queuer.settled = false
    if (queuePhase === "preview") {
      queueCurrentLinks = queueChunks[0].join("\n")
      const payload = {
        action: "preview",
        file: "",
        links: queueCurrentLinks,
        options: queueOptions,
        minimum: 0,
        allowAuth: queueAllowAuth,
        duplicates: false
      }
      queuer.operation = "preview"
      queuer.payload = JSON.stringify(payload)
    } else if (queuePhase === "enqueue") {
      const payload = {
        action: "enqueue",
        file: "",
        links: queueCurrentLinks,
        options: queueOptions,
        minimum: 0,
        allowAuth: queueAllowAuth,
        duplicates: false,
        signature: queueSignature
      }
      queuer.operation = "enqueue"
      queuer.payload = JSON.stringify(payload)
    } else {
      resetQueueState()
      return
    }
    queuer.stdinEnabled = true
    queuer.running = true
  }
  function settleQueue(finished) {
    if (finished !== root.queueToken || queuer.settled) return
    queuer.settled = true
    const op = queuer.operation
    const raw = queuer.gotOutput ? queuer.output : ""
    queuer.operation = ""
    queuer.output = ""
    if (cancelling) {
      resetQueueState()
      autoPipeline = false
      if (!transfer.running) cancelling = false
      notice = root.catalog.t("spotify.stopped")
      return
    }
    let data = null
    if (raw !== "") {
      try { data = JSON.parse(raw) }
      catch (e) { data = null }
    }
    if (!data || typeof data !== "object") {
      resetQueueState()
      autoPipeline = false
      failQueue(root.catalog.t("spotify.queueInvalid"))
      return
    }
    if (data.error) {
      resetQueueState()
      autoPipeline = false
      failQueue(String(data.error))
      return
    }
    if (op === "preview") {
      if (Number(data.accepted) > 0 && data.signature) {
        queueSignature = String(data.signature)
        queuePhase = "enqueue"
        pumpQueue()
      } else {
        queueSkipped += Array.isArray(data.skipped_lines) ? data.skipped_lines.length : 0
        queueChunks = queueChunks.slice(1)
        queueCurrentLinks = ""
        queueSignature = ""
        queuePhase = queueChunks.length > 0 ? "preview" : ""
        if (queueChunks.length > 0) pumpQueue()
        else finishQueue()
      }
    } else if (op === "enqueue") {
      queueAdded += Number(data.accepted) || 0
      queueSkipped += Array.isArray(data.skipped_lines) ? data.skipped_lines.length : 0
      queueChunks = queueChunks.slice(1)
      queueCurrentLinks = ""
      queueSignature = ""
      queuePhase = queueChunks.length > 0 ? "preview" : ""
      if (queueChunks.length > 0) pumpQueue()
      else finishQueue()
    }
  }
  function finishQueue() {
    const added = queueAdded
    const skipped = queueSkipped
    const review = root.reviewCount
    resetQueueState()
    autoPipeline = false
    notice = review > 0
      ? root.catalog.t("spotify.queuedWithReview").arg(added).arg(skipped).arg(review)
      : root.catalog.t("spotify.queuedSummary").arg(added).arg(skipped)
    if (review > 0) filter = "review"
    root.queued(added, skipped, review)
    if (added === 0 && review > 0) root.reviewNeeded(root.sessionName, 0, review)
  }
  function failQueue(message) {
    const text = String(message || root.catalog.t("spotify.queueInvalid")).slice(0, 600)
    lastError = text
    root.failure(text)
  }
  function cancel() {
    if (!transfer.running && !queuer.running) return
    cancelling = true
    pending = []
    autoPipeline = false
    pendingStartUrl = false
    if (transfer.running) transfer.running = false
    if (queuer.running) {
      resetQueueState()
      queuer.running = false
    }
  }
  function fail(message) {
    const text = String(message || root.catalog.t("spotify.invalid")).slice(0, 600)
    if (transfer.setup) setupError = text
    else lastError = text
    root.failure(text)
  }
  function handle(line) {
    if (transfer.token !== root.token || transfer.ended) return
    let data
    try { data = JSON.parse(line) }
    catch (e) { return }
    if (!data || typeof data !== "object") return
    if (data.event === "rows") {
      if (operation !== "show" || !Array.isArray(data.rows) || data.rows.length > 100
          || incoming.length + data.rows.length > 10000) {
        cancel()
        fail("")
        return
      }
      for (const row of data.rows) incoming.push(row)
    } else if (data.event === "progress") {
      done = Number(data.done) || 0
      total = Number(data.total) || 0
    } else if (data.event === "match") {
      if (operation === "match") apply(data.index, data.match)
    } else if (data.event === "error") {
      transfer.ended = true
      pending = []
      autoPipeline = false
      pendingStartUrl = false
      fail(data.error)
    } else if (data.event === "cancelled") {
      transfer.ended = true
      pending = []
      autoPipeline = false
      pendingStartUrl = false
      notice = root.catalog.t("spotify.stopped")
    } else if (data.event === "done") {
      transfer.ended = true
      finish(data)
    }
  }
  function finish(data) {
    if (operation === "status") {
      setupError = ""
      status = {ytmusicapi: data.ytmusicapi === true,
        credentials: ["token", "client"].includes(data.credentials) ? data.credentials : "none",
        sessions: Array.isArray(data.sessions) ? data.sessions.slice(0, 200) : []}
      if (pendingStartUrl) {
        pendingStartUrl = false
        const target = link.text.trim()
        if (hasCredentials && target !== "") {
          queue({action: "import", source: {kind: "url", value: target}, own: true, network: true})
        } else {
          autoPipeline = false
          setupError = root.catalog.t("spotify.credentialsHint")
        }
      }
    } else if (operation === "import") {
      notice = root.catalog.t("spotify.imported").arg(Number(data.count) || 0)
        .arg(Number(data.added) || 0).arg(Number(data.kept) || 0).arg(String(data.name || ""))
      const sid = String(data.session || "")
      if (sid !== "") queue({action: "show", session: sid})
      if (autoPipeline && canSearch && sid !== "") {
        queue({action: "match", session: sid, network: true})
      } else {
        autoPipeline = false
        filter = "all"
        queue({action: "status"})
      }
    } else if (operation === "show") {
      if (data.count !== incoming.length) { fail(""); return }
      load({session: data.session, name: data.name, rows: incoming})
    } else if (operation === "match") {
      if (filter === "review") rebuild()
      queue({action: "status"})
      if (autoPipeline) {
        autoPipeline = false
        const review = root.reviewCount
        if (review > 0) filter = "review"
        const urls = readyUrls()
        if (urls.length > 0) {
          beginQueue(urls, false)
        } else if (review > 0) {
          root.reviewNeeded(root.sessionName, 0, review)
        }
      }
    } else if (operation === "select") {
      // The correction is stored per track, so repeats of that track follow it.
      if (Array.isArray(data.indices)) for (const index of data.indices) apply(index, data.match)
      else queue({action: "show", session: session})
      apply(data.index, data.match)
    } else if (operation === "export") {
      exported = {path: String(data.path || ""), rows: Number(data.rows) || 0}
    }
  }
  function settle(finished) {
    if (finished === token && !transfer.ended) {
      // No final line: stopped by Cancel, or the helper failed. Report it
      // once and stay idle; nothing is retried without the user asking.
      pending = []
      autoPipeline = false
      pendingStartUrl = false
      if (cancelling) notice = root.catalog.t("spotify.stopped")
      else fail("")
    }
    incoming = []
    settling = false
    if (!queuer.running) cancelling = false
    operation = ""
    done = 0
    total = 0
    pump()
  }

  onVisibleChanged: {
    if (visible) { if (!busy) queue({action: "status"}); scanExports() }
    else { clientId.text = ""; clientSecret.text = "" }
  }
  Component.onCompleted: if (visible) { if (!busy) queue({action: "status"}); scanExports() }
  Component.onDestruction: {
    transfer.running = false
    queuer.running = false
    scanner.running = false
  }

  Timer {
    interval: 2000
    repeat: true
    running: root.watching && root.visible
    onTriggered: root.watchTick()
  }

  ListModel { id: rowsModel }

  Process {
    id: transfer
    property string payload
    property int token
    property bool ended
    property bool setup
    command: ["python3", decodeURIComponent(String(Qt.resolvedUrl("../transfer.py")).replace(/^file:\/\//, ""))]
    onStarted: { write(payload); payload = ""; stdinEnabled = false }
    stdout: SplitParser { onRead: line => root.handle(line) }
    onExited: {
      // Let output that is still queued behind the exit arrive first.
      root.settling = true
      const finished = transfer.token
      Qt.callLater(() => root.settle(finished))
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
        if (queuer.token !== root.queueToken) return
        queuer.output = text
        queuer.gotOutput = true
        if (queuer.exited) {
          const finished = queuer.token
          Qt.callLater(() => root.settleQueue(finished))
        }
      }
    }
    onExited: {
      queuer.exited = true
      const finished = queuer.token
      Qt.callLater(() => root.settleQueue(finished))
    }
  }

  // Lists playlist CSV exports in the download folder; one short run per listing.
  Process {
    id: scanner
    property string payload
    property string output
    property int token
    property bool watched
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
        Qt.callLater(() => root.scanned(finished))
      }
    }
    onExited: {
      scanner.exited = true
      const finished = scanner.token
      Qt.callLater(() => root.scanned(finished))
    }
  }

  Label { text: root.catalog.t("spotify.subtitle"); wrapMode: Text.Wrap }

  TextField {
    id: link
    Layout.fillWidth: true
    visible: !root.fromFile
    placeholderText: root.catalog.t("spotify.linkPlaceholder")
    onAccepted: root.startPrimary()
  }
  TextField {
    id: file
    Layout.fillWidth: true
    visible: root.fromFile
    placeholderText: root.catalog.t("spotify.filePlaceholder")
    onAccepted: root.startPrimary()
  }

  ColumnLayout {
    Layout.fillWidth: true
    visible: !root.fromFile && (!root.status || root.status.credentials === "none")
    spacing: Style.space(4)
    Label {
      wrapMode: Text.Wrap
      text: root.catalog.t("spotify.credNone")
    }
    Label {
      text: root.catalog.t("spotify.setupHint")
      wrapMode: Text.Wrap
      opacity: 0.75
    }
    RowLayout {
      Layout.fillWidth: true
      TextField {
        id: clientId
        Layout.fillWidth: true
        placeholderText: root.catalog.t("spotify.clientId")
      }
      TextField {
        id: clientSecret
        Layout.fillWidth: true
        password: true
        echoMode: TextInput.Password
        placeholderText: root.catalog.t("spotify.clientSecret")
      }
    }
    Label { text: root.catalog.t("spotify.sessionOnly"); wrapMode: Text.Wrap; opacity: 0.75 }
    Label {
      visible: !root.hasCredentials && root.setupError === ""
      text: root.catalog.t("spotify.credentialsHint")
      wrapMode: Text.Wrap
      opacity: 0.75
    }
  }

  RowLayout {
    Layout.fillWidth: true
    Action {
      selected: root.own
      text: root.catalog.t("spotify.own")
      onClicked: root.own = !root.own
    }
    Action {
      active: enabled
      enabled: !root.busy && root.own && root.source !== ""
        && (root.fromFile ? root.source.charAt(0) === "/" : root.hasCredentials)
      text: root.fromFile ? root.catalog.t("spotify.import") : root.catalog.t("spotify.start")
      onClicked: root.startPrimary()
    }
    Action {
      visible: root.lengthy || root.queueing
      enabled: !root.cancelling
      text: root.catalog.t("spotify.cancel")
      onClicked: root.cancel()
    }
    Item { Layout.fillWidth: true }
    Action {
      selected: root.showMore
      text: root.showMore ? root.catalog.t("spotify.less") : root.catalog.t("spotify.more")
      onClicked: root.showMore = !root.showMore
    }
  }

  Rectangle {
    Layout.fillWidth: true
    implicitHeight: Style.space(3)
    visible: root.lengthy && root.total > 0
    color: Qt.alpha(Commons.Color.popups.text, 0.15)
    Rectangle {
      height: parent.height
      width: parent.width * Math.max(0, Math.min(1, root.total > 0 ? root.done / root.total : 0))
      color: Commons.Color.accent
    }
  }
  Label {
    visible: root.busy
    wrapMode: Text.Wrap
    text: root.stepText
      + (root.lengthy && root.total > 0 ? "  ·  " + root.catalog.t("spotify.progress").arg(root.done).arg(root.total) : "")
  }
  Label { visible: root.notice !== ""; text: root.notice; wrapMode: Text.Wrap }
  Label {
    visible: root.setupError !== ""
    text: root.setupError
    color: Commons.Color.urgent
    wrapMode: Text.Wrap
    maximumLineCount: 6
  }
  Label {
    visible: root.lastError !== ""
    text: root.lastError
    color: Commons.Color.urgent
    wrapMode: Text.Wrap
    maximumLineCount: 6
  }

  RowLayout {
    Layout.fillWidth: true
    visible: root.pendingAuthUrls.length > 0
    Label {
      text: root.catalog.t("spotify.authQueueHint")
      wrapMode: Text.Wrap
      opacity: 0.85
    }
    Action {
      enabled: !root.busy
      text: root.catalog.t("spotify.confirmQueue").arg(root.pendingAuthUrls.length)
      onClicked: root.beginQueue(root.pendingAuthUrls.slice(), true)
    }
    Action {
      text: "×"
      onClicked: root.pendingAuthUrls = []
    }
  }

  ColumnLayout {
    Layout.fillWidth: true
    visible: root.session === "" || root.showMore || root.watching || !!root.foundExport || root.watchNote !== ""
    spacing: Style.space(4)
    Label { text: root.catalog.t("spotify.exportifyHint"); wrapMode: Text.Wrap; opacity: 0.75 }
    RowLayout {
      Layout.fillWidth: true
      Action {
        text: root.catalog.t("spotify.exportifyOpen")
        onClicked: root.openExportify()
      }
      Action {
        visible: root.watching || !!root.foundExport
        text: root.catalog.t("spotify.exportifyStop")
        onClicked: root.stopWatching()
      }
      Label {
        visible: root.watchText !== ""
        text: root.watchText
        wrapMode: Text.Wrap
        maximumLineCount: 2
        opacity: 0.85
      }
    }
    Label {
      visible: root.recentExports.length > 0
      text: root.catalog.t("spotify.exportifyRecent")
      font.bold: true
    }
    Repeater {
      model: root.recentExports
      delegate: RowLayout {
        id: recent
        required property var modelData
        Layout.fillWidth: true
        Label { text: String(recent.modelData.name) }
        Label {
          Layout.fillWidth: false
          opacity: 0.75
          text: [root.catalog.t("spotify.exportifyRow").arg(Number(recent.modelData.tracks) || 0),
            root.when(recent.modelData.modified)].filter(part => part !== "").join(" · ")
        }
        Action {
          enabled: !root.busy && root.own
          text: root.catalog.t("spotify.import")
          onClicked: root.importExport(String(recent.modelData.path))
        }
      }
    }
    Label {
      visible: !root.own && root.recentExports.length > 0 && !root.foundExport
      text: root.catalog.t("spotify.ownHint")
      wrapMode: Text.Wrap
      opacity: 0.75
    }
  }

  ColumnLayout {
    Layout.fillWidth: true
    visible: root.session !== "" && (root.reviewCount > 0 || root.readyCount > 0 || root.showMore || root.filter === "all")
    spacing: Style.space(8)
    Label { text: root.sessionName; font.bold: true }
    Label {
      wrapMode: Text.Wrap
      text: root.reviewCount > 0 && !root.showMore
        ? root.catalog.t("spotify.reviewPrompt").arg(root.reviewCount)
        : root.catalog.t("spotify.summary").arg(root.counts.total).arg(root.counts.matched).arg(root.counts.uncertain)
          .arg(root.counts.missing).arg(root.counts.error).arg(root.counts.none)
    }
    RowLayout {
      Layout.fillWidth: true
      Action {
        enabled: !root.busy && root.readyCount > 0
        text: root.catalog.t("spotify.queueReady").arg(root.readyCount)
        onClicked: root.beginQueue(root.readyUrls(), false)
      }
      Action {
        visible: root.counts.none > 0 || root.showMore
        enabled: !root.busy && root.canSearch && root.counts.total > 0
        text: root.catalog.t("spotify.find")
        onClicked: root.send({action: "match", session: root.session, network: root.network})
      }
      Action {
        visible: root.counts.missing + root.counts.error > 0
        enabled: !root.busy && root.canSearch && root.counts.missing + root.counts.error > 0
        text: root.catalog.t("spotify.retry")
        onClicked: root.send({action: "match", session: root.session, network: root.network, retry: true})
      }
      Item { Layout.fillWidth: true }
      Action { text: root.catalog.t("spotify.filterReview"); selected: root.filter === "review"; onClicked: root.filter = "review" }
      Action { text: root.catalog.t("spotify.filterAll"); selected: root.filter === "all"; onClicked: root.filter = "all" }
    }
    Label { visible: rowsModel.count === 0; text: root.catalog.t("spotify.empty"); opacity: 0.75 }
    ListView {
      id: list
      Layout.fillWidth: true
      Layout.preferredHeight: Math.min(contentHeight, Style.space(340))
      visible: count > 0
      clip: true
      boundsBehavior: Flickable.StopAtBounds
      model: rowsModel
      Controls.ScrollBar.vertical: Controls.ScrollBar {}
      delegate: Item {
        id: line
        required property int row
        required property string title
        required property string artists
        required property string duration
        required property string spotifyId
        required property string outcome
        required property int confidence
        required property int rev
        readonly property bool open: root.expanded === row
        function toggle() { root.expanded = open ? -1 : row }
        width: ListView.view.width
        height: body.implicitHeight + Style.space(6)
        activeFocusOnTab: true
        Keys.onReturnPressed: toggle()
        Keys.onEnterPressed: toggle()
        Keys.onSpacePressed: toggle()
        Rectangle {
          anchors.fill: parent
          color: Qt.alpha(Commons.Color.popups.text, line.activeFocus ? 0.12 : line.open ? 0.06 : 0)
        }
        MouseArea {
          anchors.left: parent.left
          anchors.right: parent.right
          anchors.top: parent.top
          height: head.height + Style.space(6)
          cursorShape: Qt.PointingHandCursor
          onClicked: { line.forceActiveFocus(); line.toggle() }
        }
        ColumnLayout {
          id: body
          anchors.left: parent.left
          anchors.right: parent.right
          anchors.top: parent.top
          anchors.topMargin: Style.space(3)
          anchors.rightMargin: Style.space(10)
          spacing: Style.space(4)
          RowLayout {
            id: head
            Layout.fillWidth: true
            spacing: Style.space(8)
            Label {
              Layout.fillWidth: false
              Layout.preferredWidth: Style.space(30)
              horizontalAlignment: Text.AlignRight
              opacity: 0.6
              text: line.row + 1
            }
            ColumnLayout {
              Layout.fillWidth: true
              spacing: 0
              Label { text: line.title }
              Label { text: line.artists; opacity: 0.7 }
            }
            Label { Layout.fillWidth: false; text: line.duration; opacity: 0.7 }
            Label {
              Layout.fillWidth: false
              color: root.outcomeColor(line.outcome)
              text: root.outcomeText(line.outcome)
                + (line.confidence > 0 && (line.outcome === "matched" || line.outcome === "uncertain") ? " " + line.confidence + "%" : "")
            }
            Action {
              visible: /^[A-Za-z0-9]{22}$/.test(line.spotifyId)
              text: root.catalog.t("spotify.trackLink")
              onClicked: root.openTrack(line.spotifyId)
            }
          }
          Loader {
            Layout.fillWidth: true
            Layout.leftMargin: Style.space(38)
            active: line.open
            visible: active
            sourceComponent: ColumnLayout {
              id: detail
              readonly property var match: { line.rev; return root.tracks[line.row]?.match || null }
              readonly property var candidates: Array.isArray(match?.candidates) ? match.candidates.slice(0, 3) : []
              readonly property string targetUrl: { line.rev; return root.candidateUrl(root.tracks[line.row]) }
              spacing: Style.space(4)
              Label {
                visible: detail.match?.status === "error" && !!detail.match.error
                text: String(detail.match?.error || "")
                color: Commons.Color.urgent
                wrapMode: Text.Wrap
                maximumLineCount: 4
              }
              Label { visible: detail.candidates.length === 0; text: root.catalog.t("spotify.noCandidates"); opacity: 0.75 }
              Repeater {
                model: detail.candidates
                delegate: RowLayout {
                  id: option
                  required property var modelData
                  required property int index
                  readonly property bool chosen: detail.match?.selected === index
                  Layout.fillWidth: true
                  Label {
                    font.bold: option.chosen
                    wrapMode: Text.Wrap
                    maximumLineCount: 2
                    text: [String(option.modelData.title || option.modelData.video_id || ""), root.names(option.modelData.artists),
                      Number(option.modelData.duration_s) > 0 ? root.clock(Number(option.modelData.duration_s) * 1000) : "",
                      root.percent(option.modelData.score) + "%"].filter(part => part !== "").join(" · ")
                  }
                  Action {
                    selected: option.chosen
                    enabled: !root.busy
                    text: root.catalog.t("spotify.use")
                    onClicked: root.send({action: "select", session: root.session, index: line.row, choice: option.index})
                  }
                  Action {
                    visible: root.playable(option.modelData.url)
                    text: root.catalog.t("spotify.open")
                    onClicked: root.openCandidate(option.modelData.url)
                  }
                }
              }
              RowLayout {
                Layout.fillWidth: true
                TextField {
                  id: manual
                  Layout.fillWidth: true
                  placeholderText: root.catalog.t("spotify.manualPlaceholder")
                }
                Action {
                  enabled: !root.busy && manual.text.trim() !== ""
                  text: root.catalog.t("spotify.manualUse")
                  onClicked: root.send({action: "select", session: root.session, index: line.row, choice: {link: manual.text.trim()}})
                }
              }
              RowLayout {
                Layout.fillWidth: true
                Action {
                  enabled: !root.busy && !!detail.match
                  text: root.catalog.t("spotify.clear")
                  onClicked: root.send({action: "select", session: root.session, index: line.row, choice: null})
                }
                Action {
                  visible: detail.targetUrl !== ""
                  enabled: !root.busy && detail.targetUrl !== ""
                  text: root.catalog.t("spotify.queueAll")
                  onClicked: root.beginQueue([detail.targetUrl], false)
                }
                Label { visible: !!detail.match?.corrected; text: root.catalog.t("spotify.corrected"); opacity: 0.75 }
              }
            }
          }
        }
      }
    }
  }

  ColumnLayout {
    Layout.fillWidth: true
    visible: root.showMore
    spacing: Style.space(8)
    RowLayout {
      Layout.fillWidth: true
      Action { text: root.catalog.t("spotify.sourceLink"); selected: !root.fromFile; onClicked: root.fromFile = false }
      Action { text: root.catalog.t("spotify.sourceFile"); selected: root.fromFile; onClicked: root.fromFile = true }
      Item { Layout.fillWidth: true }
      Action {
        selected: root.network
        text: root.catalog.t("spotify.network")
        onClicked: root.network = !root.network
      }
    }
    Label { visible: !root.network; text: root.catalog.t("spotify.networkHint"); wrapMode: Text.Wrap; opacity: 0.75 }
    RowLayout {
      Layout.fillWidth: true
      visible: !!root.status
      ColumnLayout {
        Layout.fillWidth: true
        spacing: Style.space(2)
        Label {
          wrapMode: Text.Wrap
          text: root.status?.credentials === "token" ? root.catalog.t("spotify.credToken")
            : root.status?.credentials === "client" ? root.catalog.t("spotify.credClient")
            : root.catalog.t("spotify.credNone")
        }
        Label {
          wrapMode: Text.Wrap
          opacity: root.status?.ytmusicapi ? 1 : 0.75
          text: root.status?.ytmusicapi ? root.catalog.t("spotify.searchReady") : root.catalog.t("spotify.searchMissing")
        }
      }
      Action {
        enabled: !root.busy
        text: root.catalog.t("spotify.refresh")
        onClicked: root.send({action: "status"})
      }
    }
    Label {
      visible: sessions.count > 0
      text: root.catalog.t("spotify.sessions")
      font.bold: true
    }
    ListView {
      id: sessions
      Layout.fillWidth: true
      Layout.preferredHeight: Math.min(contentHeight, Style.space(96))
      visible: count > 0
      clip: true
      boundsBehavior: Flickable.StopAtBounds
      spacing: Style.space(2)
      model: root.status?.sessions || []
      Controls.ScrollBar.vertical: Controls.ScrollBar {}
      delegate: RowLayout {
        id: saved
        required property var modelData
        width: ListView.view.width
        Label { text: String(saved.modelData.name || saved.modelData.id || "") }
        Label {
          Layout.fillWidth: false
          opacity: 0.75
          text: [root.catalog.t("spotify.sessionRow").arg(Number(saved.modelData.count) || 0).arg(Number(saved.modelData.matched) || 0),
            root.when(saved.modelData.updated)].filter(part => part !== "").join(" · ")
        }
        Action {
          selected: root.session !== "" && root.session === saved.modelData.id
          enabled: !root.busy
          text: root.catalog.t("spotify.open")
          onClicked: root.send({action: "show", session: String(saved.modelData.id)})
        }
      }
    }
    ColumnLayout {
      Layout.fillWidth: true
      visible: root.session !== ""
      spacing: Style.space(6)
      Label { text: root.catalog.t("spotify.exportTitle"); font.bold: true }
      RowLayout {
        Layout.fillWidth: true
        Action { text: root.catalog.t("spotify.formatCsv"); selected: root.format === "csv"; onClicked: root.format = "csv" }
        Action { text: root.catalog.t("spotify.formatJson"); selected: root.format === "json"; onClicked: root.format = "json" }
        Action { text: root.catalog.t("spotify.formatLinks"); selected: root.format === "links"; onClicked: root.format = "links" }
        Label { text: root.catalog.t("spotify.exportHint"); opacity: 0.75 }
      }
      RowLayout {
        Layout.fillWidth: true
        TextField {
          id: dest
          Layout.fillWidth: true
          placeholderText: root.catalog.t("spotify.destPlaceholder")
        }
        Action {
          enabled: !root.busy && dest.text.trim().charAt(0) === "/"
          text: root.catalog.t("spotify.export")
          onClicked: {
            root.send({action: "export", session: root.session, format: root.format, dest: dest.text.trim()})
          }
        }
      }
      Label {
        visible: !!root.exported
        wrapMode: Text.WrapAnywhere
        maximumLineCount: 4
        text: root.exported ? root.catalog.t("spotify.exported").arg(root.exported.rows).arg(root.exported.path) : ""
      }
    }
  }
}
