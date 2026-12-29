pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as Controls
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// Spotify Import: reads the track list of the user's own playlist, looks for
// the same songs on YouTube Music and writes the reviewed list to a file.
// Nothing here retrieves recordings; the only outputs are metadata and links.
ColumnLayout {
  id: root
  required property var catalog
  // Optional absolute folder used to suggest an export path. Empty: no suggestion.
  property string folder: ""
  signal failure(string message)
  spacing: Style.space(8)

  property bool own: false
  property bool network: false
  property bool fromFile: false
  property var status: null
  property string session: ""
  property string sessionName: ""
  // Source of truth for the review list: [{index, track, match}]. Changed in
  // place and never bound, so one result costs one model row, not a relayout.
  property var tracks: []
  property var slots: ({})
  property var counts: ({total: 0, matched: 0, uncertain: 0, missing: 0, error: 0, none: 0})
  property string filter: "all"
  property int expanded: -1
  property string format: "csv"
  property string autoDest: ""
  property var exported: null

  // One request runs at a time. `token` names the running one, so output that
  // belongs to an earlier request is dropped.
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

  readonly property bool busy: transfer.running || settling || pending.length > 0
  readonly property bool lengthy: transfer.running && (operation === "import" || operation === "match")
  readonly property bool canSearch: network && !!status?.ytmusicapi
  readonly property bool hasCredentials: !status || status.credentials !== "none"
    || (clientId.text.trim() !== "" && clientSecret.text !== "")
  readonly property string source: (fromFile ? file.text : link.text).trim()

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
  function record(item) {
    const track = item.track || {}
    return {row: item.index, title: String(track.title || ""), artists: names(track.artists),
      duration: clock(track.duration_ms), spotifyId: String(track.spotify_id || ""),
      outcome: outcomeOf(item.match), confidence: percent(item.match?.confidence), rev: 0}
  }
  function rebuild() {
    const records = [], map = {}
    const tally = {total: tracks.length, matched: 0, uncertain: 0, missing: 0, error: 0, none: 0}
    for (const item of tracks) {
      const outcome = outcomeOf(item.match)
      tally[outcome] += 1
      if (filter === "review" && !needsReview(outcome)) continue
      map[item.index] = records.length
      records.push(record(item))
    }
    slots = map
    counts = tally
    rowsModel.clear()
    if (records.length) rowsModel.append(records)
  }
  function apply(index, match) {
    const item = tracks[index]
    if (!item) return
    const before = outcomeOf(item.match)
    item.match = match && typeof match === "object" ? match : null
    const after = outcomeOf(item.match)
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

  function openTrack(id) {
    if (/^[A-Za-z0-9]{22}$/.test(id)) Qt.openUrlExternally("https://open.spotify.com/track/" + id)
  }
  function playable(url) {
    const text = String(url || "")
    return text.length < 256 && !/[\s"'<>\\]/.test(text)
      && (text.startsWith("https://music.youtube.com/watch?v=") || text.startsWith("https://www.youtube.com/watch?v="))
  }
  function openCandidate(url) { if (playable(url)) Qt.openUrlExternally(String(url)) }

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
  function cancel() {
    if (!transfer.running) return
    cancelling = true
    pending = []
    transfer.running = false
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
      fail(data.error)
    } else if (data.event === "cancelled") {
      transfer.ended = true
      pending = []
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
    } else if (operation === "import") {
      notice = root.catalog.t("spotify.imported").arg(Number(data.count) || 0)
        .arg(Number(data.added) || 0).arg(Number(data.kept) || 0).arg(String(data.name || ""))
      queue({action: "show", session: String(data.session || "")})
      queue({action: "status"})
    } else if (operation === "show") {
      if (data.count !== incoming.length) { fail(""); return }
      load({session: data.session, name: data.name, rows: incoming})
    } else if (operation === "match") {
      if (filter === "review") rebuild()
      queue({action: "status"})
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
      if (cancelling) notice = root.catalog.t("spotify.stopped")
      else fail("")
    }
    incoming = []
    settling = false
    cancelling = false
    operation = ""
    done = 0
    total = 0
    pump()
  }

  onVisibleChanged: {
    if (visible) { if (!busy) queue({action: "status"}) }
    else { clientId.text = ""; clientSecret.text = "" }
  }
  Component.onCompleted: if (visible && !busy) queue({action: "status"})
  Component.onDestruction: transfer.running = false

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

  Label { text: root.catalog.t("spotify.notice"); wrapMode: Text.Wrap }
  Action {
    selected: root.own
    text: root.catalog.t("spotify.own")
    onClicked: root.own = !root.own
  }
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
  TextField {
    id: link
    Layout.fillWidth: true
    visible: !root.fromFile
    placeholderText: root.catalog.t("spotify.linkPlaceholder")
  }
  TextField {
    id: file
    Layout.fillWidth: true
    visible: root.fromFile
    placeholderText: root.catalog.t("spotify.filePlaceholder")
  }
  Label { visible: !root.network; text: root.catalog.t("spotify.networkHint"); wrapMode: Text.Wrap; opacity: 0.75 }

  ColumnLayout {
    Layout.fillWidth: true
    spacing: Style.space(4)
    Label {
      visible: !!root.status && !root.fromFile
      wrapMode: Text.Wrap
      text: root.status?.credentials === "token" ? root.catalog.t("spotify.credToken")
        : root.status?.credentials === "client" ? root.catalog.t("spotify.credClient")
        : root.catalog.t("spotify.credNone")
    }
    Label {
      visible: !root.fromFile && root.status?.credentials === "none"
      text: root.catalog.t("spotify.setupHint")
      wrapMode: Text.Wrap
      opacity: 0.75
    }
    RowLayout {
      Layout.fillWidth: true
      visible: !root.fromFile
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
    Label { visible: !root.fromFile; text: root.catalog.t("spotify.sessionOnly"); wrapMode: Text.Wrap; opacity: 0.75 }
    Label {
      visible: root.setupError !== ""
      text: root.setupError
      color: Commons.Color.urgent
      wrapMode: Text.Wrap
      maximumLineCount: 6
    }
    Label {
      visible: !!root.status
      wrapMode: Text.Wrap
      opacity: root.status?.ytmusicapi ? 1 : 0.75
      text: root.status?.ytmusicapi ? root.catalog.t("spotify.searchReady") : root.catalog.t("spotify.searchMissing")
    }
  }

  Label {
    visible: !root.own || (!root.fromFile && root.network && !root.hasCredentials)
    wrapMode: Text.Wrap
    opacity: 0.75
    text: !root.own ? root.catalog.t("spotify.ownHint") : root.catalog.t("spotify.credentialsHint")
  }
  RowLayout {
    Layout.fillWidth: true
    Action {
      enabled: !root.busy && root.own && root.source !== ""
        && (root.fromFile ? root.source.charAt(0) === "/" : root.network && root.hasCredentials)
      text: root.catalog.t("spotify.import")
      onClicked: root.send({action: "import", source: {kind: root.fromFile ? "file" : "url", value: root.source},
        own: root.own, network: root.network})
    }
    Action {
      visible: root.lengthy
      enabled: !root.cancelling
      text: root.catalog.t("spotify.cancel")
      onClicked: root.cancel()
    }
    Label {
      visible: root.busy
      text: root.lengthy && root.total > 0 ? root.catalog.t("spotify.progress").arg(root.done).arg(root.total)
        : root.catalog.t("spotify.working")
    }
    Item { visible: !root.busy; Layout.fillWidth: true }
    Action {
      enabled: !root.busy
      text: root.catalog.t("spotify.refresh")
      onClicked: root.send({action: "status"})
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
  Label { visible: root.notice !== ""; text: root.notice; wrapMode: Text.Wrap }
  Label {
    visible: root.lastError !== ""
    text: root.lastError
    color: Commons.Color.urgent
    wrapMode: Text.Wrap
    maximumLineCount: 6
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
    spacing: Style.space(8)
    Label { text: root.sessionName; font.bold: true }
    Label {
      wrapMode: Text.Wrap
      text: root.catalog.t("spotify.summary").arg(root.counts.total).arg(root.counts.matched).arg(root.counts.uncertain)
        .arg(root.counts.missing).arg(root.counts.error).arg(root.counts.none)
    }
    RowLayout {
      Layout.fillWidth: true
      Action {
        enabled: !root.busy && root.canSearch && root.counts.total > 0
        text: root.catalog.t("spotify.find")
        onClicked: root.send({action: "match", session: root.session, network: root.network})
      }
      Action {
        enabled: !root.busy && root.canSearch && root.counts.missing + root.counts.error > 0
        text: root.catalog.t("spotify.retry")
        onClicked: root.send({action: "match", session: root.session, network: root.network, retry: true})
      }
      Item { Layout.fillWidth: true }
      Action { text: root.catalog.t("spotify.filterAll"); selected: root.filter === "all"; onClicked: root.filter = "all" }
      Action { text: root.catalog.t("spotify.filterReview"); selected: root.filter === "review"; onClicked: root.filter = "review" }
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
                Label { visible: !!detail.match?.corrected; text: root.catalog.t("spotify.corrected"); opacity: 0.75 }
              }
            }
          }
        }
      }
    }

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
