import QtQuick
import Quickshell.Io

Process {
  id: monitor
  property bool enabled: false
  signal detected(string link)

  // Keep only in-memory fingerprints to suppress repeats and the last queued URL.
  property string previous: ""
  property string ignored: ""
  function ignore(link) {
    ignored = link ? Qt.md5(link.trim()) : ""
  }
  function isIgnored(link) {
    return !!ignored && ignored === Qt.md5(link.trim())
  }

  // wl-paste marks password-manager selections via CLIPBOARD_STATE. Reject
  // them before reading stdin. Each selection gets one bounded reader so a
  // multi-line clipboard cannot become several independent URL events.
  readonly property string reader: [
    "import os, signal, sys",
    "from urllib.parse import urlsplit",
    "if os.environ.get('CLIPBOARD_STATE') != 'data': sys.exit()",
    "signal.alarm(3)",
    "try:",
    "    raw = sys.stdin.buffer.read(32769)",
    "    if len(raw) > 32768: sys.exit()",
    "    link = raw.decode('utf-8').strip()",
    "    if not link or len(link) > 8192 or chr(92) in link: sys.exit()",
    "    if any(c.isspace() or not c.isprintable() for c in link): sys.exit()",
    "    url = urlsplit(link)",
    "    if url.scheme in ('http', 'https') and url.hostname and url.username is None and url.port != 0:",
    "        print(link)",
    "except (ValueError, OSError): pass"
  ].join("\n")
  command: ["setpriv", "--pdeathsig", "TERM", "wl-paste", "--type", "text",
            "--watch", "python3", "-I", "-c", reader]
  // Restart a disconnected watch without polling the clipboard.
  property Timer retry: Timer { interval: 5000 }
  running: enabled && !retry.running
  onExited: if (enabled) retry.restart()
  onEnabledChanged: if (!enabled) retry.stop()
  Component.onDestruction: {
    running = false
    retry.stop()
  }
  stdout: SplitParser {
    onRead: function(link) {
      if (!monitor.enabled || link.length > 8192 || !/^https?:\/\/\S+$/i.test(link)) return
      const fingerprint = Qt.md5(link)
      if (monitor.previous === fingerprint || monitor.ignored === fingerprint) return
      monitor.previous = fingerprint
      monitor.detected(link)
    }
  }
}
