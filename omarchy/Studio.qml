pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import QtQuick.Dialogs as Dialogs
import Quickshell.Io
import qs.Commons
import qs.Ui

ColumnLayout {
  id: root
  required property var catalog
  signal failure(string message)
  property string sourcePath: ""
  readonly property bool choosing: chooser.visible
  property string pendingOpen: ""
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
  spacing: Style.space(7)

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
  function openFile(path, confirmed) {
    if (!path) return
    if (worker.running) { fail(t("Wait")); return }
    if (dirty && !confirmed) { pendingOpen = path; return }
    pendingOpen = ""
    const isCaption = /\.(srt|vtt)$/i.test(path)
    if (dirty && confirmed) {
      rows = []
      dirty = false
      loaded = ""
    }
    mode = isCaption ? "editor" : /\.(mp3|m4a|opus|wav|aac|flac|ogg|oga|aif|aiff|alac)$/i.test(path)
      ? "normalize" : "speech"
    sourcePath = path
    input.text = path
    output.clear()
    if (isCaption) run(true)
  }
  onModeChanged: {
    format.value = mode === "normalize" ? "opus" : mode === "embed" ? "mkv" : "srt"
    output.clear()
    problem = ""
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
        if (root.cancelled) { root.problem = root.catalog.t("cancelled"); return }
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

  component FileRow: RowLayout {
    id: fileRow
    property alias text: entry.text
    property alias hint: entry.placeholderText
    Layout.fillWidth: true
    TextField {
      id: entry
      Layout.fillWidth: true
      Layout.minimumWidth: 0
      maximumLength: 4096
    }
    Action {
      text: root.t("Browse")
      onClicked: { chooser.field = entry; chooser.open() }
    }
  }

  RowLayout {
    visible: !!root.pendingOpen
    Layout.fillWidth: true
    Label { text: root.pendingOpen; elide: Text.ElideMiddle }
    Action { text: root.t("Dirty"); onClicked: root.openFile(root.pendingOpen, true) }
    Action { text: root.catalog.t("cancel"); onClicked: root.pendingOpen = "" }
  }

  ColumnLayout {
    Layout.fillWidth: true
    enabled: !worker.running && !root.pendingOpen
    spacing: Style.space(7)
    RowLayout {
      Layout.fillWidth: true
      Dropdown {
        Layout.fillWidth: true
        value: root.mode
        options: ["editor","speech","embed","normalize"].map((m,i) =>
          ({value:m, label:root.t(["Editor","Voice","Mux","Audio"][i])}))
        onChanged: value => root.mode = value
      }
      Dropdown {
        id: format
        Layout.fillWidth: true
        options: root.editing ? ["srt","vtt","txt"] : root.speech ? ["srt"] :
          root.normalization ? ["opus","mp3","m4a","flac","wav"] : ["mkv","mp4"]
        value: "srt"
        onChanged: value => { format.value = value; output.clear() }
      }
    }
    Label {
      text: root.t(root.editing ? "EditorHint" : root.speech ? "VoiceHint" : root.normalization ? "AudioHint" : "MuxHint")
      wrapMode: Text.Wrap
      opacity: 0.8
    }
    FileRow {
      id: input
      hint: root.t(root.editing ? "Sub" : "Local")
      onTextChanged: { output.clear(); root.copyNumber = 1; root.saved = ""; root.discarding = false }
    }
    FileRow { id: subtitle; visible: root.mode === "embed"; hint: root.t("Sub") }
    FileRow { id: modelFile; visible: root.speech; hint: root.t("Model") }
    RowLayout {
      visible: root.speech
      Layout.fillWidth: true
      TextField { id: language; Layout.fillWidth: true; placeholderText: root.t("Lang"); maximumLength: 4 }
      Action { text: root.t("Translation"); selected: root.translate; onClicked: root.translate = !root.translate }
    }
    Label { visible: root.speech && root.translate; text: root.t("TranslateHint"); wrapMode: Text.Wrap }
    RowLayout {
      visible: root.normalization
      Layout.fillWidth: true
      Label { text: root.t("Target") }
      TextField {
        id: target
        Layout.preferredWidth: Style.space(82)
        validator: IntValidator { bottom: -35; top: -5 }
        placeholderText: "-16"
      }
    }
    RowLayout {
      visible: root.editing
      Layout.fillWidth: true
      Action {
        text: root.t(root.discarding ? "Dirty" : "Load")
        enabled: !!input.text.trim()
        onClicked: root.run(true)
      }
      TextField {
        id: search
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        maximumLength: 256
        placeholderText: root.t("Search")
        enabled: root.hasCue
        onAccepted: root.seek(1)
        onTextEdited: if (root.commit() && root.hits.length) root.show(root.hits[0])
      }
      Label {
        visible: root.hasCue
        Layout.fillWidth: false
        text: root.hits.length ? root.t("Index").arg(Math.max(0, root.hits.indexOf(root.index) + 1)).arg(root.hits.length) : root.t("NoMatches")
      }
      Action { text: "‹"; enabled: !!root.hits.length; onClicked: root.seek(-1) }
      Action { text: "›"; enabled: !!root.hits.length; onClicked: root.seek(1) }
    }
    ColumnLayout {
      visible: root.hasCue
      Layout.fillWidth: true
      spacing: Style.space(6)
      RowLayout {
        Layout.fillWidth: true
        TextField {
          id: start
          Layout.fillWidth: true
          Layout.minimumWidth: 0
          placeholderText: root.t("Start")
          maximumLength: 12
          onTextEdited: root.dirty = true
        }
        Label { Layout.fillWidth: false; text: "→" }
        TextField {
          id: end
          Layout.fillWidth: true
          Layout.minimumWidth: 0
          placeholderText: root.t("End")
          maximumLength: 12
          onTextEdited: root.dirty = true
        }
        Action { text: root.t("Add"); onClicked: root.insertCue() }
        Action { text: root.t("Delete"); enabled: root.rows.length > 1; onClicked: root.removeCue() }
      }
      TextField {
        id: line
        Layout.fillWidth: true
        maximumLength: 2000
        placeholderText: root.t("Captions")
        onTextEdited: root.dirty = true
        onAccepted: root.seek(1)
      }
      Label {
        text: root.t("Preview") + "  ·  " + root.clock(root.parse(start.text) + root.offset) + " – "
              + root.clock(root.parse(end.text) + root.offset) + (root.dirty ? "  ·  " + root.t("Changed") : "")
        opacity: 0.8
      }
      Label {
        text: line.text
        horizontalAlignment: Text.AlignHCenter
        font.bold: true
        wrapMode: Text.Wrap
        maximumLineCount: 4
      }
      RowLayout {
        Layout.fillWidth: true
        TextField {
          id: shift
          Layout.fillWidth: true
          Layout.minimumWidth: 0
          placeholderText: root.t("Offset")
          validator: IntValidator { bottom: -86400000; top: 86400000 }
        }
        Action { text: root.t("Repeat"); selected: root.clean; onClicked: root.clean = !root.clean }
        Action {
          visible: format.value === "txt"
          text: root.t("Times")
          selected: root.timestamps
          onClicked: root.timestamps = !root.timestamps
        }
      }
      Label { text: root.t("TextExport"); wrapMode: Text.Wrap; opacity: 0.8 }
    }
    RowLayout {
      Layout.fillWidth: true
      visible: !root.editing || root.hasCue
      TextField {
        id: output
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        maximumLength: 4096
        placeholderText: root.fileName() || root.t("Output")
      }
      Action {
        active: enabled
        enabled: !!input.text.trim() && (!root.editing || root.loaded === input.text.trim()) &&
          (!root.speech || !!modelFile.text.trim()) && (root.mode !== "embed" || !!subtitle.text.trim())
        text: root.t(root.editing ? "Save" : root.speech ? "Transcribe" : root.normalization ? "Audio" : "Mux")
        onClicked: root.run(false)
      }
    }
  }
  Action {
    visible: worker.running && !root.editing
    text: root.catalog.t("cancel")
    enabled: !root.cancelled
    onClicked: { root.cancelled = true; worker.signal(15) }
  }
  Label {
    visible: worker.running || !!root.problem || !!root.saved
    text: worker.running ? root.t("Wait") : root.problem || root.t("Saved").arg(root.saved)
    wrapMode: Text.Wrap
  }
}
