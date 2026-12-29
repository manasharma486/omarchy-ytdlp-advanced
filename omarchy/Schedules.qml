pragma ComponentBehavior: Bound
import QtQuick

// Controller for scheduled downloads, recordings and subscriptions (the rules
// of `extras.py`). Not visual: the panel owns one instance, the list shows its
// `rules` in the "Scheduled" section and ScheduleCard creates rules through it.
//
// INTERFACE
//   in   polling: bool         refresh every 15 s while true (panel: open and on the main page)
//        inlineErrors: bool    a ScheduleCard is waiting for its create() and shows the backend's
//                              answer itself: a refused rule is then reported by `rejected` only
//   out  rules: [rule]         reply of `extras.py list`; rule = {id, kind: "schedule" | "record" |
//                              "subscribe", url, options, enabled: bool, next: epoch seconds | null,
//                              every: seconds | null, error: string, ...}
//        service: object|null  reply of `extras.py timer status` = {installed, active, status};
//                              null until the first reply
//        timerState: string    "unknown" (no reply yet) | "on" (installed and active) | "off"
//        loaded: bool          `rules` holds a reply (false before the first one)
//        timerNeeded: bool     rules exist but the user timer is not installed and active
//        busy: bool            a change is being written
//   fn   refresh()                             read rules and timer state
//        create(kind, link, options, fields)   new rule; false when the request was not sent.
//                                              fields (all optional): {at: "YYYY-MM-DDTHH:MM" local
//                                              time, duration: seconds, reconnect: attempts 0–10,
//                                              minutes: 5–525600, limit: 1–1000, network: connection
//                                              name}. The backend validates and answers through
//                                              `created` or `rejected`.
//        act(id, op)                           op = "run" | "pause" | "resume" | "remove"
//        enableTimer()                         install and start the user timer
//        disableTimer()                        remove the user timer
//        tick()                                check every rule now
//   sig  failure(message)      a command failed, or a rule reported an error when it was written
//        submitted()           a rule was created, changed or run: the queue may hold new jobs
//        created(rule)         the rule asked for with create() exists (also followed by submitted)
//        rejected(message)     create() was refused; `message` is the backend's sentence. Also sent
//                              as `failure` unless `inlineErrors` is set.
Item {
  id: schedules
  visible: false

  property bool polling: false
  property bool inlineErrors: false
  property var rules: []
  property var service: null
  property bool loaded: false
  readonly property string timerState: !service ? "unknown" : service.installed && service.active ? "on" : "off"
  readonly property bool timerNeeded: rules.length > 0 && !!service && !(service.installed && service.active)
  readonly property bool busy: edit.running || edit.pending.length > 0

  // create() is handing its request over: a refusal before it is queued belongs to it too.
  property bool sending: false
  readonly property var kinds: ["schedule", "record", "subscribe"]
  readonly property var operations: ["run", "pause", "resume", "remove"]

  signal failure(string message)
  signal submitted()
  signal created(var rule)
  signal rejected(string message)

  function refresh() {
    if (!query.running) query.run(["list"])
    if (!timerQuery.running) timerQuery.run(["timer", "status"])
  }

  // The arguments of `extras.py schedule | record | subscribe`. Only values the
  // command line can carry are passed on; ranges are the backend's to judge, so
  // its message reaches the card.
  function createArgs(kind, link, options, fields) {
    const extra = fields || {}
    const whole = value => /^\d{1,9}$/.test(String(value)) ? String(Number(value)) : ""
    const args = [kind, link, "--options", JSON.stringify(options || {})]
    const at = String(extra.at || "").trim()
    if (at) args.push("--at=" + at)
    if (kind === "record") {
      if (whole(extra.duration) && Number(extra.duration) > 0) args.push("--duration", whole(extra.duration))
      if (whole(extra.reconnect) && Number(extra.reconnect) > 0) args.push("--reconnect", whole(extra.reconnect))
    }
    if (kind === "subscribe")
      args.push("--minutes", whole(extra.minutes) || "360", "--limit", whole(extra.limit) || "10")
    const network = String(extra.network || "").trim()
    if (network) args.push("--network=" + network)
    return args
  }

  function create(kind, link, options, fields) {
    const url = String(link || "").trim()
    if (!kinds.includes(kind) || !/^https?:\/\/\S+$/.test(url)) return false
    // A schedule without a start time is nothing the backend accepts.
    if (kind === "schedule" && !String(fields?.at || "").trim()) return false
    sending = true
    edit.run(createArgs(kind, url, options, fields))
    sending = false
    return true
  }

  function act(id, op) {
    if (operations.includes(op) && /^[0-9a-f]{1,64}$/.test(String(id))) edit.run([op, String(id)])
  }

  function enableTimer() { edit.run(["timer", "install"]) }
  function disableTimer() { edit.run(["timer", "remove"]) }
  function tick() { edit.run(["tick"]) }

  onPollingChanged: if (polling) refresh()

  JsonCommand {
    id: query
    script: "extras.py"
    onSuccess: function(result) {
      schedules.rules = Array.isArray(result) ? result : []
      schedules.loaded = true
    }
    onFailure: message => schedules.failure(message)
  }
  JsonCommand {
    id: timerQuery
    script: "extras.py"
    onSuccess: result => schedules.service = result && typeof result === "object" ? result : null
    onFailure: message => schedules.failure(message)
  }
  JsonCommand {
    id: edit
    script: "extras.py"
    // The request being answered is a create(). Refusals of run() itself (too
    // many or too large requests) arrive while `sending`, before anything ran.
    readonly property bool creating: schedules.sending
      || (active && schedules.kinds.includes(String(request[0] || "")))
    onSuccess: function(result) {
      // `timer install | remove` answer with the new state.
      if (request[0] === "timer" && result && typeof result === "object") schedules.service = result
      schedules.refresh()
      if (creating) schedules.created(result)
      schedules.submitted()
      if (result?.error) schedules.failure(result.error)
    }
    onFailure: function(message) {
      // Read first: the card stops waiting (and listening) once it has its answer.
      const inline = creating && schedules.inlineErrors
      if (creating) schedules.rejected(message)
      if (!inline) schedules.failure(message)
    }
  }
  Timer {
    running: schedules.polling
    repeat: true
    interval: 15000
    onTriggered: schedules.refresh()
  }
}
