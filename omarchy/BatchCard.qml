pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// The card under the composer while the link field holds several links or a
// path to a .txt file of links (mock-up Batch). The composer's Download button
// shows this card's `primaryLabel` and calls submit().
//
// INTERFACE
//   in   catalog               the panel's Translations
//        links: [string]       the pasted links, in order, duplicates included ([] when `file` is used)
//        file: string          path of a .txt file of links, as typed ("~" allowed; "" when `links` is used)
//        options: object       the composer's current options (mode, quality, dest, sign-in keys, ...)
//        ready: bool           false while an option is invalid: nothing may be queued
//        active: bool          the card is on screen; previews run only while true
//        home: string          $HOME (the helper expands "~" itself)
//        foreground: color
//   out  readyCount: int       links that would be queued now (new and valid); 0 while unknown
//        primaryLabel: string  text for the composer's Download button, e.g. "Download 2"
//                              ("" = keep the plain "Download")
//        canSubmit: bool       submit() would queue something (preview done, gates confirmed)
//        busy: bool            a preview or the queueing is running
//   fn   submit()              queue the new links; a no-op unless canSubmit. True when it started
//   sig  submitted(int count)  that many downloads were queued; the composer clears the field
//        failure(string message)   queueing failed (preview problems show inside the card)
//        cancelled()           kept for the composer's wiring; the card has no dismiss control
//                              (clearing the field or Esc ends the batch)
//
// HOW IT WORKS
// Every change of the links, file, options or the card's own settings makes a
// new `input` string. A debounced `toolbox.py` preview runs for it and its
// reply is kept only while `input` is still the same. Queueing sends the same
// input back together with the preview's signature, so the helper refuses
// anything that was not previewed. Options that sign in or reroute traffic
// (browser, cookies, proxy, referer, headers) need the explicit confirmation
// in the card first; any change of links or options withdraws it.
Card {
  id: card

  required property var catalog
  required property var links
  required property string file
  required property var options
  property bool ready: true
  property bool active: true
  property string home: ""

  // The user's choices inside the card.
  property bool duplicates: false
  property bool allowAuth: false

  // Reply of the last preview, valid for `previewed` only.
  property var result: null
  property string previewed: ""
  property string problem: ""
  property var freeBytes: null
  // Pasted lines the helper refused: {index in links: reason}.
  property var refused: ({})
  property bool wantDisk: false

  readonly property bool fromFile: file !== ""
  readonly property string optionsKey: JSON.stringify(options || {})
  readonly property string sourceKey: fromFile ? "file\n" + file : links.join("\n")
  readonly property bool signedIn: !!(options.browser || options.cookies_file || options.proxy
    || options.referer || Object.keys(options.headers || {}).length)
  readonly property bool gated: signedIn && !allowAuth
  // Indexes of the pasted links that are sent to the helper, one per line.
  readonly property var sent: {
    const kept = []
    for (let n = 0; n < links.length; n++) if (refused[n] === undefined && !card.unsafe(links[n])) kept.push(n)
    return kept
  }
  readonly property bool hasInput: fromFile || sent.length > 0
  readonly property string input: JSON.stringify({file: fromFile ? file : "",
      links: fromFile ? "" : sent.map(n => links[n]).join("\n"), options: options,
      minimum: minimum.text, allowAuth: allowAuth, duplicates: duplicates})
  readonly property bool current: result !== null && previewed === input
  readonly property bool wanted: active && ready && !gated && hasInput && !current && problem === ""
  // "new" | "duplicate" | "invalid" | "" (not known yet), one per pasted link.
  readonly property var marks: {
    const skipped = current ? (result.skipped_lines || []) : []
    return links.map((link, n) => {
      const line = sent.indexOf(n) + 1
      return line === 0 ? "invalid" : !current ? "" : skipped.indexOf(line) >= 0 ? "duplicate" : "new"
    })
  }
  readonly property int invalidCount: fromFile ? 0 : links.length - sent.length
  readonly property int duplicateCount: current ? (result.skipped_lines || []).length : 0

  readonly property int readyCount: current && result.dry_run === true ? result.accepted : 0
  readonly property string primaryLabel: readyCount > 0
    ? catalog.t("composer.downloadCount").arg(Commons.I18n.formatNumber(readyCount)) : ""
  readonly property bool canSubmit: ready && active && !gated && readyCount > 0 && !!result.signature
  readonly property bool busy: helper.running || debounce.running

  signal submitted(int count)
  signal failure(string message)
  signal cancelled()

  onInputChanged: { result = null; previewed = ""; problem = ""; freeBytes = null; wantDisk = false; card.plan() }
  // `wanted` settles after the handlers above have run (it also depends on the
  // sign-in confirmation and on `hasInput`), so the preview follows it directly.
  onWantedChanged: card.plan()
  onWantDiskChanged: card.plan()
  onOptionsKeyChanged: { allowAuth = false; refused = ({}) }
  onSourceKeyChanged: { allowAuth = false; duplicates = false; refused = ({}) }

  // A line the helper would split in two (it reads one link per line).
  function unsafe(link) { return /[\u0000-\u0020\u007f\u0085\u2028\u2029]/.test(link) }
  function amount(bytes) { return Commons.I18n.formatNumber(bytes / 1073741824, 1) }
  function count(n) { return Commons.I18n.formatNumber(n) }
  function plan() { if (wanted || wantDisk) debounce.restart(); else debounce.stop() }

  // True when the queueing started.
  function submit() {
    if (!canSubmit || helper.running) return false
    run("enqueue")
    return true
  }

  function run(action) {
    if (helper.running) return
    const payload = action === "disk" ? {dest: options.dest} : JSON.parse(input)
    payload.action = action
    // Only what the preview showed may be queued: the helper compares this
    // signature with the request it receives.
    if (action === "enqueue") payload.signature = result.signature
    helper.context = input
    helper.operation = action
    helper.payload = JSON.stringify(payload)
    helper.stdinEnabled = true
    helper.running = true
  }

  function refuse(line, reason) {
    const index = sent[line - 1]
    if (index === undefined || Object.keys(refused).length >= 20) return false
    const next = Object.assign({}, refused)
    next[index] = reason
    refused = next
    return true
  }

  function received(text, operation, context) {
    let data = null
    try { data = JSON.parse(text) } catch (e) {}
    const stale = context !== input
    if (data === null || typeof data !== "object") data = {error: catalog.t("batch.invalidReply")}
    if (operation === "enqueue") {
      if (data.error) {
        card.failure(String(data.error))
        if (!stale) { result = null; previewed = "" }
        card.plan()
      } else {
        card.submitted(Number(data.accepted) || 0)
      }
      return
    }
    if (stale) { card.plan(); return }
    if (operation === "disk") {
      if (!data.error) freeBytes = data.free_bytes
      return
    }
    if (data.error) {
      const line = /^Line (\d+): (.*)$/.exec(String(data.error))
      // A refused pasted line is marked and left out; the rest is checked again.
      if (line && !fromFile && card.refuse(Number(line[1]), line[2])) return
      problem = String(data.error)
      wantDisk = true
      card.plan()
      return
    }
    freeBytes = data.free_bytes
    previewed = context
    result = data
  }

  Timer {
    id: debounce
    interval: 350
    onTriggered: {
      if (helper.running) { restart(); return }
      if (card.wanted) card.run("preview")
      else if (card.wantDisk) { card.wantDisk = false; card.run("disk") }
    }
  }

  // The request (links, options, sign-in settings) goes to the helper on
  // standard input only, never on the command line.
  Process {
    id: helper
    property string payload
    property string context
    property string operation
    command: ["python3", decodeURIComponent(String(Qt.resolvedUrl("../toolbox.py")).replace(/^file:\/\//, ""))]
    onStarted: { write(payload); payload = ""; stdinEnabled = false }
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: card.received(text, helper.operation, helper.context)
    }
  }

  border.color: Qt.alpha(Commons.Color.accent, 0.55)

  RowLayout {
    Layout.fillWidth: true
    spacing: Style.space(8)
    Label {
      Layout.fillWidth: false
      text: "\u{F0279}"
      color: Commons.Color.accent
      font.pixelSize: Style.font.heading
      elide: Text.ElideNone
    }
    Label {
      text: card.fromFile ? card.catalog.t("batch.fileTitle").arg(card.file)
        : card.catalog.t("batch.title").arg(card.count(card.links.length))
      color: card.foreground
      font.pixelSize: Style.font.body
      font.bold: true
      elide: Text.ElideMiddle
    }
    Label {
      Layout.fillWidth: false
      Layout.maximumWidth: card.width * 0.6
      visible: text !== ""
      color: card.foreground
      muted: true
      text: card.gated ? card.catalog.t("batch.waiting")
        : !card.ready ? ""
        : card.current ? (card.invalidCount > 0 && card.duplicateCount === 0
            ? card.catalog.t("batch.summaryRefused").arg(card.count(card.result.accepted)).arg(card.count(card.invalidCount))
            : card.invalidCount > 0
            ? card.catalog.t("batch.summaryInvalid").arg(card.count(card.result.accepted)).arg(card.count(card.duplicateCount)).arg(card.count(card.invalidCount))
            : card.duplicateCount > 0
              ? card.catalog.t("batch.summary").arg(card.count(card.result.accepted)).arg(card.count(card.duplicateCount))
              : card.catalog.t("batch.summaryNew").arg(card.count(card.result.accepted)))
        : card.wanted ? card.catalog.t("batch.checking")
        : !card.hasInput && card.invalidCount > 0
          ? card.catalog.t("batch.summaryRefused").arg(card.count(0)).arg(card.count(card.invalidCount))
        : ""
    }
  }

  ListView {
    id: list
    readonly property real rowHeight: Style.space(24)
    visible: !card.fromFile && count > 0
    Layout.fillWidth: true
    Layout.preferredHeight: Math.min(count, 8) * rowHeight
    clip: true
    interactive: count > 8
    boundsBehavior: Flickable.StopAtBounds
    model: card.links
    delegate: RowLayout {
      id: line
      required property string modelData
      required property int index
      readonly property string mark: card.marks[index] || ""
      readonly property bool skipped: mark === "duplicate" || mark === "invalid"
      width: ListView.view.width
      height: list.rowHeight
      spacing: Style.space(8)
      Label {
        Layout.fillWidth: false
        Layout.preferredWidth: Style.space(18)
        horizontalAlignment: Text.AlignHCenter
        text: line.mark === "new" ? "\u{F012C}" : line.skipped ? "\u{F0156}" : "\u{F09DF}"
        color: line.mark === "new" ? Commons.Color.accent : card.foreground
        muted: line.mark !== "new"
        font.pixelSize: Style.font.body
        elide: Text.ElideNone
      }
      Label {
        // Sign-in details typed into a link are not echoed back (the host starts after the last "@").
        text: line.modelData.replace(/^https?:\/\//i, "").replace(/^[^\/?#]*@/, "•••@")
        color: card.foreground
        muted: line.skipped
        font.strikeout: line.skipped
        elide: Text.ElideMiddle
      }
      Label {
        Layout.fillWidth: false
        visible: line.skipped
        text: line.mark === "invalid" ? card.catalog.t("batch.invalid") : card.catalog.t("batch.duplicate")
        color: card.foreground
        muted: true
      }
    }
  }
  // A file's links are not listed; the sites they lead to are.
  Label {
    visible: card.fromFile && text !== ""
    text: card.current ? (card.result.sites || []).filter(site => !!site).join(" · ") : ""
    color: card.foreground
    wrapMode: Text.WrapAnywhere
    maximumLineCount: 4
  }
  // Why the first refused line was refused, in the helper's words.
  Label {
    visible: text !== ""
    text: {
      const first = Object.keys(card.refused).map(Number).sort((a, b) => a - b)[0]
      return first === undefined ? "" : String(card.refused[first])
    }
    color: card.foreground
    muted: true
    wrapMode: Text.Wrap
    maximumLineCount: 2
  }
  Label {
    visible: card.problem !== ""
    text: card.problem
    color: Commons.Color.urgent
    wrapMode: Text.Wrap
    maximumLineCount: 3
  }

  // Signed-in options would be used for every link of the batch: ask first.
  Label {
    visible: card.signedIn
    text: card.catalog.t("batch.authWarning")
    color: card.foreground
    wrapMode: Text.Wrap
  }
  Chip {
    visible: card.signedIn
    selected: card.allowAuth
    text: card.catalog.t("batch.authConfirm")
    onClicked: card.allowAuth = !card.allowAuth
  }

  RowLayout {
    Layout.fillWidth: true
    spacing: Style.space(8)
    Label {
      text: card.freeBytes === null || card.freeBytes === undefined ? ""
        : card.catalog.t("batch.free").arg(card.amount(card.freeBytes))
      color: card.foreground
      muted: true
    }
    Chip {
      visible: card.duplicates || card.duplicateCount > 0
      selected: card.duplicates
      text: card.catalog.t("batch.duplicates")
      onClicked: card.duplicates = !card.duplicates
    }
    TextField {
      id: minimum
      Layout.preferredWidth: Style.space(150)
      foreground: card.foreground
      font.pixelSize: Style.font.caption
      placeholderText: card.catalog.t("batch.minimum")
      maximumLength: 7
      validator: IntValidator { bottom: 0; top: 9999999 }
      Accessible.name: placeholderText
    }
  }
  Label {
    visible: !card.fromFile
    text: card.catalog.t("batch.hint")
    color: card.foreground
    muted: true
    wrapMode: Text.Wrap
  }
}
