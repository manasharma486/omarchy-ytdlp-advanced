import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// Icon-only button. `tooltipText` is required in practice: it is both the
// tooltip and the accessible name. `destructive` turns the hover urgent.
PanelActionButton {
  property bool destructive: false
  focusable: true
  foreground: Commons.Color.popups.text
  hoverColor: destructive ? Commons.Color.urgent : foreground
  Accessible.role: Accessible.Button
  Accessible.name: tooltipText
}
