import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons

// Centred muted line with an icon for a list that has nothing to show.
ColumnLayout {
  id: empty
  property string icon: ""
  property string text: ""
  property string hint: ""
  Layout.fillWidth: true
  Layout.topMargin: Style.space(18)
  Layout.bottomMargin: Style.space(18)
  spacing: Style.space(6)
  Accessible.role: Accessible.StaticText
  Accessible.name: text

  Label {
    visible: empty.icon !== ""
    text: empty.icon
    horizontalAlignment: Text.AlignHCenter
    font.pixelSize: Style.font.heading * 1.5
    opacity: 0.45
  }
  Label {
    text: empty.text
    muted: true
    horizontalAlignment: Text.AlignHCenter
    wrapMode: Text.Wrap
    font.pixelSize: Style.font.body
  }
  Label {
    visible: empty.hint !== ""
    text: empty.hint
    muted: true
    horizontalAlignment: Text.AlignHCenter
    wrapMode: Text.Wrap
  }
}
