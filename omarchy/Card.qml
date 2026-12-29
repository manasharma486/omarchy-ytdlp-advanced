import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons

// Bordered block. With `interactive` it is one big button (hover, focus,
// Enter/Space, `clicked`); nothing uses that at present. Without, it is a quiet frame
// for content placed inside it, such as the inspect preview.
Rectangle {
  id: card
  property string icon: ""
  property string title: ""
  property string description: ""
  property bool interactive: false
  property color foreground: Commons.Color.popups.text
  property real padding: Style.space(10)
  default property alias content: slot.data
  signal clicked()

  readonly property bool hot: interactive && pointer.containsMouse
  readonly property bool lit: interactive && (activeFocus || hot)

  Layout.fillWidth: true
  implicitWidth: Style.space(200)
  implicitHeight: column.implicitHeight + padding * 2
  radius: Style.cornerRadius
  color: lit ? Style.controlFill(activeFocus, hot, foreground, Commons.Color.accent) : "transparent"
  border.width: lit ? Math.max(1, Style.controlBorderWidth(activeFocus, hot)) : 1
  border.color: lit ? Style.controlBorder(activeFocus, hot, foreground, Commons.Color.accent)
    : Qt.alpha(foreground, 0.18)
  opacity: enabled ? 1 : 0.45

  activeFocusOnTab: interactive
  Keys.onReturnPressed: if (interactive) card.clicked()
  Keys.onEnterPressed: if (interactive) card.clicked()
  Keys.onSpacePressed: if (interactive) card.clicked()
  Accessible.role: interactive ? Accessible.Button : Accessible.Grouping
  Accessible.name: title
  Accessible.description: description

  MouseArea {
    id: pointer
    anchors.fill: parent
    enabled: card.interactive
    hoverEnabled: card.interactive
    cursorShape: card.interactive ? Qt.PointingHandCursor : Qt.ArrowCursor
    onClicked: {
      card.forceActiveFocus()
      card.clicked()
    }
  }

  ColumnLayout {
    id: column
    anchors.top: parent.top
    anchors.left: parent.left
    anchors.right: parent.right
    anchors.margins: card.padding
    spacing: Style.space(6)

    RowLayout {
      visible: card.icon !== "" || card.title !== "" || card.description !== ""
      Layout.fillWidth: true
      spacing: Style.space(10)
      Label {
        visible: card.icon !== ""
        Layout.fillWidth: false
        Layout.alignment: Qt.AlignTop
        text: card.icon
        color: card.foreground
        font.pixelSize: Style.font.heading * 1.25
        elide: Text.ElideNone
      }
      ColumnLayout {
        Layout.fillWidth: true
        spacing: Style.space(2)
        Label {
          visible: card.title !== ""
          text: card.title
          color: card.foreground
          font.pixelSize: Style.font.body
          font.bold: true
        }
        Label {
          visible: card.description !== ""
          text: card.description
          color: card.foreground
          muted: true
          wrapMode: Text.Wrap
          maximumLineCount: 3
        }
      }
    }
    ColumnLayout {
      id: slot
      visible: children.length > 0
      Layout.fillWidth: true
      spacing: Style.space(6)
    }
  }
}
