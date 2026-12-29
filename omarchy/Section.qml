import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons

// Collapsible group: a header (chevron, title, optional count, one-line
// summary) and the content placed inside it. The content stays instantiated
// while collapsed, so state and helpers inside keep working; it is only hidden.
//
// The header assigns `expanded`, so set it imperatively (`section.expanded =
// true`) rather than binding it, or the first click breaks the binding.
Rectangle {
  id: section
  property string title: ""
  property string summary: ""
  // "" = the muted summary; "warning" draws it in the theme's caution colour.
  property string summaryTone: ""
  property int count: 0
  property bool expanded: false
  property bool collapsible: true
  property color foreground: Commons.Color.popups.text
  default property alias content: body.data
  signal toggled(bool expanded)

  function toggle() {
    if (!collapsible) return
    expanded = !expanded
    toggled(expanded)
  }

  Layout.fillWidth: true
  implicitWidth: Style.space(240)
  implicitHeight: column.implicitHeight
  radius: Style.cornerRadius
  color: "transparent"
  border.width: 1
  border.color: Qt.alpha(foreground, 0.18)

  ColumnLayout {
    id: column
    anchors.top: parent.top
    anchors.left: parent.left
    anchors.right: parent.right
    spacing: 0

    Rectangle {
      id: head
      readonly property bool hot: section.collapsible && pointer.containsMouse
      Layout.fillWidth: true
      implicitHeight: headRow.implicitHeight + Style.space(14)
      radius: section.radius
      color: section.collapsible && (activeFocus || hot)
        ? Style.controlFill(activeFocus, hot, section.foreground, Commons.Color.accent) : "transparent"
      activeFocusOnTab: section.collapsible
      Keys.onReturnPressed: section.toggle()
      Keys.onEnterPressed: section.toggle()
      Keys.onSpacePressed: section.toggle()
      Accessible.role: Accessible.Button
      Accessible.name: section.title
      Accessible.description: section.summary

      MouseArea {
        id: pointer
        anchors.fill: parent
        enabled: section.collapsible
        hoverEnabled: section.collapsible
        cursorShape: section.collapsible ? Qt.PointingHandCursor : Qt.ArrowCursor
        onClicked: {
          head.forceActiveFocus()
          section.toggle()
        }
      }
      RowLayout {
        id: headRow
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        anchors.leftMargin: Style.space(10)
        anchors.rightMargin: Style.space(10)
        spacing: Style.space(8)
        Label {
          visible: section.collapsible
          Layout.fillWidth: false
          text: section.expanded ? "\u{F0140}" : Commons.I18n.rightToLeft ? "\u{F0141}" : "\u{F0142}"
          color: section.foreground
          font.pixelSize: Style.font.body
          opacity: 0.7
          elide: Text.ElideNone
        }
        Label {
          Layout.fillWidth: false
          Layout.maximumWidth: headRow.width * 0.6
          text: section.title
          color: section.foreground
          font.pixelSize: Style.font.body
          font.bold: true
        }
        Badge {
          visible: section.count > 0
          tone: "accent"
          text: Commons.I18n.formatNumber(section.count)
        }
        Label {
          text: section.summary
          color: section.summaryTone === "warning" ? Commons.Color.warning : section.foreground
          muted: section.summaryTone === ""
          horizontalAlignment: Text.AlignRight
        }
      }
    }
    ColumnLayout {
      id: body
      visible: section.expanded
      Layout.fillWidth: true
      Layout.leftMargin: Style.space(10)
      Layout.rightMargin: Style.space(10)
      Layout.bottomMargin: Style.space(10)
      spacing: Style.space(6)
      opacity: section.expanded ? 1 : 0
      Behavior on opacity { NumberAnimation { duration: Style.duration(120); easing.type: Easing.OutCubic } }
    }
  }
}
