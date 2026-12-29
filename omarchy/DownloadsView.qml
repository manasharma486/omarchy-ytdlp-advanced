pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// The list under the composer: Active / Done / Scheduled.
//
// The panel owns the queue snapshot and every command. This view shows what it
// is given and reports what the user asked for.
ColumnLayout {
  id: pane

  required property var catalog
  // "active" | "done" | "scheduled"
  required property string view
  // The rows of the current page, and whether they belong to the current
  // view, search and offset (false while a new listing is on its way).
  required property var jobs
  required property bool listed
  // Latest reply of `main.py list`: pending, active, history, total, limit, rate.
  required property var snapshot
  required property int pageOffset
  // Total bytes per second, newest last.
  required property var samples
  // Reply of `extras.py stats`, for the Done pane.
  required property var stats
  // What the Scheduled form would create a rule from.
  required property string automationLink
  required property var automationOptions
  property color foreground: Commons.Color.popups.text

  readonly property string searchText: search.text
  readonly property bool listing: pane.view === "active" || pane.view === "done"
  readonly property var items: listing ? jobs : []
  property bool confirmClear: false

  signal viewChosen(string name)
  signal searchEdited()
  signal pageRequested(int offset)
  // Arguments for `main.py`, e.g. ["pause", id] or ["clear"].
  signal action(var args)
  signal reorderStarted()
  signal reorderEnded()
  signal studioRequested(string path)
  signal failure(string message)
  // A schedule was created or changed and the queue may have new jobs.
  signal submitted()

  function refreshAutomation() { automation.refresh() }

  onViewChanged: confirmClear = false
  onVisibleChanged: if (!visible) confirmClear = false

  spacing: Style.space(10)

  RowLayout {
    Layout.fillWidth: true
    spacing: Style.space(8)
    Segmented {
      value: pane.view
      items: [
        {value: "active", label: pane.catalog.t("downloads.active"), count: pane.snapshot.pending || 0},
        {value: "done", label: pane.catalog.t("downloads.done")},
        {value: "scheduled", label: pane.catalog.t("downloads.scheduled")}
      ]
      onChanged: name => pane.viewChosen(name)
    }
    Item { Layout.fillWidth: true }
    Row {
      id: chart
      readonly property int bars: 24
      readonly property real peak: Math.max(1, ...pane.samples)
      visible: pane.snapshot.active > 0
      Layout.alignment: Qt.AlignVCenter
      height: Style.space(16)
      spacing: Style.space(1)
      Repeater {
        model: chart.bars
        delegate: Item {
          id: bar
          required property int index
          readonly property real sample: pane.samples[index + pane.samples.length - chart.bars] || 0
          width: Style.space(3)
          height: chart.height
          Rectangle {
            anchors.bottom: parent.bottom
            width: parent.width
            height: Math.max(1, chart.height * bar.sample / chart.peak)
            color: pane.foreground
            opacity: bar.index < chart.bars - pane.samples.length ? 0.15 : 0.7
          }
        }
      }
    }
    Label {
      visible: pane.snapshot.active > 0
      Layout.fillWidth: false
      text: pane.catalog.t("downloads.speed").arg(Commons.I18n.formatNumber((pane.snapshot.rate || 0) / 1048576, 2))
      color: pane.foreground
      muted: true
    }
  }

  TextField {
    id: search
    visible: pane.view === "done" && (pane.snapshot.history > 0 || text !== "")
    Layout.fillWidth: true
    foreground: pane.foreground
    placeholderText: pane.catalog.t("searchHistory")
    maximumLength: 256
    onTextChanged: pane.searchEdited()
  }
  RowLayout {
    visible: pane.view === "done" && pane.snapshot.history > 0
    Layout.fillWidth: true
    spacing: Style.space(6)
    Label {
      text: pane.catalog.t("stats").arg(pane.stats.counts?.completed || 0).arg(pane.stats.counts?.failed || 0)
          .arg(Commons.I18n.formatNumber((pane.stats.output_bytes || 0) / 1048576, 1))
      color: pane.foreground
      muted: true
      wrapMode: Text.Wrap
    }
    Action {
      destructive: true
      selected: pane.confirmClear
      text: pane.confirmClear ? pane.catalog.t("confirm") : pane.catalog.t("clear")
      onClicked: {
        if (pane.confirmClear) pane.action(["clear"])
        pane.confirmClear = !pane.confirmClear
      }
    }
  }

  Repeater {
    model: pane.items.length
    delegate: JobRow {
      required property int index
      Layout.fillWidth: true
      job: pane.items[index] || ({status: "queued"})
      catalog: pane.catalog
      queueIndex: job.queueIndex ?? -1
      onReorderStarted: pane.reorderStarted()
      onReorderEnded: pane.reorderEnded()
      onAction: args => pane.action(args)
      onStudioRequested: path => pane.studioRequested(path)
    }
  }
  RowLayout {
    visible: pane.items.length > 0 && pane.snapshot.total > pane.snapshot.limit
    Layout.fillWidth: true
    IconAction {
      iconText: Commons.I18n.rightToLeft ? "\u{F0142}" : "\u{F0141}"
      tooltipText: pane.catalog.t("downloads.previous")
      enabled: pane.pageOffset > 0
      onClicked: pane.pageRequested(Math.max(0, pane.pageOffset - pane.snapshot.limit))
    }
    Label {
      horizontalAlignment: Text.AlignHCenter
      color: pane.foreground
      muted: true
      text: pane.catalog.t("downloads.range").arg(Commons.I18n.formatNumber(pane.pageOffset + 1))
        .arg(Commons.I18n.formatNumber(pane.pageOffset + pane.items.length)).arg(Commons.I18n.formatNumber(pane.snapshot.total))
    }
    IconAction {
      iconText: Commons.I18n.rightToLeft ? "\u{F0141}" : "\u{F0142}"
      tooltipText: pane.catalog.t("downloads.next")
      enabled: pane.pageOffset + pane.items.length < pane.snapshot.total
      onClicked: pane.pageRequested(pane.pageOffset + pane.snapshot.limit)
    }
  }

  EmptyState {
    visible: pane.view === "active" && pane.listed && pane.items.length === 0
    icon: "\u{F0B8F}"
    text: pane.catalog.t("downloads.emptyActive")
  }
  EmptyState {
    visible: pane.view === "done" && pane.listed && pane.items.length === 0
    icon: search.text.trim() !== "" ? "\u{F0349}" : "\u{F02DA}"
    text: search.text.trim() !== "" ? pane.catalog.t("downloads.emptySearch") : pane.catalog.t("downloads.emptyDone")
  }

  Automation {
    id: automation
    Layout.fillWidth: true
    visible: pane.view === "scheduled"
    link: pane.automationLink
    options: pane.automationOptions
    onFailure: message => pane.failure(message)
    onSubmitted: pane.submitted()
  }
  EmptyState {
    visible: pane.view === "scheduled" && automation.rules.length === 0
    icon: "\u{F00F0}"
    text: pane.catalog.t("downloads.emptyScheduled")
  }
}
