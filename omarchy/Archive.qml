pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as Controls
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// ZIP export: packs existing local media into a new archive through archive.py.
// Requests start only from a button. Nothing here retries on its own.
ColumnLayout {
  id: root
  required property var catalog
  signal failure(string message)
  spacing: Style.space(8)

  readonly property string home: Quickshell.env("HOME") || ""
  property bool sidecars: false
  property bool authorized: false
  property var found: null        // result of the last scan of the current input
  property var progress: null     // latest progress event of a running export
  property var created: null      // done event of the last export
  property string error: ""
  property string notice: ""
  property string suggestion: ""

  // One helper at a time. `operation` is the request being answered, `queued`
  // one that arrived while the previous process was still exiting.
  property string operation: ""
  property var queued: null
  property bool stopping: false
  property int serial: 0
  readonly property bool busy: operation !== "" || queued !== null
  readonly property string sourcePath: normalized(source.text)
  readonly property string destPath: normalized(dest.text)
  readonly property string context: JSON.stringify([sourcePath, sidecars])
  onContextChanged: { found = null; authorized = false }

  function normalized(text) {
    let path = String(text || "").trim()
    if (path === "~" || path.startsWith("~/")) path = home + path.slice(1)
    while (path.length > 1 && path.endsWith("/")) path = path.slice(0, -1)
    return path
  }
  function parentPath(path) { return path.slice(0, path.lastIndexOf("/")) || "/" }
  function mib(bytes) { return Commons.I18n.formatNumber((bytes || 0) / 1048576, 1) }
  function reason(text) {
    if (text === "hidden") return root.catalog.t("zip.reasonHidden")
    if (text === "symbolic link") return root.catalog.t("zip.reasonLink")
    if (text === "not a regular file") return root.catalog.t("zip.reasonSpecial")
    if (text === "unsupported type") return root.catalog.t("zip.reasonType")
    if (text === "unrelated") return root.catalog.t("zip.reasonUnrelated")
    if (text === "unsafe name" || text === "name is not valid UTF-8") return root.catalog.t("zip.reasonName")
    if (text === "nested too deeply") return root.catalog.t("zip.reasonDeep")
    if (text.startsWith("unreadable") || text === "vanished") return root.catalog.t("zip.reasonUnreadable")
    if (text.endsWith("during export")) return root.catalog.t("zip.reasonChanged")
    return text
  }

  function send(action) {
    const request = {action: action, source: sourcePath, sidecars: sidecars}
    if (action === "zip") { request.dest = destPath; request.authorized = authorized }
    error = ""
    notice = ""
    if (action === "zip") created = null
    const job = {action: action, context: context, payload: JSON.stringify(request)}
    if (worker.running) queued = job
    else launch(job)
  }
  function launch(job) {
    queued = null
    serial += 1
    stopping = false
    progress = null
    operation = job.action
    worker.token = serial
    worker.context = job.context
    worker.payload = job.payload
    worker.stdinEnabled = true
    worker.running = true
  }
  function cancel() {
    queued = null
    if (operation === "") return
    stopping = true
    worker.running = false   // SIGTERM: the helper removes its partial file
  }
  function fail(message) {
    error = String(message || root.catalog.t("zip.invalid")).slice(0, 400)
    root.failure(error)
  }
  function finish() {
    operation = ""
    progress = null
    stopping = false
  }
  function receive(line) {
    if (operation === "" || worker.token !== serial || line.length > 2097152) return
    let data
    try { data = JSON.parse(line) }
    catch (e) { return }
    if (!data || typeof data.event !== "string") return
    if (data.event === "progress") {
      if (operation === "zip") progress = data
      return
    }
    const action = operation
    finish()
    if (data.event === "error") { fail(data.error); return }
    if (data.event === "cancelled") { notice = root.catalog.t("zip.cancelled"); return }
    if (data.event !== "done") return
    if (action === "zip") {
      created = data
      authorized = false
      return
    }
    if (worker.context !== context) return   // the input changed while scanning
    found = data
    const next = parentPath(sourcePath).replace(/\/$/, "") + "/" + data.suggested
    if (dest.text.trim() === "" || dest.text === suggestion) dest.text = next
    suggestion = next
  }

  Process {
    id: worker
    property string payload
    property string context
    property int token: 0
    command: ["python3", decodeURIComponent(String(Qt.resolvedUrl("../archive.py")).replace(/^file:\/\//, ""))]
    onStarted: { write(payload); payload = ""; stdinEnabled = false }
    stdout: SplitParser { onRead: line => root.receive(line) }
    onExited: {
      // No final event arrived: either Cancel stopped the helper or it broke.
      if (root.operation !== "" && worker.token === root.serial) {
        const stopped = root.stopping
        root.finish()
        if (stopped) root.notice = root.catalog.t("zip.cancelled")
        else root.fail("")
      }
      if (root.queued) root.launch(root.queued)
    }
  }
  Component.onDestruction: { queued = null; worker.running = false }

  Label { text: root.catalog.t("zip.note"); wrapMode: Text.Wrap; elide: Text.ElideNone }
  TextField {
    id: source
    Layout.fillWidth: true
    font.pixelSize: Style.font.caption
    placeholderText: root.catalog.t("zip.source")
    enabled: !root.busy
  }
  RowLayout {
    Layout.fillWidth: true
    Action {
      text: root.catalog.t("zip.sidecars")
      selected: root.sidecars
      enabled: !root.busy
      onClicked: root.sidecars = !root.sidecars
    }
    Item { Layout.fillWidth: true }
    Action {
      text: root.catalog.t("zip.scan")
      enabled: !root.busy && root.sourcePath.startsWith("/")
      onClicked: root.send("scan")
    }
  }

  ColumnLayout {
    visible: !!root.found
    Layout.fillWidth: true
    spacing: Style.space(4)
    Label {
      text: !root.found ? "" : root.found.files > 0
        ? root.catalog.t("zip.summary").arg(root.found.files).arg(root.mib(root.found.bytes))
        : root.catalog.t("zip.empty")
    }
    Controls.ScrollView {
      id: entries
      visible: (root.found?.entries || []).length > 0
      Layout.fillWidth: true
      Layout.preferredHeight: Math.min(Style.space(120), contentHeight)
      clip: true
      Column {
        width: entries.availableWidth
        Repeater {
          model: root.found?.entries || []
          delegate: Label {
            required property string modelData
            width: entries.availableWidth
            text: modelData
            elide: Text.ElideMiddle
            opacity: 0.8
          }
        }
        Label {
          width: entries.availableWidth
          visible: !!root.found && root.found.files > root.found.entries.length
          text: root.catalog.t("zip.more").arg(root.found ? root.found.files - root.found.entries.length : 0)
          opacity: 0.6
        }
      }
    }
    Label {
      visible: (root.found?.skipped_total || 0) > 0
      text: root.catalog.t("zip.skipped").arg(root.found?.skipped_total || 0)
    }
    Controls.ScrollView {
      id: skipped
      visible: (root.found?.skipped || []).length > 0
      Layout.fillWidth: true
      Layout.preferredHeight: Math.min(Style.space(64), contentHeight)
      clip: true
      Column {
        width: skipped.availableWidth
        Repeater {
          model: root.found?.skipped || []
          delegate: Label {
            required property var modelData
            width: skipped.availableWidth
            text: modelData.path + "  ·  " + root.reason(String(modelData.reason))
            elide: Text.ElideMiddle
            opacity: 0.6
          }
        }
      }
    }
  }

  TextField {
    id: dest
    Layout.fillWidth: true
    font.pixelSize: Style.font.caption
    placeholderText: root.catalog.t("zip.dest")
    enabled: !root.busy
  }
  Action {
    Layout.fillWidth: true
    leftAlign: true
    text: root.catalog.t("zip.authorized")
    selected: root.authorized
    enabled: !root.busy && !!root.found && root.found.files > 0
    onClicked: root.authorized = !root.authorized
  }
  RowLayout {
    Layout.fillWidth: true
    Action {
      text: root.catalog.t("zip.create")
      enabled: !root.busy && root.authorized && !!root.found && root.found.files > 0
        && root.destPath.startsWith("/") && root.destPath.toLowerCase().endsWith(".zip")
      onClicked: root.send("zip")
    }
    Action {
      text: root.catalog.t("cancel")
      visible: root.operation !== ""
      enabled: !root.stopping
      onClicked: root.cancel()
    }
    Label {
      visible: root.busy
      text: root.stopping ? root.catalog.t("zip.stopping") : !root.progress ? root.catalog.t("zip.working")
        : root.catalog.t("zip.progress").arg(root.progress.files).arg(root.progress.total_files)
            .arg(root.mib(root.progress.bytes)).arg(root.mib(root.progress.total_bytes))
    }
  }
  Rectangle {
    visible: root.operation === "zip" && !!root.progress
    Layout.fillWidth: true
    implicitHeight: Style.space(3)
    color: Qt.alpha(Commons.Color.popups.text, 0.15)
    Rectangle {
      height: parent.height
      width: parent.width * Math.max(0, Math.min(1, !root.progress ? 0 : root.progress.total_bytes > 0
        ? root.progress.bytes / root.progress.total_bytes
        : root.progress.files / Math.max(1, root.progress.total_files)))
      color: Commons.Color.popups.text
    }
  }
  Label {
    visible: root.operation === "zip" && !!root.progress
    text: root.progress?.name || ""
    elide: Text.ElideMiddle
    opacity: 0.7
  }

  Label { visible: text.length > 0; text: root.notice }
  Label { visible: text.length > 0; text: root.error; wrapMode: Text.Wrap; elide: Text.ElideNone }
  ColumnLayout {
    visible: !!root.created
    Layout.fillWidth: true
    spacing: Style.space(4)
    Label {
      text: root.catalog.t("zip.created").arg(root.created?.path || "")
      wrapMode: Text.WrapAnywhere
      elide: Text.ElideNone
    }
    RowLayout {
      Layout.fillWidth: true
      Action {
        text: root.catalog.t("zip.openFolder")
        onClicked: Qt.openUrlExternally("file://" + root.parentPath(String(root.created?.path || "/"))
          .split("/").map(encodeURIComponent).join("/"))
      }
      Label {
        text: !root.created ? "" : root.catalog.t("zip.summary").arg(root.created.files).arg(root.mib(root.created.bytes))
          + (root.created.skipped_total > 0 ? "  ·  " + root.catalog.t("zip.left").arg(root.created.skipped_total) : "")
      }
    }
  }
}
