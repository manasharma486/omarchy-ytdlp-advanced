pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as Controls
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui

ColumnLayout {
  id: root
  required property var catalog
  required property var options
  signal submitted()
  signal failure(string message)
  signal spotifyQueued(int added, int skipped, int reviewCount)
  signal spotifyReviewNeeded(string sessionName, int queuedCount, int reviewCount)
  spacing: Style.space(8)

  property string page: "batch"
  property bool fromFile: false
  property bool duplicates: false
  property bool allowAuth: false
  property var result: null
  property var freeBytes: null
  property var report: null
  property var plan: null
  onVisibleChanged: if (!visible) plan = null
  onPageChanged: plan = null
  property var engines: ({})
  property string channel: "nightly"
  property var check: null
  readonly property bool signedIn: !!(options.browser || options.cookies_file || options.proxy || options.referer || Object.keys(options.headers || {}).length)
  readonly property bool busy: helper.running || engine.running
  readonly property string input: JSON.stringify({file: fromFile ? file.text.trim() : "",
      links: fromFile ? "" : links.text, options: options, minimum: minimum.text,
      allowAuth: allowAuth, duplicates: duplicates})
  onInputChanged: { result = null; freeBytes = null }
  onOptionsChanged: allowAuth = false
  onFromFileChanged: allowAuth = false
  function trKey(key) { return catalog.t("tools." + key) }
  function startSpotify(url) { page = "spotify"; spotifyPane.startFromUrl(url) }
  function openSpotifyReview() { page = "spotify"; spotifyPane.showReview() }
  function amount(n) { return Commons.I18n.formatNumber(n / 1073741824, 1) }
  function run(action, packageName) {
    if (busy) return
    const payload = action === "preview" || action === "enqueue" ? JSON.parse(input) : {}
    payload.action = action
    if (action === "enqueue") payload.signature = result?.signature
    if (action === "plan") { plan = null; payload.package = packageName }
    if (action === "install") { payload.package = plan.package; plan = null }
    if (action === "disk") payload.dest = options.dest
    helper.context = input
    helper.payload = JSON.stringify(payload)
    helper.operation = action
    helper.stdinEnabled = true
    helper.running = true
  }
  Process {
    id: helper
    property string payload
    property string context
    property string operation
    command: ["python3", decodeURIComponent(String(Qt.resolvedUrl("../toolbox.py")).replace(/^file:\/\//, ""))]
    onStarted: { write(payload); payload = ""; stdinEnabled = false }
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: {
        let data
        try { data = JSON.parse(text) }
        catch (e) { root.failure(root.trKey("invalid")); return }
        if (data.error) { root.failure(data.error); return }
        if (helper.operation === "plan") {
          if (root.visible && root.page === "doctor") root.plan = data
          return
        }
        if (helper.operation === "install") {
          root.plan = null
          Qt.callLater(() => root.run("doctor"))
          return
        }
        if (helper.operation === "doctor") { root.report = data; return }
        if (helper.operation === "enqueue") root.submitted()
        if (root.input !== helper.context) return
        root.freeBytes = data.free_bytes
        if (helper.operation !== "disk") root.result = data
      }
    }
  }
  JsonCommand {
    id: engine
    script: "engine.py"
    onSuccess: function(data) {
      if (data.engines) root.engines = data.engines
      else if (request[0] === "check") root.check = data
      else engine.run(["status"])
    }
    onFailure: message => root.failure(message)
  }
  RowLayout {
    Layout.fillWidth: true
    uniformCellSizes: true
    Repeater {
      model: ["batch", "spotify", "zip", "engines", "doctor"]
      delegate: Action {
        required property string modelData
        Layout.fillWidth: true
        selected: root.page === modelData
        text: root.trKey(modelData)
        onClicked: {
          root.page = modelData
          if (modelData === "engines" && !root.busy) engine.run(["status"])
          if (modelData === "doctor" && !root.report) root.run("doctor")
        }
      }
    }
  }
  Label { visible: root.busy; text: root.trKey("busy") }
  Spotify {
    id: spotifyPane
    Layout.fillWidth: true
    visible: root.visible && root.page === "spotify"
    catalog: root.catalog
    folder: root.options.dest || ""
    options: root.options
    onFailure: message => root.failure(message)
    onQueued: (added, skipped, reviewCount) => {
      root.submitted()
      root.spotifyQueued(added, skipped, reviewCount)
    }
    onReviewNeeded: (sessionName, queuedCount, reviewCount) => root.spotifyReviewNeeded(sessionName, queuedCount, reviewCount)
  }
  Archive {
    Layout.fillWidth: true
    visible: root.visible && root.page === "zip"
    catalog: root.catalog
    onFailure: message => root.failure(message)
  }
  ColumnLayout {
    visible: root.page === "batch"
    Layout.fillWidth: true
    spacing: Style.space(8)
    RowLayout {
      Layout.fillWidth: true
      Action { text: root.trKey("paste"); selected: !root.fromFile; onClicked: root.fromFile = false }
      Action { text: root.trKey("file"); selected: root.fromFile; onClicked: root.fromFile = true }
      Item { Layout.fillWidth: true }
      Action {
        text: root.trKey(root.duplicates ? "repeat" : "skip")
        selected: !root.duplicates
        onClicked: root.duplicates = !root.duplicates
      }
    }
    Controls.ScrollView {
      visible: !root.fromFile
      Layout.fillWidth: true
      Layout.preferredHeight: Style.space(105)
      clip: true
      Controls.TextArea {
        id: links
        KeyNavigation.tab: minimum
        KeyNavigation.priority: KeyNavigation.BeforeItem
        textFormat: TextEdit.PlainText
        wrapMode: TextEdit.WrapAnywhere
        selectByMouse: true
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
        color: Commons.Color.popups.text
        placeholderTextColor: Qt.alpha(color, 0.6)
        placeholderText: root.trKey("list")
        background: Rectangle { color: Qt.alpha(Commons.Color.popups.text, 0.045); border.color: Qt.alpha(Commons.Color.popups.text, 0.22) }
        onTextChanged: root.allowAuth = false
      }
    }
    TextField {
      id: file
      Layout.fillWidth: true
      visible: root.fromFile
      placeholderText: root.trKey("path")
      onTextChanged: root.allowAuth = false
    }
    RowLayout {
      Layout.fillWidth: true
      TextField { id: minimum; Layout.fillWidth: true; placeholderText: root.trKey("minimum"); validator: IntValidator { bottom: 0 } }
      Action { text: root.trKey("disk"); enabled: !root.busy; onClicked: root.run("disk") }
      Label { visible: root.freeBytes !== null; text: root.trKey("free").arg(root.amount(root.freeBytes)) }
    }
    Label { visible: root.signedIn; text: root.trKey("authWarning"); wrapMode: Text.Wrap }
    Action {
      visible: root.signedIn
      selected: root.allowAuth
      text: root.trKey("auth")
      onClicked: root.allowAuth = !root.allowAuth
    }
    RowLayout {
      Layout.fillWidth: true
      Action {
        enabled: !root.busy && (!root.signedIn || root.allowAuth) && !!(root.fromFile ? file.text.trim() : links.text.trim())
        text: root.trKey("preview")
        onClicked: root.run("preview")
      }
      Action {
        enabled: !root.busy && !!root.result?.dry_run && root.result.accepted > 0
        text: root.trKey("queue")
        onClicked: root.run("enqueue")
      }
      Label {
        visible: !!root.result
        wrapMode: Text.Wrap
        text: !root.result ? "" : root.result.dry_run
          ? root.trKey("summary").arg(root.result.accepted).arg(root.result.skipped_lines.length).arg(root.amount(root.result.free_bytes))
          : root.trKey("added").arg(root.result.accepted).arg(root.result.skipped_lines.length)
      }
    }
    Label { text: (root.result?.sites || []).join(" · "); visible: text.length > 0; wrapMode: Text.WrapAnywhere; maximumLineCount: 5 }
  }
  ColumnLayout {
    Layout.fillWidth: true
    visible: root.page === "engines"
    Dropdown {
      Layout.fillWidth: true
      options: ["stable", "nightly", "master"]
      value: root.channel
      enabled: !root.busy
      onChanged: value => { root.channel = value; root.check = null }
    }
    RowLayout {
      Layout.fillWidth: true
      Action { text: root.trKey("check"); enabled: !root.busy; onClicked: engine.run(["check", root.channel]) }
      Action {
        readonly property bool automatic: !!root.engines[root.channel]?.auto
        enabled: !root.busy && (!!root.engines[root.channel]?.installed || automatic)
        text: root.trKey("auto") + " · " + root.trKey(automatic ? "on" : "off")
        selected: automatic
        onClicked: engine.run(["auto", root.channel, automatic ? "off" : "on"])
      }
      Action { visible: !!root.check; text: root.trKey("notes"); onClicked: Qt.openUrlExternally(root.check.notes) }
    }
    Label { visible: !!root.check; text: root.trKey(root.check?.available ? "new" : "current") }
    Label { text: root.trKey("updateHint"); wrapMode: Text.Wrap }
  }
  ColumnLayout {
    Layout.fillWidth: true
    visible: root.page === "doctor"
    Action { text: root.trKey("scan"); enabled: !root.busy; onClicked: root.run("doctor") }
    Label { text: root.trKey("need"); wrapMode: Text.Wrap }
    Label {
      visible: !!root.report
      text: ["yt-dlp " + (root.report?.engines.system.version || "—"),
        "EJS " + (root.report?.engines.system.ejs || "—"), root.report?.engines.system.javascript || ""].join("  ·  ")
    }
    ColumnLayout {
      Layout.fillWidth: true
      visible: !!root.plan
      Label { text: root.trKey("packagePrompt").arg(root.plan?.package || ""); wrapMode: Text.Wrap }
      Label { text: root.plan?.packages || ""; wrapMode: Text.WrapAnywhere }
      Label { text: root.plan?.command || ""; wrapMode: Text.WrapAnywhere; opacity: 0.75 }
      RowLayout {
        Action { text: root.trKey("authorize"); enabled: !root.busy; onClicked: root.run("install") }
        Action { text: root.catalog.t("cancel"); enabled: !root.busy; onClicked: root.plan = null }
      }
    }
    Repeater {
      model: root.report?.packages || []
      delegate: RowLayout {
        id: programRow
        required property var modelData
        Layout.fillWidth: true
        Label { text: modelData.program }
        Label { text: root.trKey(modelData.found ? "found" : "missing") }
        Action {
          text: root.catalog.t("advanced.install")
          visible: !programRow.modelData.found
          enabled: !root.busy
          onClicked: root.run("plan", programRow.modelData.package)
        }
      }
    }
  }
}
