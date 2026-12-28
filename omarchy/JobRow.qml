pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons
import qs.Ui

ColumnLayout {
  id: row
  required property var job
  required property int queueIndex
  signal reorderStarted()
  signal reorderEnded()
  signal action(var args)
  signal studioRequested(string path)
  readonly property string status: job.status
  readonly property bool queued: status === "queued"
  readonly property bool running: status === "running"
  readonly property bool paused: status === "paused"
  readonly property bool finished: !queued && !running && !paused
  readonly property bool hasOutput: status === "completed" && !!job.path
  property bool expanded: false
  spacing: Style.space(4)
  required property var catalog

  DropArea {
    id: target
    Layout.fillWidth: true
    implicitHeight: details.implicitHeight
    keys: ["madn.ytdlp.job"]
    onEntered: function(drag) {
      drag.accepted = row.queued && row.queueIndex >= 0 && drag.source && drag.source !== row
    }
    onDropped: function(drop) {
      if (!row.queued || row.queueIndex < 0 || !drop.source?.queued || drop.source === row) return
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
        visible: row.queued && row.queueIndex >= 0
        implicitWidth: Style.spacing.controlHeight
        implicitHeight: Style.spacing.controlHeight
        Label {
          anchors.centerIn: parent
          text: "⠿"
          color: grip.containsMouse || proxy.Drag.active ? Commons.Color.accent : Commons.Color.popups.text
          font.pixelSize: Style.font.body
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
          text: row.job.title || row.job.url
          font.pixelSize: Style.font.body
          font.bold: true
          maximumLineCount: row.expanded ? 4 : 1
          wrapMode: Text.WrapAnywhere
          TapHandler { onTapped: row.expanded = !row.expanded }
        }
        Label {
          opacity: 0.8
          text: {
            const j = row.job
            let parts = [catalog.t(j.status)]
            if (row.running) {
              if (j.phase === "processing" || j.phase === "starting") parts = [catalog.t(j.phase)]
              else if (j.progress > 0) parts = [Commons.I18n.formatNumber(j.progress, 1) + "%"]
              if (j.item) parts.push(j.item + "/" + (j.count || "?"))
              if (j.speed) parts.push(j.speed)
              if (j.eta) parts.push(catalog.t("eta").arg(j.eta))
            } else {
              parts.push(catalog.t(j.options?.mode || "video"))
              if (row.finished) parts.push(new Date(j.created * 1000).toLocaleString(Qt.locale(Commons.I18n.formatLocale), Locale.ShortFormat))
            }
            return parts.join("  ·  ")
          }
        }
      }
      Action { visible: row.queued; text: "↑"; tooltipText: catalog.t("up"); onClicked: row.action(["move", row.job.id, "up"]) }
      Action { visible: row.queued; text: "↓"; tooltipText: catalog.t("down"); onClicked: row.action(["move", row.job.id, "down"]) }
      Action {
        visible: !row.finished
        text: catalog.t(row.paused ? "resume" : "pause")
        onClicked: row.action([row.paused ? "resume" : "pause", row.job.id])
      }
      Action { visible: !row.finished; text: catalog.t("cancel"); onClicked: row.action(["cancel", row.job.id]) }
    }
  }
  // Give history titles and dates the full width, even with all five actions.
  RowLayout {
    visible: row.finished
    Layout.fillWidth: true
    spacing: Style.space(4)
    Action { visible: row.hasOutput; text: catalog.t("open"); onClicked: row.action(["open", row.job.id]) }
    Action { visible: row.status === "completed"; text: catalog.t("folder"); onClicked: row.action(["folder", row.job.id]) }
    Action {
      visible: row.hasOutput
      text: catalog.t("studio")
      tooltipText: catalog.t("openStudio")
      onClicked: row.studioRequested(row.job.path)
    }
    Item { Layout.fillWidth: true }
    Action { text: catalog.t("retry"); onClicked: row.action(["retry", row.job.id]) }
    Action { text: "×"; tooltipText: catalog.t("remove"); onClicked: row.action(["remove", row.job.id]) }
  }
  Rectangle {
    visible: row.running && row.job.progress > 0 && row.job.phase === "downloading"
    Layout.fillWidth: true
    implicitHeight: Style.space(4)
    radius: height / 2
    color: Qt.alpha(Commons.Color.popups.text, 0.15)
    Rectangle {
      width: parent.width * Math.max(0, Math.min(1, row.job.progress / 100))
      height: parent.height
      radius: parent.radius
      color: Commons.Color.accent
    }
  }
  Label {
    readonly property string access: row.job.drm ? "drm" : row.job.access || "unknown"
    visible: row.status === "failed" && access !== "unknown"
    text: row.catalog.t("access." + access)
    font.bold: true
    color: Commons.Color.accent
  }
  Label {
    text: row.job.error || row.job.message || ""
    visible: text !== ""
    maximumLineCount: row.expanded ? 16 : 2
    wrapMode: Text.Wrap
    TapHandler { onTapped: row.expanded = !row.expanded }
  }
  PanelSeparator { Layout.fillWidth: true; foreground: Commons.Color.popups.text }
}
