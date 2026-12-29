import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons

// Header of a sub-page or sheet: a back action, the title, and whatever the
// caller puts inside as right-aligned extras.
RowLayout {
  id: header
  property string title: ""
  // Visible text of the back action, e.g. "Back" or the parent page's name.
  property string backLabel: ""
  default property alias extras: slot.data
  signal back()

  Layout.fillWidth: true
  spacing: Style.space(6)

  Action {
    // Points back the way the language reads.
    iconText: Commons.I18n.rightToLeft ? "\u{F0142}" : "\u{F0141}"
    iconSize: Style.font.body
    text: header.backLabel
    onClicked: header.back()
  }
  Label {
    text: header.title
    font.pixelSize: Style.font.body
    font.bold: true
    Accessible.role: Accessible.Heading
    Accessible.name: text
  }
  RowLayout {
    id: slot
    Layout.fillWidth: false
    spacing: Style.space(6)
  }
}
