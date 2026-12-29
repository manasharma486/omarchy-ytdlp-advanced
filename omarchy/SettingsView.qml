pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// The Settings page: General, Remembered sites, Health, Statistics & backup
// and About, as stacked collapsible sections under the panel's SubHeader.
//
// It also answers two questions for the panel while it is not showing: which
// remembered site settings apply to the composer's link (the site* properties
// and signals, backed by Preferences), and whether something needs attention
// (the dot on the gear, backed by Health).
//
// Nothing runs at load. `active` (the panel opened) reads the local engine
// status once; showing the page reads the sites, the report and the health
// check. Everything else waits for its button.
ColumnLayout {
  id: root

  required property var catalog
  // The link in the composer; remembered sites are looked up for its host.
  required property string link
  required property var options
  // Fill in a link from the clipboard when the panel opens.
  required property bool watchClipboard
  required property int concurrency
  // True once the panel is open.
  property bool active: false
  property color foreground: Commons.Color.popups.text

  // Site lookup state for the composer's link.
  readonly property string siteLink: preferences.link
  readonly property string siteHost: preferences.selectedHost
  readonly property bool siteLoaded: preferences.loaded
  readonly property bool siteResolving: preferences.resolving
  // Whether the panel's options still carry site settings (its site patch is
  // not empty). The panel binds it; the "Applied" badge follows it.
  property bool siteApplied: true

  // Health, as the panel and the render scripts know it.
  property alias engines: health.engines
  property alias dependencies: health.dependencies
  property alias report: health.report
  property alias plan: health.plan
  property alias channel: health.channel
  property alias check: health.check
  property alias musicSearch: health.musicSearch
  property alias service: health.service
  readonly property bool busy: health.busy
  readonly property bool engineMissing: health.engineMissing
  readonly property bool programMissing: health.programMissing
  readonly property bool needsAttention: health.needsAttention

  signal failure(string message)
  signal watchClipboardToggled()
  signal concurrencyChosen(int value)
  // A default download option was changed here ("completion", "engine");
  // `undefined` removes the key. The panel maps it to its change(key, value).
  signal optionChanged(string key, var value)
  // A lookup for a new link began; then either applyOptions() or siteLookupFailed().
  signal siteLookupStarted()
  signal siteLookupFailed(string message)
  signal applyOptions(var values)
  signal presetsChanged()

  // Opens the section that explains the dot on the gear.
  function showAttention() { health.showAttention() }
  function run(action, packageName) { health.run(action, packageName) }

  onVisibleChanged: if (visible) preferences.refresh()

  spacing: Style.space(10)

  // A setting that is on or off: the whole line is the control.
  component SwitchRow: Item {
    id: line
    property string label: ""
    property bool checked: false
    property color foreground: Commons.Color.popups.text
    signal clicked()

    Layout.fillWidth: true
    implicitHeight: Math.max(content.implicitHeight, Style.spacing.controlHeight)
    activeFocusOnTab: true
    Keys.onReturnPressed: line.clicked()
    Keys.onEnterPressed: line.clicked()
    Keys.onSpacePressed: line.clicked()
    Accessible.role: Accessible.CheckBox
    Accessible.name: label
    Accessible.checkable: true
    Accessible.checked: checked

    RowLayout {
      id: content
      anchors.left: parent.left
      anchors.right: parent.right
      anchors.verticalCenter: parent.verticalCenter
      spacing: Style.space(8)
      Label {
        text: line.label
        color: line.foreground
        font.pixelSize: Style.font.body
        wrapMode: Text.Wrap
        elide: Text.ElideNone
      }
      ToggleSwitch {
        checked: line.checked
        interactive: false
        cursorRing: true
        hasCursor: line.activeFocus || pointer.containsMouse
        foreground: line.foreground
      }
    }
    MouseArea {
      id: pointer
      anchors.fill: parent
      hoverEnabled: true
      cursorShape: Qt.PointingHandCursor
      onClicked: {
        line.forceActiveFocus()
        line.clicked()
      }
    }
  }

  Section {
    title: root.catalog.t("settings.general")
    foreground: root.foreground
    expanded: true
    SwitchRow {
      foreground: root.foreground
      label: root.catalog.t("settings.clipboardOpen")
      checked: root.watchClipboard
      onClicked: root.watchClipboardToggled()
    }
    // On = the default "when a download finishes" option is "notify".
    SwitchRow {
      foreground: root.foreground
      label: root.catalog.t("settings.notify")
      checked: root.options.completion === "notify"
      onClicked: root.optionChanged("completion", checked ? undefined : "notify")
    }
    RowLayout {
      Layout.fillWidth: true
      spacing: Style.space(8)
      Label {
        text: root.catalog.t("settings.parallel")
        color: root.foreground
        font.pixelSize: Style.font.body
      }
      Dropdown {
        id: parallel
        Layout.preferredWidth: Style.space(74)
        foreground: root.foreground
        showLabel: false
        options: ["1", "2", "3", "4", "5", "6", "7", "8"]
        Accessible.name: root.catalog.t("settings.parallel")
        Binding { target: parallel; property: "value"; value: String(root.concurrency) }
        onChanged: value => root.concurrencyChosen(Number(value))
      }
    }
  }

  Section {
    title: root.catalog.t("settings.sites")
    foreground: root.foreground
    summary: !preferences.loaded || preferences.hosts.length === 0 ? ""
      : preferences.hosts.length === 1 ? root.catalog.t("settings.sitesOne")
      : root.catalog.t("settings.sitesMany").arg(Commons.I18n.formatNumber(preferences.hosts.length))
    // Stays instantiated while collapsed or while another page shows: the
    // composer's link is resolved against the remembered sites.
    Preferences {
      id: preferences
      Layout.fillWidth: true
      catalog: root.catalog
      foreground: root.foreground
      link: root.link
      options: root.options
      patchApplied: root.siteApplied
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

  Health {
    id: health
    catalog: root.catalog
    foreground: root.foreground
    options: root.options
    active: root.active
    shown: root.visible
    onFailure: message => root.failure(message)
    onOptionChanged: (key, value) => root.optionChanged(key, value)
  }

  Section {
    title: root.catalog.t("settings.stats")
    foreground: root.foreground
    // The summary is about this week, so it shows for the 7-day report only.
    summary: {
      const count = preferences.counts.completed || 0
      if (preferences.days !== 7 || !preferences.report.total || count === 0) return ""
      return count === 1 ? root.catalog.t("settings.weekOne")
        : root.catalog.t("settings.weekMany").arg(Commons.I18n.formatNumber(count))
    }
    RowLayout {
      Layout.fillWidth: true
      spacing: Style.space(8)
      Label { text: preferences.trKey("report"); color: root.foreground; font.bold: true }
      Segmented {
        value: String(preferences.days)
        items: [7, 30, 90].map(count => ({value: String(count), label: preferences.trKey("days").arg(preferences.number(count))}))
        Accessible.name: preferences.trKey("period")
        onChanged: value => preferences.setDays(Number(value))
      }
    }
    // The line that used to sit above the history list.
    Label {
      visible: (preferences.totals?.total || 0) > 0
      color: root.foreground
      wrapMode: Text.Wrap
      text: preferences.trKey("allTime").arg(preferences.number(preferences.totals?.counts?.completed || 0))
        .arg(preferences.number(preferences.totals?.counts?.failed || 0))
        .arg(preferences.number((preferences.totals?.output_bytes || 0) / 1048576, 1))
    }
    Label {
      visible: !preferences.reporting && !preferences.report.total
      color: root.foreground
      muted: true
      text: preferences.trKey("noJobs")
    }
    ColumnLayout {
      Layout.fillWidth: true
      visible: !!preferences.report.total
      spacing: Style.space(5)
      Label {
        color: root.foreground
        text: preferences.trKey("results").arg(preferences.number(preferences.counts.completed || 0))
          .arg(preferences.number(preferences.counts.failed || 0)).arg(preferences.number(preferences.counts.cancelled || 0))
        wrapMode: Text.Wrap
      }
      Label {
        visible: preferences.attempts > 0
        color: root.foreground
        text: preferences.trKey("performance")
          .arg(preferences.number(100 * (preferences.counts.completed || 0) / Math.max(1, preferences.attempts), 1))
          .arg(preferences.number((preferences.report.average || 0) / 60, 1))
          .arg(preferences.number((preferences.report.bytes || 0) / 1048576, 1))
        wrapMode: Text.Wrap
      }
      RowLayout {
        Layout.fillWidth: true
        Layout.preferredHeight: Style.space(44)
        spacing: Style.space(1)
        Repeater {
          model: preferences.report.daily || []
          delegate: Rectangle {
            required property int modelData
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignBottom
            Layout.preferredHeight: Math.max(1, Style.space(44) * modelData / Math.max(1, preferences.peak))
            color: root.foreground
            opacity: modelData ? 0.8 : 0.2
          }
        }
      }
      Label {
        color: root.foreground
        muted: true
        text: preferences.trKey("daily").arg(preferences.report.first || "").arg(preferences.report.last || "")
          .arg(preferences.number(preferences.peak))
        wrapMode: Text.Wrap
      }
      Repeater {
        model: preferences.report.modes || []
        delegate: RowLayout {
          id: modeRow
          required property var modelData
          Layout.fillWidth: true
          Label { text: preferences.catalog.t(modeRow.modelData[0]); color: root.foreground }
          Label {
            text: preferences.number(modeRow.modelData[1])
            color: root.foreground
            horizontalAlignment: Text.AlignRight
          }
        }
      }
      Label { text: preferences.trKey("explain"); color: root.foreground; wrapMode: Text.Wrap; muted: true }
    }

    PanelSeparator { Layout.fillWidth: true; foreground: root.foreground }

    Label { text: preferences.trKey("transfer"); color: root.foreground; font.bold: true }
    Label { text: preferences.trKey("transferHint"); color: root.foreground; wrapMode: Text.Wrap; muted: true }
    TextField {
      id: file
      Layout.fillWidth: true
      foreground: root.foreground
      maximumLength: 2048
      placeholderText: preferences.trKey("file")
      enabled: !preferences.transferring
      onTextChanged: preferences.setTransferPath(text)
    }
    RowLayout {
      Layout.fillWidth: true
      spacing: Style.space(6)
      enabled: !!preferences.transferPath && !preferences.transferring
      Action {
        text: preferences.trKey("export")
        onClicked: preferences.exportBackup()
      }
      // Preview first; the filled "Import" appears only for a previewed file.
      Action {
        visible: !preferences.confirming
        text: preferences.trKey("import")
        onClicked: preferences.previewBackup()
      }
      Action {
        visible: preferences.confirming
        primary: true
        text: preferences.trKey("apply")
        onClicked: preferences.importBackup()
      }
      Action {
        visible: preferences.confirming
        text: preferences.catalog.t("cancel")
        onClicked: preferences.cancelImport()
      }
      Item { Layout.fillWidth: true }
    }
    Label {
      visible: !!text
      text: preferences.transferMessage
      color: root.foreground
      wrapMode: Text.Wrap
    }
  }

  Section {
    title: root.catalog.t("settings.about")
    foreground: root.foreground
    summary: manifest.version ? root.catalog.t("settings.versionShort").arg(manifest.version) : ""
    // The version shown is the one in the plugin's own manifest.
    FileView {
      id: manifest
      readonly property string version: {
        try { return String(JSON.parse(text()).version || "").slice(0, 32) } catch (e) { return "" }
      }
      path: decodeURIComponent(String(Qt.resolvedUrl("../manifest.json")).replace(/^file:\/\//, ""))
      blockLoading: true
    }
    RowLayout {
      Layout.fillWidth: true
      spacing: Style.space(8)
      Label {
        color: root.foreground
        text: root.catalog.t("settings.aboutLine")
          .arg(manifest.version ? root.catalog.t("settings.versionShort").arg(manifest.version) : "")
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
