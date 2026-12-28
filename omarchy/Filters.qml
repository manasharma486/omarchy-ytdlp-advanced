pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Ui

ColumnLayout {
  id: root
  required property string section
  required property var options
  required property var catalog
  required property color foreground
  signal changed(string key, var value)

  component Page: GridLayout {
    Layout.fillWidth: true
    columns: 2
    uniformCellWidths: true
    columnSpacing: Style.space(10)
    rowSpacing: Style.space(8)
  }

  component Field: ColumnLayout {
    id: field
    required property string key
    property string hint: ""
    property int digits: 0
    Layout.fillWidth: true
    Layout.minimumWidth: 0
    spacing: Style.spacing.labelGap

    PanelSectionHeader {
      Layout.fillWidth: true
      foreground: root.foreground
      text: root.catalog.t("advanced." + field.key)
      elide: Text.ElideRight
    }
    TextField {
      Layout.fillWidth: true
      Layout.minimumWidth: 0
      foreground: root.foreground
      placeholderText: field.hint
      maximumLength: field.digits || 1024
      validator: RegularExpressionValidator {
        regularExpression: field.digits ? /[0-9]*/ : /.*/
      }
      // Dates are YYYYMMDD strings. Numeric strings keep a zero limit explicit.
      text: String(root.options[field.key] ?? "")
      onTextEdited: root.changed(field.key, text || undefined)
    }
  }

  component Hint: Text {
    Layout.fillWidth: true
    Layout.columnSpan: 2
    textFormat: Text.PlainText
    wrapMode: Text.Wrap
    color: root.foreground
    opacity: 0.8
    font.family: Style.font.family
    font.pixelSize: Style.font.caption
  }

  component Flag: Toggle {
    id: flag
    required property string key
    Layout.fillWidth: true
    Layout.minimumWidth: 0
    titleSize: Style.font.body
    foreground: root.foreground
    label: root.catalog.t("advanced." + flag.key)
    checked: !!root.options[flag.key]
    onClicked: root.changed(flag.key, !checked)
  }

  Page {
    visible: root.section === "filters"
    Field {
      key: "title_contains"
      hint: root.catalog.t("advanced.titleHint")
      Layout.columnSpan: 2
    }
    Field { key: "dateafter"; digits: 8; hint: "YYYYMMDD" }
    Field { key: "datebefore"; digits: 8; hint: "YYYYMMDD" }
    Field { key: "min_duration"; digits: 8; hint: "0" }
    Field { key: "max_duration"; digits: 8; hint: root.catalog.t("advanced.unlimited") }
    Field { key: "max_downloads"; digits: 6; hint: root.catalog.t("advanced.unlimited"); Layout.columnSpan: 2 }
  }

  Page {
    visible: root.section === "files"
    Field {
      key: "filename"
      hint: "%(title)s [%(id)s].%(ext)s"
      Layout.columnSpan: 2
    }
    Hint { text: root.catalog.t("advanced.filenameHint") }
    Flag { key: "embed_chapters"; Layout.columnSpan: 2 }
    Flag { key: "live" }
    Field { key: "wait_for_video"; digits: 5; hint: "1–86400" }
    Field { key: "sleep"; digits: 5; hint: "0–86400" }
    Field { key: "sleep_max"; digits: 5; hint: "0–86400" }
    Hint { text: root.catalog.t("advanced.delayHint") }
  }
}
