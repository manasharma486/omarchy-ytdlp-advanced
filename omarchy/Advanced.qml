pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons
import qs.Ui

ColumnLayout {
  id: advanced
  required property var options
  signal changed(string key, var value)

  property color foreground: Commons.Color.foreground
  readonly property bool captionsOnly: options.mode === "subtitles" || options.mode === "transcript"
  property string section: "transfer"
  onCaptionsOnlyChanged: if (captionsOnly) section = "captions"
  spacing: Style.space(8)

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

  component EngineButton: Button {
    foreground: advanced.foreground
    enabled: !engine.running
    opacity: enabled ? 1 : 0.5
    fontSize: Style.font.caption
    focusable: true
    bordered: true
  }

  function trOption(key) {
    return strings.t("advanced." + key)
  }

  function choice(value, key) {
    return {value: value, label: trOption(key || value)}
  }

  component Page: GridLayout {
    Layout.fillWidth: true
    columns: 2
    columnSpacing: Style.space(10)
    rowSpacing: Style.space(8)
    uniformCellWidths: true
  }

  component Choice: Dropdown {
    id: picker
    required property string key
    property string fallback: ""
    Layout.fillWidth: true
    Layout.minimumWidth: 0
    foreground: advanced.foreground
    label: advanced.trOption(key)
    // Dropdown assigns value internally when selected. Keep following preset changes.
    Binding {
      target: picker
      property: "value"
      value: String(advanced.options[picker.key] || picker.fallback)
    }
    onChanged: function(value) {
      if (key === "browser" && advanced.options.profile)
        advanced.changed("profile", undefined)
      advanced.changed(key, !value ? undefined : key === "audio_bitrate" ? Number(value) : value)
    }
  }

  component Field: ColumnLayout {
    id: field
    required property string key
    property bool numeric: false
    property string hint: ""
    opacity: enabled ? 1 : 0.5
    Layout.fillWidth: true
    Layout.minimumWidth: 0
    spacing: Style.spacing.labelGap

    PanelSectionHeader {
      Layout.fillWidth: true
      foreground: advanced.foreground
      text: advanced.trOption(field.key)
      elide: Text.ElideRight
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
      text: String(advanced.options[field.key] ?? "")
      onTextEdited: advanced.changed(field.key, !text ? undefined : field.numeric ? Number(text) : text)
    }
  }

  component Flag: Toggle {
    required property string key
    Layout.fillWidth: true
    Layout.minimumWidth: 0
    foreground: advanced.foreground
    titleSize: Style.font.body
    checked: !!advanced.options[key]
    label: advanced.trOption(key)
    onClicked: {
      if (key === "playlist" && checked) {
        advanced.changed("playlist_items", undefined)
        advanced.changed("playlist_reverse", undefined)
      }
      advanced.changed(key, !checked)
    }
  }

  component Hint: Text {
    Layout.fillWidth: true
    Layout.columnSpan: 2
    textFormat: Text.PlainText
    wrapMode: Text.Wrap
    color: advanced.foreground
    opacity: 0.8
    font.family: Style.font.family
    font.pixelSize: Style.font.caption
  }

  GridLayout {
    Layout.fillWidth: true
    columns: 3
    uniformCellWidths: true
    rowSpacing: Style.space(4)
    columnSpacing: Style.space(4)
    Repeater {
      model: ["transfer", "media", "captions", "playlists", "clips", "access"]
      delegate: Button {
        required property string modelData
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        foreground: advanced.foreground
        text: advanced.trOption(modelData)
        fontSize: Style.font.caption
        focusable: true
        selected: advanced.section === modelData
        bordered: true
        onClicked: advanced.section = modelData
      }
    }
  }

  Page {
    visible: advanced.section === "transfer"
    Choice {
      key: "engine"
      fallback: "system"
      options: [advanced.choice("system"), "stable", "nightly", "master",
                advanced.choice("pinned"), advanced.choice("custom")]
    }
    Choice {
      key: "speed"
      fallback: "auto"
      options: [advanced.choice("auto"), advanced.choice("balanced"), advanced.choice("fast"),
                advanced.choice("turbo"), advanced.choice("recovery")]
    }
    RowLayout {
      Layout.columnSpan: 2
      Layout.fillWidth: true
      visible: advanced.channel === "pinned"
      Dropdown {
        id: pinSource
        Layout.fillWidth: true
        Layout.preferredWidth: 1
        foreground: advanced.foreground
        label: advanced.trOption("source")
        options: ["stable", "nightly", "master"]
        value: "stable"
      }
      ColumnLayout {
        Layout.fillWidth: true
        Layout.preferredWidth: 1
        spacing: Style.spacing.labelGap
        PanelSectionHeader {
          foreground: advanced.foreground
          text: advanced.trOption("version")
        }
        TextField {
          id: pinVersion
          Layout.fillWidth: true
          foreground: advanced.foreground
          placeholderText: "YYYY.MM.DD"
          maximumLength: 20
        }
      }
    }
    TextField {
      id: customPath
      Layout.columnSpan: 2
      Layout.fillWidth: true
      visible: advanced.channel === "custom"
      foreground: advanced.foreground
      placeholderText: advanced.trOption("customPath")
    }
    RowLayout {
      Layout.columnSpan: 2
      Layout.fillWidth: true
      spacing: Style.space(6)
      Hint {
        Layout.minimumWidth: 0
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
    Hint {
      visible: !!advanced.engineError
      text: advanced.engineError
      color: Commons.Color.urgent
    }
    PanelSeparator { Layout.columnSpan: 2; Layout.fillWidth: true; foreground: advanced.foreground }
    Field { key: "fragments"; numeric: true; hint: "1–16" }
    Field { key: "rate"; hint: "5M" }
    Field { key: "retries"; numeric: true; hint: advanced.trOption("auto") }
    Field { key: "max_filesize"; hint: "2G" }
    Hint { text: advanced.trOption("transferHint") }
  }

  Page {
    visible: advanced.section === "media"
    Choice {
      key: "codec"
      options: [advanced.choice("", "auto")].concat(
        advanced.options.container === "webm" ? ["vp9", "av1"] :
        advanced.options.container === "mov" ? ["h264", "h265"] : ["h264", "h265", "vp9", "av1"])
    }
    Choice {
      key: "container"
      options: [advanced.choice("", "auto"), "mp4", "mkv"]
        .concat(["h264", "h265", "hevc"].includes(advanced.options.codec) ? [] : ["webm"])
        .concat(["vp9", "av1"].includes(advanced.options.codec) ? [] : ["mov"])
    }
    Field { key: "fps"; numeric: true; hint: "60" }
    Field { key: "audio_language"; hint: "en" }
    Choice {
      key: "dynamic_range"
      options: [advanced.choice("", "auto"), {value: "hdr", label: "HDR"}, {value: "sdr", label: "SDR"}]
    }
    Choice {
      key: "audio_bitrate"
      options: [advanced.choice("", "auto"), "128", "192", "256", "320"]
    }
    Flag { key: "embed_metadata" }
    Flag {
      key: "embed_thumbnail"
      enabled: advanced.options.container !== "webm" && !(advanced.options.mode === "audio" && advanced.options.audio_format === "wav")
      opacity: enabled ? 1 : 0.45
    }
    Flag { key: "split_chapters" }
    Choice {
      key: "sponsorblock"
      fallback: "off"
      options: [advanced.choice("off"), advanced.choice("mark"), advanced.choice("remove")]
    }
  }

  Page {
    visible: advanced.section === "captions"
    Flag { key: "write_subs"; visible: !advanced.captionsOnly }
    Flag { key: "embed_subs"; visible: !advanced.captionsOnly }
    Choice {
      key: "sub_source"
      fallback: "both"
      options: [advanced.choice("manual"),
                advanced.choice("auto", "generated"), advanced.choice("both")]
    }
    Choice {
      key: "sub_format"
      fallback: "srt"
      visible: advanced.options.mode !== "transcript"
      options: ["srt", "vtt", "ass", "lrc", advanced.choice("best")]
    }
    Field { key: "languages"; hint: "en,hi"; Layout.columnSpan: 2 }
    Hint { text: advanced.trOption("languagesHint") }
  }

  Page {
    visible: advanced.section === "playlists"
    Flag { key: "playlist" }
    Flag { key: "playlist_reverse"; visible: !!advanced.options.playlist }
    Field {
      key: "playlist_items"
      visible: !!advanced.options.playlist
      hint: "1-5,8,12"
      Layout.columnSpan: 2
    }
    Choice {
      key: "organize"
      fallback: "none"
      options: [advanced.choice("none"), advanced.choice("channel"), advanced.choice("site"),
                advanced.choice("date"), advanced.choice("playlist", "byPlaylist")]
    }
    Choice {
      key: "overwrite"
      fallback: "default"
      options: [advanced.choice("default"), advanced.choice("skip"), advanced.choice("replace")]
    }
    Field { key: "archive"; hint: "/path/archive.txt"; Layout.columnSpan: 2 }
    Hint { text: advanced.trOption("archiveHint") }
  }

  Page {
    visible: advanced.section === "clips"
    Field { key: "section"; enabled: (!advanced.options.duration && !advanced.options.live_from_start) || !!advanced.options.section; hint: "00:01:00-00:02:30"; Layout.columnSpan: 2 }
    Flag { key: "live_from_start"; enabled: checked || (!advanced.options.duration && !advanced.options.section); opacity: enabled ? 1 : 0.45 }
    Field { key: "duration"; enabled: (!advanced.options.section && !advanced.options.live_from_start) || !!advanced.options.duration; numeric: true; hint: "600" }
    Hint { text: advanced.trOption("liveHint") }
  }

  Page {
    visible: advanced.section === "access"
    Choice {
      key: "browser"
      Layout.columnSpan: 2
      options: [advanced.choice("", "off"), {value: "firefox", label: "Firefox"},
                {value: "chrome", label: "Chrome"}, {value: "chromium", label: "Chromium"},
                {value: "brave", label: "Brave"}]
    }
    Field {
      key: "profile"
      Layout.columnSpan: 2
      visible: !!advanced.options.browser
      hint: advanced.trOption("default")
    }
    Hint { text: advanced.trOption("accessHint") }
  }
}
