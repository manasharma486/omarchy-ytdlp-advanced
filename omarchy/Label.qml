import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons

// Plain-text label in the panel's caption size. `muted` is the secondary-text
// look used for meta lines and hints.
Text {
  property bool muted: false
  Layout.fillWidth: true
  Layout.minimumWidth: 0
  textFormat: Text.PlainText
  font.family: Style.font.family
  font.pixelSize: Style.font.caption
  color: Commons.Color.popups.text
  opacity: muted ? 0.7 : 1
  elide: Text.ElideRight
}
