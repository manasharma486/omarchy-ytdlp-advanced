pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// The card under the composer after "Schedule…", "Record live…" or "Subscribe
// to new uploads…" was chosen from the Download button's menu (mock-up
// Schedule). It creates one rule from the composer's link and current options.
//
// INTERFACE
//   in   catalog               the panel's Translations
//        kind: string          "schedule" | "record" | "subscribe"
//        link: string          the composer's single link ("" while there is none or it is not usable)
//        options: object       the options a download of this link would start with (panel `submission`)
//        controller: Schedules the panel's Schedules instance; the card calls controller.create(...)
//        ready: bool           false while the link's site settings are looked up or an option is invalid
//        foreground: color
//   out  busy: bool            the rule is being written
//        canSubmit: bool       every field is usable and nothing is being written
//        problem: string       what keeps the card from being sent ("" when nothing does)
//        error: string         the backend's answer to the last attempt ("" after any edit)
//        at: string            the start as it is sent, "YYYY-MM-DDTHH:MM" local time; "" = now
//   fn   submit()              create the rule (what the primary button does)
//        reset()               every field back to its default (start: the next full hour)
//   sig  submitted()           the rule was created; the composer closes the card and clears the link
//        cancelled()           Cancel was pressed; the composer closes the card and keeps the link
//
// The start is a day picked from a list plus a time, so the only thing typed is
// "HH:MM"; the line under the fields repeats the moment in words before
// anything is sent. Whatever the backend still refuses (a time that does not
// exist on a clock-change night, an option it cannot use) is shown in the card.
Card {
  id: card

  required property var catalog
  required property string kind
  required property string link
  required property var options
  required property var controller
  property bool ready: true

  // A create() of this card is on its way.
  property bool waiting: false
  readonly property bool busy: waiting
  property string error: ""

  // The fields. `day`: "now", days from today "0".."6", or "date" (typed date).
  property string day: "0"
  property string duration: ""      // seconds, "" = until the stream ends, "custom" = typed minutes
  property string reconnect: "3"    // attempts, "0" = none
  property string interval: "360"   // minutes, "custom" = typed minutes
  property bool networkShown: false
  // Read again while the card shows, so "today" and "already passed" stay true.
  property date clock: new Date()

  readonly property var locale: Qt.locale(Commons.I18n.formatLocale)
  readonly property bool startsNow: day === "now"
  // Recordings whose length the options already fix take no "Stop after": a
  // duration from Options stays in force when the card sends none.
  readonly property bool durationFixed: !!options?.live_from_start || !!options?.section || !!options?.duration
  readonly property var time: parseTime(timeField.text)
  readonly property var startDate: {
    if (startsNow || !time) return null
    const base = day === "date" ? parseDate(dateField.text)
      : new Date(clock.getFullYear(), clock.getMonth(), clock.getDate() + Number(day))
    return base ? new Date(base.getFullYear(), base.getMonth(), base.getDate(), time[0], time[1]) : null
  }
  readonly property string at: startDate ? stamp(startDate) : ""
  readonly property string problem: {
    if (!link) return catalog.t("schedule.needLink")
    if (!startsNow) {
      if (day === "date" && !parseDate(dateField.text))
        return catalog.t("schedule.badDate").arg(stamp(clock).slice(0, 10))
      if (!time) return catalog.t("schedule.badTime")
      if (startDate.getTime() <= clock.getTime()) return catalog.t("schedule.past")
    }
    if (kind === "record" && !durationFixed && duration === "custom" && !minutes(durationField.text, 1, 525600))
      return catalog.t("schedule.badMinutes").arg(Commons.I18n.formatNumber(1)).arg(Commons.I18n.formatNumber(525600))
    if (kind === "subscribe") {
      if (interval === "custom" && !minutes(intervalField.text, 5, 525600))
        return catalog.t("schedule.badMinutes").arg(Commons.I18n.formatNumber(5)).arg(Commons.I18n.formatNumber(525600))
      if (!minutes(limitField.text, 1, 1000)) return catalog.t("schedule.badLimit")
    }
    return ""
  }
  readonly property bool canSubmit: ready && !waiting && problem === ""
  // The moment in words: what the day and time fields were understood as.
  readonly property string summary: {
    if (startsNow) return catalog.t(kind === "subscribe" ? "schedule.checksNow" : "schedule.startsNow")
    if (!startDate) return ""
    return catalog.t(kind === "subscribe" ? "schedule.checksAt" : "schedule.startsAt")
      .arg(startDate.toLocaleDateString(locale, Locale.LongFormat))
      .arg(startDate.toLocaleTimeString(locale, Locale.ShortFormat))
  }

  signal submitted()
  signal cancelled()

  function pad(number) { return String(number).padStart(2, "0") }
  // Local time without an offset: the backend reads it as this machine's time.
  function stamp(date) {
    return date.getFullYear() + "-" + pad(date.getMonth() + 1) + "-" + pad(date.getDate())
      + "T" + pad(date.getHours()) + ":" + pad(date.getMinutes())
  }
  // "6", "06:00", "6.30", "0630" → [hours, minutes]; null when it is no time of day.
  function parseTime(text) {
    const found = /^(\d{1,2})(?:[:.]?(\d{2}))?$/.exec(String(text).trim())
    if (!found) return null
    const hours = Number(found[1]), mins = Number(found[2] || 0)
    return hours < 24 && mins < 60 ? [hours, mins] : null
  }
  // "2026-12-30" → that day; null for anything else, including 30 February.
  function parseDate(text) {
    const found = /^(\d{4})-(\d{1,2})-(\d{1,2})$/.exec(String(text).trim())
    if (!found) return null
    const date = new Date(Number(found[1]), Number(found[2]) - 1, Number(found[3]))
    return date.getFullYear() === Number(found[1]) && date.getMonth() === Number(found[2]) - 1
      && date.getDate() === Number(found[3]) ? date : null
  }
  // A whole number of minutes (or items) inside the range, else 0.
  function minutes(text, low, high) {
    const value = /^\d{1,6}$/.test(String(text).trim()) ? Number(text) : 0
    return value >= low && value <= high ? value : 0
  }
  function dayOptions() {
    const list = kind === "schedule" ? [] : [{value: "now", label: catalog.t("schedule.now")}]
    list.push({value: "0", label: catalog.t("schedule.today")}, {value: "1", label: catalog.t("schedule.tomorrow")})
    for (let offset = 2; offset < 7; offset++) {
      const date = new Date(clock.getFullYear(), clock.getMonth(), clock.getDate() + offset)
      list.push({value: String(offset), label: date.toLocaleDateString(locale, "ddd d MMM")})
    }
    list.push({value: "date", label: catalog.t("schedule.otherDate")})
    return list
  }

  // The default start: the next full hour (a subscription checks right away).
  function resetStart() {
    clock = new Date()
    const next = new Date(clock.getFullYear(), clock.getMonth(), clock.getDate(), clock.getHours() + 1)
    day = kind === "subscribe" ? "now" : next.getDate() === clock.getDate() ? "0" : "1"
    timeField.text = pad(next.getHours()) + ":00"
    dateField.text = stamp(next).slice(0, 10)
  }
  function reset() {
    resetStart()
    duration = ""
    reconnect = "3"
    interval = "360"
    durationField.text = ""
    intervalField.text = ""
    limitField.text = "10"
    networkField.text = ""
    networkShown = false
    error = ""
  }

  function submit() {
    clock = new Date()
    if (!canSubmit) return
    const fields = {}
    if (!startsNow) fields.at = at
    if (kind === "record") {
      if (!durationFixed && duration !== "")
        fields.duration = duration === "custom" ? minutes(durationField.text, 1, 525600) * 60 : Number(duration)
      fields.reconnect = Number(reconnect)
    }
    if (kind === "subscribe") {
      fields.minutes = interval === "custom" ? minutes(intervalField.text, 5, 525600) : Number(interval)
      fields.limit = minutes(limitField.text, 1, 1000)
    }
    if (networkShown && networkField.text.trim()) fields.network = networkField.text.trim()
    error = ""
    waiting = true
    if (!controller.create(kind, link, options, fields)) waiting = false
  }

  onKindChanged: {
    waiting = false
    reset()
  }
  // Shown again with the fields of an earlier visit: keep them unless the start went stale.
  onVisibleChanged: {
    if (!visible) waiting = false
    else {
      clock = new Date()
      if (!startsNow && (!startDate || startDate.getTime() <= clock.getTime())) resetStart()
    }
  }
  onWaitingChanged: if (controller) controller.inlineErrors = waiting
  Component.onCompleted: reset()

  Connections {
    target: card.controller
    function onCreated(rule) {
      if (!card.waiting) return
      card.waiting = false
      card.reset()
      card.submitted()
    }
    function onRejected(message) {
      if (!card.waiting) return
      card.waiting = false
      card.error = message
    }
  }
  Timer {
    running: card.visible
    repeat: true
    interval: 20000
    onTriggered: card.clock = new Date()
  }

  readonly property string heading: kind === "record" ? catalog.t("schedule.titleRecord")
    : kind === "subscribe" ? catalog.t("schedule.titleSubscribe") : catalog.t("schedule.titleSchedule")
  Accessible.name: heading

  // A caption over one control.
  component Field: ColumnLayout {
    property string caption: ""
    Layout.fillWidth: true
    Layout.minimumWidth: 0
    Layout.preferredWidth: Style.space(100)
    Layout.alignment: Qt.AlignTop
    spacing: Style.space(3)
    Label { text: parent.caption; color: card.foreground; muted: true }
  }
  component Picker: Dropdown {
    id: picker
    required property string current
    Layout.fillWidth: true
    Layout.minimumWidth: 0
    foreground: card.foreground
    showLabel: false
    // As tall as the text fields beside it.
    rowHeight: timeField.implicitHeight
    Binding { target: picker; property: "value"; value: picker.current }
  }
  component Entry: TextField {
    Layout.fillWidth: true
    Layout.minimumWidth: 0
    foreground: card.foreground
    onTextEdited: card.error = ""
    onAccepted: card.submit()
  }

  // Title row, drawn like the Batch and Spotify cards: a small outlined icon
  // (the recording's ring in the urgent colour, as in the mock-up) and the title.
  RowLayout {
    Layout.fillWidth: true
    spacing: Style.space(8)
    Label {
      Layout.fillWidth: false
      Layout.preferredWidth: Style.space(18)
      horizontalAlignment: Text.AlignHCenter
      text: card.kind === "record" ? "\u{F0EC3}" : card.kind === "subscribe" ? "\u{F009C}" : "\u{F0150}"
      color: card.kind === "record" ? Commons.Color.urgent : Commons.Color.accent
      font.pixelSize: Style.font.body * 1.2
      elide: Text.ElideNone
    }
    Label {
      text: card.heading
      color: card.foreground
      font.pixelSize: Style.font.body
      font.bold: true
    }
  }

  GridLayout {
    Layout.fillWidth: true
    // A recording with a typed date has five fields: its last two go on a second line.
    columns: card.kind === "record" && card.day === "date" ? 3 : 5
    columnSpacing: Style.space(8)
    rowSpacing: Style.space(6)

    Field {
      caption: card.catalog.t(card.kind === "subscribe" ? "schedule.firstCheck" : "schedule.start")
      Layout.preferredWidth: Style.space(card.day === "date" ? 130 : 110)
      Picker {
        current: card.day
        options: card.dayOptions()
        Accessible.name: parent.caption
        onChanged: function(value) {
          card.day = value
          card.error = ""
        }
      }
    }
    Field {
      visible: card.day === "date"
      caption: card.catalog.t("schedule.date")
      Entry {
        id: dateField
        placeholderText: card.catalog.t("schedule.dateHint")
        maximumLength: 10
        inputMethodHints: Qt.ImhDate
        Accessible.name: parent.caption
      }
    }
    Field {
      visible: !card.startsNow
      caption: card.catalog.t("schedule.time")
      Layout.preferredWidth: Style.space(70)
      Entry {
        id: timeField
        placeholderText: card.catalog.t("schedule.timeHint")
        maximumLength: 5
        inputMethodHints: Qt.ImhTime
        Accessible.name: parent.caption
      }
    }
    Field {
      visible: card.kind === "record"
      caption: card.catalog.t("schedule.stopAfter")
      Picker {
        enabled: !card.durationFixed
        opacity: enabled ? 1 : 0.45
        current: card.durationFixed ? "" : card.duration
        options: [{value: "", label: card.catalog.t(card.durationFixed ? "schedule.fromOptions" : "schedule.untilEnd")}].concat(
          [["1800", "dur30m"], ["3600", "dur1h"], ["7200", "dur2h"], ["10800", "dur3h"], ["21600", "dur6h"],
           ["43200", "dur12h"], ["custom", "custom"]].map(o => ({value: o[0], label: card.catalog.t("schedule." + o[1])})))
        Accessible.name: parent.caption
        onChanged: function(value) {
          card.duration = value
          card.error = ""
          if (value === "custom") durationField.forceActiveFocus()
        }
      }
      Entry {
        id: durationField
        visible: card.duration === "custom" && !card.durationFixed
        placeholderText: card.catalog.t("schedule.customMinutes")
        maximumLength: 6
        validator: IntValidator { bottom: 1; top: 525600 }
        Accessible.name: placeholderText
      }
    }
    Field {
      visible: card.kind === "record"
      caption: card.catalog.t("schedule.ifDrops")
      Picker {
        current: card.reconnect
        options: [{value: "0", label: card.catalog.t("schedule.reconnectNone")}].concat(["3", "5", "10"].map(count =>
          ({value: count, label: card.catalog.t("schedule.reconnectTimes").arg(Commons.I18n.formatNumber(Number(count)))})))
        Accessible.name: parent.caption
        onChanged: function(value) {
          card.reconnect = value
          card.error = ""
        }
      }
    }
    Field {
      visible: card.kind === "subscribe"
      caption: card.catalog.t("schedule.checkEvery")
      Picker {
        current: card.interval
        options: [["60", "every1h"], ["360", "every6h"], ["720", "every12h"], ["1440", "everyDay"], ["10080", "everyWeek"],
                  ["custom", "custom"]].map(o => ({value: o[0], label: card.catalog.t("schedule." + o[1])}))
        Accessible.name: parent.caption
        onChanged: function(value) {
          card.interval = value
          card.error = ""
          if (value === "custom") intervalField.forceActiveFocus()
        }
      }
      Entry {
        id: intervalField
        visible: card.interval === "custom"
        placeholderText: card.catalog.t("schedule.customMinutes")
        maximumLength: 6
        validator: IntValidator { bottom: 1; top: 525600 }
        Accessible.name: placeholderText
      }
    }
    Field {
      visible: card.kind === "subscribe"
      caption: card.catalog.t("schedule.newest")
      Layout.preferredWidth: Style.space(70)
      Entry {
        id: limitField
        maximumLength: 4
        validator: IntValidator { bottom: 1; top: 1000 }
        Accessible.name: parent.caption
      }
    }
  }
  Field {
    visible: card.networkShown
    caption: card.catalog.t("schedule.networkLabel")
    Entry {
      id: networkField
      placeholderText: card.catalog.t("schedule.networkHint")
      maximumLength: 256
      Accessible.name: parent.caption
    }
  }
  Label {
    visible: card.kind === "record" && card.durationFixed
    text: card.catalog.t("schedule.durationFixed")
    color: card.foreground
    muted: true
    wrapMode: Text.Wrap
  }
  // One line of feedback: the backend's refusal, else what is missing, else the
  // start in words.
  Label {
    id: feedback
    readonly property bool warning: card.error !== "" || (card.problem !== "" && !!card.link)
    visible: text !== ""
    text: card.error !== "" ? card.error : card.problem !== "" ? card.problem : card.summary
    color: warning ? Commons.Color.urgent : card.foreground
    muted: !warning
    wrapMode: Text.Wrap
    maximumLineCount: 4
    Accessible.role: warning ? Accessible.AlertMessage : Accessible.StaticText
  }
  RowLayout {
    Layout.fillWidth: true
    spacing: Style.space(6)
    Action {
      primary: true
      enabled: card.canSubmit
      text: card.kind === "record" ? card.catalog.t("schedule.submitRecord")
        : card.kind === "subscribe" ? card.catalog.t("schedule.submitSubscribe") : card.catalog.t("schedule.submitSchedule")
      onClicked: card.submit()
    }
    Action {
      selected: card.networkShown
      text: card.catalog.t("schedule.network")
      onClicked: {
        card.networkShown = !card.networkShown
        card.error = ""
        if (card.networkShown) networkField.forceActiveFocus()
      }
    }
    Item { Layout.fillWidth: true }
    Action { text: card.catalog.t("schedule.cancel"); onClicked: card.cancelled() }
  }
}
