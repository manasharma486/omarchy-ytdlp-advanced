import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// Text button. Quiet by default; `primary` is the one filled action of a view
// and `destructive` shows the urgent colour while hovered or focused.
Button {
  id: control
  property bool primary: false
  property bool destructive: false
  readonly property bool filled: primary && enabled

  focusable: true
  bordered: primary
  foreground: filled ? Commons.Color.popups.background
    : destructive && (hot || activeFocus) ? Commons.Color.urgent : Commons.Color.popups.text
  fontSize: Style.font.caption
  opacity: enabled ? 1 : 0.45
  Accessible.role: Accessible.Button
  Accessible.name: text !== "" ? text : tooltipText

  // The kit paints state fills as translucent tints of the foreground, which
  // would wash a filled button out. Keep it solid and shade it instead.
  Binding {
    target: control
    property: "color"
    when: control.filled
    value: control.activeFocus || control.hot ? Qt.lighter(control.accent, 1.18) : control.accent
    restoreMode: Binding.RestoreBinding
  }
}
