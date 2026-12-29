import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// One-of-N filter row on the kit's ButtonGroup: a single Tab stop, Left/Right
// walks the segments, Enter or Space picks. It never changes `value` itself;
// bind `value` and assign in `onChanged`.
//
// `items` is [{value, label, count?, icon?, tooltip?}]; a count above zero is
// shown after the label.
ButtonGroup {
  property var items: []
  options: items.map(item => ({
    value: item.value,
    label: item.count > 0 ? item.label + "  " + Commons.I18n.formatNumber(item.count) : item.label,
    icon: item.icon || "",
    tooltip: item.tooltip || ""
  }))
  foreground: Commons.Color.popups.text
  background: "transparent"
  fontSize: Style.font.caption
  spacing: Style.space(4)
}
