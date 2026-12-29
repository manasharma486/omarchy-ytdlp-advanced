pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// Remembered sites, plus the state behind Statistics & backup.
//
// This item is the body of Settings → Remembered sites and must stay
// instantiated while hidden: `lookup(link)` resolves the saved settings of the
// composer's link, and the panel holds a download back until it has answered
// (`resolving`, `loaded`, `selectedHost`, `applyOptions`).
//
// SettingsView draws Settings → Statistics & backup from this same instance
// (report, totals and the backup functions).
//
// Nothing runs at load. `refresh()` reads the sites and the report, `lookup()`
// reads the sites once for the first link with a host.
ColumnLayout {
  id: prefs
  required property var catalog
  required property string link
  required property var options
  property color foreground: Commons.Color.popups.text
  signal failure(string message)
  signal applyOptions(var values)
  signal presetsChanged()
  property var sites: ({})
  property bool loaded: false
  property string selectedHost: ""
  // The site whose settings are on the composer's options now: the link's own
  // (applyCurrent) or one picked with "Apply now" (applySite). "" when none.
  property string appliedHost: ""
  // The link host that applyCurrent() last answered for. A site-list reply only
  // applies again when this differs, so "Apply now" and a reset both stay as they are.
  property string resolvedHost: ""
  // Whether the panel still holds site settings; it drops them on Reset, on a
  // preset and on loading a job's options.
  property bool patchApplied: true
  onPatchAppliedChanged: if (!patchApplied) appliedHost = ""
  // Result of the last site action, shown under the list.
  property string message: ""
  // Statistics.
  property int days: 7
  property var report: ({})
  // Reply of `extras.py stats`: every job still in the list, not only a period.
  property var totals: null
  // Backup.
  property string transferPath: ""
  property bool confirming: false
  property string digest: ""
  property string transferMessage: ""
  readonly property bool transferring: transfer.running
  readonly property bool reporting: stats.running
  readonly property bool resolving: !!selectedHost && !loaded && library.running
  readonly property bool saving: library.running
  readonly property var hosts: Object.keys(sites).sort()
  readonly property var counts: report.counts || ({})
  readonly property int attempts: (counts.completed || 0) + (counts.failed || 0)
  readonly property int peak: Math.max(0, ...(report.daily || []))
  spacing: Style.space(6)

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
    resolvedHost = selectedHost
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

  // "Apply now" on a row: use that site's settings for the link in the composer,
  // until a link from another site replaces them.
  function applySite(host) {
    if (!hosts.includes(host)) return
    appliedHost = host
    applyOptions(Object.assign({}, sites[host]))
  }
  function remember() {
    if (selectedHost && !library.running) library.run(["set", selectedHost, JSON.stringify(portable())])
  }
  function forgetSite(host) {
    if (!library.running) library.run(["forget", host])
  }

  // Called when the Settings page shows.
  function refresh() {
    if (!library.running) library.run(["sites"])
    stats.run(["report", String(days)])
    if (!overall.running) overall.run(["stats"])
  }
  function setDays(value) {
    days = value
    stats.run(["report", String(value)])
  }

  function setTransferPath(text) {
    transferPath = text.trim()
    confirming = false
    transferMessage = ""
  }
  function exportBackup() {
    if (transferPath && !transfer.running) transfer.run(["export", transferPath])
  }
  // Import is two steps: a preview that changes nothing, then the import of
  // exactly the previewed content (its digest).
  function previewBackup() {
    if (transferPath && !transfer.running) transfer.run(["preview", transferPath])
  }
  function cancelImport() {
    confirming = false
    transferMessage = ""
  }
  function importBackup() {
    if (transferPath && confirming && digest && !transfer.running)
      transfer.run(["import", transferPath, "--expected", digest])
  }

  JsonCommand {
    id: library
    script: "preferences.py"
    onSuccess: function(result) {
      const changed = JSON.stringify(prefs.sites[prefs.selectedHost]) !== JSON.stringify(result.sites[prefs.selectedHost])
      prefs.sites = result.sites
      prefs.loaded = true
      if (changed || prefs.resolvedHost !== prefs.selectedHost) prefs.applyCurrent()
      // The site applied by hand was forgotten: back to what the link's own site says.
      else if (prefs.appliedHost && !prefs.hosts.includes(prefs.appliedHost)) prefs.applyCurrent()
      if (request[0] === "set") prefs.message = prefs.trKey("saved").arg(request[1])
      if (request[0] === "forget") prefs.message = prefs.trKey("removed").arg(request[1])
    }
    onFailure: message => prefs.failure(message)
  }
  JsonCommand {
    id: transfer
    script: "preferences.py"
    onSuccess: function(result) {
      if (request[1] !== prefs.transferPath) return
      const action = request[0]
      prefs.confirming = action === "preview"
      prefs.digest = result.digest || ""
      let text = prefs.trKey(prefs.confirming ? "preview" : action + "ed")
        .arg(prefs.number(result.presets)).arg(prefs.number(result.sites))
      if (prefs.confirming) text = text.arg(prefs.number(result.skipped))
      if (action === "export") text = text.arg(prefs.number(result.omitted))
      prefs.transferMessage = text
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
  JsonCommand {
    id: overall
    script: "extras.py"
    onSuccess: result => prefs.totals = result
    onFailure: message => prefs.failure(message)
  }

  Label { text: prefs.trKey("hint"); color: prefs.foreground; wrapMode: Text.Wrap; muted: true }
  // Add: the site of the link that is in the composer.
  RowLayout {
    Layout.fillWidth: true
    Label {
      visible: !prefs.selectedHost
      color: prefs.foreground
      muted: true
      wrapMode: Text.Wrap
      text: prefs.trKey("missing")
    }
    Action {
      visible: !!prefs.selectedHost
      Layout.maximumWidth: Style.space(420)
      enabled: !prefs.saving
      iconText: "\u{F0415}"
      iconSize: Style.font.body
      text: prefs.trKey("set").arg(prefs.selectedHost)
      onClicked: prefs.remember()
    }
    Item { visible: !!prefs.selectedHost; Layout.fillWidth: true }
  }
  Label {
    visible: prefs.loaded && prefs.hosts.length === 0
    color: prefs.foreground
    muted: true
    text: prefs.trKey("none")
  }
  Repeater {
    model: prefs.hosts
    delegate: RowLayout {
      id: site
      required property string modelData
      readonly property bool applied: prefs.appliedHost === site.modelData
      Layout.fillWidth: true
      spacing: Style.space(8)
      Label {
        Layout.fillWidth: false
        Layout.maximumWidth: Style.space(260)
        text: site.modelData
        color: prefs.foreground
        font.bold: true
      }
      Label {
        color: prefs.foreground
        muted: true
        text: prefs.catalog.t(prefs.sites[site.modelData]?.mode || "video")
      }
      Badge { visible: site.applied; tone: "accent"; text: prefs.trKey("applied") }
      Action {
        visible: !site.applied
        text: prefs.trKey("use")
        onClicked: prefs.applySite(site.modelData)
      }
      IconAction {
        iconText: "\u{F0156}"
        tooltipText: prefs.trKey("forgetSite").arg(site.modelData)
        destructive: true
        enabled: !prefs.saving
        onClicked: prefs.forgetSite(site.modelData)
      }
    }
  }
  Label { visible: !!text; text: prefs.message; color: prefs.foreground; wrapMode: Text.Wrap; muted: true }

}
