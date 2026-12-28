import QtQuick
import qs.Commons
import Quickshell.Io

// Serialise actions on each channel so clicks during a refresh are not lost.
Process {
  id: process
  property string script: "main.py"
  property var pending: []
  property var request: []
  signal success(var result)
  signal failure(string message)

  function run(args) {
    pending.push(args)
    if (!running) next()
  }

  function next() {
    if (running || !pending.length) return
    request = pending.shift()
    const path = decodeURIComponent(String(Qt.resolvedUrl("../" + script)).replace(/^file:\/\//, ""))
    command = ["python3", path].concat(request)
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
  onExited: Qt.callLater(process.next)
  property Translations strings: Translations { directory: Qt.resolvedUrl("i18n") }
}
