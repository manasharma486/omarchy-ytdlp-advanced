pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// The link composer at the top of the main page: link field, the split Download
// button, mode chips, the context row (quality or format, preset, folder), the
// inspect preview and — depending on what the field holds — one card:
//
//   kind "single"   an ordinary link (or nothing yet)        → chips + context row;
//                   ScheduleCard when the Download menu asked for one
//   kind "spotify"  a Spotify link or a path ending ".csv"   → SpotifyCard (chips and context row
//                   hidden, Download disabled: the card has every action)
//   kind "batch"    2+ http(s) links, or a path ending ".txt" → BatchCard (the Download button
//                   shows the card's `primaryLabel` and calls its submit())
//
// It owns no download state: every choice leaves as a signal and comes back
// through `options`. Several pasted links are kept in `batchLinks` and the
// field shows "3 links pasted"; editing or clearing the field ends the batch.
ColumnLayout {
  id: composer

  required property var catalog
  required property var options
  required property var presets
  required property string presetName
  required property string home
  required property string defaultDest
  // The panel's controllers; the cards work through them.
  required property var spotifyFlow
  required property var schedules
  property color foreground: Commons.Color.popups.text

  // State of the link, decided by the panel.
  property bool resolving: false
  property bool siteApplied: false
  // No site lookup is running and no option is invalid: cards may queue.
  property bool ready: true
  property bool canSubmit: false
  property bool submitting: false
  property bool canInspect: false
  property bool inspecting: false
  // `source` is a Spotify playlist or track link (the panel's isSpotifyUrl).
  property bool spotifyLink: false
  property string validationError: ""
  // What a download of `link` would start with (options + chosen format): the
  // ScheduleCard creates its rule from it.
  property var submission: ({})

  // Result of the last inspection of this link.
  property var formats: []
  property string formatId: ""
  property string inspectedTitle: ""
  property string access: ""
  property bool drm: false

  // Options link.
  property int changedCount: 0
  property string optionsSummary: ""

  // What the field holds.
  readonly property string linkText: urlField.text
  // Trimmed text of the field: a link or a path. "" while a pasted batch shows.
  readonly property string source: batchLinks.length > 0 ? "" : urlField.text.trim()
  readonly property bool pathLike: source.startsWith("/") || source === "~" || source.startsWith("~/")
  property var batchLinks: []
  readonly property string batchFile: pathLike && /\.txt$/i.test(source) ? source : ""
  readonly property string kind: batchLinks.length > 0 || batchFile !== "" ? "batch"
    : spotifyLink || (pathLike && /\.csv$/i.test(source)) ? "spotify" : "single"
  // The single link a download, an inspection or a schedule would use.
  readonly property string link: kind === "single" ? source : ""
  // "" | "schedule" | "record" | "subscribe": the card chosen from the Download menu.
  property string scheduleKind: ""
  // Which card shows: "" | "spotify" | "batch" | "schedule".
  readonly property string card: kind !== "single" ? kind : scheduleKind !== "" ? "schedule" : ""
  readonly property string batchLabel: catalog.t("composer.linksPasted").arg(Commons.I18n.formatNumber(batchLinks.length))
  // For the harness and for debugging: the card instances.
  readonly property var cards: ({spotify: spotifyCard, batch: batchCard, schedule: scheduleCard})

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
  readonly property bool menuOpen: moreMenu.opened || downloadMenu.opened

  signal submitted()
  signal inspectRequested()
  signal pasteRequested()
  signal changed(string key, var value)
  signal presetChosen(string name)
  signal formatChosen(string id)
  signal optionsRequested()
  signal openFolderRequested()
  // "Edit options" handed a job back: the panel replaces its options with these.
  signal optionsLoaded(var options)
  signal batchSubmitted(int count)
  signal scheduleSubmitted()
  signal reviewRequested()
  signal settingsRequested()
  signal failure(string message)

  // The http(s) links in a piece of text, in order (at most 200).
  function linksIn(text) {
    return String(text || "").split(/\s+/).filter(part => /^https?:\/\/\S+$/i.test(part)).slice(0, 200)
  }
  // Put text in the field. Text with two or more links becomes a batch.
  function setLink(text) {
    const found = linksIn(text)
    if (found.length >= 2) {
      batchLinks = found
      urlField.text = batchLabel
    } else {
      batchLinks = []
      urlField.text = String(text || "").trim()
    }
  }
  // "Edit options" of a queued job: its link and options come back here.
  function load(link, options) {
    scheduleKind = ""
    optionsLoaded(options || {})
    setLink(link)
    focusLink()
  }
  function clearLink() {
    batchLinks = []
    urlField.clear()
  }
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
  // The user edited the field: keep `batchLinks` and the text in step.
  function absorb() {
    if (batchLinks.length > 0) {
      if (urlField.text === batchLabel) return
      const rest = urlField.text.replace(batchLabel, "")
      batchLinks = []
      if (rest !== urlField.text) {
        urlField.text = rest
        return
      }
    }
    const found = linksIn(urlField.text)
    if (found.length >= 2) {
      batchLinks = found
      urlField.text = batchLabel
    }
  }
  // What Enter and the main part of the Download button do.
  function primary() {
    if (kind === "batch") batchCard.submit()
    else if (kind === "single" && scheduleKind !== "") scheduleCard.submit()
    else if (kind === "single") submitted()
  }
  // Esc: close what is open here. False when there was nothing to close.
  function dismiss() {
    if (editingFolder) closeFolder()
    else if (scheduleKind !== "") scheduleKind = ""
    else if (kind !== "single") clearLink()
    else return false
    return true
  }
  function pickDownload(value) {
    if (value === "now") primary()
    else scheduleKind = value
  }

  onVisibleChanged: if (!visible && editingFolder) closeFolder()
  onKindChanged: {
    if (kind !== "single") scheduleKind = ""
    syncSpotify()
  }
  onSourceChanged: syncSpotify()
  // The Spotify flow follows the field: it starts when a Spotify link or a
  // .csv path appears and is cancelled when the field holds something else.
  function syncSpotify() {
    if (!spotifyFlow) return
    if (kind === "spotify") {
      if (spotifyFlow.source !== source) spotifyFlow.start(source)
    } else if (spotifyFlow.phase !== "") spotifyFlow.cancel()
  }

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
      placeholderText: composer.catalog.t("composer.link")
      trailingPadding: pasteButton.width + Style.space(8)
      onTextChanged: composer.absorb()
      onAccepted: composer.primary()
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
    // Split button: the main part downloads now, the arrow opens the other ways.
    RowLayout {
      Layout.fillWidth: false
      Layout.fillHeight: true
      spacing: Style.space(1)
      Action {
        primary: true
        Layout.fillHeight: true
        text: composer.kind === "batch" && batchCard.primaryLabel !== "" ? batchCard.primaryLabel
          : composer.catalog.t("composer.download")
        enabled: composer.kind === "batch" ? batchCard.canSubmit && !batchCard.busy
          : composer.kind === "single" && composer.canSubmit && !composer.submitting
        onClicked: composer.kind === "batch" ? batchCard.submit() : composer.submitted()
      }
      Action {
        id: arrow
        visible: composer.kind === "single"
        primary: true
        Layout.fillHeight: true
        iconText: "\u{F0140}"
        iconSize: Style.font.body
        tooltipText: composer.catalog.t("composer.downloadMenu")
        enabled: composer.canSubmit && !composer.submitting
        onClicked: downloadMenu.opened ? downloadMenu.close() : downloadMenu.open()
        PopMenu {
          id: downloadMenu
          alignRight: true
          menuWidth: Style.space(250)
          foreground: composer.foreground
          options: [
            {value: "now", label: composer.catalog.t("composer.downloadNow"), icon: "\u{F01DA}"},
            {value: "schedule", label: composer.catalog.t("composer.scheduleMenu"), icon: "\u{F0954}"},
            {value: "record", label: composer.catalog.t("composer.recordMenu"), icon: "\u{F044A}"},
            {value: "subscribe", label: composer.catalog.t("composer.subscribeMenu"), icon: "\u{F009A}"}
          ]
          onChosen: value => composer.pickDownload(value)
        }
      }
    }
  }

  RowLayout {
    visible: composer.kind !== "spotify"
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
        // The modes, then "Formats": check access and list what the link offers.
        options: composer.moreModes.map(mode => ({value: mode, label: composer.catalog.t(mode)})).concat([{
          value: "@formats", icon: "\u{F1207}", enabled: composer.canInspect,
          label: composer.inspecting ? composer.catalog.t("inspecting") : composer.catalog.t("composer.formats")
        }])
        onChosen: function(value) {
          if (value === "@formats") composer.inspectRequested()
          else composer.changed("mode", value)
        }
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
    visible: composer.kind !== "spotify"
    Layout.fillWidth: true
    spacing: Style.space(6)
    Picker {
      visible: composer.media && composer.options.mode !== "audio"
      Layout.preferredWidth: Style.space(96)
      current: composer.options.quality
      options: [{value: "best", label: composer.catalog.t("composer.best")}]
        .concat(["2160", "1440", "1080", "720", "480", "360"].map(h => ({value: h, label: h + "p"})))
      onChanged: value => composer.changed("quality", value)
    }
    Picker {
      visible: composer.options.mode === "audio"
      Layout.preferredWidth: Style.space(150)
      current: composer.options.audio_format
      options: [{value: "keep", label: composer.catalog.t("keep")}, "mp3", "m4a", "aac", "opus", "flac", "wav", "vorbis", "alac"]
      onChanged: value => composer.changed("audio_format", value)
    }
    Picker {
      Layout.preferredWidth: Style.space(170)
      current: composer.presetName
      options: [{value: "", label: composer.catalog.t("composer.preset").arg(composer.catalog.t("composer.presetDefaults"))}]
        .concat(Object.keys(composer.presets).sort().map(name => ({value: name, label: composer.catalog.t("composer.preset").arg(name)})))
      onChanged: value => composer.presetChosen(value)
    }
    Item { Layout.fillWidth: true }
    Label {
      visible: !composer.editingFolder
      Layout.fillWidth: false
      Layout.maximumWidth: Style.space(200)
      text: composer.catalog.t("composer.savingTo").arg(composer.shownDest)
      color: composer.foreground
      muted: true
      elide: Text.ElideMiddle
    }
    Action {
      visible: !composer.editingFolder
      text: composer.catalog.t("composer.change")
      verticalPadding: Style.space(3)
      onClicked: composer.editFolder()
    }
  }
  RowLayout {
    visible: composer.editingFolder && composer.kind !== "spotify"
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
    visible: composer.kind === "single" && (composer.resolving || composer.siteApplied || composer.inspecting)
    text: composer.inspecting ? composer.catalog.t("inspecting")
      : composer.resolving ? composer.catalog.t("applyingSite") : composer.catalog.t("siteApplied")
    color: composer.foreground
    muted: true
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
  SpotifyCard {
    id: spotifyCard
    visible: composer.kind === "spotify"
    catalog: composer.catalog
    flow: composer.spotifyFlow
    options: composer.options
    home: composer.home
    defaultDest: composer.defaultDest
    ready: composer.ready
    foreground: composer.foreground
    onChanged: (key, value) => composer.changed(key, value)
    onReviewRequested: composer.reviewRequested()
    onSettingsRequested: composer.settingsRequested()
    onCancelled: composer.clearLink()
  }
  BatchCard {
    id: batchCard
    visible: composer.kind === "batch"
    catalog: composer.catalog
    links: composer.batchLinks
    file: composer.batchFile
    options: composer.options
    ready: composer.ready
    active: visible
    home: composer.home
    foreground: composer.foreground
    onSubmitted: function(count) {
      composer.clearLink()
      composer.batchSubmitted(count)
    }
    onFailure: message => composer.failure(message)
    onCancelled: composer.clearLink()
  }
  ScheduleCard {
    id: scheduleCard
    visible: composer.card === "schedule"
    catalog: composer.catalog
    kind: composer.scheduleKind || "schedule"
    link: composer.canSubmit ? composer.link : ""
    options: composer.submission
    controller: composer.schedules
    ready: composer.ready
    foreground: composer.foreground
    onSubmitted: {
      composer.scheduleKind = ""
      composer.clearLink()
      composer.scheduleSubmitted()
    }
    onCancelled: composer.scheduleKind = ""
  }
}
