import QtQuick
import qs.Commons
import qs.Commons as Commons

// Small tinted tag for a count or a state. tone: "neutral", "accent" or "urgent".
Rectangle {
  id: badge
  property string text: ""
  property string tone: "neutral"
  readonly property color ink: tone === "urgent" ? Commons.Color.urgent
    : tone === "accent" ? Commons.Color.accent : Commons.Color.popups.text

  implicitWidth: label.implicitWidth + Style.space(10)
  implicitHeight: label.implicitHeight + Style.space(4)
  radius: Style.cornerRadius
  color: Qt.alpha(ink, tone === "neutral" ? 0.08 : 0.22)
  border.width: 1
  border.color: Qt.alpha(ink, tone === "neutral" ? 0.3 : 0.75)
  Accessible.role: Accessible.StaticText
  Accessible.name: text

  Label {
    id: label
    anchors.centerIn: parent
    text: badge.text
    // The tone tints the tag; the text keeps the panel's contrast.
    font.bold: true
    elide: Text.ElideNone
  }
}
