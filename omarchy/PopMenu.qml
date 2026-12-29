pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls as Controls
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// Small menu that drops below the item it is declared in: the composer's
// "More" modes, or a row's overflow actions. Call open(); `chosen(value)`
// fires for the picked row and the menu closes itself.
//
// `options` is [{value, label, icon?, destructive?, enabled?}]. `value` marks
// the current choice, if the menu represents one.
Controls.Popup {
  id: menu
  property var options: []
  property string value: ""
  property color foreground: Commons.Color.popups.text
  property real menuWidth: Style.space(190)
  // Line the menu up with the right edge of its parent instead of the left.
  property bool alignRight: false
  signal chosen(string value)

  readonly property var borderSpec: Border.localOrSurfaceSpec("popups", "border", Commons.Color.popups.border,
    Commons.Color.popups.border, Style.normalBorderWidth)
  readonly property int rowHeight: Style.spacing.popupRowHeight

  function pick(index) {
    const option = options[index]
    if (!option || option.enabled === false) return
    close()
    chosen(String(option.value))
  }

  x: alignRight && parent ? parent.width - width : 0
  y: parent ? parent.height + Style.spacing.xxs : 0
  width: menuWidth
  implicitHeight: Math.min(options.length, 8) * rowHeight + topPadding + bottomPadding
  leftPadding: Border.left(borderSpec) + Style.spacing.hairline
  rightPadding: Border.right(borderSpec) + Style.spacing.hairline
  topPadding: Border.top(borderSpec) + Style.spacing.hairline
  bottomPadding: Border.bottom(borderSpec) + Style.spacing.hairline
  closePolicy: Controls.Popup.CloseOnPressOutsideParent | Controls.Popup.CloseOnEscape
  focus: true

  background: BorderSurface {
    color: Commons.Color.popups.background
    borderSpec: menu.borderSpec
    radius: Style.cornerRadius
  }

  onOpened: {
    let index = 0
    for (let k = 0; k < options.length; k++)
      if (String(options[k].value) === value) index = k
    list.currentIndex = index
    list.forceActiveFocus()
  }

  contentItem: ListView {
    id: list
    implicitHeight: contentHeight
    clip: true
    boundsBehavior: Flickable.StopAtBounds
    model: menu.options
    currentIndex: -1
    Keys.priority: Keys.BeforeItem
    Keys.onPressed: function(event) {
      if (event.key === Qt.Key_Escape) menu.close()
      else if (event.key === Qt.Key_Down || event.text === "j")
        list.currentIndex = Math.min(menu.options.length - 1, list.currentIndex + 1)
      else if (event.key === Qt.Key_Up || event.text === "k")
        list.currentIndex = Math.max(0, list.currentIndex - 1)
      else if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter || event.key === Qt.Key_Space)
        menu.pick(list.currentIndex)
      else return
      event.accepted = true
    }
    WheelScroll { flickable: list; stepHeight: menu.rowHeight }

    delegate: Rectangle {
      id: row
      required property var modelData
      required property int index
      readonly property bool current: index === list.currentIndex
      readonly property bool usable: modelData.enabled !== false
      readonly property color ink: modelData.destructive && current ? Commons.Color.urgent : menu.foreground
      width: list.width
      height: menu.rowHeight
      color: current && usable ? Style.hoverFillFor(ink, Commons.Color.accent) : "transparent"
      opacity: usable ? 1 : 0.45
      Accessible.role: Accessible.MenuItem
      Accessible.name: modelData.label || ""

      Label {
        id: glyph
        visible: !!row.modelData.icon
        anchors.left: parent.left
        anchors.leftMargin: Style.spacing.controlPaddingX
        anchors.verticalCenter: parent.verticalCenter
        width: visible ? implicitWidth : 0
        text: row.modelData.icon || ""
        color: row.ink
        font.pixelSize: Style.font.body
        elide: Text.ElideNone
      }
      Label {
        anchors.left: glyph.right
        anchors.leftMargin: glyph.visible ? Style.spacing.controlGap : 0
        anchors.right: parent.right
        anchors.rightMargin: Style.spacing.controlPaddingX
        anchors.verticalCenter: parent.verticalCenter
        text: row.modelData.label || ""
        color: row.ink
        font.bold: String(row.modelData.value) === menu.value
      }
      MouseArea {
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: row.usable ? Qt.PointingHandCursor : Qt.ArrowCursor
        onEntered: list.currentIndex = row.index
        onClicked: menu.pick(row.index)
      }
    }
  }
}
