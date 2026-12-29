pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// Settings: General, site rules with statistics and backup, Engine,
// Diagnostics and About, as stacked collapsible sections.
//
// It also answers two questions for the panel while it is not showing: which
// saved site settings apply to the current link (the site* properties and
// signals, backed by Preferences), and whether something needs attention.
ColumnLayout {
  id: root

  required property var catalog
  // The link in the composer; site rules are looked up for its host.
  required property string link
  required property var options
  required property bool watchClipboard
  required property int concurrency
  // True once the panel is open. The first time, the local engine status is
  // read so the health dot can show without visiting this page.
  property bool active: false
  property color foreground: Commons.Color.popups.text

  // Site-rule lookup state for the composer's link.
  readonly property string siteLink: preferences.link
  readonly property string siteHost: preferences.selectedHost
  readonly property bool siteLoaded: preferences.loaded
  readonly property bool siteResolving: preferences.resolving

  readonly property string channelInUse: options.engine || "system"
  readonly property bool engineMissing: engines[channelInUse]?.installed === false
  readonly property bool programMissing: {
    const required = channelInUse === "system" ? ["yt-dlp", "ffmpeg", "ffprobe"] : ["ffmpeg", "ffprobe"]
    if (report?.packages) return report.packages.some(item => required.includes(item.program) && !item.found)
    return !!dependencies && (!dependencies.ffmpeg || !dependencies.ffprobe)
  }
  readonly property bool needsAttention: engineMissing || programMissing

  signal failure(string message)
  signal watchClipboardToggled()
  signal concurrencyChosen(int value)
  // A lookup for a new link began; then either applyOptions() or siteLookupFailed().
  signal siteLookupStarted()
  signal siteLookupFailed(string message)
  signal applyOptions(var values)
  signal presetsChanged()

  // Opens the section that explains the health dot.
  function showAttention() {
    if (engineMissing) engineSection.expanded = true
    if (programMissing || !engineMissing) diagnosticsSection.expanded = true
    if (!report) run("doctor")
  }

  property bool statusRead: false
  onActiveChanged: {
    if (!active || statusRead) return
    statusRead = true
    engine.run(["status"])
  }
  onVisibleChanged: if (!visible) plan = null

  // Engine (update channels).
  property var engines: ({})
  property var dependencies: null
  property string channel: "nightly"
  property var check: null
  // Diagnostics (dependency report and package installs).
  property var report: null
  property var plan: null
  readonly property bool busy: helper.running || engine.running

  function run(action, packageName) {
    if (helper.running) return
    const payload = {action: action}
    if (action === "plan") { plan = null; payload.package = packageName }
    if (action === "install") { payload.package = plan.package; plan = null }
    helper.payload = JSON.stringify(payload)
    helper.operation = action
    helper.stdinEnabled = true
    helper.running = true
  }
  Process {
    id: helper
    property string payload
    property string operation
    command: ["python3", decodeURIComponent(String(Qt.resolvedUrl("../toolbox.py")).replace(/^file:\/\//, ""))]
    onStarted: { write(payload); payload = ""; stdinEnabled = false }
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: {
        let data
        try { data = JSON.parse(text) }
        catch (e) { root.failure(root.catalog.t("tools.invalid")); return }
        if (data.error) { root.failure(data.error); return }
        if (helper.operation === "plan") {
          if (root.visible && diagnosticsSection.expanded) root.plan = data
          return
        }
        if (helper.operation === "install") {
          root.plan = null
          Qt.callLater(() => root.run("doctor"))
          return
        }
        if (helper.operation === "doctor") root.report = data
      }
    }
  }
  JsonCommand {
    id: engine
    script: "engine.py"
    onSuccess: function(data) {
      if (data.engines) {
        root.engines = data.engines
        root.dependencies = data.dependencies || null
      } else if (request[0] === "check") root.check = data
      else engine.run(["status"])
    }
    onFailure: message => root.failure(message)
  }

  spacing: Style.space(10)

  Section {
    title: root.catalog.t("settings.general")
    expanded: true
    Toggle {
      Layout.fillWidth: true
      foreground: root.foreground
      titleSize: Style.font.body
      label: root.catalog.t("monitorClipboard")
      description: root.catalog.t("monitorHint")
      checked: root.watchClipboard
      onClicked: root.watchClipboardToggled()
    }
    RowLayout {
      Layout.fillWidth: true
      Layout.leftMargin: Style.spacing.rowPaddingX
      spacing: Style.space(8)
      ColumnLayout {
        Layout.fillWidth: true
        spacing: Style.spacing.xs
        Label { text: root.catalog.t("parallel"); color: root.foreground; font.pixelSize: Style.font.body; font.bold: true }
        Label { text: root.catalog.t("settings.parallelHint"); color: root.foreground; muted: true; wrapMode: Text.Wrap }
      }
      Dropdown {
        id: parallel
        Layout.preferredWidth: Style.space(74)
        foreground: root.foreground
        showLabel: false
        options: ["1", "2", "3", "4", "5", "6", "7", "8"]
        Binding { target: parallel; property: "value"; value: String(root.concurrency) }
        onChanged: value => root.concurrencyChosen(Number(value))
      }
    }
  }

  Section {
    title: root.catalog.t("settings.sites")
    summary: preferences.hosts.length > 0 ? Commons.I18n.formatNumber(preferences.hosts.length) : ""
    // Stays instantiated while collapsed or while another page shows: the
    // composer's link is resolved against its saved sites.
    Preferences {
      id: preferences
      Layout.fillWidth: true
      catalog: root.catalog
      link: root.link
      options: root.options
      // Use this binding's change signal so lookup sees the new host
      // synchronously even when its cache is already populated.
      onLinkChanged: {
        root.siteLookupStarted()
        preferences.lookup(link)
      }
      onFailure: message => root.siteLookupFailed(message)
      onApplyOptions: values => root.applyOptions(values)
      onPresetsChanged: root.presetsChanged()
    }
  }

  Section {
    id: engineSection
    title: root.catalog.t("settings.engine")
    summary: root.engineMissing ? root.catalog.t("settings.engineMissing")
      : [root.channelInUse, root.engines[root.channelInUse]?.version || ""].filter(Boolean).join("  ·  ")
    count: root.engineMissing ? 1 : 0
    onToggled: expanded => { if (expanded && !engine.running) engine.run(["status"]) }
    Dropdown {
      Layout.fillWidth: true
      foreground: root.foreground
      options: ["stable", "nightly", "master"]
      value: root.channel
      enabled: !root.busy
      onChanged: value => { root.channel = value; root.check = null }
    }
    RowLayout {
      Layout.fillWidth: true
      Action { text: root.catalog.t("tools.check"); enabled: !root.busy; onClicked: engine.run(["check", root.channel]) }
      Action {
        readonly property bool automatic: !!root.engines[root.channel]?.auto
        enabled: !root.busy && (!!root.engines[root.channel]?.installed || automatic)
        text: root.catalog.t("tools.auto") + " · " + (automatic ? root.catalog.t("tools.on") : root.catalog.t("tools.off"))
        selected: automatic
        onClicked: engine.run(["auto", root.channel, automatic ? "off" : "on"])
      }
      Action { visible: !!root.check; text: root.catalog.t("tools.notes"); onClicked: Qt.openUrlExternally(root.check.notes) }
      Item { Layout.fillWidth: true }
      Label { visible: root.busy; Layout.fillWidth: false; text: root.catalog.t("tools.busy"); muted: true }
    }
    Label { visible: !!root.check; text: root.check?.available ? root.catalog.t("tools.new") : root.catalog.t("tools.current") }
    Label { text: root.catalog.t("tools.updateHint"); wrapMode: Text.Wrap; muted: true }
  }

  Section {
    id: diagnosticsSection
    title: root.catalog.t("settings.diagnostics")
    summary: root.programMissing ? root.catalog.t("settings.programMissing") : ""
    count: root.programMissing ? 1 : 0
    onToggled: expanded => {
      if (expanded && !root.report) root.run("doctor")
      if (!expanded) root.plan = null
    }
    RowLayout {
      Layout.fillWidth: true
      Action { text: root.catalog.t("tools.scan"); enabled: !root.busy; onClicked: root.run("doctor") }
      Item { Layout.fillWidth: true }
      Label { visible: root.busy; Layout.fillWidth: false; text: root.catalog.t("tools.busy"); muted: true }
    }
    Label { text: root.catalog.t("tools.need"); wrapMode: Text.Wrap; muted: true }
    Label {
      visible: !!root.report
      text: ["yt-dlp " + (root.report?.engines.system.version || "—"),
        "EJS " + (root.report?.engines.system.ejs || "—"), root.report?.engines.system.javascript || ""].join("  ·  ")
    }
    ColumnLayout {
      Layout.fillWidth: true
      visible: !!root.plan
      Label { text: root.catalog.t("tools.packagePrompt").arg(root.plan?.package || ""); wrapMode: Text.Wrap }
      Label { text: root.plan?.packages || ""; wrapMode: Text.WrapAnywhere }
      Label { text: root.plan?.command || ""; wrapMode: Text.WrapAnywhere; opacity: 0.75 }
      RowLayout {
        Action { text: root.catalog.t("tools.authorize"); enabled: !root.busy; onClicked: root.run("install") }
        Action { text: root.catalog.t("cancel"); enabled: !root.busy; onClicked: root.plan = null }
      }
    }
    Repeater {
      model: root.report?.packages || []
      delegate: RowLayout {
        id: programRow
        required property var modelData
        Layout.fillWidth: true
        Label { text: programRow.modelData.program }
        Label {
          visible: programRow.modelData.found
          Layout.fillWidth: false
          text: root.catalog.t("tools.found")
          muted: true
        }
        Badge {
          visible: !programRow.modelData.found
          tone: "urgent"
          text: root.catalog.t("tools.missing")
        }
        Action {
          text: root.catalog.t("advanced.install")
          visible: !programRow.modelData.found
          enabled: !root.busy
          onClicked: root.run("plan", programRow.modelData.package)
        }
      }
    }
  }

  Section {
    title: root.catalog.t("settings.about")
    summary: manifest.version ? root.catalog.t("settings.version").arg(manifest.version) : ""
    FileView {
      id: manifest
      readonly property string version: {
        try { return String(JSON.parse(text()).version || "") } catch (e) { return "" }
      }
      path: decodeURIComponent(String(Qt.resolvedUrl("../manifest.json")).replace(/^file:\/\//, ""))
      blockLoading: true
    }
    RowLayout {
      Layout.fillWidth: true
      Label {
        text: manifest.version ? "yt-dlp Advanced  ·  " + root.catalog.t("settings.version").arg(manifest.version) : "yt-dlp Advanced"
      }
      Action {
        iconText: "\u{F03CC}"
        iconSize: Style.font.body
        text: root.catalog.t("settings.readme")
        onClicked: Qt.openUrlExternally("https://github.com/manasharma486/omarchy-ytdlp-advanced#readme")
      }
    }
  }
}
