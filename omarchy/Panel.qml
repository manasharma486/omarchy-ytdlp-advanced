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
  readonly property bool resolving: settingsView.siteResolving || settingsView.siteLink !== link
    || (!!settingsView.siteHost && !settingsView.siteLoaded && !lookupFailed)
  readonly property bool ready: !resolving && !optionsSheet.validationError
  readonly property bool inspectingCurrent: inspection.running && inspection.requestedLink === link
  readonly property bool canSubmit: !!link && ready && !(media && protectedOnly) && !inspectingCurrent
  // The composer and the list show on Downloads unless the options sheet covers them.
  readonly property bool showDownload: page === "downloads" && sheet === ""
  readonly property var privateKeys: ["proxy", "headers", "cookies_file", "referer", "user_agent"]

  function savedOptions(values) {
    const safe = Object.assign({}, values)
    for (const key of privateKeys) delete safe[key]
    return safe
  }

  property var snapshot: ({items: [], pending: 0, active: 0, history: 0, total: 0, rate: 0})
  property int pageOffset: 0
  // Navigation. page: "downloads" | "tools" | "settings"; view (the Downloads
  // filter): "active" | "done" | "scheduled"; sheet: "" | "options".
  property string page: "downloads"
  property string view: "active"
  property string sheet: ""
  // The backend still calls its two list sections "queue" and "history".
  readonly property string section: view === "done" ? "history" : "queue"
  readonly property string query: section === "history" ? downloadsView.searchText.trim() : ""
  readonly property var listArgs: ["list", "--section", section, "--offset", String(pageOffset), "--search=" + query]
  readonly property bool listed: snapshot.section === section && snapshot.query === query && snapshot.offset === pageOffset
  readonly property var jobs: listed ? snapshot.items : []
  property string failure: ""
  property string spotifyNotice: ""
  property bool spotifyHasReview: false
  property int concurrency: 2
  property var samples: []
  readonly property real rate: snapshot.rate
  property var formats: []
  property string formatId: ""
  property string inspectedTitle: ""
  property var presets: ({})
  property string presetName: ""
  property var stats: ({})
  readonly property bool busy: !!snapshot.busy
  readonly property string barStatus: snapshot.progress > 0
    ? Commons.I18n.formatNumber(snapshot.progress, 0) + "%" : Commons.I18n.formatNumber(snapshot.pending)
  readonly property string link: composer.link
  // Options that differ from the defaults, not counting what the composer shows itself.
  readonly property int changedCount: Object.keys(options).filter(key =>
    !["mode", "quality", "audio_format", "dest"].includes(key) && options[key] !== undefined).length
  // For the harness and for debugging: the area components by name.
  readonly property var areas: ({composer: composer, downloads: downloadsView, options: optionsSheet,
                                 tools: toolsPane, settings: settingsView})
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
      composer.commitFolder()
      failure = ""
      spotifyNotice = ""
      spotifyHasReview = false
      const target = link
      monitor.ignore(target)
      composer.clearLink()
      root.page = "tools"
      toolsPane.startSpotify(target)
      return
    }
    if (inspect ? (!link || !ready || inspection.running) : (!canSubmit || actions.running)) return
    composer.commitFolder()
    failure = ""
    if (inspect) inspection.probe(link, options)
    else invoke(["add", link, "--options", JSON.stringify(submission)])
  }

  function openFolder() {
    composer.commitFolder()
    if (root.options.dest.startsWith("/")) Quickshell.execDetached(["xdg-open", root.options.dest])
    else root.failure = strings.t("absolute")
  }

  // Esc: leave the sheet or the open tool first, then close the panel.
  function back() {
    if (sheet !== "") sheet = ""
    else if (page !== "tools" || !toolsPane.goBack()) root.close()
  }

  function showTools() {
    sheet = ""
    page = "tools"
  }

  function showQueue() {
    sheet = ""
    page = "downloads"
    view = "active"
    scroll.contentY = 0
  }

  function paste() {
    if (!clipboard.running) clipboard.running = true
  }

  function choosePreset(name) {
    sitePatch = {}
    optionsSheet.clearHeaderDraft()
    presetName = name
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
      if (view === "scheduled") downloadsView.refreshAutomation()
      if (view === "done") statistics.run(["stats"])
    } else {
      reordering = false
      composer.commitFolder()
    }
  }
  onPageChanged: {
    reordering = false
    // The sheet belongs to Downloads: leaving the page any way closes it, so
    // Esc never spends a press on a sheet nobody can see.
    if (page !== "downloads") sheet = ""
    // The list was not shown while another page was up; bring it up to date.
    else reload.restart()
    scroll.contentY = 0
  }
  onSheetChanged: scroll.contentY = 0
  // Coming back to the composer, typing goes to the link field again.
  onShowDownloadChanged: if (showDownload && opened) Qt.callLater(composer.focusLink)
  onViewChanged: {
    reordering = false
    goToPage(0)
    if (view === "scheduled") downloadsView.refreshAutomation()
    if (view === "done") statistics.run(["stats"])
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
      if (root.view === "done" && changed) statistics.run(["stats"])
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
        if (root.link === request[1]) composer.clearLink()
        root.showQueue()
      }
      if (request[0] === "retry") root.showQueue()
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
  // Formats (inspect) is offered for a resolved, ordinary link that is not being checked already.
  QtObject {
    id: inspectGate
    readonly property bool enabled: !!root.link && root.ready && !inspection.running && !root.isSpotifyUrl(root.link)
  }
  JsonCommand {
    id: presetCommand
    script: "extras.py"
    onSuccess: function(result) {
      root.presets = result
      if (request[0] === "forget") root.presetName = ""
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
      if (!composer.linkText && !(root.opened && composer.linkFocused)) composer.setLink(link)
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
        if (link.length <= 8192 && (/^https?:\/\/\S+$/i.test(link) || root.isSpotifyUrl(link))) composer.setLink(link)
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

  // Dismissible inline message under the navigation row.
  component Notice: Rectangle {
    id: notice
    property string icon: ""
    property string text: ""
    property bool urgent: false
    property int lines: 3
    default property alias actions: noticeActions.data
    signal dismissed()
    readonly property color ink: urgent ? Commons.Color.urgent : root.fg

    Layout.fillWidth: true
    implicitHeight: noticeRow.implicitHeight + Style.space(10)
    radius: Style.cornerRadius
    color: Qt.alpha(ink, 0.08)
    border.width: 1
    border.color: Qt.alpha(ink, urgent ? 0.45 : 0.18)
    Accessible.role: Accessible.AlertMessage
    Accessible.name: text

    RowLayout {
      id: noticeRow
      anchors.left: parent.left
      anchors.right: parent.right
      anchors.verticalCenter: parent.verticalCenter
      anchors.leftMargin: Style.space(10)
      anchors.rightMargin: Style.space(4)
      spacing: Style.space(8)
      Label {
        Layout.fillWidth: false
        text: notice.icon
        color: notice.ink
        font.pixelSize: Style.font.body
        elide: Text.ElideNone
      }
      Label { text: notice.text; wrapMode: Text.Wrap; maximumLineCount: notice.lines }
      RowLayout { id: noticeActions; Layout.fillWidth: false; spacing: Style.space(4) }
      IconAction {
        iconText: "\u{F0156}"
        tooltipText: strings.t("dismiss")
        onClicked: notice.dismissed()
      }
    }
  }

  Ui.KeyboardPanel {
    id: panel
    anchorItem: button
    owner: root
    bar: root.bar
    open: root.opened
    yielding: toolsPane.choosing
    focusTarget: root.showDownload ? composer.linkField : scroll
    contentWidth: panel.fittedContentWidth(Style.space(580))
    contentHeight: panel.fittedContentHeight(Math.min(Style.space(710), header.implicitHeight + body.implicitHeight + Style.space(12)))

    // A focus scope, so Esc still arrives after the focused control went away
    // with its page (a hub card, the sheet's Back). Controls that use the key
    // themselves (an open dropdown, the folder field) take it first.
    FocusScope {
      id: surface
      anchors.fill: parent
      focus: true
      Keys.onEscapePressed: root.back()

      ColumnLayout {
        id: header
        anchors.top: parent.top
        anchors.left: parent.left
        anchors.right: parent.right
        spacing: Style.space(6)
        RowLayout {
          Layout.fillWidth: true
          spacing: Style.space(4)
          Action {
            selected: root.page === "downloads"
            text: strings.t("nav.downloads") + (root.snapshot.pending ? "  " + Commons.I18n.formatNumber(root.snapshot.pending) : "")
            onClicked: { root.sheet = ""; root.page = "downloads" }
          }
          Action {
            selected: root.page === "tools"
            text: strings.t("nav.tools")
            onClicked: root.showTools()
          }
          Action {
            selected: root.page === "settings"
            text: strings.t("nav.settings")
            onClicked: { root.sheet = ""; root.page = "settings" }
          }
          Item { Layout.fillWidth: true }
          IconAction {
            visible: settingsView.needsAttention
            iconText: "\u{F0028}"
            foreground: Commons.Color.urgent
            hoverColor: Commons.Color.urgent
            tooltipText: strings.t("nav.health")
            onClicked: {
              root.sheet = ""
              root.page = "settings"
              settingsView.showAttention()
            }
          }
        }
        Notice {
          visible: !!root.failure
          urgent: true
          lines: 5
          icon: "\u{F05D6}"
          text: root.failure
          onDismissed: root.failure = ""
        }
        Notice {
          visible: root.spotifyNotice !== ""
          icon: "\u{F04C7}"
          text: root.spotifyNotice
          onDismissed: { root.spotifyNotice = ""; root.spotifyHasReview = false }
          Action {
            visible: root.spotifyHasReview
            text: strings.t("spotifyReview")
            onClicked: {
              root.spotifyNotice = ""
              root.spotifyHasReview = false
              root.showTools()
              toolsPane.openSpotifyReview()
            }
          }
        }
        Ui.PanelSeparator { Layout.fillWidth: true; foreground: root.fg }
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
        Ui.WheelScroll { flickable: scroll }
        Controls.ScrollBar.vertical: Controls.ScrollBar { policy: Controls.ScrollBar.AsNeeded }

        ColumnLayout {
          id: body
          width: scroll.width - Style.space(8)
          spacing: Style.space(10)

          Composer {
            id: composer
            Layout.fillWidth: true
            visible: root.showDownload
            catalog: strings
            options: root.options
            presets: root.presets
            presetName: root.presetName
            home: root.home
            defaultDest: root.defaults.dest
            foreground: root.fg
            resolving: root.resolving
            siteApplied: Object.keys(root.sitePatch).length > 0
            canSubmit: root.canSubmit
            submitting: actions.running
            canInspect: inspectGate.enabled
            inspecting: inspection.running
            spotifyLink: root.isSpotifyUrl(root.link)
            validationError: optionsSheet.validationError
            formats: root.formats
            formatId: root.formatId
            inspectedTitle: root.inspectedTitle
            access: root.access
            drm: root.drm
            changedCount: root.changedCount
            optionsSummary: [root.options.engine || "system", root.options.speed || "auto", root.options.browser || ""].filter(Boolean).join("  ·  ")
            onSubmitted: root.submit(false)
            onInspectRequested: root.submit(true)
            onPasteRequested: root.paste()
            onChanged: (key, value) => root.change(key, value)
            onPresetChosen: name => root.choosePreset(name)
            onFormatChosen: id => root.formatId = id
            onOptionsRequested: root.sheet = "options"
            onOpenFolderRequested: root.openFolder()
          }
          Ui.PanelSeparator { visible: root.showDownload; Layout.fillWidth: true; foreground: root.fg }
          DownloadsView {
            id: downloadsView
            Layout.fillWidth: true
            visible: root.opened && root.showDownload
            catalog: strings
            foreground: root.fg
            view: root.view
            jobs: root.jobs
            listed: root.listed
            snapshot: root.snapshot
            pageOffset: root.pageOffset
            samples: root.samples
            stats: root.stats
            automationLink: root.canSubmit ? root.link : ""
            automationOptions: root.submission
            onViewChosen: name => root.view = name
            onSearchEdited: root.goToPage(0)
            onPageRequested: offset => root.goToPage(offset)
            onAction: args => root.invoke(args)
            onReorderStarted: root.reordering = true
            onReorderEnded: {
              root.reordering = false
              if (!actions.running) root.refresh()
            }
            onStudioRequested: function(path) {
              toolsPane.openStudio(path)
              root.showTools()
            }
            onFailure: message => root.failure = message
            onSubmitted: root.refresh()
          }
          OptionsSheet {
            id: optionsSheet
            Layout.fillWidth: true
            visible: root.opened && root.page === "downloads" && root.sheet === "options"
            catalog: strings
            foreground: root.fg
            options: root.options
            presets: root.presets
            presetName: root.presetName
            changedCount: root.changedCount
            ready: root.ready
            onClosed: root.sheet = ""
            onChanged: (key, value) => root.change(key, value)
            onPresetNameEdited: text => root.presetName = text
            onSaveRequested: function(name) {
              composer.commitFolder()
              presetCommand.run(["save", name, "--options", JSON.stringify(root.savedOptions(root.baseOptions))])
            }
            onForgetRequested: name => presetCommand.run(["forget", name])
            onResetRequested: root.choosePreset("")
          }
          Tools {
            id: toolsPane
            Layout.fillWidth: true
            visible: root.opened && root.page === "tools"
            catalog: strings
            options: root.options
            ready: root.ready
            onFailure: message => root.failure = message
            onSubmitted: root.refresh()
            onSpotifyQueued: function(added, skipped, reviewCount) {
              root.refresh()
              if (added > 0) {
                root.spotifyHasReview = reviewCount > 0
                root.spotifyNotice = reviewCount > 0
                  ? strings.t("spotifyBannerReview").arg(added).arg(reviewCount)
                  : strings.t("spotifyBannerQueued").arg(added)
                root.showQueue()
              } else if (reviewCount > 0) {
                root.spotifyNotice = ""
                root.spotifyHasReview = false
                root.showTools()
                toolsPane.openSpotifyReview()
              }
            }
            onSpotifyReviewNeeded: function(sessionName, queuedCount, reviewCount) {
              root.spotifyNotice = ""
              root.spotifyHasReview = reviewCount > 0
              if (root.page !== "tools") {
                root.showTools()
                toolsPane.openSpotifyReview()
              }
            }
          }
          SettingsView {
            id: settingsView
            Layout.fillWidth: true
            visible: root.opened && root.page === "settings"
            catalog: strings
            foreground: root.fg
            link: root.link
            options: root.options
            watchClipboard: root.watchClipboard
            concurrency: root.concurrency
            active: root.opened
            onFailure: message => root.failure = message
            onWatchClipboardToggled: {
              root.watchClipboard = !root.watchClipboard
              persist.restart()
            }
            onConcurrencyChosen: value => config.run(["settings", "--options", JSON.stringify({concurrency: value})])
            onSiteLookupStarted: root.lookupFailed = false
            onSiteLookupFailed: function(message) {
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
      }
    }
  }
}
