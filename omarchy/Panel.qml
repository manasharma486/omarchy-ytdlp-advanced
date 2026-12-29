pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as Controls
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui as Ui

Ui.Panel {
  id: root
  moduleName: "madn.ytdlp"
  ipcTarget: moduleName
  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  Commons.Translations { id: strings; directory: Qt.resolvedUrl("i18n") }
  readonly property string home: Quickshell.env("HOME")
  readonly property color fg: Commons.Color.popups.text
  property string defaultDest: home + "/Downloads"
  readonly property var defaults: ({mode: "video", quality: "best", audio_format: "keep", dest: defaultDest})
  property var sitePatch: ({})
  readonly property var options: compatible(Object.assign({}, baseOptions, sitePatch))
  property bool watchClipboard: false
  property bool reordering: false
  property string access: ""
  property bool drm: false
  readonly property bool protectedOnly: drm && formats.length === 0
  property var baseOptions: defaults
  property bool lookupFailed: false
  readonly property bool resolving: preferences.resolving || preferences.link !== link
    || (!!preferences.selectedHost && !preferences.loaded && !lookupFailed)
  readonly property bool ready: !resolving && !advanced.validationError
  readonly property bool inspectingCurrent: inspection.running && inspection.requestedLink === link
  readonly property bool canSubmit: !!link && ready && !(media && protectedOnly) && !inspectingCurrent
  readonly property bool showDownload: page !== "studio" && page !== "tools"
  readonly property var privateKeys: ["proxy", "headers", "cookies_file", "referer", "user_agent"]

  function savedOptions(values) {
    const safe = Object.assign({}, values)
    for (const key of privateKeys) delete safe[key]
    return safe
  }

  property var snapshot: ({items: [], pending: 0, active: 0, history: 0, total: 0, rate: 0})
  property int pageOffset: 0
  readonly property string section: page === "history" ? "history" : "queue"
  readonly property string query: section === "history" ? search.text.trim() : ""
  readonly property var listArgs: ["list", "--section", section, "--offset", String(pageOffset), "--search=" + query]
  readonly property var jobs: snapshot.section === section && snapshot.query === query && snapshot.offset === pageOffset
    ? snapshot.items : []
  property string failure: ""
  property string spotifyNotice: ""
  property bool spotifyHasReview: false
  property string page: "queue"
  property int concurrency: 2
  property var samples: []
  readonly property real rate: snapshot.rate
  property var formats: []
  property string formatId: ""
  property string inspectedTitle: ""
  property var presets: ({})
  property var stats: ({})
  property bool confirmClear: false
  readonly property bool busy: !!snapshot.busy
  readonly property string barStatus: snapshot.progress > 0
    ? Commons.I18n.formatNumber(snapshot.progress, 0) + "%" : Commons.I18n.formatNumber(snapshot.pending)
  readonly property string link: urlField.text.trim()
  readonly property bool media: ["video", "video-only", "audio"].includes(options.mode)
  readonly property var submission: formatId && media ? Object.assign({}, options, {format_id: formatId}) : options

  function compatible(next) {
    if ((next.container === "webm" && ["h264", "h265", "hevc", "avc"].includes(next.codec)) ||
        (next.container === "mov" && ["vp9", "vp09", "av1", "av01"].includes(next.codec)))
      delete next.codec
    if (next.mode === "audio" ? next.audio_format === "wav" : next.container === "webm")
      delete next.embed_thumbnail
    return next
  }

  function restore() {
    const next = Object.assign({}, defaults, setting("downloadOptions", {
      mode: setting("mode", "video"), quality: setting("quality", "best"),
      audio_format: setting("audio_format", setting("audioFormat", "keep")), dest: setting("dest", "")
    }))
    if (!next.dest) next.dest = defaults.dest
    const restored = savedOptions(next)
    for (const key of privateKeys || [])
      if (baseOptions && key in baseOptions) restored[key] = baseOptions[key]
    baseOptions = compatible(restored)
  }

  function change(key, value) {
    const saved = Object.assign({}, baseOptions)
    if (value === undefined) delete saved[key]
    else saved[key] = value
    const conflict = key === "codec" && value && !compatible({codec: value, container: options.container}).codec
    if (conflict) delete saved.container
    baseOptions = compatible(saved)
    if (conflict || key in sitePatch) {
      const patch = Object.assign({}, sitePatch)
      if (conflict) delete patch.container
      delete patch[key]
      sitePatch = patch
    }
    if (["mode", "quality", "audio_language"].includes(key)) formatId = ""
    if (!privateKeys.includes(key)) persist.restart()
  }

  function refresh() {
    if (reordering) return
    if (!listing.running) listing.run(listArgs)
    else reload.restart()
  }

  function goToPage(offset) {
    pageOffset = offset
    scroll.contentY = 0
    reload.restart()
  }

  function invoke(args) {
    failure = ""
    actions.run(args)
  }

  function isSpotifyUrl(url) {
    const value = String(url || "").trim()
    if (!value || /\s/.test(value)) return false
    return /^https:\/\/open\.spotify\.com\/(?:intl-[a-z]{2}(?:-[a-z]{2})?\/)?(?:track|playlist)\/[0-9A-Za-z]{22}(?:[/?#]|$)/i.test(value)
      || /^spotify:(?:track|playlist):[0-9A-Za-z]{22}$/i.test(value)
  }

  function submit(inspect) {
    if (isSpotifyUrl(link)) {
      if (inspect || !link || !ready) return
      folder.commit()
      failure = ""
      spotifyNotice = ""
      spotifyHasReview = false
      const target = link
      monitor.ignore(target)
      urlField.clear()
      root.page = "tools"
      toolsPane.startSpotify(target)
      return
    }
    if (inspect ? (!link || !ready || inspection.running) : (!canSubmit || actions.running)) return
    folder.commit()
    failure = ""
    if (inspect) inspection.probe(link, options)
    else invoke(["add", link, "--options", JSON.stringify(submission)])
  }

  function paste() {
    if (!clipboard.running) clipboard.running = true
  }

  function choosePreset(name) {
    sitePatch = {}
    advanced.clearHeaderDraft()
    presetName.text = name
    formatId = ""
    baseOptions = compatible(Object.assign({}, defaults, savedOptions(presets[name] || {})))
    persist.restart()
  }

  onLinkChanged: {
    formats = []
    formatId = ""
    inspectedTitle = ""
    access = ""
    drm = false
    failure = ""
  }
  onSettingsChanged: {
    if (!persist.running) watchClipboard = setting("watchClipboard", false) === true
    if (!persist.running && JSON.stringify(settings?.downloadOptions) !== JSON.stringify(savedOptions(baseOptions)))
      restore()
  }
  onOpenedChanged: {
    if (opened) {
      refresh()
      config.run(["settings"])
      presetCommand.run(["presets"])
      if (page === "automation") automation.refresh()
      if (page === "history") statistics.run(["stats"])
    } else {
      reordering = false
      confirmClear = false
      folder.commit()
    }
  }
  onPageChanged: {
    reordering = false
    confirmClear = false
    goToPage(0)
    if (page === "automation") automation.refresh()
    if (page === "history") statistics.run(["stats"])
  }
  Component.onCompleted: {
    restore()
    watchClipboard = setting("watchClipboard", false) === true
    refresh()
    config.run(["default-dest"])
  }

  Timer {
    id: persist
    interval: 500
    onTriggered: {
      const entry = Object.assign({}, root.settings, {
        downloadOptions: root.savedOptions(root.baseOptions),
        watchClipboard: root.watchClipboard
      })
      if (root.bar?.shell?.updateEntryInline) root.bar.shell.updateEntryInline(root.moduleName, entry)
    }
  }
  Timer { id: reload; interval: 120; onTriggered: root.refresh() }
  Timer {
    interval: root.busy ? 1000 : root.opened ? 4000 : 20000
    running: true
    repeat: true
    onTriggered: root.refresh()
  }
  JsonCommand {
    id: listing
    onSuccess: function(result) {
      if (root.reordering || JSON.stringify(request) !== JSON.stringify(root.listArgs)) return
      const changed = result.history !== root.snapshot.history || result.latest !== root.snapshot.latest
      result.section = root.section
      result.query = root.query
      root.pageOffset = result.offset
      root.snapshot = result
      root.samples = result.active ? root.samples.slice(-39).concat([root.rate]) : []
      if (root.page === "history" && changed) statistics.run(["stats"])
    }
    onFailure: message => root.failure = message
  }
  JsonCommand {
    id: config
    onSuccess: function(result) {
      if (request[0] === "settings") root.concurrency = result.concurrency
      else {
        const useDefault = !root.settings?.downloadOptions?.dest && !root.settings?.dest && root.options.dest === root.defaultDest
        root.defaultDest = result.dest
        if (useDefault) {
          root.baseOptions = Object.assign({}, root.baseOptions, {dest: result.dest})
        }
      }
    }
    onFailure: message => root.failure = message
  }
  JsonCommand {
    id: actions
    onSuccess: function(result) {
      if (request[0] === "add") {
        monitor.ignore(request[1])
        if (root.link === request[1]) urlField.clear()
        root.page = "queue"
        scroll.contentY = 0
      }
      if (request[0] === "retry") root.page = "queue"
      root.refresh()
    }
    onFailure: message => root.failure = message
  }
  // Inspection failures also carry structured access information.
  Process {
    id: inspection
    property string requestedLink
    function probe(url, values) {
      requestedLink = url
      const script = decodeURIComponent(String(Qt.resolvedUrl("../json_command.py")).slice(7))
      command = ["python3", "-I", "-S", script, "main.py", "inspect", url, "--options", JSON.stringify(values)]
      running = true
    }
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: {
        if (root.link !== inspection.requestedLink) return
        let data
        try {
          data = JSON.parse(text)
        } catch (e) {
          root.failure = strings.t("invalidResponse").arg("main.py")
          return
        }
        root.inspectedTitle = data.title || ""
        root.formats = Array.isArray(data.formats) ? data.formats : []
        root.formatId = ""
        root.access = data.access || "unknown"
        root.drm = data.drm === true || root.access === "drm"
        root.failure = data.error || ""
      }
    }
  }
  JsonCommand {
    id: presetCommand
    script: "extras.py"
    onSuccess: function(result) {
      root.presets = result
      if (request[0] === "forget") presetName.clear()
    }
    onFailure: message => root.failure = message
  }
  JsonCommand {
    id: statistics
    script: "extras.py"
    onSuccess: result => root.stats = result
    onFailure: message => root.failure = message
  }
  ClipboardMonitor {
    id: monitor
    enabled: root.watchClipboard
    onDetected: function(link) {
      if (!urlField.text && !(root.opened && urlField.activeFocus)) urlField.text = link
    }
  }
  Process {
    id: clipboard
    command: ["python3", "-I", "-S", decodeURIComponent(String(Qt.resolvedUrl("../json_command.py")).slice(7)),
              "--paste"]
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: {
        const link = text.trim()
        if (link.length <= 8192 && (/^https?:\/\/\S+$/i.test(link) || root.isSpotifyUrl(link))) urlField.text = link
        else root.failure = strings.t("noLink")
      }
    }
  }

  Ui.WidgetButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: "\uf019" + (root.snapshot.pending && !root.bar?.vertical ? "  " + root.barStatus : "")
    tooltipText: root.snapshot.pending ? strings.t("tooltip").arg(root.snapshot.active).arg(root.snapshot.pending) : "yt-dlp"
    onPressed: root.toggle()
  }

  component Picker: Ui.Dropdown {
    id: picker
    required property string current
    Layout.fillWidth: true
    Layout.minimumWidth: 0
    Binding { target: picker; property: "value"; value: picker.current }
  }

  Ui.KeyboardPanel {
    id: panel
    anchorItem: button
    owner: root
    bar: root.bar
    open: root.opened
    yielding: studio.choosing
    focusTarget: root.showDownload ? urlField : scroll
    contentWidth: panel.fittedContentWidth(Style.space(580))
    contentHeight: panel.fittedContentHeight(Math.min(Style.space(710), header.implicitHeight + body.implicitHeight + Style.space(12)))

    ColumnLayout {
      id: header
      anchors.top: parent.top
      anchors.left: parent.left
      anchors.right: parent.right
      spacing: Style.space(6)
      RowLayout {
        Layout.fillWidth: true
        Label { text: "yt-dlp"; font.pixelSize: Style.font.title; font.bold: true }
        Label {
          Layout.fillWidth: false
          text: [root.options.engine || "system", root.options.speed || "auto", root.options.browser || ""].filter(Boolean).join("  ·  ")
          opacity: 0.8
        }
        Action {
          text: strings.t("folder")
          onClicked: {
            folder.commit()
            if (root.options.dest.startsWith("/")) Quickshell.execDetached(["xdg-open", root.options.dest])
            else root.failure = strings.t("absolute")
          }
        }
      }
      RowLayout {
        visible: !!root.failure
        Layout.fillWidth: true
        Label { text: root.failure; wrapMode: Text.Wrap; maximumLineCount: 5 }
        Action { text: "×"; tooltipText: strings.t("dismiss"); onClicked: root.failure = "" }
      }
      RowLayout {
        visible: root.spotifyNotice !== ""
        Layout.fillWidth: true
        Label { text: root.spotifyNotice; wrapMode: Text.Wrap; maximumLineCount: 3 }
        Action {
          visible: root.spotifyHasReview
          text: strings.t("spotifyReview")
          onClicked: {
            root.spotifyNotice = ""
            root.spotifyHasReview = false
            root.page = "tools"
            toolsPane.openSpotifyReview()
          }
        }
        Action { text: "×"; tooltipText: strings.t("dismiss"); onClicked: { root.spotifyNotice = ""; root.spotifyHasReview = false } }
      }
      Ui.PanelSeparator { Layout.fillWidth: true; foreground: root.fg }
      GridLayout {
        Layout.fillWidth: true
        columns: 4
        uniformCellWidths: true
        rowSpacing: Style.space(3)
        Repeater {
          model: ["queue", "history", "advanced", "automation", "studio", "tools", "preferences"]
          delegate: Action {
            required property string modelData
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            Layout.columnSpan: modelData === "preferences" ? 2 : 1
            selected: root.page === modelData
            text: strings.t(modelData) + (modelData === "queue" && root.snapshot.pending ? "  " + root.snapshot.pending : "")
            onClicked: root.page = modelData
          }
        }
      }
    }

    Flickable {
      id: scroll
      anchors.top: header.bottom
      anchors.topMargin: Style.space(10)
      anchors.left: parent.left
      anchors.right: parent.right
      anchors.bottom: parent.bottom
      contentHeight: body.implicitHeight
      contentWidth: width
      clip: true
      boundsBehavior: Flickable.StopAtBounds
      flickableDirection: Flickable.VerticalFlick
      Keys.onEscapePressed: root.close()
      Ui.WheelScroll { flickable: scroll }
      Controls.ScrollBar.vertical: Controls.ScrollBar { policy: Controls.ScrollBar.AsNeeded }

      ColumnLayout {
        id: body
        width: scroll.width - Style.space(8)
        spacing: Style.space(10)

        RowLayout {
          Layout.fillWidth: true
          visible: root.showDownload
          Ui.TextField {
            id: urlField
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            maximumLength: 8192
            placeholderText: strings.t("link")
            onAccepted: root.submit(false)
          }
          Action { text: strings.t("paste"); onClicked: root.paste() }
          Action {
            text: strings.t(inspection.running ? "inspecting" : "inspect")
            enabled: !!root.link && root.ready && !inspection.running && !root.isSpotifyUrl(root.link)
            onClicked: root.submit(true)
          }
          Action {
            text: strings.t("add")
            enabled: root.canSubmit && !actions.running
            active: enabled
            onClicked: root.submit(false)
          }
        }
        RowLayout {
          Layout.fillWidth: true
          uniformCellSizes: true
          visible: root.showDownload
          Picker {
            label: strings.t("mode")
            options: ["video", "video-only", "audio", "subtitles", "transcript", "thumbnail", "metadata"].map(k => ({value: k, label: strings.t(k)}))
            current: root.options.mode
            onChanged: value => root.change("mode", value)
          }
          Picker {
            visible: root.media && root.options.mode !== "audio"
            label: strings.t("quality")
            current: root.options.quality
            options: [{value: "best", label: strings.t("best")}].concat(["2160","1440","1080","720","480","360"].map(h => ({value:h, label:h+"p"})))
            onChanged: value => root.change("quality", value)
          }
          Picker {
            visible: root.options.mode === "audio"
            label: strings.t("format")
            current: root.options.audio_format
            options: [{value: "keep", label: strings.t("keep")}, "mp3", "m4a", "aac", "opus", "flac", "wav", "vorbis", "alac"]
            onChanged: value => root.change("audio_format", value)
          }
          Picker {
            label: strings.t("preset")
            current: presetName.text
            options: [{value: "", label: strings.t("defaults")}].concat(Object.keys(root.presets).sort())
            onChanged: value => root.choosePreset(value)
          }
        }
        Label {
          visible: root.showDownload && (root.resolving || Object.keys(root.sitePatch).length > 0)
          text: strings.t(root.resolving ? "applyingSite" : "siteApplied")
          opacity: 0.8
        }
        Label {
          visible: root.showDownload && !!root.access
          text: {
            if (!root.drm) return strings.t("access." + (root.access || "unknown"))
            const parts = [strings.t("access.drm")]
            if (!["drm", "unknown"].includes(root.access)) parts.push(strings.t("access." + root.access))
            parts.push(strings.t(root.protectedOnly ? "access.noFormats" : "access.mixed"))
            return parts.join("  ·  ")
          }
          wrapMode: Text.Wrap
        }
        Label { visible: root.showDownload && !!root.inspectedTitle; text: root.inspectedTitle; font.bold: true }
        Picker {
          visible: root.showDownload && root.formats.length > 0
          enabled: root.media
          current: root.formatId
          options: [{value: "", label: strings.t("automatic")}].concat(root.formats.map(f => ({
            value: f.format_id,
            label: [f.format_id, f.ext, f.resolution, f.note, f.video_only ? strings.t("video-only") : "",
              f.size ? Commons.I18n.formatNumber(f.size / 1048576, 1) + " MiB" : ""].filter(Boolean).join("  ·  ")
          })))
          onChanged: function(value) {
            if (value && root.options.audio_language) root.change("audio_language", undefined)
            root.formatId = value
          }
        }
        FolderField {
          id: folder
          visible: root.showDownload
          Layout.fillWidth: true
          home: root.home
          placeholder: strings.t("destination")
          value: root.options.dest
          foreground: root.fg
          onCommitted: path => root.change("dest", path || root.defaults.dest)
          onEscaped: root.close()
        }
        RowLayout {
          visible: root.page === "queue"
          Layout.fillWidth: true
          Label {
            text: root.snapshot.pending ? strings.t("active").arg(root.snapshot.active).arg(root.concurrency) : strings.t("empty")
            opacity: 0.8
          }
          Label { Layout.fillWidth: false; text: strings.t("parallel") }
          Picker {
            Layout.fillWidth: false
            Layout.preferredWidth: Style.space(74)
            current: String(root.concurrency)
            options: ["1","2","3","4","5","6","7","8"]
            onChanged: value => config.run(["settings", "--options", JSON.stringify({concurrency: Number(value)})])
          }
        }
        RowLayout {
          visible: root.page === "history"
          Layout.fillWidth: true
          Label {
            text: strings.t("stats").arg(root.stats.counts?.completed || 0).arg(root.stats.counts?.failed || 0)
                .arg(Commons.I18n.formatNumber((root.stats.output_bytes || 0) / 1048576, 1))
            wrapMode: Text.Wrap
          }
          Action {
            visible: root.snapshot.history > 0
            text: strings.t(root.confirmClear ? "confirm" : "clear")
            onClicked: {
              if (root.confirmClear) root.invoke(["clear"])
              root.confirmClear = !root.confirmClear
            }
          }
        }
        RowLayout {
          visible: root.page === "queue" && root.snapshot.active > 0
          Layout.fillWidth: true
          Label {
            Layout.fillWidth: false
            text: strings.t("aggregate").arg(Commons.I18n.formatNumber(root.rate / 1048576, 2))
          }
          RowLayout {
            Layout.fillWidth: true
            Layout.preferredHeight: Style.space(20)
            spacing: Style.space(1)
            readonly property real peak: Math.max(1, ...root.samples)
            id: chart
            Repeater {
              model: 40
              delegate: Rectangle {
                required property int index
                Layout.fillWidth: true
                Layout.alignment: Qt.AlignBottom
                Layout.preferredHeight: Math.max(1, Style.space(19) * (root.samples[index + root.samples.length - 40] || 0) / chart.peak)
                color: root.fg
                opacity: index < 40 - root.samples.length ? 0.15 : 0.8
              }
            }
          }
        }
        Ui.TextField {
          id: search
          visible: root.page === "history" && root.snapshot.history > 0
          Layout.fillWidth: true
          placeholderText: strings.t("searchHistory")
          maximumLength: 256
          onTextChanged: root.goToPage(0)
        }
        Repeater {
          id: rows
          readonly property var items: root.page === "history" || root.page === "queue" ? root.jobs : []
          model: rows.items.length
          delegate: JobRow {
            required property int index
            Layout.fillWidth: true
            job: rows.items[index] || ({status: "queued"})
            catalog: strings
            queueIndex: job.queueIndex ?? -1
            onReorderStarted: root.reordering = true
            onReorderEnded: {
              root.reordering = false
              if (!actions.running) root.refresh()
            }
            onAction: args => root.invoke(args)
            onStudioRequested: function(path) {
              studio.openFile(path)
              root.page = "studio"
            }
          }
        }
        RowLayout {
          visible: rows.items.length > 0 && root.snapshot.total > root.snapshot.limit
          Layout.fillWidth: true
          Action {
            text: "←"
            enabled: root.pageOffset > 0
            onClicked: root.goToPage(Math.max(0, root.pageOffset - root.snapshot.limit))
          }
          Label {
            Layout.fillWidth: true
            horizontalAlignment: Text.AlignHCenter
            text: (root.pageOffset + 1) + "–" + (root.pageOffset + rows.items.length) + " / " + root.snapshot.total
          }
          Action {
            text: "→"
            enabled: root.pageOffset + rows.items.length < root.snapshot.total
            onClicked: root.goToPage(root.pageOffset + root.snapshot.limit)
          }
        }
        RowLayout {
          visible: root.page === "advanced"
          Layout.fillWidth: true
          Ui.TextField { id: presetName; Layout.fillWidth: true; maximumLength: 64; placeholderText: strings.t("presetName") }
          Action {
            enabled: !!presetName.text.trim() && root.ready
            text: strings.t("save")
            onClicked: {
              folder.commit()
              presetCommand.run(["save", presetName.text.trim(), "--options", JSON.stringify(root.savedOptions(root.baseOptions))])
            }
          }
          Action {
            visible: Object.keys(root.presets).includes(presetName.text)
            text: strings.t("forget")
            onClicked: presetCommand.run(["forget", presetName.text])
          }
          Action { text: strings.t("reset"); onClicked: root.choosePreset("") }
        }
        Label {
          visible: !!advanced.validationError && !(root.page === "advanced" && advanced.section === "network")
          text: advanced.validationError
          wrapMode: Text.Wrap
        }
        Advanced {
          id: advanced
          Layout.fillWidth: true
          visible: root.opened && root.page === "advanced"
          options: root.options
          foreground: root.fg
          onChanged: (key, value) => root.change(key, value)
        }
        ColumnLayout {
          visible: root.opened && root.page === "preferences"
          Layout.fillWidth: true
          Ui.Toggle {
            Layout.fillWidth: true
            foreground: root.fg
            label: strings.t("monitorClipboard")
            checked: root.watchClipboard
            onClicked: {
              root.watchClipboard = !root.watchClipboard
              persist.restart()
            }
          }
          Label {
            text: strings.t("monitorHint")
            opacity: 0.8
            wrapMode: Text.Wrap
          }
          Ui.PanelSeparator { Layout.fillWidth: true; foreground: root.fg }
          Preferences {
            id: preferences
            Layout.fillWidth: true
            catalog: strings
            link: root.link
            options: root.options
            // Use this binding's change signal so lookup sees the new host
            // synchronously even when its cache is already populated.
            onLinkChanged: {
              root.lookupFailed = false
              preferences.lookup(root.link)
            }
            onFailure: function(message) {
              root.lookupFailed = true
              root.failure = message
            }
            onApplyOptions: function(values) {
              root.sitePatch = values
              root.formatId = ""
            }
            onPresetsChanged: presetCommand.run(["presets"])
          }
        }
        Studio {
          id: studio
          Layout.fillWidth: true
          visible: root.opened && root.page === "studio"
          catalog: strings
          onFailure: message => root.failure = message
        }
        Tools {
          id: toolsPane
          Layout.fillWidth: true
          visible: root.opened && root.page === "tools"
          catalog: strings
          options: root.options
          enabled: root.ready
          onFailure: message => root.failure = message
          onSubmitted: root.refresh()
          onSpotifyQueued: function(added, skipped, reviewCount) {
            root.refresh()
            if (added > 0) {
              root.spotifyHasReview = reviewCount > 0
              root.spotifyNotice = reviewCount > 0
                ? strings.t("spotifyBannerReview").arg(added).arg(reviewCount)
                : strings.t("spotifyBannerQueued").arg(added)
              root.page = "queue"
              scroll.contentY = 0
            } else if (reviewCount > 0) {
              root.spotifyNotice = ""
              root.spotifyHasReview = false
              root.page = "tools"
              toolsPane.openSpotifyReview()
            }
          }
          onSpotifyReviewNeeded: function(sessionName, queuedCount, reviewCount) {
            root.spotifyNotice = ""
            root.spotifyHasReview = reviewCount > 0
            if (root.page !== "tools") {
              root.page = "tools"
              toolsPane.openSpotifyReview()
            }
          }
        }
        Automation {
          id: automation
          Layout.fillWidth: true
          visible: root.opened && root.page === "automation"
          link: root.canSubmit ? root.link : ""
          options: root.submission
          onFailure: message => root.failure = message
          onSubmitted: root.refresh()
        }
      }
    }
  }
}
