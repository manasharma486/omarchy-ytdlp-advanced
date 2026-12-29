pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// Settings → Health: the engine in use, the programs the downloader relies
// on, and what is missing. Quiet and collapsed while everything is there; a
// warning border and "n things need attention" otherwise.
//
// Processes, all local unless a button says otherwise:
//   engine.py status   once when the panel first opens (`active`), for the header dot
//   toolbox.py doctor  each time the Settings page is shown (`shown`)
//   transfer.py status with it: is YouTube Music search (python-ytmusicapi) there
//   extras.py timer status   with it: is the background timer on (read only)
//   extras.py timer install / remove   only from their buttons, next to "Auto-update"
//   engine.py check / install / rollback / auto   only from their buttons (network)
//   toolbox.py plan    "Install" on a missing item: asks pacman what would be installed
//   toolbox.py install only from the plan's own button, see run()
Section {
  id: health

  required property var catalog
  required property var options
  // True once the panel is open.
  property bool active: false
  // True while the Settings page is showing.
  property bool shown: false

  // Reply of `engine.py status`: {channel: {installed, version, auto, rollback}}.
  property var engines: ({})
  // {ffmpeg, ffprobe, aria2c, node, deno}: path or null. Null until read.
  property var dependencies: null
  // Reply of `toolbox.py doctor`: engines, dependencies, packages: [{program, package, found}].
  property var report: null
  // Reply of `toolbox.py plan`: {package, packages, command}. Only this is ever installed.
  property var plan: null
  // Whether python-ytmusicapi can be imported; null until read.
  property var musicSearch: null
  // Reply of `extras.py timer status | install | remove`: {installed, active, status}.
  // Null until read. The timer runs the engine auto-update and the scheduled downloads.
  property var service: null
  // Reply of `engine.py check` for `channel`.
  property var check: null
  // The engine picked in "Change engine"; follows the one in use until chosen.
  property string channel: selectable.includes(channelInUse) ? channelInUse : "system"
  property bool changing: false
  // The user opened or closed the section: do not open it again by itself.
  property bool touched: false

  readonly property var selectable: ["system", "stable", "nightly", "master"]
  readonly property string channelInUse: options.engine || "system"
  readonly property bool managed: channel !== "system"
  readonly property var info: engines[channel] || null
  readonly property bool busy: helper.running || engine.running
  readonly property bool timerOn: !!service?.installed && !!service?.active

  // One entry per program group whose state is known.
  readonly property var programs: {
    const packages = report?.packages || null
    const known = dependencies
    const has = name => {
      const entry = packages ? packages.find(item => item.program === name) : null
      if (entry) return !!entry.found
      return known && name in known ? !!known[name] : null
    }
    const list = []
    const add = (found, name, text, packageName, required) => {
      if (found !== null) list.push({found: found, name: name, text: text, packageName: packageName, required: !!required})
    }
    const absent = name => catalog.t("health.notInstalled").arg(name)
    const ffmpeg = has("ffmpeg"), ffprobe = has("ffprobe")
    add(ffmpeg === null || ffprobe === null ? null : ffmpeg && ffprobe, "FFmpeg", absent("FFmpeg"), "ffmpeg", true)
    // One JavaScript runtime is enough. The other one is still listed with its
    // own Install, but as `spare`: it is not counted as needing attention. With
    // neither, the Deno line carries the warning.
    const deno = has("deno"), node = has("node")
    if (deno !== null && node !== null) {
      const other = (name, used) => catalog.t("health.spareRuntime").arg(name).arg(used)
      add(deno, "Deno", node ? other("Deno", "Node.js") : catalog.t("health.noRuntime"), "deno")
      add(node, "Node.js", deno ? other("Node.js", "Deno") : absent("Node.js"), "nodejs")
      list[list.length - 2].spare = !deno && node
      list[list.length - 1].spare = !node
    }
    add(has("aria2c"), "aria2", absent("aria2"), "aria2")
    // Only the doctor reports these two; it names them by package.
    const packaged = name => {
      const entry = packages ? packages.find(item => item.package === name) : null
      return entry ? !!entry.found : null
    }
    add(packaged("whisper-cpp"), "whisper.cpp", absent("whisper.cpp"), "whisper-cpp")
    add(packaged("wl-clipboard"), "wl-clipboard", absent("wl-clipboard"), "wl-clipboard")
    add(musicSearch, catalog.t("health.music"), catalog.t("health.noMusic"), "python-ytmusicapi")
    return list
  }
  readonly property var present: programs.filter(item => item.found)
  readonly property var missing: programs.filter(item => !item.found)
  readonly property bool engineKnown: engines[channelInUse] !== undefined
  readonly property bool engineMissing: engines[channelInUse]?.installed === false
  readonly property bool programMissing: programs.some(item => item.required && !item.found)
  // The header dot: only what stops downloads from working.
  readonly property bool needsAttention: engineMissing || programMissing
  // The section's own summary also counts optional programs.
  readonly property int issues: missing.filter(item => !item.spare).length + (engineMissing ? 1 : 0)

  signal failure(string message)
  // The user picked another engine for downloads: option key and value.
  signal optionChanged(string key, var value)

  function channelName(name) {
    return ["system", "pinned", "custom"].includes(name) ? catalog.t("advanced." + name) : name
  }

  // Opens the section on what the header dot is about.
  function showAttention() {
    expanded = true
    if (engineMissing) changing = true
  }

  // Reads everything the section shows. Local only.
  function scan() {
    run("doctor")
    if (!music.running) {
      music.reply = ""
      music.stdinEnabled = true
      music.running = true
    }
    if (!background.active) background.run(["timer", "status"])
  }

  // "doctor" and "plan" only read. "install" is the one call that changes the
  // system: it installs exactly the package of the plan that is on screen, and
  // the backend builds the command and asks for authorization itself.
  function run(action, packageName) {
    if (helper.running) return
    const payload = {action: action}
    if (action === "plan") {
      plan = null
      payload.package = packageName
    }
    if (action === "install") {
      if (!plan) return
      payload.package = plan.package
      plan = null
    }
    helper.payload = JSON.stringify(payload)
    helper.operation = action
    helper.stdinEnabled = true
    helper.running = true
  }

  onActiveChanged: if (active && !engineKnown && !engine.running) engine.run(["status"])
  onShownChanged: {
    if (shown) scan()
    if (shown && issues > 0 && !touched) expanded = true
    if (!shown) {
      plan = null
      changing = false
    }
  }
  onIssuesChanged: if (issues > 0 && shown && !touched) expanded = true
  onToggled: opened => {
    touched = true
    if (!opened) plan = null
  }

  Process {
    id: helper
    property string payload
    property string operation
    command: ["python3", decodeURIComponent(String(Qt.resolvedUrl("../toolbox.py")).replace(/^file:\/\//, ""))]
    onStarted: { write(payload); payload = ""; stdinEnabled = false }
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: {
        let data
        try { data = JSON.parse(text) }
        catch (e) { health.failure(health.catalog.t("tools.invalid")); return }
        if (data.error) { health.failure(data.error); return }
        if (helper.operation === "plan") {
          // A plan that arrives after the page was left is dropped, not kept for later.
          if (health.shown && health.expanded) health.plan = data
          return
        }
        if (helper.operation === "install") {
          health.plan = null
          Qt.callLater(health.scan)
          return
        }
        if (helper.operation === "doctor") {
          health.report = data
          if (data.engines) health.engines = data.engines
          if (data.dependencies) health.dependencies = data.dependencies
        }
      }
    }
  }
  JsonCommand {
    id: engine
    script: "engine.py"
    onSuccess: function(data) {
      if (data.engines) {
        health.engines = data.engines
        health.dependencies = data.dependencies || null
      } else if (request[0] === "check") {
        if (request[1] === health.channel) health.check = data
      } else engine.run(["status"])
    }
    onFailure: message => health.failure(message)
  }
  // The user timer of `extras.py`. Every action answers with the new state.
  JsonCommand {
    id: background
    script: "extras.py"
    onSuccess: result => health.service = result && typeof result === "object" ? result : null
    onFailure: message => health.failure(message)
  }
  // `transfer.py status` answers with one JSON line: {"event": "done", "ytmusicapi": bool, …}.
  Process {
    id: music
    property string reply
    command: ["python3", decodeURIComponent(String(Qt.resolvedUrl("../transfer.py")).replace(/^file:\/\//, ""))]
    onStarted: { write(JSON.stringify({action: "status", sessions: false, panel: true})); stdinEnabled = false }
    stdout: SplitParser {
      onRead: line => { if (!music.reply && line.length < 262144) music.reply = line }
    }
    onExited: {
      try {
        const data = JSON.parse(music.reply)
        if (typeof data.ytmusicapi === "boolean") health.musicSearch = data.ytmusicapi
      } catch (e) {}
      music.reply = ""
    }
  }

  title: catalog.t("settings.health")
  summary: issues === 0 ? ""
    : issues === 1 ? catalog.t("health.attentionOne")
    : catalog.t("health.attentionMany").arg(Commons.I18n.formatNumber(issues))
  summaryTone: issues > 0 ? "warning" : ""
  border.color: issues > 0 ? Qt.alpha(Commons.Color.warning, 0.85) : Qt.alpha(foreground, 0.18)

  component Mark: Label {
    property bool good: true
    // Not there, and nothing to worry about.
    property bool quiet: false
    Layout.fillWidth: false
    Layout.alignment: Qt.AlignVCenter
    text: quiet ? "\u{F0377}" : good ? "\u{F012C}" : "\u{F002A}"
    color: quiet ? health.foreground : good ? Commons.Color.accent : Commons.Color.warning
    muted: quiet
    font.pixelSize: Style.font.body
    elide: Text.ElideNone
  }

  // The engine in use.
  RowLayout {
    Layout.fillWidth: true
    spacing: Style.space(8)
    Mark { visible: health.engineKnown; good: !health.engineMissing }
    Label {
      color: health.foreground
      muted: !health.engineKnown
      wrapMode: Text.Wrap
      text: {
        const current = health.engines[health.channelInUse]
        const name = health.channelName(health.channelInUse)
        if (!current) return health.catalog.t("health.checking")
        if (current.installed === false) return health.catalog.t("health.engineMissing").arg(name)
        return current.version ? health.catalog.t("health.engine").arg(current.version).arg(name)
          : health.catalog.t("health.engineNoVersion").arg(name)
      }
    }
    Action {
      text: health.catalog.t("health.change")
      selected: health.changing
      onClicked: health.changing = !health.changing
    }
  }

  // "Change engine": pick a channel, install or update it, then use it.
  Card {
    visible: health.changing
    foreground: health.foreground
    RowLayout {
      Layout.fillWidth: true
      spacing: Style.space(8)
      Dropdown {
        id: picker
        Layout.preferredWidth: Style.space(150)
        foreground: health.foreground
        showLabel: false
        Accessible.name: health.catalog.t("health.channel")
        options: health.selectable.map(name => ({value: name, label: health.channelName(name)}))
        enabled: !health.busy
        Binding { target: picker; property: "value"; value: health.channel }
        onChanged: value => {
          health.channel = value
          health.check = null
        }
      }
      Label {
        color: health.foreground
        muted: true
        text: !health.info ? "" : health.info.installed === false ? health.catalog.t("advanced.missing")
          : health.info.version || ""
      }
      Badge {
        visible: health.channel === health.channelInUse
        text: health.catalog.t("health.inUse")
      }
      Action {
        visible: health.channel !== health.channelInUse
        enabled: !!health.info?.installed
        text: health.catalog.t("health.use")
        onClicked: health.optionChanged("engine", health.channel === "system" ? undefined : health.channel)
      }
    }
    RowLayout {
      Layout.fillWidth: true
      spacing: Style.space(4)
      // A managed build is downloaded and verified by engine.py.
      Action {
        visible: health.managed
        enabled: !health.busy
        text: health.catalog.t(health.info?.installed ? "advanced.update" : "advanced.install")
        onClicked: engine.run(["install", health.channel])
      }
      // The system engine is a package: it goes through the plan below.
      Action {
        visible: !health.managed && health.info?.installed === false
        enabled: !health.busy
        text: health.catalog.t("advanced.install")
        onClicked: health.run("plan", "yt-dlp")
      }
      Action {
        visible: health.managed
        enabled: !health.busy
        text: health.catalog.t("tools.check")
        onClicked: engine.run(["check", health.channel])
      }
      Action {
        visible: health.managed && !!health.info?.rollback
        enabled: !health.busy
        text: health.catalog.t("advanced.rollback")
        onClicked: engine.run(["rollback", health.channel])
      }
      Item { Layout.fillWidth: true }
      Label {
        visible: engine.running
        Layout.fillWidth: false
        color: health.foreground
        muted: true
        text: health.catalog.t("tools.busy")
      }
    }
    RowLayout {
      visible: !!health.check && health.managed
      Layout.fillWidth: true
      spacing: Style.space(8)
      Label {
        Layout.fillWidth: false
        color: health.foreground
        text: health.check?.available ? health.catalog.t("tools.new") : health.catalog.t("tools.current")
      }
      Action {
        // Only a web address from the release metadata is opened.
        visible: /^https:\/\/[^\s]+$/.test(health.check?.notes || "")
        iconText: "\u{F03CC}"
        iconSize: Style.font.body
        text: health.catalog.t("tools.notes")
        onClicked: Qt.openUrlExternally(health.check.notes)
      }
      Item { Layout.fillWidth: true }
    }
    Toggle {
      readonly property bool automatic: !!health.info?.auto
      visible: health.managed
      Layout.fillWidth: true
      foreground: health.foreground
      titleSize: Style.font.caption
      label: health.catalog.t("tools.auto")
      description: health.catalog.t("health.autoHint")
      checked: automatic
      enabled: !health.busy && (!!health.info?.installed || automatic)
      opacity: enabled ? 1 : 0.45
      onClicked: engine.run(["auto", health.channel, automatic ? "off" : "on"])
    }
    // The timer behind "Auto-update" (and the scheduled downloads). It can be
    // turned on here, so auto-update does not need a schedule to exist first.
    RowLayout {
      visible: !!health.service && (health.managed || !!health.service.installed)
      Layout.fillWidth: true
      spacing: Style.space(8)
      Mark { good: health.timerOn }
      Label {
        color: health.foreground
        muted: health.timerOn
        wrapMode: Text.Wrap
        text: health.catalog.t(health.timerOn ? "health.timerOn" : "health.timerOff")
      }
      Action {
        visible: !health.timerOn
        enabled: !background.active
        text: health.catalog.t("downloads.timerEnable")
        onClicked: background.run(["timer", "install"])
      }
      Action {
        visible: !!health.service?.installed
        enabled: !background.active
        destructive: true
        text: health.catalog.t("downloads.timerRemove")
        onClicked: background.run(["timer", "remove"])
      }
    }
    Label {
      visible: !health.managed
      color: health.foreground
      muted: true
      wrapMode: Text.Wrap
      text: health.catalog.t("health.systemHint")
    }
    Label {
      visible: !health.managed && !!health.report?.engines?.system?.ejs
      color: health.foreground
      muted: true
      wrapMode: Text.Wrap
      text: health.catalog.t("health.solver").arg(health.report?.engines?.system?.ejs || "")
        .arg(health.report?.engines?.system?.javascript || "—")
    }
    Label {
      color: health.foreground
      muted: true
      wrapMode: Text.Wrap
      text: health.catalog.t("health.channelHint")
    }
  }

  // Everything that is there, as one line.
  RowLayout {
    visible: health.present.length > 0
    Layout.fillWidth: true
    spacing: Style.space(8)
    Mark {}
    Label {
      color: health.foreground
      wrapMode: Text.Wrap
      text: Qt.locale(Commons.I18n.formatLocale).createSeparatedList(health.present.map(item => item.name))
    }
  }

  // One line per missing item. "Install" only asks for the plan.
  Repeater {
    model: health.missing
    delegate: RowLayout {
      id: lack
      required property var modelData
      Layout.fillWidth: true
      spacing: Style.space(8)
      Mark { good: false; quiet: !!lack.modelData.spare }
      Label {
        color: health.foreground
        muted: !!lack.modelData.spare
        wrapMode: Text.Wrap
        text: lack.modelData.text
      }
      Action {
        text: health.catalog.t("advanced.install")
        enabled: !health.busy
        selected: health.plan?.package === lack.modelData.packageName
        onClicked: health.run("plan", lack.modelData.packageName)
      }
    }
  }

  // The plan: what pacman would install and the exact command, both from the
  // backend. Nothing is installed before "Continue to authorization".
  Card {
    visible: !!health.plan
    foreground: health.foreground
    Label {
      color: health.foreground
      wrapMode: Text.Wrap
      text: health.catalog.t("tools.packagePrompt").arg(health.plan?.package || "")
    }
    Label {
      color: health.foreground
      wrapMode: Text.WrapAnywhere
      maximumLineCount: 12
      text: health.catalog.t("health.willInstall").arg(String(health.plan?.packages || "").split("\n").join(", "))
    }
    Label {
      color: health.foreground
      muted: true
      wrapMode: Text.WrapAnywhere
      maximumLineCount: 4
      text: health.plan?.command || ""
    }
    RowLayout {
      Layout.fillWidth: true
      spacing: Style.space(6)
      Item { Layout.fillWidth: true }
      Action {
        text: health.catalog.t("cancel")
        enabled: !health.busy
        onClicked: health.plan = null
      }
      Action {
        primary: true
        text: health.catalog.t("tools.authorize")
        enabled: !health.busy && !!health.plan
        onClicked: health.run("install")
      }
    }
  }

  RowLayout {
    Layout.fillWidth: true
    Label {
      color: health.foreground
      muted: true
      text: helper.running || music.running ? health.catalog.t("health.checking") : ""
    }
    Action {
      text: health.catalog.t("health.recheck")
      enabled: !helper.running
      onClicked: health.scan()
    }
  }
}
