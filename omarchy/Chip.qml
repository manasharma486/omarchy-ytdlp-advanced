import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// Small bordered pill for one choice out of a few. `selected` fills it.
Button {
  focusable: true
  bordered: true
  foreground: Commons.Color.popups.text
  fontSize: Style.font.caption
  iconSize: Style.font.body
  verticalPadding: Style.space(4)
  opacity: enabled ? 1 : 0.45
  Accessible.role: Accessible.Button
  Accessible.name: text !== "" ? text : tooltipText
  Accessible.checkable: true
  Accessible.checked: selected
}
