pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// The Options page: search, presets, and every download option in collapsible
// groups (Advanced.qml). It stays instantiated while another page shows: the
// panel reads `validationError` from it to decide whether a download may start.
// The panel draws the sub-header (Back, title, "n changed", Reset).
ColumnLayout {
  id: sheet

  required property var catalog
  required property var options
  required property var presets
  // The chosen preset ("" = Defaults). Saving under a new name reports it
  // through presetNameEdited() first, so the dropdown follows.
  required property string presetName
  required property int changedCount
  // False while the link's site settings are still being looked up or a
  // header draft is incomplete: saving a preset then would save a half state.
  required property bool ready
  property color foreground: Commons.Color.popups.text

  readonly property string validationError: advanced.validationError
  // Options that differ from their resting value, summed over the groups.
  readonly property int changedTotal: advanced.changedTotal
  readonly property bool saved: Object.keys(presets || {}).includes(presetName)
  // The inline "Save as preset…" row is showing.
  property bool naming: false
  function clearHeaderDraft() { advanced.clearHeaderDraft() }

  signal closed()
  signal changed(string key, var value)
  signal presetNameEdited(string text)
  signal presetChosen(string name)
  signal saveRequested(string name)
  signal forgetRequested(string name)
  signal resetRequested()

  function startNaming() {
    nameField.text = presetName
    naming = true
    nameField.forceActiveFocus()
    nameField.selectAll()
  }
  function save() {
    const name = nameField.text.trim()
    if (!name || !ready) return
    naming = false
    if (name !== presetName) presetNameEdited(name)
    saveRequested(name)
  }
  // Esc for the panel: closes the name row, then clears the search. False
  // when there was nothing of its own to close.
  function dismiss() {
    if (naming) { naming = false; return true }
    if (search.text) { search.clear(); return true }
    return false
  }

  onVisibleChanged: if (!visible) {
    naming = false
    search.clear()
  }

  spacing: Style.space(10)

  TextField {
    id: search
    Layout.fillWidth: true
    foreground: sheet.foreground
    maximumLength: 64
    horizontalPadding: Style.space(30)
    placeholderText: sheet.catalog.t("sheet.search")
    Accessible.name: sheet.catalog.t("sheet.search")

    Label {
      anchors.left: parent.left
      anchors.leftMargin: Style.space(10)
      anchors.verticalCenter: parent.verticalCenter
      text: "\u{F0349}"
      color: sheet.foreground
      font.pixelSize: Style.font.body
      muted: true
      elide: Text.ElideNone
    }
    IconAction {
      visible: !!search.text
      anchors.right: parent.right
      anchors.rightMargin: Style.space(4)
      anchors.verticalCenter: parent.verticalCenter
      iconText: "\u{F0156}"
      tooltipText: sheet.catalog.t("sheet.clearSearch")
      onClicked: {
        search.clear()
        search.forceActiveFocus()
      }
    }
  }

  RowLayout {
    visible: !sheet.naming
    Layout.fillWidth: true
    spacing: Style.space(6)
    Dropdown {
      id: presetPicker
      Layout.preferredWidth: Style.space(200)
      Layout.minimumWidth: 0
      foreground: sheet.foreground
      showLabel: false
      Accessible.name: sheet.catalog.t("composer.preset").arg(sheet.presetName || sheet.catalog.t("composer.presetDefaults"))
      options: [{value: "", label: sheet.catalog.t("composer.preset").arg(sheet.catalog.t("composer.presetDefaults"))}]
        .concat(Object.keys(sheet.presets || {}).sort().map(name => ({value: name, label: sheet.catalog.t("composer.preset").arg(name)})))
      // Dropdown assigns value internally when selected. Keep following the panel.
      Binding { target: presetPicker; property: "value"; value: sheet.presetName }
      onChanged: function(value) {
        if (value) sheet.presetChosen(value)
        else sheet.resetRequested()
      }
    }
    Item { Layout.fillWidth: true }
    Action {
      visible: sheet.saved
      destructive: true
      text: sheet.catalog.t("forget")
      onClicked: sheet.forgetRequested(sheet.presetName)
    }
    Action {
      text: sheet.catalog.t("sheet.saveAs")
      onClicked: sheet.startNaming()
    }
  }

  RowLayout {
    visible: sheet.naming
    Layout.fillWidth: true
    spacing: Style.space(6)
    TextField {
      id: nameField
      Layout.fillWidth: true
      Layout.minimumWidth: 0
      foreground: sheet.foreground
      maximumLength: 64
      placeholderText: sheet.catalog.t("presetName")
      Accessible.name: sheet.catalog.t("presetName")
      onAccepted: sheet.save()
    }
    Action {
      primary: true
      enabled: !!nameField.text.trim() && sheet.ready
      text: sheet.catalog.t("save")
      onClicked: sheet.save()
    }
    Action {
      text: sheet.catalog.t("sheet.cancel")
      onClicked: sheet.naming = false
    }
  }

  Advanced {
    id: advanced
    Layout.fillWidth: true
    options: sheet.options
    foreground: sheet.foreground
    query: search.text
    onChanged: (key, value) => sheet.changed(key, value)
  }
}
