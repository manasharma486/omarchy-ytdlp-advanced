import QtQuick
import qs.Commons
import Quickshell.Io

// Serialise actions on each channel so clicks during a refresh are not lost.
Process {
  id: process
  property string script: "main.py"
  property var pending: []
  property var request: []
  property bool active: false
  signal success(var result)
  signal failure(string message)
  // True while `failure` reports a request that run() did not take. `request`
  // is then still the one that is running, not the one refused.
  property bool refused: false

  // False when the request was refused (reported through `failure`).
  function run(args) {
    if (pending.length >= 16) return refuse(strings.t("requestBusy"))
    let remaining = 32768
    if (args.length > 32 || args.some(arg => (remaining -= String(arg).length) < 0))
      return refuse(strings.t("requestTooLarge"))
    pending.push(args.slice())
    if (!active) next()
    return true
  }

  function refuse(message) {
    refused = true
    failure(message)
    refused = false
    return false
  }

  function next() {
    if (active || running || !pending.length) return
    active = true
    request = pending.shift()
    const path = decodeURIComponent(String(Qt.resolvedUrl("../json_command.py")).replace(/^file:\/\//, ""))
    // The wrapper enforces deadlines and caps stdout at 4 MiB before Qt buffers it.
    command = ["python3", "-I", "-S", path, script].concat(request)
    running = true
  }

  stdout: StdioCollector {
    waitForEnd: true
    onStreamFinished: {
      let data
      try {
        data = JSON.parse(text)
      } catch (e) {
        process.failure(strings.t("invalidResponse").arg(process.script))
        return
      }
      if (typeof data?.error === "string" && data.error && !data.id) process.failure(data.error)
      else process.success(data)
    }
  }
  // Wait for the old collector and callbacks before dispatching follow-up work.
  onExited: Qt.callLater(process.advance)
  function advance() {
    active = false
    next()
  }
  property Translations strings: Translations { directory: Qt.resolvedUrl("i18n") }
}
