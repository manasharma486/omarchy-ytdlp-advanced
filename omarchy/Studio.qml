pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import QtQuick.Dialogs as Dialogs
import Qt.labs.folderlistmodel
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// The Studio page: one local file, four things to do with it. The panel draws
// the sub-header; a finished download's menu opens its file here through
// openFile(path, mode).
ColumnLayout {
  id: root
  required property var catalog
  signal failure(string message)
  property string sourcePath: ""
  readonly property bool choosing: chooser.visible
  property string pendingOpen: ""
  property string pendingMode: ""
  property string settledMode: "editor"
  // What the page says under the form; failures go to the panel's notice.
  property string note: ""
  readonly property string home: Quickshell.env("HOME") || ""
  readonly property color fg: Commons.Color.popups.text
  readonly property bool busy: worker.running
  readonly property bool filtering: search.text.trim() !== ""
  property string requestedSource: ""
  property int copyNumber: 1
  property string mode: "editor"
  property var rows: []
  property int index: 0
  property bool dirty: false
  property bool discarding: false
  property bool clean: false
  property bool timestamps: false
  property bool translate: false
  property string saved: ""
  property string problem: ""
  property string loaded: ""
  property string payload: ""
  property bool cancelled: false
  readonly property bool editing: mode === "editor"
  readonly property bool speech: mode === "speech"
  readonly property bool normalization: mode === "normalize"
  readonly property bool hasCue: editing && rows.length > 0
  readonly property int offset: Number(shift.text || "0")
  readonly property var hits: {
    const term = search.text.trim().toLowerCase()
    let list = []
    for (let i = 0; i < rows.length; i++)
      if (!term || rows[i][2].toLowerCase().includes(term)) list.push(i)
    return list
  }
  spacing: Style.space(10)

  function t(key) { return catalog.t("studio" + key) }
  function fail(message) { problem = message; failure(message) }
  function fileName() {
    const base = input.text.trim().replace(/\.[^/.]+$/, "")
    if (!base) return ""
    const suffix = mode === "editor" ? ".edited" : mode === "speech" ? ".speech"
      : mode === "normalize" ? ".normalized" : ".captioned"
    return base + suffix + (copyNumber > 1 ? "." + copyNumber : "") + "." + format.value
  }
  function clock(ms) {
    const n = Math.max(0, ms)
    return [Math.floor(n / 3600000), Math.floor(n / 60000) % 60, Math.floor(n / 1000) % 60]
      .map(v => String(v).padStart(2, "0")).join(":") + "." + String(n % 1000).padStart(3, "0")
  }
  function parse(text) {
    const v = /^(\d\d):([0-5]\d):([0-5]\d)[.,](\d{3})$/.exec(text)
    return v ? (((Number(v[1]) * 60 + Number(v[2])) * 60 + Number(v[3])) * 1000 + Number(v[4])) : -1
  }
  function show(i) {
    index = i
    const row = rows[i]
    if (!row) return
    start.text = clock(row[0])
    end.text = clock(row[1])
    line.text = row[2]
  }
  function commit() {
    if (!rows.length) return true
    const a = parse(start.text), b = parse(end.text)
    if (a < 0 || b <= a || !line.text.trim()) { fail(t("BadTime")); return false }
    const row = rows[index]
    if (a !== row[0] || b !== row[1] || line.text !== row[2]) {
      const copy = rows.slice()
      copy[index] = [a, b, line.text.trim()]
      rows = copy
      dirty = true
    }
    return true
  }
  function seek(direction) {
    if (!commit() || !hits.length) return
    const i = hits.indexOf(index)
    show(hits[i < 0 ? 0 : (i + direction + hits.length) % hits.length])
  }
  function insertCue() {
    if (!commit()) return
    if (rows.length >= 20000) { fail(t("Limit")); return }
    const a = rows[index][1]
    const copy = rows.slice()
    copy.splice(index + 1, 0, [a, a + 2000, ""])
    rows = copy
    dirty = true
    show(index + 1)
    line.forceActiveFocus()
  }
  function removeCue() {
    const copy = rows.slice()
    copy.splice(index, 1)
    rows = copy
    dirty = true
    show(Math.min(index, rows.length - 1))
  }
  function run(load) {
    if (worker.running) return
    if (load && dirty && !discarding) { discarding = true; return }
    if (mode === "editor" && !load && !commit()) return
    saved = ""
    problem = ""
    note = ""
    discarding = false
    const request = {mode: load ? "load" : editing ? "save" : mode, source: input.text.trim()}
    requestedSource = request.source
    if (!load) request.output = output.text.trim() || fileName()
    if (editing && !load) Object.assign(request, {rows, offset, clean, timestamps})
    if (speech) Object.assign(request, {model: modelFile.text, language: language.text.trim(), translate})
    if (normalization) request.target = Number(target.text || "-16")
    if (mode === "embed") request.subtitles = subtitle.text
    cancelled = false
    payload = JSON.stringify(request) + "\n"
    worker.running = true
  }
  // `wanted` is the mode a download's menu asked for ("editor" | "speech" |
  // "embed" | "normalize"); without it the file type decides.
  function openFile(path, wanted, confirmed) {
    if (!path) return
    if (worker.running) { fail(t("Wait")); return }
    // Shown the short way; studio.py expands it again.
    if (home && path.startsWith(home + "/")) path = "~" + path.slice(home.length)
    const want = ["editor", "speech", "embed", "normalize"].includes(wanted) ? wanted : ""
    if (dirty && confirmed !== true) { pendingOpen = path; pendingMode = want; return }
    const asked = want || pendingMode
    pendingOpen = ""
    pendingMode = ""
    const isCaption = /\.(srt|vtt)$/i.test(path)
    // The cues of the file that was open do not belong to this one.
    rows = []
    dirty = false
    discarding = false
    loaded = ""
    mode = asked || (isCaption ? "editor" : /\.(mp3|m4a|opus|wav|aac|flac|ogg|oga|aif|aiff|alac)$/i.test(path)
      ? "normalize" : "speech")
    sourcePath = path
    input.text = path
    output.clear()
    if (isCaption && mode === "editor") run(true)
  }
  function fileUrl(path) { return "file://" + path.split("/").map(encodeURIComponent).join("/") }
  onModeChanged: {
    // The chips are disabled while the guard asks, so a change now comes from
    // whoever opened the file: it is the mode meant for that file, and the
    // edits being asked about stay on screen.
    if (pendingOpen) {
      if (mode !== settledMode) { pendingMode = mode; mode = settledMode }
      return
    }
    settledMode = mode
    format.value = mode === "normalize" ? "opus" : mode === "embed" ? "mkv" : "srt"
    output.clear()
    problem = ""
    note = ""
    saved = ""
    discarding = false
    if (mode === "editor" && loaded) input.text = loaded
    else if (mode !== "editor" && !input.text) input.text = sourcePath
  }
  onSourcePathChanged: if (!dirty && !worker.running) input.text = sourcePath
  Process {
    id: worker
    command: ["python3", decodeURIComponent(String(Qt.resolvedUrl("../studio.py")).replace(/^file:\/\//, ""))]
    stdinEnabled: true
    onStarted: {
      worker.write(root.payload)
      root.payload = ""
    }
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: {
        if (root.cancelled) { root.problem = root.note = root.catalog.t("cancelled"); return }
        let data
        try { data = JSON.parse(text) } catch (e) { root.fail(root.t("Invalid")); return }
        if (data.error) { root.fail(data.error); return }
        if (Array.isArray(data.rows) && data.rows.length) {
          if (root.requestedSource !== input.text.trim()) return
          root.rows = data.rows
          root.loaded = root.requestedSource
          root.dirty = false
          search.clear()
          root.show(0)
        } else if (data.path) {
          root.saved = data.path
          root.copyNumber++
          output.clear()
          if (root.editing && format.value !== "txt") root.dirty = false
        } else root.fail(root.t("Invalid"))
      }
    }
  }
  Dialogs.FileDialog {
    id: chooser
    property var field
    onAccepted: {
      const url = String(selectedFile)
      if (url.startsWith("file:///")) field.text = decodeURIComponent(url.slice(7))
    }
  }

  component Input: TextField {
    Layout.fillWidth: true
    Layout.minimumWidth: 0
    foreground: root.fg
  }

  // A muted caption above one control.
  component Field: ColumnLayout {
    property alias label: caption.text
    Layout.fillWidth: true
    spacing: Style.space(4)
    Label { id: caption; muted: true }
  }

  // A path field that completes file and folder names from the folder being
  // typed, with a button for the file chooser. Tab fills in as far as the
  // candidates agree; Enter and Escape put the list away.
  component PathField: ColumnLayout {
    id: pathField
    property alias text: entry.text
    property alias hint: entry.placeholderText
    property string icon: "\u{F0224}"
    property int shownCount: 6
    // The list is offered from the first keystroke or focus until a path is taken.
    property bool suggesting: false
    signal entered()

    readonly property string expanded: {
      const typed = entry.text
      return typed === "~" ? root.home + "/" : typed.startsWith("~/") ? root.home + typed.slice(1) : typed
    }
    readonly property int cut: expanded.lastIndexOf("/")
    readonly property string folder: expanded.startsWith("/") ? expanded.slice(0, cut + 1) : ""
    readonly property string stem: expanded.slice(cut + 1)
    readonly property var matches: {
      const model = lister.item
      const found = []
      if (!model || model.status !== FolderListModel.Ready) return found
      const count = Math.min(model.count, 5000)
      for (let k = 0; k < count && found.length < 256; k++) {
        const name = String(model.get(k, "fileName"))
        if (name.startsWith(pathField.stem))
          found.push(pathField.folder + name + (model.get(k, "fileIsDir") ? "/" : ""))
      }
      return found.length === 1 && found[0] === pathField.expanded ? [] : found
    }
    readonly property string common: {
      if (!matches.length || matches.length >= 256) return ""
      let prefix = matches[0]
      for (const path of matches) while (!path.startsWith(prefix)) prefix = prefix.slice(0, -1)
      return prefix
    }
    readonly property bool listVisible: suggesting && matches.length > 0

    function take(path) {
      entry.text = path
      entry.cursorPosition = path.length
    }
    function choose(path) {
      take(path)
      entry.forceActiveFocus()
      if (path.endsWith("/")) { suggesting = true; return }
      suggesting = false
      entered()
    }

    Layout.fillWidth: true
    spacing: Style.space(4)

    Loader {
      id: lister
      active: pathField.suggesting && pathField.folder !== ""
      sourceComponent: FolderListModel {
        folder: root.fileUrl(pathField.folder)
        showDirsFirst: true
        showDotAndDotDot: false
        showHidden: pathField.stem.startsWith(".")
        showOnlyReadable: true
      }
    }

    Input {
      id: entry
      maximumLength: 4096
      horizontalPadding: Style.space(30)
      onTextEdited: pathField.suggesting = true
      onActiveFocusChanged: pathField.suggesting = activeFocus
      Keys.onPressed: function(event) {
        if (event.key === Qt.Key_Tab && pathField.listVisible) {
          if (pathField.common && pathField.common !== pathField.expanded) pathField.take(pathField.common)
          event.accepted = true
        } else if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter) {
          pathField.suggesting = false
          pathField.entered()
          event.accepted = true
        } else if (event.key === Qt.Key_Escape && pathField.listVisible) {
          // Only the list closes; the next Escape leaves the page.
          pathField.suggesting = false
          event.accepted = true
        }
      }

      Label {
        anchors.left: parent.left
        anchors.leftMargin: Style.space(9)
        anchors.verticalCenter: parent.verticalCenter
        text: pathField.icon
        muted: true
        font.pixelSize: Style.font.body
        elide: Text.ElideNone
      }
      IconAction {
        anchors.right: parent.right
        anchors.rightMargin: Style.space(3)
        anchors.verticalCenter: parent.verticalCenter
        iconText: "\u{F0DCF}"
        fontSize: Style.font.body
        tooltipText: root.t("Browse")
        onClicked: { chooser.field = entry; chooser.open() }
      }
    }

    Repeater {
      model: pathField.listVisible ? pathField.matches.slice(0, pathField.shownCount) : []
      delegate: CursorSurface {
        id: suggestion
        required property string modelData
        Layout.fillWidth: true
        implicitHeight: suggestionText.implicitHeight + Style.space(6)
        foreground: root.fg
        Accessible.role: Accessible.ListItem
        Accessible.name: modelData
        Label {
          id: suggestionText
          anchors.left: parent.left
          anchors.right: parent.right
          anchors.verticalCenter: parent.verticalCenter
          anchors.leftMargin: Style.space(10)
          anchors.rightMargin: Style.space(10)
          text: suggestion.modelData
          muted: true
          elide: Text.ElideLeft
        }
        MouseArea {
          anchors.fill: parent
          hoverEnabled: true
          cursorShape: Qt.PointingHandCursor
          onContainsMouseChanged: suggestion.hasCursor = containsMouse
          onClicked: pathField.choose(suggestion.modelData)
        }
      }
    }
    Label {
      visible: pathField.listVisible && pathField.matches.length > pathField.shownCount
      Layout.leftMargin: Style.space(10)
      text: root.t("MoreFiles")
      muted: true
    }
  }

  // Opening another file would drop the edits: ask first.
  Card {
    visible: !!root.pendingOpen
    Label { text: root.t("Dirty"); font.pixelSize: Style.font.body; font.bold: true }
    Label { text: root.pendingOpen; muted: true; elide: Text.ElideMiddle }
    RowLayout {
      Layout.fillWidth: true
      spacing: Style.space(6)
      Item { Layout.fillWidth: true }
      Action {
        text: root.t("Keep")
        onClicked: { root.pendingOpen = ""; root.pendingMode = "" }
      }
      Action { destructive: true; text: root.t("Discard"); onClicked: root.openFile(root.pendingOpen, root.pendingMode, true) }
    }
  }

  ColumnLayout {
    Layout.fillWidth: true
    enabled: !worker.running && !root.pendingOpen
    spacing: Style.space(10)

    PathField {
      id: input
      hint: root.t(root.editing ? "Sub" : "Local")
      onTextChanged: { output.clear(); root.copyNumber = 1; root.saved = ""; root.discarding = false }
      onEntered: if (root.editing && /\.(srt|vtt)$/i.test(text.trim()) && root.loaded !== text.trim()) root.run(true)
    }

    Flow {
      Layout.fillWidth: true
      spacing: Style.space(6)
      Repeater {
        model: [["editor", "Editor"], ["speech", "Voice"], ["embed", "Mux"], ["normalize", "Audio"]]
        delegate: Chip {
          required property var modelData
          text: root.t(modelData[1])
          selected: root.mode === modelData[0]
          onClicked: root.mode = modelData[0]
        }
      }
    }

    Card {
      // Subtitles: nothing loaded yet, or another file typed.
      RowLayout {
        visible: root.editing && (!root.hasCue || root.loaded !== input.text.trim())
        Layout.fillWidth: true
        spacing: Style.space(10)
        Label {
          text: root.hasCue ? "" : root.t("EditorHint")
          muted: true
          wrapMode: Text.Wrap
          maximumLineCount: 3
        }
        Action {
          text: root.t(root.discarding ? "Dirty" : "Load")
          destructive: root.discarding
          enabled: !!input.text.trim()
          onClicked: root.run(true)
        }
      }

      RowLayout {
        visible: root.hasCue
        Layout.fillWidth: true
        spacing: Style.space(6)
        Label {
          Layout.fillWidth: false
          muted: true
          text: !root.hits.length ? root.t("NoMatches")
            : root.filtering ? root.t("Match").arg(Commons.I18n.formatNumber(Math.max(0, root.hits.indexOf(root.index)) + 1))
                                              .arg(Commons.I18n.formatNumber(root.hits.length))
            : root.t("Cue").arg(Commons.I18n.formatNumber(root.index + 1)).arg(Commons.I18n.formatNumber(root.rows.length))
        }
        // Unsaved edits show as the way to take them back; the tag is for
        // when another path has been typed over them.
        Badge { visible: root.dirty && root.loaded !== input.text.trim(); text: root.t("Changed"); tone: "accent" }
        Action {
          visible: root.dirty && root.loaded === input.text.trim()
          destructive: root.discarding
          text: root.t(root.discarding ? "Dirty" : "Revert")
          onClicked: root.run(true)
        }
        Item { Layout.fillWidth: true }
        Input {
          id: search
          Layout.minimumWidth: Style.space(70)
          Layout.maximumWidth: Style.space(160)
          Layout.preferredWidth: Style.space(160)
          maximumLength: 256
          font.pixelSize: Style.font.caption
          verticalPadding: Style.space(4)
          placeholderText: root.t("Search")
          visible: !root.discarding
          enabled: root.hasCue
          onAccepted: root.seek(1)
          onTextEdited: if (root.commit() && root.hits.length) root.show(root.hits[0])
        }
        IconAction {
          iconText: Commons.I18n.rightToLeft ? "\u{F0142}" : "\u{F0141}"
          tooltipText: root.t("Previous")
          enabled: !!root.hits.length
          onClicked: root.seek(-1)
        }
        IconAction {
          iconText: Commons.I18n.rightToLeft ? "\u{F0141}" : "\u{F0142}"
          tooltipText: root.t("Next")
          enabled: !!root.hits.length
          onClicked: root.seek(1)
        }
      }
      RowLayout {
        visible: root.hasCue
        Layout.fillWidth: true
        spacing: Style.space(8)
        Field {
          label: root.t("Start")
          Input { id: start; maximumLength: 12; onTextEdited: root.dirty = true }
        }
        Field {
          label: root.t("End")
          Input { id: end; maximumLength: 12; onTextEdited: root.dirty = true }
        }
      }
      Field {
        visible: root.hasCue
        label: root.t("Text")
        Input {
          id: line
          maximumLength: 2000
          onTextEdited: root.dirty = true
          onAccepted: root.seek(1)
        }
      }
      RowLayout {
        visible: root.hasCue
        Layout.fillWidth: true
        spacing: Style.space(6)
        Action { Layout.alignment: Qt.AlignBottom; text: root.t("Add"); onClicked: root.insertCue() }
        Action {
          Layout.alignment: Qt.AlignBottom
          destructive: true
          text: root.t("Delete")
          enabled: root.rows.length > 1
          onClicked: root.removeCue()
        }
        Item { Layout.fillWidth: true }
        Field {
          Layout.fillWidth: false
          Layout.preferredWidth: Style.space(160)
          label: root.t("Offset")
          Input {
            id: shift
            placeholderText: "0"
            validator: IntValidator { bottom: -86400000; top: 86400000 }
          }
        }
      }
      Label {
        visible: root.hasCue && root.offset !== 0 && root.parse(start.text) >= 0 && root.parse(end.text) >= 0
        text: root.t("Shifted").arg(root.clock(root.parse(start.text) + root.offset))
                                .arg(root.clock(root.parse(end.text) + root.offset))
        muted: true
      }
      Flow {
        visible: root.hasCue
        Layout.fillWidth: true
        spacing: Style.space(6)
        Chip { text: root.t("Repeat"); selected: root.clean; onClicked: root.clean = !root.clean }
        Chip {
          visible: format.value === "txt"
          text: root.t("Times")
          selected: root.timestamps
          onClicked: root.timestamps = !root.timestamps
        }
      }
      Label {
        visible: root.hasCue && root.filtering
        text: root.t("TextExport")
        muted: true
        wrapMode: Text.Wrap
      }

      // Transcribe, Embed, Normalize audio
      Label {
        visible: !root.editing
        text: root.t(root.speech ? "VoiceHint" : root.normalization ? "AudioHint" : "MuxHint")
        muted: true
        wrapMode: Text.Wrap
      }
      Field {
        visible: root.mode === "embed"
        label: root.t("Sub")
        PathField { id: subtitle; icon: "\u{F09EE}" }
      }
      Field {
        visible: root.speech
        label: root.t("Model")
        PathField { id: modelFile }
      }
      RowLayout {
        visible: root.speech
        Layout.fillWidth: true
        spacing: Style.space(8)
        Field {
          label: root.t("Lang")
          Input { id: language; maximumLength: 4 }
        }
        Chip {
          Layout.alignment: Qt.AlignBottom
          text: root.t("Translation")
          selected: root.translate
          onClicked: root.translate = !root.translate
        }
      }
      Label {
        visible: root.speech && root.translate
        text: root.t("TranslateHint")
        muted: true
        wrapMode: Text.Wrap
      }
      Field {
        visible: root.normalization
        label: root.t("Target")
        Input {
          id: target
          Layout.fillWidth: false
          Layout.preferredWidth: Style.space(82)
          validator: IntValidator { bottom: -35; top: -5 }
          placeholderText: "-16"
        }
      }

      Field {
        visible: !root.editing || root.hasCue
        label: root.t("Output")
        Input {
          id: output
          maximumLength: 4096
          placeholderText: root.fileName()
        }
      }
    }

    RowLayout {
      Layout.fillWidth: true
      spacing: Style.space(8)
      Action {
        primary: true
        enabled: !!input.text.trim() && (!root.editing || (root.hasCue && root.loaded === input.text.trim())) &&
          (!root.speech || !!modelFile.text.trim()) && (root.mode !== "embed" || !!subtitle.text.trim())
        text: root.t(root.editing ? "Save" : root.speech ? "Transcribe" : root.normalization ? "Normalize" : "Mux")
        onClicked: root.run(false)
      }
      Dropdown {
        id: format
        Layout.preferredWidth: Style.space(92)
        options: (root.editing ? ["srt","vtt","txt"] : root.speech ? ["srt"] :
          root.normalization ? ["opus","mp3","m4a","flac","wav"] : ["mkv","mp4"])
          .map(name => ({value: name, label: name.toUpperCase()}))
        value: "srt"
        onChanged: value => { format.value = value; output.clear() }
      }
      Label {
        text: root.t("Kept")
        muted: true
        horizontalAlignment: Text.AlignRight
      }
    }
  }

  // Transcribing and re-encoding take a while and report no percentage.
  Rectangle {
    id: track
    visible: worker.running
    Layout.fillWidth: true
    implicitHeight: Style.space(3)
    radius: height / 2
    color: Qt.alpha(root.fg, 0.15)
    clip: true
    Rectangle {
      id: runner
      width: parent.width * 0.3
      height: parent.height
      radius: height / 2
      color: Commons.Color.accent
      NumberAnimation on x {
        running: track.visible && Style.duration(1400) > 0
        from: -runner.width
        to: track.width
        duration: Style.duration(1400)
        loops: Animation.Infinite
      }
    }
  }
  RowLayout {
    visible: worker.running || !!root.note || !!root.saved
    Layout.fillWidth: true
    spacing: Style.space(8)
    Label {
      text: worker.running ? root.t("Wait") : root.note || root.t("Saved").arg(root.saved)
      muted: worker.running || !!root.note
      wrapMode: Text.Wrap
      maximumLineCount: 4
      elide: Text.ElideMiddle
    }
    Action {
      visible: worker.running && !root.editing
      text: root.catalog.t("cancel")
      enabled: !root.cancelled
      onClicked: { root.cancelled = true; worker.signal(15) }
    }
  }
}
