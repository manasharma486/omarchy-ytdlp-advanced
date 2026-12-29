pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// Every download option, opened from the composer's Options button. It stays
// instantiated while closed: the panel reads `validationError` from it to
// decide whether a download may start.
ColumnLayout {
  id: sheet

  required property var catalog
  required property var options
  required property var presets
  // Name in the preset field. Follows the chosen preset; edits come back
  // through presetNameEdited().
  required property string presetName
  required property int changedCount
  // False while the link's site settings are still being looked up or a
  // header draft is incomplete: saving a preset then would save a half state.
  required property bool ready
  property color foreground: Commons.Color.popups.text

  readonly property string validationError: advanced.validationError
  function clearHeaderDraft() { advanced.clearHeaderDraft() }

  signal closed()
  signal changed(string key, var value)
  signal presetNameEdited(string text)
  signal saveRequested(string name)
  signal forgetRequested(string name)
  signal resetRequested()

  onPresetNameChanged: if (nameField.text !== presetName) nameField.text = presetName
  Component.onCompleted: nameField.text = presetName

  spacing: Style.space(10)

  SubHeader {
    title: sheet.catalog.t("sheet.title")
    backLabel: sheet.catalog.t("sheet.back")
    onBack: sheet.closed()
    Label {
      visible: sheet.changedCount > 0
      Layout.fillWidth: false
      text: sheet.catalog.t("sheet.changed").arg(Commons.I18n.formatNumber(sheet.changedCount))
      color: sheet.foreground
      muted: true
    }
    Action {
      destructive: true
      text: sheet.catalog.t("sheet.reset")
      onClicked: sheet.resetRequested()
    }
  }

  RowLayout {
    Layout.fillWidth: true
    spacing: Style.space(6)
    TextField {
      id: nameField
      Layout.fillWidth: true
      foreground: sheet.foreground
      maximumLength: 64
      placeholderText: sheet.catalog.t("presetName")
      onTextEdited: sheet.presetNameEdited(text)
    }
    Action {
      enabled: !!nameField.text.trim() && sheet.ready
      text: sheet.catalog.t("save")
      onClicked: sheet.saveRequested(nameField.text.trim())
    }
    Action {
      visible: Object.keys(sheet.presets).includes(nameField.text)
      destructive: true
      text: sheet.catalog.t("forget")
      onClicked: sheet.forgetRequested(nameField.text)
    }
  }

  // The Network group shows its own message next to the header fields.
  Label {
    visible: !!advanced.validationError && advanced.section !== "network"
    text: advanced.validationError
    color: Commons.Color.urgent
    wrapMode: Text.Wrap
  }

  Advanced {
    id: advanced
    Layout.fillWidth: true
    options: sheet.options
    foreground: sheet.foreground
    onChanged: (key, value) => sheet.changed(key, value)
  }
}
