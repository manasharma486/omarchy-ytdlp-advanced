pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// The rows of two option groups of the Options page: "filters" (which items
// of a link are downloaded) and "files" (file names, live recording, delays).
// Advanced.qml places one instance in each of the two groups.
//
// `needle` is the lower-case search text; a row whose label and key do not
// contain it is hidden, unless `showAll` (the group's title matched).
GridLayout {
  id: root
  required property string group
  required property var options
  required property var catalog
  required property color foreground
  property string needle: ""
  property bool showAll: false
  signal changed(string key, var value)

  // The option keys of each group, in reading order.
  readonly property var keys: ({
    filters: ["title_contains", "dateafter", "datebefore", "min_duration", "max_duration", "max_downloads"],
    files: ["filename", "embed_chapters", "live", "wait_for_video", "sleep", "sleep_max"]
  })

  function label(key) { return catalog.t("advanced." + key) }
  function hit(key) {
    return key.includes(needle) || key.replace(/_/g, " ").includes(needle) || label(key).toLowerCase().includes(needle)
  }
  function shows(key) { return !needle || showAll || hit(key) }

  Layout.fillWidth: true
  columns: 2
  uniformCellWidths: true
  columnSpacing: Style.space(10)
  rowSpacing: Style.space(8)

  component Field: ColumnLayout {
    id: field
    required property string key
    property string hint: ""
    property int digits: 0
    visible: root.shows(key)
    Layout.fillWidth: true
    Layout.minimumWidth: 0
    spacing: Style.spacing.labelGap

    Label {
      text: root.label(field.key)
      color: root.foreground
      muted: true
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
      Accessible.name: root.label(field.key)
      // Dates are YYYYMMDD strings. Numeric strings keep a zero limit explicit.
      text: String(root.options[field.key] ?? "")
      onTextEdited: root.changed(field.key, text || undefined)
    }
  }

  component Hint: Label {
    // The option this hint explains; it is searched with that option.
    property string about: ""
    visible: !root.needle || root.showAll || (!!about && root.hit(about))
    Layout.columnSpan: 2
    wrapMode: Text.Wrap
    color: root.foreground
    muted: true
  }

  component Flag: Item {
    id: flag
    required property string key
    readonly property bool checked: !!root.options[key]
    function flip() { root.changed(key, !checked) }

    visible: root.shows(key)
    Layout.columnSpan: 2
    Layout.fillWidth: true
    Layout.minimumWidth: 0
    implicitHeight: flagRow.implicitHeight
    activeFocusOnTab: true
    Keys.onReturnPressed: flip()
    Keys.onEnterPressed: flip()
    Keys.onSpacePressed: flip()
    Accessible.role: Accessible.CheckBox
    Accessible.name: root.label(key)
    Accessible.checkable: true
    Accessible.checked: checked

    Rectangle {
      anchors.fill: parent
      anchors.margins: -Style.space(3)
      radius: Style.cornerRadius
      color: flag.activeFocus || flagPointer.containsMouse
        ? Style.controlFill(flag.activeFocus, flagPointer.containsMouse, root.foreground, Commons.Color.accent) : "transparent"
    }
    RowLayout {
      id: flagRow
      anchors.left: parent.left
      anchors.right: parent.right
      spacing: Style.space(8)
      Label {
        text: root.label(flag.key)
        color: root.foreground
        font.pixelSize: Style.font.body
      }
      ToggleSwitch {
        checked: flag.checked
        interactive: false
        cursorRing: false
        foreground: root.foreground
      }
    }
    MouseArea {
      id: flagPointer
      anchors.fill: parent
      hoverEnabled: true
      cursorShape: Qt.PointingHandCursor
      onClicked: {
        flag.forceActiveFocus()
        flag.flip()
      }
    }
  }

  // Filters
  Field {
    key: "title_contains"
    visible: root.group === "filters" && root.shows(key)
    hint: root.catalog.t("advanced.titleHint")
    Layout.columnSpan: 2
  }
  Field { key: "dateafter"; visible: root.group === "filters" && root.shows(key); digits: 8; hint: "YYYYMMDD" }
  Field { key: "datebefore"; visible: root.group === "filters" && root.shows(key); digits: 8; hint: "YYYYMMDD" }
  Field { key: "min_duration"; visible: root.group === "filters" && root.shows(key); digits: 8; hint: "0" }
  Field {
    key: "max_duration"
    visible: root.group === "filters" && root.shows(key)
    digits: 8
    hint: root.catalog.t("advanced.unlimited")
  }
  Field {
    key: "max_downloads"
    visible: root.group === "filters" && root.shows(key)
    digits: 6
    hint: root.catalog.t("advanced.unlimited")
    Layout.columnSpan: 2
  }

  // Files & timing
  Field {
    key: "filename"
    visible: root.group === "files" && root.shows(key)
    hint: "%(title)s [%(id)s].%(ext)s"
    Layout.columnSpan: 2
  }
  Hint {
    about: "filename"
    visible: root.group === "files" && (!root.needle || root.showAll || root.hit(about))
    text: root.catalog.t("advanced.filenameHint")
  }
  Flag { key: "embed_chapters"; visible: root.group === "files" && root.shows(key) }
  Flag { key: "live"; visible: root.group === "files" && root.shows(key) }
  Field {
    key: "wait_for_video"
    visible: root.group === "files" && root.shows(key)
    digits: 5
    hint: "1–86400"
    Layout.columnSpan: 2
  }
  Field { key: "sleep"; visible: root.group === "files" && root.shows(key); digits: 5; hint: "0–86400" }
  Field { key: "sleep_max"; visible: root.group === "files" && root.shows(key); digits: 5; hint: "0–86400" }
  Hint {
    about: "sleep"
    visible: root.group === "files" && (!root.needle || root.showAll || root.hit("sleep") || root.hit("sleep_max"))
    text: root.catalog.t("advanced.delayHint")
  }
}
