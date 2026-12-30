pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// Every download option of the Options page, in nine collapsible groups. Each
// group header carries a one-line summary of what is set and a count of the
// options that differ from their resting value. `query` filters the rows.
// Values leave through changed(key, value); `undefined` removes a key.
ColumnLayout {
  id: advanced
  required property var options
  signal changed(string key, var value)

  property color foreground: Commons.Color.foreground
  readonly property bool captionsOnly: options.mode === "subtitles" || options.mode === "transcript"
  onCaptionsOnlyChanged: if (captionsOnly) open("captions")
  spacing: Style.space(8)

  // The nine groups and the option keys each one holds, in reading order.
  // "filters" and "files" are drawn by Filters.qml.
  readonly property var groupNames: ["transfer", "media", "captions", "playlists", "clips", "access",
                                     "network", "filters", "files"]
  readonly property var groups: ({
    transfer: ["speed", "rate", "auto_recover", "inhibit_sleep", "completion", "fragments", "retries",
               "max_filesize", "engine"],
    media: ["codec", "container", "fps", "audio_language", "dynamic_range", "audio_bitrate", "sponsorblock",
            "embed_metadata", "embed_thumbnail", "split_chapters"],
    captions: ["write_subs", "embed_subs", "sub_source", "sub_format", "languages"],
    playlists: ["playlist", "playlist_reverse", "playlist_items", "organize", "overwrite", "archive"],
    clips: ["section", "live_from_start", "duration"],
    access: ["browser", "profile", "cookies_file"],
    network: ["connections", "chunk_size", "throttled_rate", "proxy", "referer", "user_agent", "headers"],
    filters: ["title_contains", "dateafter", "datebefore", "min_duration", "max_duration", "max_downloads"],
    files: ["filename", "embed_chapters", "live", "wait_for_video", "sleep", "sleep_max"]
  })
  readonly property var groupOf: {
    const map = {}
    for (const name of groupNames) for (const key of groups[name]) map[key] = name
    return map
  }
  readonly property var sections: ({transfer: transferGroup, media: mediaGroup, captions: captionsGroup,
                                    playlists: playlistsGroup, clips: clipsGroup, access: accessGroup,
                                    network: networkGroup, filters: filtersGroup, files: filesGroup})
  // What a choice shows when its option is not set.
  readonly property var fallbacks: ({engine: "system", speed: "auto", completion: "none", sponsorblock: "off",
                                     sub_source: "both", sub_format: "srt", organize: "none", overwrite: "default"})

  // An option counts as changed when it holds something other than its
  // resting value (off, empty, or the choice shown by default).
  function isSet(key) {
    const value = options[key]
    if (value === undefined || value === null || value === "" || value === false) return false
    if (key === "headers") return Object.keys(value).length > 0
    return value !== fallbacks[key]
  }
  function changedIn(group) { return groups[group].filter(isSet).length }
  readonly property int changedTotal: groupNames.reduce((sum, name) => sum + changedIn(name), 0)

  // Search. `query` is what the user typed; a row stays when its label or its
  // option key contains it, and a whole group stays when its title does.
  property string query: ""
  readonly property string needle: query.trim().toLowerCase()
  function hit(key) {
    return key.includes(needle) || key.replace(/_/g, " ").includes(needle)
      || strings.t("advanced." + key).toLowerCase().includes(needle)
  }
  function titleHit(group) { return strings.t("advanced." + group).toLowerCase().includes(needle) }
  function shows(key) { return !needle || titleHit(groupOf[key]) || hit(key) }
  function matched(group) { return !needle || titleHit(group) || groups[group].some(hit) }
  readonly property bool anyMatch: groupNames.some(matched)

  // Searching opens the groups that match; clearing the search puts the
  // groups back the way the user left them.
  property var remembered: null
  onNeedleChanged: {
    if (needle) {
      if (!remembered) {
        const kept = {}
        for (const name of groupNames) kept[name] = sections[name].expanded
        remembered = kept
      }
      for (const name of groupNames) sections[name].expanded = matched(name)
    } else if (remembered) {
      for (const name of groupNames) sections[name].expanded = remembered[name]
      remembered = null
    }
  }

  // Expands one group (the harness and the panel use it).
  function open(group) {
    if (sections[group]) sections[group].expanded = true
  }
  // Kept for scripts that picked a group by name before the groups became
  // collapsible: assigning it opens that group.
  property string section: "transfer"
  onSectionChanged: open(section)

  Commons.Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  readonly property string channel: options.engine || "system"
  readonly property bool managed: channel !== "system" && channel !== "custom"
  property var engines: ({})
  readonly property var engineInfo: engines[channel] || null
  property string engineError: ""

  function runEngine(args) {
    if (engine.running) return
    engineError = ""
    engine.run(args)
  }

  function refreshEngine() {
    runEngine(["status"])
  }

  // Status is local. Only explicit button clicks can install or replace an engine.
  onVisibleChanged: if (visible && !engineInfo) Qt.callLater(refreshEngine)
  Component.onCompleted: if (visible) Qt.callLater(refreshEngine)

  JsonCommand {
    id: engine
    script: "engine.py"
    onSuccess: function(result) {
      if (result.engines) advanced.engines = result.engines
      else engine.run(["status"])
    }
    onFailure: function(message) { advanced.engineError = message }
  }

  component EngineButton: Action {
    enabled: !engine.running
  }

  function trOption(key) {
    return strings.t("advanced." + key)
  }

  function choice(value, key) {
    return {value: value, label: trOption(key || value)}
  }

  readonly property var headerNames: Object.keys(options.headers || {})
  readonly property bool draftPending: !!(headerName.text || headerValue.text)
  readonly property string headerIssue: {
    if (!draftPending) return ""
    const name = headerName.text.trim().toLowerCase()
    const value = headerValue.text.trim()
    if (headerNames.length >= 12) return trOption("headersFull")
    if (name && !/^[a-z][a-z0-9-]{0,62}$/.test(name)) return trOption("badHeader")
    if (["host", "cookie", "authorization", "proxy-authorization", "content-length",
         "transfer-encoding", "connection", "constructor", "prototype"].includes(name)
        || /(?:^|-)(?:auth|token|access-token|api-key|apikey|secret|cookie|password)(?:-|$)/.test(name))
      return trOption("restrictedHeader")
    if (headerNames.some(k => k.toLowerCase() === name)) return trOption("duplicateHeader")
    if (/[\x00-\x1f\x7f]/.test(value) || /^(?:bearer|basic)\s/i.test(value))
      return trOption("restrictedHeader")
    return name && value ? "" : trOption("headerPair")
  }
  readonly property string validationError: headerIssue || (draftPending ? trOption("pendingHeader") : "")
  // A header draft blocks downloads; make sure its message can be seen.
  onValidationErrorChanged: if (validationError && !needle) open("network")

  function clearHeaderDraft() {
    headerName.clear()
    headerValue.clear()
  }

  function addHeader() {
    if (headerIssue || !draftPending) return
    const next = Object.assign({}, options.headers || {})
    next[headerName.text.trim()] = headerValue.text.trim()
    clearHeaderDraft()
    changed("headers", next)
  }

  function removeHeader(name) {
    const next = Object.assign({}, options.headers)
    delete next[name]
    changed("headers", Object.keys(next).length ? next : undefined)
  }

  // ---- One-line summaries shown in the group headers.
  function sum(key) { return strings.t("sheet." + key) }
  function join(parts) { return parts.filter(Boolean).slice(0, 3).join(" · ") }
  function named(value) { return ["stable", "nightly", "master"].includes(value) ? value : trOption(value) }

  readonly property string transferSummary: join([
    trOption(options.speed || "auto"),
    options.auto_recover ? sum("sumRecover") : "",
    channel !== "system" ? named(channel) : "",
    options.rate ? String(options.rate) : ""])
  readonly property string mediaSummary: {
    const mode = options.mode
    const parts = []
    if (mode === "audio") parts.push(!options.audio_format || options.audio_format === "keep"
      ? strings.t("keep") : String(options.audio_format).toUpperCase())
    else if (mode === "video" || mode === "video-only")
      parts.push(!options.quality || options.quality === "best" ? strings.t("composer.best") : options.quality + "p")
    if (options.codec) parts.push(String(options.codec).toUpperCase())
    if (options.container) parts.push(String(options.container).toUpperCase())
    if (options.dynamic_range) parts.push(String(options.dynamic_range).toUpperCase())
    if (isSet("sponsorblock")) parts.push(trOption("sponsorblock"))
    return join(parts) || trOption("auto")
  }
  readonly property string captionsSummary: {
    if (captionsOnly) return join([String(options.languages || ""), trOption(
      {manual: "manual", auto: "generated"}[options.sub_source] || "both")])
    return join([options.write_subs ? sum("sumSaved") : "", options.embed_subs ? sum("sumEmbedded") : "",
                 options.write_subs || options.embed_subs ? String(options.languages || "") : ""]) || trOption("off")
  }
  readonly property string playlistsSummary: join([
    options.playlist ? sum("sumPlaylist") : sum("sumSingle"),
    isSet("organize") ? trOption(options.organize === "playlist" ? "byPlaylist" : options.organize) : "",
    options.overwrite === "skip" ? sum("sumSkip") : options.overwrite === "replace" ? sum("sumReplace") : "",
    options.archive ? trOption("archive") : ""])
  readonly property string clipsSummary: options.section ? String(options.section)
    : options.live_from_start ? trOption("live_from_start")
    : options.duration ? sum("sumSeconds").arg(Commons.I18n.formatNumber(Number(options.duration)))
    : sum("sumWhole")
  readonly property string accessSummary: {
    if (options.browser) {
      const name = String(options.browser)
      return join([name.charAt(0).toUpperCase() + name.slice(1), String(options.profile || "")])
    }
    return options.cookies_file ? trOption("cookies_file") : sum("sumSignedOut")
  }
  readonly property string networkSummary: join([
    options.proxy ? sum("sumProxy") : "",
    headerNames.length ? sum("sumHeaders").arg(Commons.I18n.formatNumber(headerNames.length)) : "",
    !options.proxy && !headerNames.length && changedIn("network") ? sum("sumCustom") : ""]) || sum("sumDirect")
  readonly property string filtersSummary: changedIn("filters")
    ? sum("sumSet").arg(Commons.I18n.formatNumber(changedIn("filters"))) : sum("sumNone")
  readonly property string filesSummary: join([
    options.filename ? sum("sumCustomNames") : sum("sumDefaultNames"),
    options.live ? trOption("live") : ""])

  // ---- Rows. Each one names its option `key`; `shown` is the row's own
  // condition, and the search can hide it on top of that.
  component Group: Section {
    id: group
    required property string name
    visible: advanced.matched(name)
    foreground: advanced.foreground
    title: advanced.trOption(name)
    count: advanced.changedIn(name)
  }

  component Page: GridLayout {
    Layout.fillWidth: true
    Layout.topMargin: Style.space(2)
    columns: 2
    columnSpacing: Style.space(10)
    rowSpacing: Style.space(8)
    uniformCellWidths: true
  }

  component Choice: ColumnLayout {
    id: picker
    required property string key
    property string fallback: ""
    property var choices: []
    property bool shown: true
    visible: shown && advanced.shows(key)
    opacity: enabled ? 1 : 0.5
    Layout.fillWidth: true
    Layout.minimumWidth: 0
    Layout.alignment: Qt.AlignTop
    spacing: Style.spacing.labelGap

    Label {
      text: advanced.trOption(picker.key)
      color: advanced.foreground
      muted: true
    }
    Dropdown {
      id: dropdown
      Layout.fillWidth: true
      Layout.minimumWidth: 0
      rowHeight: advanced.fieldHeight
      foreground: advanced.foreground
      showLabel: false
      options: picker.choices
      Accessible.name: advanced.trOption(picker.key)
      // Dropdown assigns value internally when selected. Keep following preset changes.
      Binding {
        target: dropdown
        property: "value"
        value: String(advanced.options[picker.key] || picker.fallback)
      }
      onChanged: function(value) {
        const key = picker.key
        if (key === "browser" && advanced.options.profile)
          advanced.changed("profile", undefined)
        advanced.changed(key, !value ? undefined : key === "audio_bitrate" ? Number(value) : value)
      }
    }
  }

  component Field: ColumnLayout {
    id: field
    required property string key
    property bool numeric: false
    property string hint: ""
    property bool shown: true
    visible: shown && advanced.shows(key)
    opacity: enabled ? 1 : 0.5
    Layout.fillWidth: true
    Layout.minimumWidth: 0
    Layout.alignment: Qt.AlignTop
    spacing: Style.spacing.labelGap

    Label {
      text: advanced.trOption(field.key)
      color: advanced.foreground
      muted: true
    }
    TextField {
      Layout.fillWidth: true
      Layout.minimumWidth: 0
      foreground: advanced.foreground
      placeholderText: field.hint
      maximumLength: field.numeric ? 9 : 1024
      validator: RegularExpressionValidator {
        regularExpression: field.numeric ? /[0-9]*/ : /.*/
      }
      Accessible.name: advanced.trOption(field.key)
      text: String(advanced.options[field.key] ?? "")
      onTextEdited: advanced.changed(field.key, !text ? undefined : field.numeric ? Number(text) : text)
    }
  }

  // A switch on its own line: label on the left, switch on the right.
  component Flag: Item {
    id: flag
    required property string key
    property bool shown: true
    readonly property bool checked: !!advanced.options[key]
    function flip() {
      if (key === "playlist" && checked) {
        advanced.changed("playlist_items", undefined)
        advanced.changed("playlist_reverse", undefined)
      }
      advanced.changed(key, !checked)
    }

    visible: shown && advanced.shows(key)
    opacity: enabled ? 1 : 0.45
    Layout.columnSpan: 2
    Layout.fillWidth: true
    Layout.minimumWidth: 0
    implicitHeight: flagRow.implicitHeight
    activeFocusOnTab: true
    Keys.onReturnPressed: flip()
    Keys.onEnterPressed: flip()
    Keys.onSpacePressed: flip()
    Accessible.role: Accessible.CheckBox
    Accessible.name: advanced.trOption(key)
    Accessible.checkable: true
    Accessible.checked: checked

    Rectangle {
      anchors.fill: parent
      anchors.margins: -Style.space(3)
      radius: Style.cornerRadius
      color: flag.activeFocus || flagPointer.containsMouse
        ? Style.controlFill(flag.activeFocus, flagPointer.containsMouse, advanced.foreground, Commons.Color.accent)
        : "transparent"
    }
    RowLayout {
      id: flagRow
      anchors.left: parent.left
      anchors.right: parent.right
      spacing: Style.space(8)
      Label {
        text: advanced.trOption(flag.key)
        color: advanced.foreground
        font.pixelSize: Style.font.body
      }
      ToggleSwitch {
        checked: flag.checked
        interactive: false
        cursorRing: false
        foreground: advanced.foreground
      }
    }
    MouseArea {
      id: flagPointer
      anchors.fill: parent
      hoverEnabled: true
      cursorShape: Qt.PointingHandCursor
      onClicked: {
        flag.forceActiveFocus()
        flag.flip()
      }
    }
  }

  // Explanation under the option named by `about`; it is searched with it.
  component Hint: Label {
    property string about: ""
    property bool shown: true
    visible: shown && (!advanced.needle || (!!about && advanced.shows(about)))
    Layout.columnSpan: 2
    wrapMode: Text.Wrap
    color: advanced.foreground
    muted: true
  }

  // Dropdowns take the height of a text field so two-column rows line up.
  readonly property real fieldHeight: Math.max(Style.spacing.controlHeight, probe.implicitHeight)
  TextField { id: probe; visible: false; Accessible.ignored: true }

  Label {
    visible: !advanced.anyMatch
    text: strings.t("sheet.noMatch").arg(advanced.query.trim())
    color: advanced.foreground
    muted: true
    wrapMode: Text.Wrap
  }

  Group {
    id: transferGroup
    name: "transfer"
    summary: advanced.transferSummary
    expanded: true
    Page {
      Choice {
        key: "speed"
        fallback: "auto"
        choices: [advanced.choice("auto"), advanced.choice("balanced"), advanced.choice("fast"),
                  advanced.choice("turbo"), advanced.choice("recovery")]
      }
      Field { key: "rate"; hint: "5M" }
      Hint { about: "speed"; text: advanced.trOption("transferHint") }
      Flag { key: "auto_recover" }
      Flag { key: "inhibit_sleep" }
      Hint { about: "auto_recover"; text: advanced.trOption("recoveryHint") }
      Choice {
        key: "completion"
        Layout.columnSpan: 2
        fallback: "none"
        choices: [advanced.choice("none", "noAction"), advanced.choice("notify"),
                  advanced.choice("folder", "openFolder")]
      }
      Hint {
        about: "completion"
        shown: advanced.options.completion === "folder"
        text: advanced.trOption("openFolderHint")
      }
      Field { key: "fragments"; numeric: true; hint: "1–16" }
      Field { key: "retries"; hint: "0–100 / infinite" }
      Field { key: "max_filesize"; hint: "2G"; Layout.columnSpan: 2 }

      // The engine that runs the download. Settings → Health shows it too.
      PanelSeparator {
        visible: advanced.shows("engine")
        Layout.columnSpan: 2
        Layout.fillWidth: true
        foreground: advanced.foreground
      }
      Choice {
        key: "engine"
        Layout.columnSpan: 2
        fallback: "system"
        choices: [advanced.choice("system"), "stable", "nightly", "master",
                  advanced.choice("pinned"), advanced.choice("custom")]
      }
      RowLayout {
        Layout.columnSpan: 2
        Layout.fillWidth: true
        visible: advanced.channel === "pinned" && advanced.shows("engine")
        spacing: Style.space(10)
        ColumnLayout {
          Layout.fillWidth: true
          Layout.preferredWidth: 1
          spacing: Style.spacing.labelGap
          Label {
            text: advanced.trOption("source")
            color: advanced.foreground
            muted: true
          }
          Dropdown {
            id: pinSource
            Layout.fillWidth: true
            rowHeight: advanced.fieldHeight
            foreground: advanced.foreground
            showLabel: false
            Accessible.name: advanced.trOption("source")
            options: ["stable", "nightly", "master"]
            value: "stable"
          }
        }
        ColumnLayout {
          Layout.fillWidth: true
          Layout.preferredWidth: 1
          spacing: Style.spacing.labelGap
          Label {
            text: advanced.trOption("version")
            color: advanced.foreground
            muted: true
          }
          TextField {
            id: pinVersion
            Layout.fillWidth: true
            foreground: advanced.foreground
            placeholderText: "YYYY.MM.DD"
            maximumLength: 20
            Accessible.name: advanced.trOption("version")
          }
        }
      }
      TextField {
        id: customPath
        Layout.columnSpan: 2
        Layout.fillWidth: true
        visible: advanced.channel === "custom" && advanced.shows("engine")
        foreground: advanced.foreground
        placeholderText: advanced.trOption("customPath")
        maximumLength: 4096
        Accessible.name: advanced.trOption("customPath")
      }
      RowLayout {
        Layout.columnSpan: 2
        Layout.fillWidth: true
        visible: advanced.shows("engine")
        spacing: Style.space(6)
        Label {
          muted: true
          color: advanced.foreground
          text: {
            const info = advanced.engineInfo
            if (engine.running) return advanced.trOption("working")
            if (!info) return ""
            if (!info.installed) return advanced.trOption("missing")
            return info.version || info.path || ""
          }
        }
        EngineButton {
          text: advanced.trOption("refresh")
          onClicked: advanced.refreshEngine()
        }
        EngineButton {
          visible: advanced.channel === "custom"
          text: advanced.trOption("savePath")
          enabled: !engine.running && !!customPath.text.trim()
          onClicked: advanced.runEngine(["custom", customPath.text.trim()])
        }
        EngineButton {
          visible: advanced.managed && !!advanced.engineInfo?.rollback
          text: advanced.trOption("rollback")
          onClicked: advanced.runEngine(["rollback", advanced.channel])
        }
        EngineButton {
          visible: advanced.managed
          text: advanced.trOption(advanced.engineInfo?.installed && advanced.channel !== "pinned" ? "update" : "install")
          enabled: !engine.running && (advanced.channel !== "pinned" || !!pinVersion.text.trim())
          onClicked: {
            const args = ["install", advanced.channel]
            if (advanced.channel === "pinned")
              args.push("--version", pinVersion.text.trim(), "--source", pinSource.value)
            advanced.runEngine(args)
          }
        }
      }
      // Next to the engine controls it concerns.
      Hint {
        about: "engine"
        shown: !!advanced.engineError
        text: advanced.engineError
        color: Commons.Color.urgent
        opacity: 1
      }
    }
  }

  Group {
    id: mediaGroup
    name: "media"
    summary: advanced.mediaSummary
    Page {
      Choice {
        key: "codec"
        choices: [advanced.choice("", "auto")].concat(
          advanced.options.container === "webm" ? ["vp9", "av1"] :
          advanced.options.container === "mov" ? ["h264", "h265"] : ["h264", "h265", "vp9", "av1"])
      }
      Choice {
        key: "container"
        choices: [advanced.choice("", "auto"), "mp4", "mkv"]
          .concat(["h264", "h265", "hevc"].includes(advanced.options.codec) ? [] : ["webm"])
          .concat(["vp9", "av1"].includes(advanced.options.codec) ? [] : ["mov"])
      }
      Field { key: "fps"; numeric: true; hint: "60" }
      Field { key: "audio_language"; hint: "en" }
      Choice {
        key: "dynamic_range"
        choices: [advanced.choice("", "auto"), {value: "hdr", label: "HDR"}, {value: "sdr", label: "SDR"}]
      }
      Choice {
        key: "audio_bitrate"
        choices: [advanced.choice("", "auto"), "128", "192", "256", "320"]
      }
      Choice {
        key: "sponsorblock"
        Layout.columnSpan: 2
        fallback: "off"
        choices: [advanced.choice("off"), advanced.choice("mark"), advanced.choice("remove")]
      }
      Flag { key: "embed_metadata" }
      Flag {
        key: "embed_thumbnail"
        enabled: advanced.options.mode === "audio" ? advanced.options.audio_format !== "wav" : advanced.options.container !== "webm"
      }
      Flag { key: "split_chapters" }
    }
  }

  Group {
    id: captionsGroup
    name: "captions"
    summary: advanced.captionsSummary
    Page {
      Flag { key: "write_subs"; shown: !advanced.captionsOnly }
      Flag { key: "embed_subs"; shown: !advanced.captionsOnly }
      Choice {
        key: "sub_source"
        fallback: "both"
        choices: [advanced.choice("manual"),
                  advanced.choice("auto", "generated"), advanced.choice("both")]
      }
      Choice {
        key: "sub_format"
        fallback: "srt"
        shown: advanced.options.mode !== "transcript"
        choices: ["srt", "vtt", "ass", "lrc", advanced.choice("best")]
      }
      Field { key: "languages"; hint: "en,hi"; Layout.columnSpan: 2 }
      Hint { about: "languages"; text: advanced.trOption("languagesHint") }
    }
  }

  Group {
    id: playlistsGroup
    name: "playlists"
    summary: advanced.playlistsSummary
    Page {
      Flag { key: "playlist" }
      Flag { key: "playlist_reverse"; shown: !!advanced.options.playlist }
      Field {
        key: "playlist_items"
        shown: !!advanced.options.playlist
        hint: "1-5,8,12"
        Layout.columnSpan: 2
      }
      Choice {
        key: "organize"
        fallback: "none"
        choices: [advanced.choice("none"), advanced.choice("channel"), advanced.choice("site"),
                  advanced.choice("date"), advanced.choice("playlist", "byPlaylist")]
      }
      Choice {
        key: "overwrite"
        fallback: "default"
        choices: [advanced.choice("default"), advanced.choice("skip"), advanced.choice("replace")]
      }
      Field { key: "archive"; hint: "/path/archive.txt"; Layout.columnSpan: 2 }
      Hint { about: "archive"; text: advanced.trOption("archiveHint") }
    }
  }

  Group {
    id: clipsGroup
    name: "clips"
    summary: advanced.clipsSummary
    Page {
      Field {
        key: "section"
        enabled: (!advanced.options.duration && !advanced.options.live_from_start) || !!advanced.options.section
        hint: "00:01:00-00:02:30"
        Layout.columnSpan: 2
      }
      Flag {
        key: "live_from_start"
        enabled: checked || (!advanced.options.duration && !advanced.options.section)
      }
      Field {
        key: "duration"
        enabled: (!advanced.options.section && !advanced.options.live_from_start) || !!advanced.options.duration
        numeric: true
        hint: "600"
        Layout.columnSpan: 2
      }
      Hint { about: "section"; text: advanced.trOption("liveHint") }
    }
  }

  Group {
    id: accessGroup
    name: "access"
    summary: advanced.accessSummary
    Page {
      Choice {
        key: "browser"
        Layout.columnSpan: 2
        choices: [advanced.choice("", "off"), {value: "firefox", label: "Firefox"},
                  {value: "chrome", label: "Chrome"}, {value: "chromium", label: "Chromium"},
                  {value: "brave", label: "Brave"}, {value: "edge", label: "Edge"},
                  {value: "opera", label: "Opera"}, {value: "vivaldi", label: "Vivaldi"}]
        enabled: !advanced.options.cookies_file
      }
      Field {
        key: "profile"
        Layout.columnSpan: 2
        shown: !!advanced.options.browser
        hint: advanced.trOption("default")
      }
      Hint { about: "browser"; text: advanced.trOption("accessHint") }
      Field {
        key: "cookies_file"
        Layout.columnSpan: 2
        hint: "/path/cookies.txt"
        enabled: !advanced.options.browser
      }
      Hint { about: "cookies_file"; text: advanced.trOption("cookiesHint") }
    }
  }

  // A header draft that is not finished blocks downloads. While the Network
  // group is closed, say so right above it.
  Label {
    visible: !!advanced.validationError && (!networkGroup.expanded || !advanced.shows("headers"))
    text: strings.t("sheet.headerError").arg(advanced.validationError)
    color: Commons.Color.urgent
    wrapMode: Text.Wrap
  }

  Group {
    id: networkGroup
    name: "network"
    summary: advanced.networkSummary
    Page {
      Field { key: "connections"; numeric: true; hint: "1–16" }
      Field { key: "chunk_size"; hint: "1M" }
      Field { key: "throttled_rate"; hint: "100K" }
      Field { key: "proxy"; hint: "socks5://localhost:1080" }
      Field { key: "referer"; hint: "https://example.org/" }
      Field { key: "user_agent"; hint: advanced.trOption("default") }
      Hint { about: "proxy"; text: advanced.trOption("networkHint") }

      Label {
        visible: advanced.shows("headers")
        Layout.columnSpan: 2
        Layout.topMargin: Style.space(4)
        text: advanced.trOption("headers")
        color: advanced.foreground
        muted: true
      }
      Repeater {
        model: advanced.headerNames
        delegate: RowLayout {
          id: savedHeader
          required property string modelData
          visible: advanced.shows("headers")
          Layout.columnSpan: 2
          Layout.fillWidth: true
          spacing: Style.space(6)
          Label {
            text: savedHeader.modelData
            color: advanced.foreground
            font.pixelSize: Style.font.body
          }
          Label {
            Layout.maximumWidth: savedHeader.width * 0.5
            text: String((advanced.options.headers || {})[savedHeader.modelData] ?? "")
            color: advanced.foreground
            muted: true
            horizontalAlignment: Text.AlignRight
          }
          Action {
            destructive: true
            text: advanced.trOption("removeHeader")
            onClicked: advanced.removeHeader(savedHeader.modelData)
          }
        }
      }
      RowLayout {
        visible: advanced.shows("headers")
        Layout.columnSpan: 2
        Layout.fillWidth: true
        spacing: Style.space(6)
        TextField {
          id: headerName
          Layout.fillWidth: true
          Layout.minimumWidth: 0
          foreground: advanced.foreground
          placeholderText: advanced.trOption("headerName")
          maximumLength: 64
          Accessible.name: advanced.trOption("headerName")
          onAccepted: headerValue.forceActiveFocus()
        }
        TextField {
          id: headerValue
          Layout.fillWidth: true
          Layout.minimumWidth: 0
          foreground: advanced.foreground
          placeholderText: advanced.trOption("headerValue")
          maximumLength: 1024
          Accessible.name: advanced.trOption("headerValue")
          onAccepted: advanced.addHeader()
        }
        Action {
          text: advanced.trOption("addHeader")
          enabled: advanced.draftPending && !advanced.headerIssue
          onClicked: advanced.addHeader()
        }
      }
      // Right under the two fields it is about.
      Hint {
        about: "headers"
        shown: !!advanced.validationError
        text: advanced.validationError
        color: advanced.headerIssue ? Commons.Color.urgent : advanced.foreground
        opacity: advanced.headerIssue ? 1 : 0.7
      }
      Hint { about: "headers"; text: advanced.trOption("headerHint") }
    }
  }

  Group {
    id: filtersGroup
    name: "filters"
    summary: advanced.filtersSummary
    Filters {
      group: "filters"
      Layout.topMargin: Style.space(2)
      options: advanced.options
      catalog: strings
      foreground: advanced.foreground
      needle: advanced.needle
      showAll: !!advanced.needle && advanced.titleHit("filters")
      onChanged: (key, value) => advanced.changed(key, value)
    }
  }

  Group {
    id: filesGroup
    name: "files"
    summary: advanced.filesSummary
    Filters {
      group: "files"
      Layout.topMargin: Style.space(2)
      options: advanced.options
      catalog: strings
      foreground: advanced.foreground
      needle: advanced.needle
      showAll: !!advanced.needle && advanced.titleHit("files")
      onChanged: (key, value) => advanced.changed(key, value)
    }
  }
}
