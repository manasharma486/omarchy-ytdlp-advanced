pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as Controls
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// Tools: a hub of cards, each opening one tool full-panel with a sub-header
// that leads back. page: "" (hub) | "batch" | "spotify" | "studio" | "zip".
ColumnLayout {
  id: root
  required property var catalog
  required property var options
  // False while the link's site settings are being resolved or an option is
  // invalid: tools that queue downloads with `options` wait for it.
  property bool ready: true
  signal submitted()
  signal failure(string message)
  signal spotifyQueued(int added, int skipped, int reviewCount)
  signal spotifyReviewNeeded(string sessionName, int queuedCount, int reviewCount)
  spacing: Style.space(8)

  property string page: ""
  readonly property var pages: [
    {name: "batch", icon: "\u{F126F}"}, {name: "spotify", icon: "\u{F04C7}"},
    {name: "studio", icon: "\u{F0A17}"}, {name: "zip", icon: "\u{F07B9}"}
  ]
  // True while Studio's file chooser is up, so the panel can yield to it.
  readonly property bool choosing: studio.choosing
  property bool fromFile: false
  property bool duplicates: false
  property bool allowAuth: false
  property var result: null
  property var freeBytes: null
  readonly property bool signedIn: !!(options.browser || options.cookies_file || options.proxy || options.referer || Object.keys(options.headers || {}).length)
  readonly property bool busy: helper.running
  readonly property string input: JSON.stringify({file: fromFile ? file.text.trim() : "",
      links: fromFile ? "" : links.text, options: options, minimum: minimum.text,
      allowAuth: allowAuth, duplicates: duplicates})
  onInputChanged: { result = null; freeBytes = null }
  onOptionsChanged: allowAuth = false
  onFromFileChanged: allowAuth = false
  function trKey(key) { return catalog.t("tools." + key) }
  function startSpotify(url) { page = "spotify"; spotifyPane.startFromUrl(url) }
  function openSpotifyReview() { page = "spotify"; spotifyPane.showReview() }
  function openStudio(path) { page = "studio"; studio.openFile(path) }
  // Leaves the open tool for the hub. False when the hub is already showing.
  function goBack() {
    if (page === "") return false
    page = ""
    return true
  }
  function amount(n) { return Commons.I18n.formatNumber(n / 1073741824, 1) }
  function run(action) {
    if (busy) return
    const payload = action === "preview" || action === "enqueue" ? JSON.parse(input) : {}
    payload.action = action
    if (action === "enqueue") payload.signature = result?.signature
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
        if (helper.operation === "enqueue") root.submitted()
        if (root.input !== helper.context) return
        root.freeBytes = data.free_bytes
        if (helper.operation !== "disk") root.result = data
      }
    }
  }

  GridLayout {
    visible: root.page === ""
    Layout.fillWidth: true
    columns: 2
    uniformCellWidths: true
    columnSpacing: Style.space(10)
    rowSpacing: Style.space(10)
    Repeater {
      model: root.pages
      delegate: Card {
        required property var modelData
        Layout.fillWidth: true
        Layout.fillHeight: true
        interactive: true
        icon: modelData.icon
        title: root.catalog.t("hub." + modelData.name)
        description: root.catalog.t("hub." + modelData.name + "Hint")
        onClicked: root.page = modelData.name
      }
    }
  }
  SubHeader {
    visible: root.page !== ""
    title: root.page === "" ? "" : root.catalog.t("hub." + root.page)
    backLabel: root.catalog.t("hub.back")
    onBack: root.goBack()
  }
  Label { visible: root.busy && root.page === "batch"; text: root.trKey("busy"); muted: true }
  Spotify {
    id: spotifyPane
    Layout.fillWidth: true
    visible: root.visible && root.page === "spotify"
    enabled: root.ready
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
    enabled: root.ready
    catalog: root.catalog
    onFailure: message => root.failure(message)
  }
  Studio {
    id: studio
    Layout.fillWidth: true
    visible: root.visible && root.page === "studio"
    catalog: root.catalog
    onFailure: message => root.failure(message)
  }
  ColumnLayout {
    visible: root.page === "batch"
    enabled: root.ready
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
}
