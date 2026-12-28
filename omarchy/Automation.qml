pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons
import qs.Ui

ColumnLayout {
  id: automation
  required property string link
  required property var options
  property var rules: []
  property var service: null
  property string kind: "schedule"
  property bool reconnect: false
  signal failure(string message)
  signal submitted()
  spacing: Style.space(8)
  Commons.Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  function refresh() {
    if (!query.running) query.run(["list"])
    if (!timerQuery.running) timerQuery.run(["timer", "status"])
  }

  function createRule() {
    let args = [kind, link, "--options", JSON.stringify(options)]
    if (when.text.trim()) args.push("--at", when.text.trim())
    if (kind === "record" && duration.enabled && duration.text) args.push("--duration", duration.text)
    if (kind === "subscribe") args.push("--minutes", minutes.text || "360", "--limit", limit.text || "10")
    if (kind === "record" && reconnect) args.push("--reconnect", "3")
    if (network.text.trim()) args.push("--network", network.text.trim())
    edit.run(args)
  }

  JsonCommand {
    id: query
    script: "extras.py"
    onSuccess: result => automation.rules = result
    onFailure: message => automation.failure(message)
  }
  JsonCommand {
    id: timerQuery
    script: "extras.py"
    onSuccess: result => automation.service = result
    onFailure: message => automation.failure(message)
  }
  JsonCommand {
    id: edit
    script: "extras.py"
    onSuccess: function(result) {
      automation.refresh()
      automation.submitted()
      if (result.error) automation.failure(result.error)
    }
    onFailure: message => automation.failure(message)
  }
  Timer {
    running: automation.visible
    repeat: true
    interval: 15000
    onTriggered: automation.refresh()
  }

  RowLayout {
    Layout.fillWidth: true
    Dropdown {
      Layout.fillWidth: true
      options: ["schedule", "subscribe", "record"].map(k => ({value: k, label: strings.t(k)}))
      value: automation.kind
      onChanged: value => automation.kind = value
    }
    TextField {
      id: when
      Layout.fillWidth: true
      placeholderText: "YYYY-MM-DDTHH:MM"
      maximumLength: 32
    }
    Action {
      text: strings.t("create")
      active: enabled
      enabled: !!automation.link && !edit.running && (automation.kind !== "schedule" || !!when.text.trim())
      onClicked: automation.createRule()
    }
  }
  Label {
    text: strings.t(automation.kind === "schedule" ? "when" : "optionalWhen")
    opacity: 0.8
    wrapMode: Text.Wrap
  }
  RowLayout {
    Layout.fillWidth: true
    TextField {
      id: minutes
      visible: automation.kind === "subscribe"
      Layout.fillWidth: true
      placeholderText: strings.t("minutes")
      validator: IntValidator { bottom: 5; top: 525600 }
    }
    TextField {
      id: limit
      visible: automation.kind === "subscribe"
      Layout.fillWidth: true
      placeholderText: strings.t("limit")
      validator: IntValidator { bottom: 1; top: 1000 }
    }
    TextField {
      id: duration
      enabled: !automation.options.live_from_start && !automation.options.section
      visible: automation.kind === "record"
      Layout.fillWidth: true
      placeholderText: strings.t("duration")
      validator: IntValidator { bottom: 1; top: 31536000 }
    }
    TextField { id: network; Layout.fillWidth: true; placeholderText: strings.t("network") }
  }
  RowLayout {
    Layout.fillWidth: true
    Label { text: strings.t(automation.service?.active ? "timerOn" : "timerOff"); wrapMode: Text.Wrap }
    Action { text: strings.t("tick"); onClicked: edit.run(["tick"]) }
    Action {
      enabled: !!automation.service && !edit.running
      text: strings.t(automation.service?.installed ? "disableTimer" : "enableTimer")
      onClicked: edit.run(["timer", automation.service.installed ? "remove" : "install"])
    }
  }
  Action {
    visible: automation.kind === "record"
    selected: automation.reconnect
    text: strings.t(automation.reconnect ? "reconnectOn" : "reconnectOff")
    onClicked: automation.reconnect = !automation.reconnect
  }
  PanelSeparator { Layout.fillWidth: true }
  Repeater {
    model: automation.rules
    delegate: ColumnLayout {
      id: rule
      required property var modelData
      Layout.fillWidth: true
      Label { text: strings.t(rule.modelData.kind) + "  ·  " + rule.modelData.url; font.bold: true }
      RowLayout {
        Layout.fillWidth: true
        Label {
          text: !rule.modelData.next ? strings.t("submitted") : !rule.modelData.enabled ? strings.t("paused")
              : new Date(rule.modelData.next * 1000).toLocaleString(Qt.locale(Commons.I18n.formatLocale), Locale.ShortFormat)
        }
        Action { text: strings.t("run"); onClicked: edit.run(["run", rule.modelData.id]) }
        Action {
          visible: !!rule.modelData.next
          text: strings.t(rule.modelData.enabled ? "pause" : "resume")
          onClicked: edit.run([rule.modelData.enabled ? "pause" : "resume", rule.modelData.id])
        }
        Action { text: strings.t("remove"); onClicked: edit.run(["remove", rule.modelData.id]) }
      }
      Label { text: rule.modelData.error || ""; visible: text !== ""; wrapMode: Text.Wrap }
    }
  }
}
