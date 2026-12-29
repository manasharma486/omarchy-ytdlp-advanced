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
  readonly property var privateKeys: ["proxy", "headers", "cookies_file", "referer", "user_agent"]

  function savedOptions(values) {
    const safe = Object.assign({}, values)
    for (const key of privateKeys) delete safe[key]
    return safe
  }

  // Pages. "main" is the one screen (composer + list); the others are
  // sub-pages that replace the body and start with a SubHeader:
  // "options" | "settings" | "studio" | "review".
  property string page: "main"

  // The list is two listings. `snapshot` is the reply for the queue section
  // (running, queued and paused jobs) and carries the counts the bar button
  // shows; `earlier` is the reply for the history section, paged and searched.
  property var snapshot: ({items: [], pending: 0, active: 0, history: 0, total: 0, rate: 0})
  property var earlier: ({items: [], history: 0, total: 0})
  property int queueOffset: 0
  property int pageOffset: 0
  property bool queueListed: false
  readonly property string query: downloadsView.searchText.trim()
  readonly property var queueArgs: ["list", "--section", "queue", "--offset", String(queueOffset), "--search="]
  readonly property var listArgs: ["list", "--section", "history", "--offset", String(pageOffset), "--search=" + query]
  // False while a listing for a new search or page is on its way.
  readonly property bool listed: earlier.query === query && earlier.offset === pageOffset
  readonly property var jobs: snapshot.items || []
  readonly property var earlierJobs: listed ? earlier.items || [] : []
  property string failure: ""
  property string spotifyNotice: ""
  property bool spotifyHasReview: false
  property int concurrency: 2
  readonly property real rate: snapshot.rate
  property var formats: []
  property string formatId: ""
  // The format an edited job came back with. It belongs to that link only:
  // it is never part of `baseOptions` (which is saved and used for every link).
  property string jobFormat: ""
  // Default options that Settings shows as its own switches: choosing a preset
  // or editing a job keeps them unless the preset or the job sets them.
  readonly property var settingsKeys: ["completion", "engine"]
  property string inspectedTitle: ""
  property var presets: ({})
  property string presetName: ""
  // Folders besides the download folder where an Exportify file was picked
  // by hand; the Spotify flow scans them too. Kept in the plugin settings.
  property var spotifyFolders: []
  // The link queued last: filling the field from the clipboard skips it.
  property string queuedLink: ""
  readonly property bool busy: !!snapshot.busy
  readonly property string barStatus: snapshot.progress > 0
    ? Commons.I18n.formatNumber(snapshot.progress, 0) + "%" : Commons.I18n.formatNumber(snapshot.pending)
  readonly property string link: composer.link
  // Options that differ from the defaults, not counting what the composer shows itself.
  // (The sheet counts values that differ from their resting state, so a
  // toggle switched on and off again is not counted.)
  readonly property int changedCount: optionsSheet.changedTotal
  // For the harness and for debugging: the area components by name.
  readonly property var areas: ({composer: composer, downloads: downloadsView, options: optionsSheet,
                                 settings: settingsView, studio: studio, review: reviewPage,
                                 spotify: spotifyFlow, schedules: schedules})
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
    if (["mode", "quality", "audio_language"].includes(key)) dropFormat()
    if (!privateKeys.includes(key)) persist.restart()
  }

  function refresh() {
    if (reordering) return
    if (!listing.running) listing.run(queueArgs)
    else reload.restart()
  }

  function refreshEarlier() {
    if (reordering) return
    if (!history.running) history.run(listArgs)
    else reloadEarlier.restart()
  }

  function goToPage(offset) {
    pageOffset = offset
    reloadEarlier.restart()
  }

  function goToQueuePage(offset) {
    queueOffset = offset
    reload.restart()
  }

  // True when the command was taken (it runs now or waits its turn).
  function invoke(args) {
    failure = ""
    return actions.run(args)
  }

  function dropFormat() {
    formatId = ""
    jobFormat = ""
  }

  // `values` on top of the defaults, keeping what Settings switched on.
  function withSettings(values) {
    const kept = {}
    for (const key of settingsKeys) if (baseOptions[key] !== undefined) kept[key] = baseOptions[key]
    return Object.assign({}, defaults, kept, values)
  }

  // Fills a string's %1, %2 with text from outside: a "%2" inside the text
  // must not be read as a marker by the next .arg().
  function verbatim(text) { return String(text).replace(/%(?=\d)/g, "%\u200B") }

  function isSpotifyUrl(url) {
    const value = String(url || "").trim()
    if (!value || /\s/.test(value)) return false
    return /^https:\/\/open\.spotify\.com\/(?:intl-[a-z]{2}(?:-[a-z]{2})?\/)?(?:track|playlist)\/[0-9A-Za-z]{22}(?:[/?#]|$)/i.test(value)
      || /^spotify:(?:track|playlist):[0-9A-Za-z]{22}$/i.test(value)
  }

  // Only an ordinary single link is submitted here. Spotify links and
  // batches have `link` empty: their cards under the composer do the work.
  function submit(inspect) {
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

  // Esc: an open menu takes the key itself; then a confirmation or a card
  // under the composer closes, then the sub-page, then the panel.
  function back() {
    if (page === "options" && optionsSheet.dismiss()) return
    if (page !== "main") page = "main"
    else if (!downloadsView.dismiss() && !composer.dismiss()) root.close()
  }

  function showMain() {
    page = "main"
    scroll.contentY = 0
  }

  function showSettings() {
    page = "settings"
    if (settingsView.needsAttention) settingsView.showAttention()
  }

  // Studio as a sub-page. `path` and `mode` ("editor" | "speech" | "embed" |
  // "normalize") are optional: a row opens its file in the mode it asked for.
  function openStudio(path, mode) {
    page = "studio"
    if (path) studio.openFile(path, mode || "")
    else if (mode) studio.mode = mode
  }

  // "Edit options" of a queued job: it leaves the queue and its link and
  // options come back to the composer (see `actions`).
  // One edit at a time: a second one before the first answered would lose
  // both jobs (each leaves the queue, only one can come back).
  property string editingJob: ""
  function editJob(id) {
    if (editingJob !== "" || !id) return
    if (invoke(["take", id]) !== false) editingJob = id
  }

  // Replace the options with those of a job (private keys are not in a listing).
  // The job's chosen format is not an option of the panel: see `jobFormat`.
  function loadOptions(values) {
    sitePatch = {}
    optionsSheet.clearHeaderDraft()
    presetName = ""
    dropFormat()
    const next = withSettings(values || {})
    delete next.format_id
    baseOptions = compatible(next)
    persist.restart()
  }

  // The paste button reads the clipboard and says so when it holds no link.
  // `quiet` is the read when the panel opens: it fills an empty field with
  // one link and is silent otherwise.
  function paste(quiet) {
    if (clipboard.running) return
    clipboard.quiet = quiet === true
    clipboard.running = true
  }

  function choosePreset(name) {
    sitePatch = {}
    optionsSheet.clearHeaderDraft()
    presetName = name
    dropFormat()
    const next = withSettings(savedOptions(presets[name] || {}))
    delete next.format_id
    baseOptions = compatible(next)
    persist.restart()
  }

  // Options → Reset: every option back to its default, the Settings switches
  // included (they are options of that page too and count as changed).
  function resetOptions() {
    sitePatch = {}
    optionsSheet.clearHeaderDraft()
    presetName = ""
    dropFormat()
    baseOptions = compatible(Object.assign({}, defaults))
    persist.restart()
  }

  // The tracks that still need review stay reachable: leaving the review page
  // with some left puts the notice (and its Review action) back.
  property string shownPage: "main"
  function leftReview() {
    const left = spotifyFlow.reviewTracks.length
    // While the card is open it has its own "Review first".
    if (left > 0 && spotifyFlow.session && spotifyFlow.phase === "") {
      spotifyNotice = left === 1 ? strings.t("spotifyBannerReviewOne")
        : strings.t("spotifyBannerReview").arg(Commons.I18n.formatNumber(left))
      spotifyHasReview = true
    } else if (left === 0 && spotifyHasReview) {
      spotifyNotice = ""
      spotifyHasReview = false
    }
  }

  onLinkChanged: {
    formats = []
    dropFormat()
    inspectedTitle = ""
    access = ""
    drm = false
    failure = ""
  }
  onSettingsChanged: {
    if (persist.running) return
    watchClipboard = setting("watchClipboard", false) === true
    const folders = setting("spotifyFolders", [])
    spotifyFolders = Array.isArray(folders) ? folders.filter(f => typeof f === "string" && f.startsWith("/")).slice(-8) : []
    if (JSON.stringify(settings?.downloadOptions) !== JSON.stringify(savedOptions(baseOptions)))
      restore()
  }
  onOpenedChanged: {
    if (opened) {
      refresh()
      refreshEarlier()
      schedules.refresh()
      config.run(["settings"])
      presetCommand.run(["presets"])
      // No clipboard polling: one read, only now, only for an empty field.
      if (watchClipboard && !composer.linkText) paste(true)
    } else {
      reordering = false
      composer.commitFolder()
    }
  }
  onPageChanged: {
    if (shownPage === "review") leftReview()
    shownPage = page
    reordering = false
    scroll.contentY = 0
    if (page !== "main") return
    // The list was not shown while a sub-page was up; bring it up to date.
    reload.restart()
    reloadEarlier.restart()
    schedules.refresh()
    // Typing goes to the link field again.
    if (opened) Qt.callLater(composer.focusLink)
  }
  onQueryChanged: goToPage(0)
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
        watchClipboard: root.watchClipboard,
        spotifyFolders: root.spotifyFolders
      })
      if (root.bar?.shell?.updateEntryInline) root.bar.shell.updateEntryInline(root.moduleName, entry)
    }
  }
  Timer { id: reload; interval: 120; onTriggered: root.refresh() }
  Timer { id: reloadEarlier; interval: 120; onTriggered: root.refreshEarlier() }
  Timer {
    interval: root.busy ? 1000 : root.opened ? 4000 : 20000
    running: true
    repeat: true
    onTriggered: root.refresh()
  }
  // The queue section. Its reply also says whether the history changed, so
  // the Earlier section is read again only then (and never while closed).
  JsonCommand {
    id: listing
    onSuccess: function(result) {
      if (root.reordering || JSON.stringify(request) !== JSON.stringify(root.queueArgs)) return
      const changed = result.history !== root.snapshot.history || result.latest !== root.snapshot.latest
      root.queueOffset = result.offset
      root.snapshot = result
      root.queueListed = true
      if (changed && root.opened) root.refreshEarlier()
    }
    onFailure: message => root.failure = message
  }
  JsonCommand {
    id: history
    onSuccess: function(result) {
      if (root.reordering || JSON.stringify(request) !== JSON.stringify(root.listArgs)) return
      result.query = root.query
      root.pageOffset = result.offset
      root.earlier = result
      Qt.callLater(scroll.returnToBounds)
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
        root.queuedLink = request[1]
        if (root.link === request[1]) composer.clearLink()
        root.showMain()
      }
      // "Edit options": the job left the queue; the composer gets it back.
      // The same command without that request only removes a queued job.
      // A plain removal answered meanwhile leaves a waiting edit alone.
      if (request[0] === "take" && root.editingJob === request[1]) {
        root.editingJob = ""
        if (result?.url) {
          root.showMain()
          composer.load(result.url, result.options || {})
          // After load(): the new link and the new options both drop the format.
          const format = result.options?.format_id
          if (typeof format === "string" && /^[\w.+\/-]{1,64}$/.test(format) && root.media && root.link === result.url)
            root.jobFormat = root.formatId = format
        }
      }
      root.refresh()
      root.refreshEarlier()
    }
    onFailure: function(message) {
      // A refusal to take one more command says nothing about the one running.
      if (!refused && request[0] === "take" && root.editingJob === request[1]) root.editingJob = ""
      root.failure = message
    }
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
        root.dropFormat()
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
      // The name is the chosen preset only once the preset exists.
      else if (request[0] === "save" && result && Object.keys(result).includes(request[1])) root.presetName = request[1]
    }
    onFailure: message => root.failure = message
  }
  // One bounded read of the clipboard through the supervised helper. It may
  // return several links, one per line; anything else comes back empty.
  Process {
    id: clipboard
    property bool quiet: false
    command: ["python3", "-I", "-S", decodeURIComponent(String(Qt.resolvedUrl("../json_command.py")).slice(7)),
              "--paste"]
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: {
        const links = text.split("\n").map(line => line.trim()).filter(link => link.length <= 8192
          && (/^https?:\/\/\S+$/i.test(link) || root.isSpotifyUrl(link))).slice(0, 501)
        if (clipboard.quiet) {
          if (links.length === 1 && links[0] !== root.queuedLink && !composer.linkText) composer.setLink(links[0])
        } else if (links.length > composer.maxLinks) {
          // The helper stops one past what a batch takes, so the real number is not known here.
          composer.setLink(links.slice(0, composer.maxLinks).join("\n"))
          root.failure = strings.t("composer.linksFirst").arg(Commons.I18n.formatNumber(composer.maxLinks))
        } else if (links.length > 0) composer.setLink(links.join("\n"))
        else root.failure = strings.t("noLink")
      }
    }
  }
  Schedules {
    id: schedules
    polling: root.opened && root.page === "main"
    onFailure: message => root.failure = message
    onSubmitted: root.refresh()
  }
  SpotifyFlow {
    id: spotifyFlow
    catalog: strings
    options: root.options
    home: root.home
    folders: root.spotifyFolders
    defaultDest: root.defaultDest
    ready: root.ready
    onFailure: message => root.failure = message
    onFoldersEdited: function(folders) {
      root.spotifyFolders = folders
      persist.restart()
    }
    onQueued: function(added, reviewCount) {
      root.refresh()
      if (composer.kind === "spotify" && spotifyFlow.phase === "") composer.clearLink()
      // Queued from the review page with tracks left: stay there. The notice
      // offers Review on every other page (and again after leaving this one).
      const reviewing = root.page === "review" && reviewCount > 0
      root.spotifyHasReview = reviewCount > 0
      if (added > 0) {
        // Two whole sentences, each with its own singular.
        const done = added === 1 ? strings.t("spotifyBannerQueuedOne")
          : strings.t("spotifyBannerQueued").arg(Commons.I18n.formatNumber(added))
        const left = reviewCount === 1 ? strings.t("spotifyBannerReviewOne")
          : strings.t("spotifyBannerReview").arg(Commons.I18n.formatNumber(reviewCount))
        root.spotifyNotice = reviewCount > 0 ? done + " " + left : done
        if (!reviewing) root.showMain()
      } else if (reviewCount > 0) {
        root.spotifyNotice = ""
        root.page = "review"
      }
    }
  }

  // A notice about tracks to review belongs to the import it came from: it
  // goes when that import's session is replaced or dropped.
  Connections {
    target: spotifyFlow
    function onSessionChanged() {
      if (spotifyFlow.session || !root.spotifyHasReview) return
      root.spotifyNotice = ""
      root.spotifyHasReview = false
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

  // Dismissible inline message under the header.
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
    yielding: studio.choosing
    focusTarget: root.page === "main" ? composer.linkField : scroll
    contentWidth: panel.fittedContentWidth(Style.space(580))
    contentHeight: panel.fittedContentHeight(Math.min(Style.space(710), header.implicitHeight + body.implicitHeight + Style.space(12)))

    // A focus scope, so Esc still arrives after the focused control went away
    // with its page (a sub-page's Back). Controls that use the key themselves
    // (an open menu or dropdown, the folder field) take it first.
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
          visible: root.page === "main"
          Layout.fillWidth: true
          spacing: Style.space(4)
          Label {
            text: strings.t("nav.title")
            color: root.fg
            font.pixelSize: Style.font.subtitle
            font.bold: true
            Accessible.role: Accessible.Heading
            Accessible.name: text
          }
          IconAction {
            iconText: "\u{F0A17}"
            tooltipText: strings.t("nav.studio")
            onClicked: root.openStudio("", "")
          }
          IconAction {
            id: gear
            iconText: "\u{F0493}"
            tooltipText: settingsView.needsAttention ? strings.t("nav.health") : strings.t("nav.settings")
            onClicked: root.showSettings()
            // Health dot: something in Settings → Health needs attention.
            Rectangle {
              visible: settingsView.needsAttention
              anchors.top: parent.top
              anchors.right: parent.right
              anchors.margins: Style.space(3)
              width: Style.space(7)
              height: width
              radius: width / 2
              color: Commons.Color.urgent
            }
          }
        }
        // Every sub-page starts here: Back, its title, and its extras.
        SubHeader {
          visible: root.page !== "main"
          title: root.page === "options" ? strings.t("sheet.title") : root.page === "settings" ? strings.t("nav.settings")
            : root.page === "studio" ? strings.t("nav.studio") : root.page === "review" ? strings.t("review.title") : ""
          backLabel: strings.t("nav.back")
          onBack: root.page = "main"
          Label {
            visible: root.page === "options" && root.changedCount > 0
            Layout.fillWidth: false
            text: strings.t("sheet.changed").arg(Commons.I18n.formatNumber(root.changedCount))
            color: root.fg
            muted: true
          }
          Action {
            visible: root.page === "options"
            destructive: true
            text: strings.t("sheet.reset")
            onClicked: root.resetOptions()
          }
          Label {
            visible: root.page === "review" && !!spotifyFlow.playlistName
            Layout.fillWidth: false
            // A long name is shortened in the middle: the title and "n left" stay.
            Layout.maximumWidth: Style.space(260)
            elide: Text.ElideMiddle
            text: strings.t("review.left").arg(root.verbatim(spotifyFlow.playlistName))
              .arg(Commons.I18n.formatNumber(spotifyFlow.reviewTracks.length))
            color: root.fg
            muted: true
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
            visible: root.spotifyHasReview && root.page !== "review"
            text: strings.t("spotifyReview")
            onClicked: {
              root.spotifyNotice = ""
              root.spotifyHasReview = false
              root.page = "review"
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
            visible: root.page === "main"
            catalog: strings
            options: root.options
            presets: root.presets
            presetName: root.presetName
            home: root.home
            defaultDest: root.defaults.dest
            spotifyFlow: spotifyFlow
            schedules: schedules
            foreground: root.fg
            resolving: root.resolving
            siteApplied: Object.keys(root.sitePatch).length > 0
            ready: root.ready
            canSubmit: root.canSubmit
            submitting: actions.running
            canInspect: inspectGate.enabled
            inspecting: inspection.running
            spotifyLink: root.isSpotifyUrl(composer.source)
            validationError: optionsSheet.validationError
            submission: root.submission
            formats: root.formats
            formatId: root.formatId
            inspectedTitle: root.inspectedTitle
            access: root.access
            drm: root.drm
            changedCount: root.changedCount
            optionsSummary: [root.options.engine || "system", root.options.speed || "auto", root.options.browser || ""].filter(Boolean).join("  ·  ")
            onSubmitted: root.submit(false)
            onInspectRequested: root.submit(true)
            onPasteRequested: root.paste(false)
            onChanged: (key, value) => root.change(key, value)
            onPresetChosen: name => root.choosePreset(name)
            onFormatChosen: function(id) {
              root.jobFormat = ""
              root.formatId = id
            }
            onOptionsRequested: root.page = "options"
            onOpenFolderRequested: root.openFolder()
            onOptionsLoaded: values => root.loadOptions(values)
            onBatchSubmitted: root.refresh()
            onScheduleSubmitted: root.refresh()
            onReviewRequested: root.page = "review"
            onSettingsRequested: root.showSettings()
            onFailure: message => root.failure = message
          }
          DownloadsView {
            id: downloadsView
            Layout.fillWidth: true
            visible: root.opened && root.page === "main"
            catalog: strings
            foreground: root.fg
            jobs: root.jobs
            queue: root.snapshot
            queueListed: root.queueListed
            earlierJobs: root.earlierJobs
            browser: root.options.browser || ""
            earlierListed: root.listed
            earlier: root.earlier
            pageOffset: root.pageOffset
            rules: schedules.rules
            timerNeeded: schedules.timerNeeded
            timerInstalled: !!schedules.service?.installed
            onPageRequested: offset => root.goToPage(offset)
            onQueuePageRequested: offset => root.goToQueuePage(offset)
            onAction: args => root.invoke(args)
            onClearQueueRequested: root.invoke(["clear-queue"])
            onReorderStarted: root.reordering = true
            onReorderEnded: {
              root.reordering = false
              if (!actions.running) root.refresh()
            }
            onStudioRequested: (path, mode) => root.openStudio(path, mode)
            onEditRequested: id => root.editJob(id)
            onRuleAction: (id, op) => schedules.act(id, op)
            onTimerEnableRequested: schedules.enableTimer()
            onTimerAction: op => op === "remove" ? schedules.disableTimer() : schedules.tick()
          }
          OptionsSheet {
            id: optionsSheet
            Layout.fillWidth: true
            visible: root.opened && root.page === "options"
            catalog: strings
            foreground: root.fg
            options: root.options
            presets: root.presets
            presetName: root.presetName
            changedCount: root.changedCount
            ready: root.ready
            onClosed: root.page = "main"
            onChanged: (key, value) => root.change(key, value)
            // The name becomes the chosen preset when the save succeeded (presetCommand).
            onPresetChosen: name => root.choosePreset(name)
            onSaveRequested: function(name) {
              composer.commitFolder()
              presetCommand.run(["save", name, "--options", JSON.stringify(root.savedOptions(root.baseOptions))])
            }
            onForgetRequested: name => presetCommand.run(["forget", name])
            onResetRequested: root.resetOptions()
          }
          Studio {
            id: studio
            Layout.fillWidth: true
            visible: root.opened && root.page === "studio"
            catalog: strings
            onFailure: message => root.failure = message
          }
          ReviewPage {
            id: reviewPage
            Layout.fillWidth: true
            visible: root.opened && root.page === "review"
            catalog: strings
            flow: spotifyFlow
            foreground: root.fg
            onClosed: root.page = "main"
          }
          SettingsView {
            id: settingsView
            Layout.fillWidth: true
            visible: root.opened && root.page === "settings"
            catalog: strings
            foreground: root.fg
            link: root.link
            siteApplied: Object.keys(root.sitePatch).length > 0
            options: root.options
            watchClipboard: root.watchClipboard
            concurrency: root.concurrency
            active: root.opened
            onFailure: message => root.failure = message
            onWatchClipboardToggled: {
              root.watchClipboard = !root.watchClipboard
              persist.restart()
            }
            onOptionChanged: (key, value) => root.change(key, value)
            onConcurrencyChosen: value => config.run(["settings", "--options", JSON.stringify({concurrency: value})])
            onSiteLookupStarted: root.lookupFailed = false
            onSiteLookupFailed: function(message) {
              root.lookupFailed = true
              root.failure = message
            }
            onApplyOptions: function(values) {
              root.sitePatch = values
              // An inspected choice goes with the changed options; the format
              // of the job being edited stays with its link.
              root.formatId = root.jobFormat
            }
            onPresetsChanged: presetCommand.run(["presets"])
          }
        }
      }
    }
  }
}
