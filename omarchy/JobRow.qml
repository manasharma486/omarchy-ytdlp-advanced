pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// One download in the list: title, one muted meta line, and the actions that
// fit its state.
//
//   running    pause, cancel; progress bar
//   paused     resume, cancel
//   queued     drag grip; ⋮ = Move to top, Move up, Move down, Pause, Edit options, Remove from queue
//   completed  open, show in folder; ⋮ = Studio actions for the file type, Download again, Remove
//   failed     the error (≤ 3 lines); "Retry with browser sign-in" for an access problem, else a
//              retry icon; ⋮ = Retry (access problem only), Remove
//   cancelled  retry icon; ⋮ = Remove
//
// The row never runs anything itself. `action(args)` carries the arguments of
// a `main.py` command; the other signals ask the panel for a page change.
// Title, path, error and message come from remote media: they are shown
// through Label (plain text) with a bounded number of lines and never reach
// a tooltip.
ColumnLayout {
  id: row

  required property var job
  // Position among the queued jobs (the backend's rank), -1 for any other row.
  required property int queueIndex
  required property var catalog
  // The browser chosen in Options → Sign-in, "" when none is set.
  property string browser: ""
  property color foreground: Commons.Color.popups.text

  signal reorderStarted()
  signal reorderEnded()
  // Arguments for `main.py`: ["pause", id], ["move", id, "0" | "up" | "down" | index],
  // ["retry", id, "--options", json], …
  signal action(var args)
  // mode "editor" | "speech" | "normalize"
  signal studioRequested(string path, string mode)
  // "Edit options": the job leaves the queue and goes back to the composer.
  signal editRequested(string id)

  readonly property string jobId: job.id || ""
  readonly property string status: job.status || ""
  readonly property bool queued: status === "queued"
  readonly property bool running: status === "running"
  readonly property bool paused: status === "paused"
  readonly property bool finished: !queued && !running && !paused
  readonly property bool completed: status === "completed"
  readonly property bool failed: status === "failed"
  readonly property bool hasOutput: completed && !!job.path
  readonly property bool movable: queued && queueIndex >= 0
  // What the site said about access when the download failed.
  readonly property string access: job.drm ? "drm" : job.access || "unknown"
  // A failure that signing in can fix.
  readonly property bool accessProblem: failed && ["login", "members", "private", "premium"].includes(access)
  // Which Studio tools make sense for the finished file.
  readonly property string fileKind: !hasOutput ? ""
    : /\.(srt|vtt)$/i.test(job.path) ? "captions"
    : /\.(mp3|m4a|opus|wav|aac|flac|ogg|oga|aif|aiff|alac)$/i.test(job.path) ? "audio"
    : /\.(mp4|mkv|webm|mov|m4v|avi|flv|ts|mpg|mpeg|3gp)$/i.test(job.path) ? "video" : ""
  readonly property bool menuOpen: menu.opened || browserMenu.opened
  property bool expanded: false

  // The same browsers as Options → Sign-in. Brand names are not translated.
  readonly property var browsers: [
    {value: "firefox", label: "Firefox"}, {value: "chrome", label: "Chrome"},
    {value: "chromium", label: "Chromium"}, {value: "brave", label: "Brave"},
    {value: "edge", label: "Edge"}, {value: "opera", label: "Opera"}, {value: "vivaldi", label: "Vivaldi"}]

  readonly property var menuOptions: {
    const t = key => row.catalog.t(key)
    if (row.queued) {
      const moves = !row.movable ? [] : [
        {value: "top", label: t("downloads.moveTop"), icon: "\u{F013F}", enabled: row.queueIndex > 0},
        {value: "up", label: t("up"), icon: "\u{F0143}", enabled: row.queueIndex > 0},
        {value: "down", label: t("down"), icon: "\u{F0140}"}]
      return moves.concat([
        {value: "pause", label: t("pause"), icon: "\u{F03E4}"},
        {value: "edit", label: t("downloads.editOptions"), icon: "\u{F08BB}"},
        {value: "take", label: t("downloads.removeFromQueue"), icon: "\u{F0156}", destructive: true}])
    }
    if (row.completed) {
      const studio = row.fileKind === "captions"
        ? [{value: "editor", label: t("downloads.editSubtitles"), icon: "\u{F0A17}"}]
        : row.fileKind === "audio"
          ? [{value: "speech", label: t("downloads.transcribe"), icon: "\u{F036E}"},
             {value: "normalize", label: t("downloads.normalize"), icon: "\u{F0EA2}"}]
          : row.fileKind === "video" ? [{value: "speech", label: t("downloads.transcribe"), icon: "\u{F036E}"}] : []
      return studio.concat([
        {value: "retry", label: t("downloads.again"), icon: "\u{F0450}"},
        {value: "remove", label: t("remove"), icon: "\u{F0A7A}", destructive: true}])
    }
    if (row.finished)
      return (row.accessProblem ? [{value: "retry", label: t("retry"), icon: "\u{F0450}"}] : [])
        .concat([{value: "remove", label: t("remove"), icon: "\u{F0A7A}", destructive: true}])
    return []
  }

  function choose(value) {
    if (!jobId) return
    if (value === "top") action(["move", jobId, "0"])
    else if (value === "up" || value === "down") action(["move", jobId, value])
    else if (value === "edit") editRequested(jobId)
    else if (value === "editor" || value === "speech" || value === "normalize") {
      if (hasOutput) studioRequested(job.path, value)
    }
    // "Remove from queue" takes the job out without a trace: a cancelled
    // job would stay in Earlier.
    else if (["pause", "take", "retry", "remove"].includes(value)) action([value, jobId])
  }

  // Retry signed in through a browser. A stored cookies file cannot be
  // combined with a browser, so the patch takes it out.
  function retryWith(name) {
    if (!jobId || !browsers.some(entry => entry.value === name)) return
    action(["retry", jobId, "--options", JSON.stringify({browser: name, cookies_file: null})])
  }

  function modeLabel(mode) {
    switch (mode) {
    case "audio": return catalog.t("composer.audio")
    case "subtitles": return catalog.t("composer.subtitles")
    case "video-only": return catalog.t("video-only")
    case "transcript": return catalog.t("transcript")
    case "thumbnail": return catalog.t("thumbnail")
    case "metadata": return catalog.t("metadata")
    }
    return catalog.t("composer.video")
  }

  function statusLabel() {
    if (queued) return catalog.t("queued")
    if (paused) return catalog.t("paused")
    if (completed) return catalog.t("completed")
    if (status === "cancelled") return catalog.t("cancelled")
    if (failed) return catalog.t("failed")
    return catalog.t("running")
  }

  // "Today 14:02", "Yesterday 09:30", otherwise the short date and time.
  function when(seconds) {
    if (!(seconds > 0)) return ""
    const locale = Qt.locale(Commons.I18n.formatLocale)
    const date = new Date(seconds * 1000), now = new Date()
    const day = d => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime()
    const gap = Math.round((day(now) - day(date)) / 86400000)
    const time = date.toLocaleTimeString(locale, Locale.ShortFormat)
    if (gap === 0) return catalog.t("downloads.today").arg(time)
    if (gap === 1) return catalog.t("downloads.yesterday").arg(time)
    return date.toLocaleString(locale, Locale.ShortFormat)
  }

  // A file size: "412 MiB", "1.4 GiB". "" for nothing.
  function size(bytes) {
    if (!(bytes > 0)) return ""
    const mib = bytes / 1048576
    // From the point where the rounded MiB figure would read "1024".
    return mib >= 1023.5 ? catalog.t("downloads.sizeGiB").arg(Commons.I18n.formatNumber(mib / 1024, 1))
      : catalog.t("downloads.sizeMiB").arg(Commons.I18n.formatNumber(mib, mib >= 10 ? 0 : 1))
  }

  readonly property string meta: {
    const j = row.job
    const parts = []
    if (row.running) {
      if (j.phase === "processing") parts.push(row.catalog.t("processing"))
      else if (j.phase === "starting" || !(j.progress > 0)) parts.push(row.catalog.t("starting"))
      else parts.push(row.catalog.t("downloads.percent").arg(Commons.I18n.formatNumber(j.progress, 0)))
      if (j.item > 0 && j.count > 0)
        parts.push(row.catalog.t("downloads.itemOf").arg(Commons.I18n.formatNumber(j.item)).arg(Commons.I18n.formatNumber(j.count)))
      if (j.speed) parts.push(String(j.speed).slice(0, 24))
      if (j.eta) parts.push(row.catalog.t("downloads.left").arg(String(j.eta).slice(0, 16)))
    } else if (row.finished) {
      const date = row.when(j.finished > 0 ? j.finished : j.created)
      if (date) parts.push(date)
      if (row.completed) {
        parts.push(row.modeLabel(j.options?.mode))
        // The size of the finished file, when the listing carries it.
        if (row.size(j.bytes)) parts.push(row.size(j.bytes))
      }
      else if (row.failed && row.access !== "unknown" && row.access !== "public") parts.push(row.catalog.t("access." + row.access))
      else parts.push(row.statusLabel())
    } else {
      parts.push(row.statusLabel(), row.modeLabel(j.options?.mode))
    }
    return parts.join(" · ")
  }

  // The job under an open menu must stay the job the menu was opened for.
  onJobIdChanged: {
    menu.close()
    browserMenu.close()
    expanded = false
  }
  onStatusChanged: {
    menu.close()
    browserMenu.close()
  }

  spacing: Style.space(6)

  DropArea {
    id: target
    Layout.fillWidth: true
    implicitHeight: details.implicitHeight
    keys: ["madn.ytdlp.job"]
    onEntered: function(drag) {
      drag.accepted = row.movable && drag.source && drag.source !== row
    }
    onDropped: function(drop) {
      if (!row.movable || !drop.source?.queued || drop.source === row) return
      row.action(["move", drop.source.job.id, String(row.queueIndex)])
      drop.accept(Qt.MoveAction)
    }
    Rectangle {
      anchors.fill: parent
      visible: target.containsDrag
      color: Qt.alpha(Commons.Color.accent, 0.16)
      radius: Style.cornerRadius
    }
    RowLayout {
      id: details
      width: parent.width
      spacing: Style.space(4)

      Item {
        visible: row.movable
        Layout.rightMargin: Style.space(4)
        implicitWidth: Style.space(22)
        implicitHeight: Style.spacing.controlHeight
        Accessible.role: Accessible.Grouping
        Accessible.name: row.catalog.t("dragJob")
        Label {
          anchors.centerIn: parent
          text: "\u{F01DD}"
          color: grip.containsMouse || proxy.Drag.active ? Commons.Color.accent : row.foreground
          opacity: grip.containsMouse || proxy.Drag.active ? 1 : 0.55
          font.pixelSize: Style.font.icon
          elide: Text.ElideNone
        }
        PanelToolTip { visible: grip.containsMouse && !grip.pressed; text: row.catalog.t("dragJob") }
        // Move only the drag hotspot. The layout and the source job stay in place.
        Item {
          id: proxy
          Drag.source: row
          Drag.keys: ["madn.ytdlp.job"]
          Drag.supportedActions: Qt.MoveAction
        }
        MouseArea {
          id: grip
          anchors.fill: parent
          hoverEnabled: true
          cursorShape: pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor
          preventStealing: true
          onPressed: function(mouse) {
            row.reorderStarted()
            proxy.x = mouse.x
            proxy.y = mouse.y
            proxy.Drag.start(Qt.MoveAction)
          }
          onPositionChanged: function(mouse) {
            if (!pressed) return
            proxy.x = mouse.x
            proxy.y = mouse.y
          }
          onReleased: {
            proxy.Drag.drop()
            row.reorderEnded()
          }
          onCanceled: {
            proxy.Drag.cancel()
            row.reorderEnded()
          }
        }
      }

      ColumnLayout {
        Layout.fillWidth: true
        spacing: Style.space(3)
        Label {
          text: row.job.title || row.job.url || ""
          color: row.foreground
          font.pixelSize: Style.font.body
          font.bold: true
          maximumLineCount: row.expanded ? 3 : 1
          wrapMode: row.expanded ? Text.WrapAnywhere : Text.NoWrap
          TapHandler { onTapped: row.expanded = !row.expanded }
        }
        Label { text: row.meta; color: row.foreground; muted: true }
        Label {
          visible: row.failed && text !== ""
          text: row.job.error || ""
          color: Commons.Color.urgent
          wrapMode: Text.Wrap
          maximumLineCount: row.expanded ? 12 : 3
          TapHandler { onTapped: row.expanded = !row.expanded }
        }
        Label {
          visible: text !== "" && !(row.failed && !!row.job.error)
          text: row.job.message || (row.failed ? "" : row.job.error) || ""
          color: row.foreground
          muted: true
          wrapMode: Text.Wrap
          maximumLineCount: row.expanded ? 12 : 2
          TapHandler { onTapped: row.expanded = !row.expanded }
        }
      }

      // Running and paused.
      IconAction {
        visible: row.running
        iconText: "\u{F03E4}"
        tooltipText: row.catalog.t("pause")
        foreground: row.foreground
        onClicked: row.action(["pause", row.jobId])
      }
      IconAction {
        visible: row.paused
        iconText: "\u{F040A}"
        tooltipText: row.catalog.t("resume")
        foreground: row.foreground
        onClicked: row.action(["resume", row.jobId])
      }
      IconAction {
        visible: row.running || row.paused
        iconText: "\u{F0156}"
        tooltipText: row.catalog.t("cancel")
        foreground: row.foreground
        destructive: true
        onClicked: row.action(["cancel", row.jobId])
      }

      // Completed.
      IconAction {
        visible: row.hasOutput
        iconText: "\u{F0F1B}"
        tooltipText: row.catalog.t("open")
        foreground: row.foreground
        onClicked: row.action(["open", row.jobId])
      }
      IconAction {
        visible: row.completed
        iconText: "\u{F0256}"
        tooltipText: row.catalog.t("downloads.show")
        foreground: row.foreground
        onClicked: row.action(["folder", row.jobId])
      }

      // Failed and cancelled.
      Action {
        visible: row.accessProblem
        text: row.catalog.t("downloads.retryBrowser")
        tooltipText: row.browser === "" ? row.catalog.t("downloads.browserMenu") : ""
        onClicked: {
          if (row.browser !== "") row.retryWith(row.browser)
          else if (browserMenu.opened) browserMenu.close()
          else browserMenu.open()
        }
        PopMenu {
          id: browserMenu
          alignRight: true
          foreground: row.foreground
          options: row.browsers
          onChosen: value => row.retryWith(value)
        }
      }
      IconAction {
        visible: row.finished && !row.completed && !row.accessProblem
        iconText: "\u{F0450}"
        tooltipText: row.catalog.t("retry")
        foreground: row.foreground
        onClicked: row.action(["retry", row.jobId])
      }

      IconAction {
        visible: row.menuOptions.length > 0
        iconText: "\u{F01D9}"
        tooltipText: row.catalog.t("downloads.rowMenu")
        foreground: row.foreground
        onClicked: menu.opened ? menu.close() : menu.open()
        PopMenu {
          id: menu
          alignRight: true
          menuWidth: Style.space(220)
          foreground: row.foreground
          options: row.menuOptions
          onChosen: value => row.choose(value)
        }
      }
    }
  }

  Rectangle {
    visible: row.running && row.job.progress > 0 && row.job.phase === "downloading"
    Layout.fillWidth: true
    implicitHeight: Style.space(4)
    radius: height / 2
    color: Qt.alpha(row.foreground, 0.15)
    Accessible.role: Accessible.ProgressBar
    Accessible.name: row.meta
    Rectangle {
      width: parent.width * Math.max(0, Math.min(1, row.job.progress / 100))
      height: parent.height
      radius: parent.radius
      color: Commons.Color.accent
    }
  }

  PanelSeparator { Layout.fillWidth: true; Layout.topMargin: Style.space(2); foreground: row.foreground }
}
