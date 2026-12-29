pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// The link composer at the top of Downloads: link field, the one primary
// button, mode chips, the context row (quality or format, preset, Formats),
// the folder line and the inspect preview. It owns no download state: every
// choice leaves as a signal and comes back through `options`.
ColumnLayout {
  id: composer

  required property var catalog
  required property var options
  required property var presets
  required property string presetName
  required property string home
  required property string defaultDest
  property color foreground: Commons.Color.popups.text

  // State of the link, decided by the panel.
  property bool resolving: false
  property bool siteApplied: false
  property bool canSubmit: false
  property bool submitting: false
  property bool canInspect: false
  property bool inspecting: false
  property bool spotifyLink: false
  property string validationError: ""

  // Result of the last inspection of this link.
  property var formats: []
  property string formatId: ""
  property string inspectedTitle: ""
  property string access: ""
  property bool drm: false

  // Options button.
  property int changedCount: 0
  property string optionsSummary: ""

  readonly property string link: urlField.text.trim()
  readonly property string linkText: urlField.text
  readonly property bool linkFocused: urlField.activeFocus
  readonly property Item linkField: urlField
  readonly property bool media: ["video", "video-only", "audio"].includes(options.mode)
  readonly property bool protectedOnly: drm && formats.length === 0
  readonly property var moreModes: ["video-only", "transcript", "thumbnail", "metadata"]
  readonly property string shownDest: {
    const dest = String(options.dest || "")
    return home && (dest === home || dest.startsWith(home + "/")) ? "~" + dest.slice(home.length) : dest
  }
  property bool editingFolder: false

  signal submitted()
  signal inspectRequested()
  signal pasteRequested()
  signal changed(string key, var value)
  signal presetChosen(string name)
  signal formatChosen(string id)
  signal optionsRequested()
  signal openFolderRequested()

  function setLink(text) { urlField.text = text }
  function clearLink() { urlField.clear() }
  function focusLink() { urlField.forceActiveFocus() }
  function commitFolder() { folder.commit() }
  function editFolder() {
    editingFolder = true
    Qt.callLater(folder.focusField)
  }
  function closeFolder() {
    folder.commit()
    editingFolder = false
  }
  onVisibleChanged: if (!visible && editingFolder) closeFolder()

  spacing: Style.space(6)

  component Picker: Dropdown {
    id: picker
    required property string current
    Layout.preferredWidth: Style.space(150)
    Layout.minimumWidth: 0
    foreground: composer.foreground
    showLabel: false
    Binding { target: picker; property: "value"; value: picker.current }
  }

  RowLayout {
    Layout.fillWidth: true
    spacing: Style.space(6)
    TextField {
      id: urlField
      Layout.fillWidth: true
      Layout.minimumWidth: 0
      foreground: composer.foreground
      maximumLength: 8192
      placeholderText: composer.catalog.t("link")
      trailingPadding: pasteButton.width + Style.space(8)
      onAccepted: composer.submitted()
      IconAction {
        id: pasteButton
        anchors.right: parent.right
        anchors.rightMargin: Style.space(4)
        anchors.verticalCenter: parent.verticalCenter
        iconText: "\u{F0192}"
        tooltipText: composer.catalog.t("paste")
        onClicked: composer.pasteRequested()
      }
    }
    Action {
      primary: true
      Layout.fillHeight: true
      iconText: composer.spotifyLink ? "\u{F0CB8}" : "\u{F01DA}"
      iconSize: Style.font.body
      text: composer.spotifyLink ? composer.catalog.t("composer.importPlaylist") : composer.catalog.t("composer.download")
      enabled: composer.canSubmit && !composer.submitting
      onClicked: composer.submitted()
    }
  }

  RowLayout {
    Layout.fillWidth: true
    spacing: Style.space(4)
    Repeater {
      model: ["video", "audio", "subtitles"]
      delegate: Chip {
        required property string modelData
        text: composer.catalog.t("composer." + modelData)
        tooltipText: composer.catalog.t(modelData)
        selected: composer.options.mode === modelData
        onClicked: composer.changed("mode", modelData)
      }
    }
    Chip {
      readonly property bool held: composer.moreModes.includes(composer.options.mode)
      selected: held
      text: (held ? composer.catalog.t(composer.options.mode) : composer.catalog.t("composer.more")) + "  \u{F0140}"
      onClicked: moreMenu.opened ? moreMenu.close() : moreMenu.open()
      PopMenu {
        id: moreMenu
        foreground: composer.foreground
        value: composer.options.mode
        options: composer.moreModes.map(mode => ({value: mode, label: composer.catalog.t(mode)}))
        onChosen: mode => composer.changed("mode", mode)
      }
    }
    Item { Layout.fillWidth: true }
    Action {
      iconText: "\u{F062E}"
      iconSize: Style.font.body
      verticalPadding: Style.space(4)
      text: composer.changedCount > 0
        ? composer.catalog.t("composer.optionsChanged").arg(Commons.I18n.formatNumber(composer.changedCount))
        : composer.catalog.t("composer.options")
      tooltipText: composer.optionsSummary || composer.catalog.t("composer.optionsTip")
      onClicked: composer.optionsRequested()
    }
  }

  RowLayout {
    Layout.fillWidth: true
    spacing: Style.space(6)
    Picker {
      visible: composer.media && composer.options.mode !== "audio"
      current: composer.options.quality
      options: [{value: "best", label: composer.catalog.t("best")}]
        .concat(["2160", "1440", "1080", "720", "480", "360"].map(h => ({value: h, label: h + "p"})))
      onChanged: value => composer.changed("quality", value)
    }
    Picker {
      visible: composer.options.mode === "audio"
      current: composer.options.audio_format
      options: [{value: "keep", label: composer.catalog.t("keep")}, "mp3", "m4a", "aac", "opus", "flac", "wav", "vorbis", "alac"]
      onChanged: value => composer.changed("audio_format", value)
    }
    Picker {
      current: composer.presetName
      options: [{value: "", label: composer.catalog.t("composer.noPreset")}].concat(Object.keys(composer.presets).sort())
      onChanged: value => composer.presetChosen(value)
    }
    Label {
      visible: composer.resolving || composer.siteApplied
      text: composer.resolving ? composer.catalog.t("applyingSite") : composer.catalog.t("siteApplied")
      color: composer.foreground
      muted: true
    }
    Item { visible: !(composer.resolving || composer.siteApplied); Layout.fillWidth: true }
    Action {
      iconText: "\u{F1207}"
      iconSize: Style.font.body
      text: composer.inspecting ? composer.catalog.t("inspecting") : composer.catalog.t("composer.formats")
      tooltipText: composer.catalog.t("composer.formatsTip")
      enabled: composer.canInspect
      onClicked: composer.inspectRequested()
    }
  }

  RowLayout {
    visible: !composer.editingFolder
    Layout.fillWidth: true
    spacing: Style.space(4)
    Label {
      Layout.fillWidth: false
      text: "\u{F0256}"
      color: composer.foreground
      font.pixelSize: Style.font.body
      muted: true
      elide: Text.ElideNone
    }
    Label {
      Layout.fillWidth: false
      Layout.maximumWidth: composer.width * 0.62
      text: composer.catalog.t("composer.savingTo").arg(composer.shownDest)
      color: composer.foreground
      muted: true
      elide: Text.ElideMiddle
    }
    Action {
      text: composer.catalog.t("composer.change")
      verticalPadding: Style.space(3)
      onClicked: composer.editFolder()
    }
    Item { Layout.fillWidth: true }
    IconAction {
      iconText: "\u{F0DCF}"
      tooltipText: composer.catalog.t("composer.openFolder")
      onClicked: composer.openFolderRequested()
    }
  }
  RowLayout {
    visible: composer.editingFolder
    Layout.fillWidth: true
    spacing: Style.space(4)
    FolderField {
      id: folder
      Layout.fillWidth: true
      home: composer.home
      placeholder: composer.catalog.t("destination")
      value: composer.options.dest
      foreground: composer.foreground
      onCommitted: path => composer.changed("dest", path || composer.defaultDest)
      onEscaped: {
        composer.closeFolder()
        composer.focusLink()
      }
    }
    IconAction {
      Layout.alignment: Qt.AlignTop
      iconText: "\u{F012C}"
      tooltipText: composer.catalog.t("composer.folderDone")
      onClicked: composer.closeFolder()
    }
    IconAction {
      Layout.alignment: Qt.AlignTop
      iconText: "\u{F0DCF}"
      tooltipText: composer.catalog.t("composer.openFolder")
      onClicked: composer.openFolderRequested()
    }
  }

  Label {
    visible: composer.validationError !== ""
    text: composer.validationError
    color: Commons.Color.urgent
    wrapMode: Text.Wrap
  }

  Card {
    visible: !!composer.access || !!composer.inspectedTitle || composer.formats.length > 0
    foreground: composer.foreground
    Label {
      visible: !!composer.inspectedTitle
      text: composer.inspectedTitle
      color: composer.foreground
      font.pixelSize: Style.font.body
      font.bold: true
      wrapMode: Text.Wrap
      maximumLineCount: 2
    }
    RowLayout {
      visible: !!composer.access
      Layout.fillWidth: true
      spacing: Style.space(6)
      Badge {
        visible: composer.drm
        tone: "urgent"
        text: composer.catalog.t("access.drm")
      }
      Badge {
        visible: !composer.drm || !["drm", "unknown"].includes(composer.access)
        tone: ["public", "unlisted"].includes(composer.access) ? "accent"
          : composer.access === "unknown" ? "neutral" : "urgent"
        text: composer.catalog.t("access." + (composer.access || "unknown"))
      }
      Label {
        visible: composer.drm
        text: composer.protectedOnly ? composer.catalog.t("access.noFormats") : composer.catalog.t("access.mixed")
        color: composer.foreground
        muted: true
        wrapMode: Text.Wrap
        maximumLineCount: 3
      }
      Item { visible: !composer.drm; Layout.fillWidth: true }
    }
    Picker {
      visible: composer.formats.length > 0
      enabled: composer.media
      opacity: enabled ? 1 : 0.45
      Layout.fillWidth: true
      Layout.preferredWidth: -1
      current: composer.formatId
      options: [{value: "", label: composer.catalog.t("automatic")}].concat(composer.formats.map(f => ({
        value: f.format_id,
        label: [f.format_id, f.ext, f.resolution, f.note, f.video_only ? composer.catalog.t("video-only") : "",
          f.size ? Commons.I18n.formatNumber(f.size / 1048576, 1) + " MiB" : ""].filter(Boolean).join("  ·  ")
      })))
      onChanged: function(value) {
        if (value && composer.options.audio_language) composer.changed("audio_language", undefined)
        composer.formatChosen(value)
      }
    }
  }
}
