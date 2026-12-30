pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// The one list under the composer, in three sections:
//
//   Downloading · n   running, queued and paused jobs      → JobRow
//   Scheduled · n     the rules of the Schedules controller → RuleRow (below); hidden without rules,
//                     unless the background timer is still installed (it can then be removed here)
//   Earlier           finished, failed and cancelled jobs   → JobRow; search, paging, "Clear history…"
//
// The panel owns both listings, the rules and every command. This view shows
// what it is given and reports what the user asked for. Its own state is the
// search text and which confirmation is showing.
//
// ROWS. A job row is `JobRow { job; queueIndex; catalog; browser; foreground }` and reports
// through signals, which this view passes on unchanged:
//   action(args)                 any `main.py` action: ["pause", id], ["resume", id], ["cancel", id],
//                                ["move", id, "0" | "up" | "down" | index], ["remove", id],
//                                ["retry", id], ["retry", id, "--options", json], ["open", id],
//                                ["folder", id]
//   reorderStarted() / reorderEnded()   a drag of the grip (the panel stops refreshing meanwhile)
//   studioRequested(path, mode)  open the file in Studio; mode "editor" | "speech" | "normalize"
//   editRequested(id)            "Edit options": take the job out of the queue, back into the composer
//
// The two destructive list-wide actions, `clearQueueRequested()` and `action(["clear"])`, are only
// ever emitted by the filled button of a Confirmation card.
ColumnLayout {
  id: pane

  required property var catalog
  // Downloading: the rows of the queue page and the reply of
  // `main.py list --section queue` (pending, active, total, limit, offset, rate).
  required property var jobs
  required property var queue
  // False until the first queue reply arrived (no empty state before that).
  required property bool queueListed
  // Earlier: the rows of the history page, whether they belong to the current
  // search and page (false while a new listing is on its way), and the reply
  // of `main.py list --section history` (total, limit, history).
  required property var earlierJobs
  required property bool earlierListed
  required property var earlier
  required property int pageOffset
  // Scheduled: Schedules.rules and Schedules.timerNeeded.
  required property var rules
  required property bool timerNeeded
  property bool timerInstalled: false
  // The browser chosen in Options → Sign-in ("" when none): a failed row's
  // "Retry with browser sign-in" uses it, or asks which browser when it is empty.
  property string browser: ""
  property color foreground: Commons.Color.popups.text

  // The panel derives the history listing's --search= from this.
  readonly property string searchText: search.text
  readonly property int pending: queue.pending || 0
  readonly property int historyCount: queue.history || earlier.history || 0
  readonly property bool searching: search.text.trim() !== ""
  readonly property bool nothing: queueListed && pending === 0 && rules.length === 0 && historyCount === 0 && !searching
  // "" | "queue" | "history": the confirmation card that is showing.
  property string confirming: ""
  readonly property bool menuOpen: earlierMenu.opened || scheduledMenu.opened
  // The timer outlived its rules: the section stays so it can be removed.
  readonly property bool timerLeft: rules.length === 0 && timerInstalled

  signal pageRequested(int offset)
  signal queuePageRequested(int offset)
  // Arguments for `main.py`, e.g. ["pause", id] or ["clear"].
  signal action(var args)
  // The user confirmed "Clear queue".
  signal clearQueueRequested()
  signal reorderStarted()
  signal reorderEnded()
  signal studioRequested(string path, string mode)
  signal editRequested(string id)
  // op = "run" | "pause" | "resume" | "remove"
  signal ruleAction(string id, string op)
  signal timerEnableRequested()
  // "tick" (check the rules now) | "remove" (take the user timer out again)
  signal timerAction(string op)

  // Esc: close the confirmation. False when none was showing.
  function dismiss() {
    if (confirming === "") return false
    confirming = ""
    return true
  }

  // "Today 06:00", "Tomorrow 06:00", otherwise the short date and time.
  function when(seconds) {
    if (!(seconds > 0)) return ""
    const locale = Qt.locale(Commons.I18n.formatLocale)
    const date = new Date(seconds * 1000), now = new Date()
    const day = d => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime()
    const gap = Math.round((day(date) - day(now)) / 86400000)
    const time = date.toLocaleTimeString(locale, Locale.ShortFormat)
    if (gap === 0) return catalog.t("downloads.today").arg(time)
    if (gap === 1) return catalog.t("downloads.tomorrow").arg(time)
    return date.toLocaleString(locale, Locale.ShortFormat)
  }

  // A number of seconds as whole hours ("2 h") or minutes ("45 min"); "" for none.
  function span(seconds, hoursKey, minutesKey) {
    if (!(seconds > 0)) return ""
    const minutes = Math.max(1, Math.round(seconds / 60))
    return minutes % 60 === 0 ? catalog.t(hoursKey).arg(Commons.I18n.formatNumber(minutes / 60))
      : minutes > 600 ? catalog.t(hoursKey).arg(Commons.I18n.formatNumber(minutes / 60, 1))
      : catalog.t(minutesKey).arg(Commons.I18n.formatNumber(minutes))
  }

  onVisibleChanged: if (!visible) confirming = ""
  onPendingChanged: if (pending === 0 && confirming === "queue") confirming = ""
  onHistoryCountChanged: if (historyCount === 0 && confirming === "history") confirming = ""

  spacing: Style.space(10)

  // Small caps line that starts a section; children are its right-hand extras.
  component Heading: RowLayout {
    id: heading
    property string title: ""
    default property alias extras: slot.data
    Layout.fillWidth: true
    spacing: Style.space(8)
    Label {
      text: heading.title
      color: pane.foreground
      muted: true
      font.capitalization: Font.AllUppercase
      font.letterSpacing: Style.space(1)
      Accessible.role: Accessible.Heading
      Accessible.name: text
    }
    RowLayout { id: slot; Layout.fillWidth: false; spacing: Style.space(8) }
  }

  // Previous / range / next under a section that has more rows than one page.
  component Pager: RowLayout {
    id: pager
    property int offset: 0
    property int count: 0
    property int total: 0
    property int limit: 20
    signal requested(int offset)
    Layout.fillWidth: true
    IconAction {
      iconText: Commons.I18n.rightToLeft ? "\u{F0142}" : "\u{F0141}"
      tooltipText: pane.catalog.t("downloads.previous")
      enabled: pager.offset > 0
      onClicked: pager.requested(Math.max(0, pager.offset - pager.limit))
    }
    Label {
      horizontalAlignment: Text.AlignHCenter
      color: pane.foreground
      muted: true
      text: pane.catalog.t("downloads.range").arg(Commons.I18n.formatNumber(pager.offset + 1))
        .arg(Commons.I18n.formatNumber(pager.offset + pager.count)).arg(Commons.I18n.formatNumber(pager.total))
    }
    IconAction {
      iconText: Commons.I18n.rightToLeft ? "\u{F0141}" : "\u{F0142}"
      tooltipText: pane.catalog.t("downloads.next")
      enabled: pager.offset + pager.count < pager.total
      onClicked: pager.requested(pager.offset + pager.limit)
    }
  }

  // Inline "are you sure" card: Keep is the quiet way out, only the filled
  // button acts.
  component Confirmation: Rectangle {
    id: ask
    property string text: ""
    property string confirmLabel: ""
    signal confirmed()
    signal kept()
    Layout.fillWidth: true
    implicitHeight: askRow.implicitHeight + Style.space(16)
    radius: Style.cornerRadius
    color: Qt.alpha(Commons.Color.urgent, 0.08)
    border.width: 1
    border.color: Qt.alpha(Commons.Color.urgent, 0.6)
    Accessible.role: Accessible.AlertMessage
    Accessible.name: text
    RowLayout {
      id: askRow
      anchors.left: parent.left
      anchors.right: parent.right
      anchors.verticalCenter: parent.verticalCenter
      anchors.leftMargin: Style.space(12)
      anchors.rightMargin: Style.space(8)
      spacing: Style.space(10)
      Label {
        Layout.fillWidth: false
        text: "\u{F0026}"
        color: Commons.Color.urgent
        font.pixelSize: Style.font.body
        elide: Text.ElideNone
      }
      Label {
        text: ask.text
        color: pane.foreground
        font.pixelSize: Style.font.body
        wrapMode: Text.Wrap
        maximumLineCount: 3
      }
      Action { text: pane.catalog.t("downloads.keep"); onClicked: ask.kept() }
      Action {
        primary: true
        accent: Commons.Color.urgent
        text: ask.confirmLabel
        onClicked: ask.confirmed()
      }
    }
  }

  // One scheduled rule: title, a meta line (kind, next run or state), the last
  // error, and a menu with Run now, Pause or Resume, Remove.
  component RuleRow: ColumnLayout {
    id: ruleRow
    required property var rule
    signal chosen(string op)
    readonly property string kindText: rule.kind === "record" ? pane.catalog.t("record")
      : rule.kind === "subscribe" ? pane.catalog.t("subscribe") : pane.catalog.t("schedule")
    // Kind, then the next run or the state, then how long or how often.
    readonly property string meta: {
      const parts = [kindText]
      if (!rule.next) parts.push(pane.catalog.t("downloads.ruleDone"))
      else if (!rule.enabled) parts.push(pane.catalog.t("downloads.rulePausedState"))
      else parts.push(pane.when(rule.next))
      const length = pane.span(rule.options?.duration, "downloads.hours", "downloads.minutes")
      if (rule.kind === "record" && length) parts.push(length)
      const every = pane.span(rule.every, "downloads.everyHours", "downloads.everyMinutes")
      if (rule.kind === "subscribe" && every) parts.push(every)
      return parts.join(" · ")
    }
    Layout.fillWidth: true
    spacing: Style.space(4)
    RowLayout {
      Layout.fillWidth: true
      spacing: Style.space(4)
      ColumnLayout {
        Layout.fillWidth: true
        spacing: Style.space(3)
        Label {
          text: ruleRow.rule.title || ruleRow.rule.url || ""
          color: pane.foreground
          font.pixelSize: Style.font.body
          font.bold: true
          elide: Text.ElideMiddle
        }
        Label {
          color: pane.foreground
          muted: true
          text: ruleRow.meta
        }
      }
      IconAction {
        iconText: "\u{F01D9}"
        tooltipText: pane.catalog.t("downloads.ruleMenu")
        onClicked: ruleMenu.opened ? ruleMenu.close() : ruleMenu.open()
        PopMenu {
          id: ruleMenu
          alignRight: true
          foreground: pane.foreground
          options: [{value: "run", label: pane.catalog.t("downloads.ruleRun"), icon: "\u{F040A}"}]
            .concat(!ruleRow.rule.next ? [] : ruleRow.rule.enabled
              ? [{value: "pause", label: pane.catalog.t("downloads.rulePause"), icon: "\u{F03E4}"}]
              : [{value: "resume", label: pane.catalog.t("downloads.ruleResume"), icon: "\u{F040A}"}])
            .concat([{value: "remove", label: pane.catalog.t("downloads.ruleRemove"), icon: "\u{F0156}", destructive: true}])
          onChosen: value => ruleRow.chosen(value)
        }
      }
    }
    Label {
      visible: !!ruleRow.rule.error
      text: ruleRow.rule.error || ""
      color: Commons.Color.urgent
      wrapMode: Text.Wrap
      maximumLineCount: 3
    }
    PanelSeparator { Layout.fillWidth: true; foreground: pane.foreground }
  }

  // One job, in either list. See ROWS at the top for the contract.
  component JobItem: JobRow {
    id: jobItem
    Layout.fillWidth: true
    catalog: pane.catalog
    foreground: pane.foreground
    browser: pane.browser
    queueIndex: job.status === "queued" ? job.queueIndex ?? -1 : -1
    onReorderStarted: pane.reorderStarted()
    onReorderEnded: pane.reorderEnded()
    onAction: args => pane.action(args)
    onStudioRequested: (path, mode) => pane.studioRequested(path, mode)
    onEditRequested: id => pane.editRequested(id)
  }

  Confirmation {
    visible: pane.confirming === "queue"
    // Plural entries: "1 download", "3 downloads".
    text: (pane.queue.active > 0 ? pane.catalog.tn("downloads.clearQueueAsk", pane.pending)
      : pane.catalog.tn("downloads.clearQueueAskIdle", pane.pending)).arg(Commons.I18n.formatNumber(pane.pending))
    confirmLabel: pane.catalog.t("downloads.clearConfirm")
    onKept: pane.confirming = ""
    onConfirmed: {
      pane.confirming = ""
      pane.clearQueueRequested()
    }
  }

  // ── Downloading ──────────────────────────────────────────────────────────
  Heading {
    visible: pane.pending > 0
    title: pane.catalog.t("downloads.downloading").arg(Commons.I18n.formatNumber(pane.pending))
    Label {
      visible: pane.queue.active > 0 && pane.queue.rate > 0
      Layout.fillWidth: false
      text: pane.catalog.t("downloads.speed").arg(Commons.I18n.formatNumber((pane.queue.rate || 0) / 1048576, 1))
      color: pane.foreground
      muted: true
    }
    Action {
      visible: pane.confirming !== "queue"
      destructive: true
      verticalPadding: Style.space(3)
      text: pane.catalog.t("downloads.clearQueue")
      onClicked: pane.confirming = "queue"
    }
  }
  Repeater {
    model: pane.pending > 0 ? pane.jobs.length : 0
    delegate: JobItem {
      required property int index
      job: pane.jobs[index] || ({status: "queued"})
    }
  }
  Pager {
    visible: pane.pending > 0 && (pane.queue.total || 0) > (pane.queue.limit || 20)
    offset: pane.queue.offset || 0
    count: pane.jobs.length
    total: pane.queue.total || 0
    limit: pane.queue.limit || 20
    onRequested: offset => pane.queuePageRequested(offset)
  }

  // ── Scheduled ────────────────────────────────────────────────────────────
  Heading {
    visible: pane.rules.length > 0 || pane.timerLeft
    title: pane.catalog.t("downloads.scheduledCount").arg(Commons.I18n.formatNumber(pane.rules.length))
    IconAction {
      iconText: "\u{F01D9}"
      tooltipText: pane.catalog.t("downloads.scheduledMenu")
      onClicked: scheduledMenu.opened ? scheduledMenu.close() : scheduledMenu.open()
      PopMenu {
        id: scheduledMenu
        alignRight: true
        foreground: pane.foreground
        options: [{value: "tick", label: pane.catalog.t("downloads.checkNow"), icon: "\u{F040A}"},
                  {value: "remove", label: pane.catalog.t("downloads.timerRemove"), icon: "\u{F051E}",
                   destructive: true, enabled: pane.timerInstalled}]
        onChosen: value => pane.timerAction(value)
      }
    }
  }
  RowLayout {
    visible: pane.rules.length > 0 && pane.timerNeeded
    Layout.fillWidth: true
    spacing: Style.space(6)
    Label {
      Layout.fillWidth: false
      text: "\u{F0026}"
      color: Commons.Color.urgent
      font.pixelSize: Style.font.body
      elide: Text.ElideNone
    }
    Label {
      text: pane.catalog.t("downloads.timerOff")
      color: pane.foreground
      muted: true
      wrapMode: Text.Wrap
      maximumLineCount: 3
    }
    Action { text: pane.catalog.t("downloads.timerEnable"); onClicked: pane.timerEnableRequested() }
  }
  RowLayout {
    visible: pane.timerLeft
    Layout.fillWidth: true
    spacing: Style.space(6)
    Label {
      text: pane.catalog.t("downloads.timerIdle")
      color: pane.foreground
      muted: true
      wrapMode: Text.Wrap
      maximumLineCount: 3
    }
    Action {
      destructive: true
      text: pane.catalog.t("downloads.timerRemove")
      onClicked: pane.timerAction("remove")
    }
  }
  Repeater {
    model: pane.rules
    delegate: RuleRow {
      required property var modelData
      rule: modelData
      onChosen: op => pane.ruleAction(rule.id, op)
    }
  }

  // ── Earlier ──────────────────────────────────────────────────────────────
  Confirmation {
    visible: pane.confirming === "history"
    text: pane.catalog.t("downloads.clearHistoryAsk")
    confirmLabel: pane.catalog.t("downloads.clearConfirm")
    onKept: pane.confirming = ""
    onConfirmed: {
      pane.confirming = ""
      pane.action(["clear"])
    }
  }
  Heading {
    visible: pane.historyCount > 0 || pane.searching
    title: pane.catalog.t("downloads.earlier")
    TextField {
      id: search
      Layout.preferredWidth: Style.space(190)
      foreground: pane.foreground
      font.pixelSize: Style.font.caption
      verticalPadding: Style.space(4)
      placeholderText: "\u{F0349}  " + pane.catalog.t("downloads.search")
      maximumLength: 256
      Accessible.name: pane.catalog.t("searchHistory")
    }
    IconAction {
      iconText: "\u{F01D9}"
      tooltipText: pane.catalog.t("downloads.earlierMenu")
      onClicked: earlierMenu.opened ? earlierMenu.close() : earlierMenu.open()
      PopMenu {
        id: earlierMenu
        alignRight: true
        foreground: pane.foreground
        options: [{value: "clear", label: pane.catalog.t("downloads.clearHistory"), icon: "\u{F0A7A}",
                   destructive: true, enabled: pane.historyCount > 0}]
        onChosen: pane.confirming = "history"
      }
    }
  }
  Repeater {
    model: pane.earlierJobs.length
    delegate: JobItem {
      required property int index
      job: pane.earlierJobs[index] || ({status: "completed"})
    }
  }
  EmptyState {
    visible: pane.searching && pane.earlierListed && pane.earlierJobs.length === 0
    icon: "\u{F0349}"
    text: pane.catalog.t("downloads.emptySearch")
  }
  Pager {
    visible: pane.earlierJobs.length > 0 && (pane.earlier.total || 0) > (pane.earlier.limit || 20)
    offset: pane.pageOffset
    count: pane.earlierJobs.length
    total: pane.earlier.total || 0
    limit: pane.earlier.limit || 20
    onRequested: offset => pane.pageRequested(offset)
  }

  EmptyState {
    visible: pane.nothing
    icon: "\u{F0B8F}"
    text: pane.catalog.t("downloads.empty")
  }
}
