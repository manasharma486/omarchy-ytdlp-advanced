import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons

Text {
  Layout.fillWidth: true
  Layout.minimumWidth: 0
  textFormat: Text.PlainText
  font.family: Style.font.family
  font.pixelSize: Style.font.caption
  color: Commons.Color.popups.text
  elide: Text.ElideRight
}
