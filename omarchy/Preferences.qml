pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons
import qs.Ui

ColumnLayout {
  id: prefs
  required property var catalog
  required property string link
  required property var options
  signal failure(string message)
  signal applyOptions(var values)
  signal presetsChanged()
  property var sites: ({})
  property bool loaded: false
  property string selectedHost: ""
  property string appliedHost: ""
  property string message: ""
  property int days: 7
  property var report: ({})
  property bool confirming: false
  property string digest: ""
  readonly property bool resolving: !!selectedHost && !loaded && library.running
  readonly property var hosts: Object.keys(sites).sort()
  readonly property var counts: report.counts || ({})
  readonly property int attempts: (counts.completed || 0) + (counts.failed || 0)
  readonly property int peak: Math.max(0, ...(report.daily || []))
  spacing: Style.space(8)

  function trKey(key) { return catalog.t("prefs." + key) }
  function number(value, decimals) { return Commons.I18n.formatNumber(value, decimals || 0) }

  function hostname(value) {
    // Match only an exact ASCII host. Credentials and ambiguous authority syntax are rejected.
    if (typeof value !== "string" || value.length > 8192 || /[\s\\]/.test(value)) return ""
    const match = /^https?:\/\/([a-z0-9.-]+)(?::([0-9]{1,5}))?(?:[/?#]|$)/i.exec(value)
    if (!match || (match[2] && (Number(match[2]) < 1 || Number(match[2]) > 65535))) return ""
    const name = match[1].toLowerCase().replace(/\.$/, "")
    return name.length <= 253 && name.split(".").every(label =>
      /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(label)) ? name : ""
  }

  function portable() {
    let clean = {}
    const keys = ["mode", "quality", "audio_format", "audio_bitrate", "speed", "fragments",
      "connections", "rate", "max_filesize", "codec", "container", "fps", "dynamic_range",
      "audio_language", "languages", "sub_format", "sub_source", "write_subs", "embed_subs",
      "embed_metadata", "embed_thumbnail", "embed_chapters"]
    for (const key of keys) if (options[key] !== undefined) clean[key] = options[key]
    return clean
  }

  function applyCurrent(fromLookup) {
    if (!fromLookup && hostname(link) !== selectedHost) return
    if (selectedHost && hosts.includes(selectedHost)) {
      appliedHost = selectedHost
      applyOptions(Object.assign({}, sites[selectedHost]))
    } else if (appliedHost) {
      appliedHost = ""
      applyOptions({})
    }
  }

  function lookup(url) {
    const next = hostname(url)
    if (next === selectedHost && loaded) return
    selectedHost = next
    if (loaded || !next) applyCurrent(true)
    else if (!library.running) library.run(["sites"])
  }

  function refresh() {
    if (!library.running) library.run(["sites"])
    stats.run(["report", String(days)])
  }
  onVisibleChanged: if (visible) Qt.callLater(refresh)
  Component.onCompleted: if (visible) Qt.callLater(refresh)

  JsonCommand {
    id: library
    script: "preferences.py"
    onSuccess: function(result) {
      const changed = JSON.stringify(prefs.sites[prefs.selectedHost]) !== JSON.stringify(result.sites[prefs.selectedHost])
      prefs.sites = result.sites
      prefs.loaded = true
      if (changed || prefs.appliedHost !== prefs.selectedHost) prefs.applyCurrent()
      if (request[0] === "set") prefs.message = prefs.trKey("saved").arg(request[1])
      if (request[0] === "forget") prefs.message = prefs.trKey("removed").arg(request[1])
    }
    onFailure: message => prefs.failure(message)
  }
  JsonCommand {
    id: transfer
    script: "preferences.py"
    onSuccess: function(result) {
      if (request[1] !== file.text.trim()) return
      const action = request[0]
      prefs.confirming = action === "preview"
      prefs.digest = result.digest || ""
      let text = prefs.trKey(prefs.confirming ? "preview" : action + "ed")
        .arg(prefs.number(result.presets)).arg(prefs.number(result.sites))
      if (prefs.confirming) text = text.arg(prefs.number(result.skipped))
      if (action === "export") text = text.arg(prefs.number(result.omitted))
      prefs.message = text
      if (action === "import") {
        library.run(["sites"])
        prefs.presetsChanged()
      }
    }
    onFailure: function(message) {
      prefs.confirming = false
      prefs.failure(message)
    }
  }
  JsonCommand {
    id: stats
    script: "preferences.py"
    onSuccess: result => { if (Number(request[1]) === prefs.days) prefs.report = result }
    onFailure: message => prefs.failure(message)
  }

  RowLayout {
    Layout.fillWidth: true
    Label { text: prefs.trKey("sites"); font.bold: true }
    Action {
      enabled: !!prefs.selectedHost && !library.running
      text: prefs.selectedHost ? prefs.trKey("set").arg(prefs.selectedHost) : prefs.trKey("missing")
      Layout.maximumWidth: Style.space(320)
      onClicked: library.run(["set", prefs.selectedHost, JSON.stringify(prefs.portable())])
    }
  }
  Label { text: prefs.trKey("hint"); wrapMode: Text.Wrap; opacity: 0.75 }
  Repeater {
    model: prefs.hosts
    delegate: RowLayout {
      id: site
      required property string modelData
      Layout.fillWidth: true
      Label { text: site.modelData; font.bold: prefs.appliedHost === site.modelData }
      Label { text: prefs.catalog.t(prefs.sites[site.modelData]?.mode || "video") }
      Action {
        text: prefs.catalog.t("forget")
        enabled: !library.running
        onClicked: library.run(["forget", site.modelData])
      }
    }
  }
  PanelSeparator { Layout.fillWidth: true }
  Label { text: prefs.trKey("transfer"); font.bold: true }
  Label { text: prefs.trKey("transferHint"); wrapMode: Text.Wrap; opacity: 0.75 }
  TextField {
    id: file
    Layout.fillWidth: true
    maximumLength: 2048
    placeholderText: prefs.trKey("file")
    enabled: !transfer.running
    onTextChanged: { prefs.confirming = false; prefs.message = "" }
  }
  RowLayout {
    Layout.fillWidth: true
    enabled: !!file.text.trim() && !transfer.running
    Action {
      text: prefs.trKey("export")
      onClicked: transfer.run(["export", file.text.trim()])
    }
    Action {
      text: prefs.trKey(prefs.confirming ? "apply" : "import")
      onClicked: transfer.run(prefs.confirming ? ["import", file.text.trim(), "--expected", prefs.digest] : ["preview", file.text.trim()])
    }
  }
  Label { visible: !!text; text: prefs.message; wrapMode: Text.Wrap }
  PanelSeparator { Layout.fillWidth: true }
  RowLayout {
    Layout.fillWidth: true
    Label { text: prefs.trKey("report"); font.bold: true }
    Repeater {
      model: [7, 30, 90]
      delegate: Action {
        required property int modelData
        text: prefs.trKey("days").arg(prefs.number(modelData))
        selected: prefs.days === modelData
        onClicked: {
          prefs.days = modelData
          stats.run(["report", String(modelData)])
        }
      }
    }
    Action { text: prefs.trKey("refresh"); onClicked: prefs.refresh() }
  }
  Label { visible: !stats.running && !prefs.report.total; text: prefs.trKey("noJobs") }
  ColumnLayout {
    Layout.fillWidth: true
    visible: !!prefs.report.total
    spacing: Style.space(5)
    Label {
      text: prefs.trKey("results").arg(prefs.number(prefs.counts.completed || 0))
        .arg(prefs.number(prefs.counts.failed || 0)).arg(prefs.number(prefs.counts.cancelled || 0))
      wrapMode: Text.Wrap
    }
    Label {
      visible: prefs.attempts > 0
      text: prefs.trKey("performance").arg(prefs.number(100 * (prefs.counts.completed || 0) / Math.max(1, prefs.attempts), 1))
        .arg(prefs.number((prefs.report.average || 0) / 60, 1)).arg(prefs.number((prefs.report.bytes || 0) / 1048576, 1))
      wrapMode: Text.Wrap
    }
    RowLayout {
      Layout.fillWidth: true
      Layout.preferredHeight: Style.space(44)
      spacing: Style.space(1)
      Repeater {
        model: prefs.report.daily || []
        delegate: Rectangle {
          required property int modelData
          Layout.fillWidth: true
          Layout.alignment: Qt.AlignBottom
          Layout.preferredHeight: Math.max(1, Style.space(44) * modelData / Math.max(1, prefs.peak))
          color: Commons.Color.popups.text
          opacity: modelData ? 0.8 : 0.2
        }
      }
    }
    Label {
      text: prefs.trKey("daily").arg(prefs.report.first || "").arg(prefs.report.last || "").arg(prefs.number(prefs.peak))
      wrapMode: Text.Wrap
    }
    Repeater {
      model: prefs.report.modes || []
      delegate: RowLayout {
        id: modeRow
        required property var modelData
        Layout.fillWidth: true
        Label { text: prefs.catalog.t(modeRow.modelData[0]) }
        Label { text: prefs.number(modeRow.modelData[1]); horizontalAlignment: Text.AlignRight }
      }
    }
    Label { text: prefs.trKey("explain"); wrapMode: Text.Wrap; opacity: 0.75 }
  }
}
