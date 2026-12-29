pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// The card under the composer while the link field holds a Spotify link or a
// path to a .csv export (mock-ups Spotify1–3). It shows the phases of the
// panel's SpotifyFlow and calls its functions; it owns no import state, only
// whether the path field and the folder editor are open.
//
// INTERFACE
//   in   catalog               the panel's Translations
//        flow: SpotifyFlow     the panel's instance (phase, candidates, counts, functions)
//        options: object       the composer's current options (audio_format and dest are shown in
//                              the "confirm" phase)
//        home: string          $HOME, to show folders as "~/…"
//        defaultDest: string   the default download folder
//        ready: bool           false while an option is invalid: nothing may be queued
//        foreground: color
//   sig  changed(string key, var value)  an option edited in the card ("audio_format", "dest");
//                                        the composer passes it on like its own
//        reviewRequested()     "Review n first": the panel opens the review page, the card stays
//        settingsRequested()   "Open Settings" (YouTube Music search is not installed): the panel opens
//                              Settings with Health expanded
//        cancelled()           Cancel: the composer clears the link field, which ends the flow
//
// The composer disables its Download button while this card shows; every action
// is in the card. Nothing is imported until "Use this file" is pressed: that
// click is the user's word that the playlist is theirs, and the line above the
// button says that matching sends the track names to YouTube Music. After
// flow.queued(...) the panel clears the field (the card goes away) and shows
// the notice.
Card {
  id: card

  required property var catalog
  required property var flow
  required property var options
  property string home: ""
  property string defaultDest: ""
  property bool ready: true

  signal changed(string key, var value)
  signal reviewRequested()
  signal settingsRequested()
  signal cancelled()

  readonly property string phase: flow?.phase || ""
  readonly property var files: flow?.candidates || []
  readonly property string chosenPath: flow?.selectedFile || ""
  readonly property var chosenFile: files.find(file => file.path === chosenPath) || null
  readonly property var otherFiles: files.filter(file => file.path !== chosenPath).slice(0, 4)
  readonly property int toReview: (flow?.reviewTracks || []).length
  readonly property bool gated: !!flow?.needsAuthConfirm && !flow.authConfirmed
  property bool picking: false
  property bool editingDest: false
  property bool earlier: false   // the earlier imports were asked for

  onPhaseChanged: { picking = false; editingDest = false; earlier = false }
  // The flow lists and watches only while this card is on screen.
  onVisibleChanged: if (flow) flow.present(visible)
  Component.onCompleted: if (flow) flow.present(visible)
  Component.onDestruction: if (flow) flow.present(false)

  function tilde(path) {
    const text = String(path || "")
    return home !== "" && (text === home || text.startsWith(home + "/")) ? "~" + text.slice(home.length) : text
  }
  function count(value) { return Commons.I18n.formatNumber(Number(value) || 0) }
  function saved(file) {
    const tracks = count(file.tracks)
    const age = Math.max(0, (card.flow.now || 0) - (Number(file.modified) || 0))
    if (!file.modified || !card.flow.now) return card.catalog.t("spotify.fileTracks").arg(tracks)
    if (age < 2) return card.catalog.t("spotify.savedNow").arg(tracks)
    if (age < 120) return card.catalog.t("spotify.savedSeconds").arg(tracks).arg(count(age))
    if (age < 7200) return card.catalog.t("spotify.savedMinutes").arg(tracks).arg(count(Math.floor(age / 60)))
    if (age < 172800) return card.catalog.t("spotify.savedHours").arg(tracks).arg(count(Math.floor(age / 3600)))
    return card.catalog.t("spotify.savedDays").arg(tracks).arg(count(Math.floor(age / 86400)))
  }
  // Fills %1, %2… in one pass, so a "%1" inside a file or playlist name stays as it is.
  function fill(template, values) {
    return String(template).replace(/%([1-9])/g, (whole, digit) => Number(digit) <= values.length ? String(values[Number(digit) - 1]) : whole)
  }
  function shorten(name) {
    const text = String(name || "")
    return text.length > 40 ? text.slice(0, 38) + "…" : text
  }
  function picked(path) {
    const text = String(path || "").trim()
    if (text === "") return
    if (/\.(?:csv|json)$/i.test(text)) card.flow.pickFile(text)
    else card.flow.addFolder(text)
  }

  component Step: RowLayout {
    id: step
    required property string number
    required property string text
    Layout.fillWidth: true
    spacing: Style.space(8)
    Rectangle {
      implicitWidth: Style.space(20)
      implicitHeight: Style.space(20)
      radius: width / 2
      color: "transparent"
      border.width: 1
      border.color: Qt.alpha(card.foreground, 0.3)
      Label {
        anchors.centerIn: parent
        text: step.number
        color: card.foreground
        elide: Text.ElideNone
      }
    }
    Label { text: step.text; color: card.foreground; wrapMode: Text.Wrap }
  }

  // Title row: what the card is about and, on the right, what it is doing.
  RowLayout {
    Layout.fillWidth: true
    spacing: Style.space(8)
    Label {
      Layout.fillWidth: false
      text: "\u{F075A}"
      color: Commons.Color.accent
      font.pixelSize: Style.font.body * 1.2
      elide: Text.ElideNone
    }
    Label {
      text: (card.phase === "matching" || card.phase === "confirm") && card.flow.playlistName !== ""
        ? card.flow.playlistName : card.catalog.t("spotify.title")
      color: card.foreground
      font.pixelSize: Style.font.body
      font.bold: true
    }
    Label {
      Layout.fillWidth: false
      Layout.maximumWidth: Style.space(260)
      visible: text !== ""
      muted: true
      color: card.foreground
      elide: Text.ElideMiddle
      text: card.phase === "found" && card.flow.watching && card.flow.watchFolder !== ""
        ? card.catalog.t("spotify.watchingFolder").arg(card.tilde(card.flow.watchFolder))
        : card.phase === "confirm" ? card.catalog.t("spotify.fileTracks").arg(card.count(card.flow.trackCount)) : ""
    }
  }

  // intro (Spotify1)
  ColumnLayout {
    visible: card.phase === "intro"
    Layout.fillWidth: true
    spacing: Style.space(6)
    Label { text: card.catalog.t("spotify.intro"); color: card.foreground; muted: true; wrapMode: Text.Wrap }
    Step { number: card.count(1); text: card.catalog.t("spotify.step1") }
    Step { number: card.count(2); text: card.catalog.t("spotify.step2") }
    Step { number: card.count(3); text: card.catalog.t("spotify.step3") }
    RowLayout {
      Layout.fillWidth: true
      Layout.topMargin: Style.space(4)
      spacing: Style.space(6)
      Action {
        primary: true
        iconText: "\u{F03CC}"
        text: card.catalog.t("spotify.exportifyOpen")
        onClicked: card.flow.openExportify()
      }
      Item { Layout.fillWidth: true }
      Action { text: card.catalog.t("spotify.haveFile"); onClicked: card.flow.showFiles() }
    }
  }

  // found (Spotify2)
  ColumnLayout {
    visible: card.phase === "found"
    Layout.fillWidth: true
    spacing: Style.space(6)

    Rectangle {
      visible: card.chosenPath !== ""
      Layout.fillWidth: true
      implicitHeight: fileRow.implicitHeight + Style.space(16)
      radius: Style.cornerRadius
      color: Qt.alpha(card.foreground, 0.05)
      border.width: 1
      border.color: Qt.alpha(card.foreground, 0.18)
      RowLayout {
        id: fileRow
        anchors.fill: parent
        anchors.margins: Style.space(8)
        spacing: Style.space(10)
        Label {
          Layout.fillWidth: false
          text: "\u{F0224}"
          color: card.foreground
          font.pixelSize: Style.font.heading
          elide: Text.ElideNone
        }
        ColumnLayout {
          Layout.fillWidth: true
          spacing: Style.space(2)
          Label {
            text: card.chosenFile ? card.chosenFile.name : card.chosenPath.slice(card.chosenPath.lastIndexOf("/") + 1)
            color: card.foreground
            font.bold: true
            elide: Text.ElideMiddle
          }
          Label {
            text: card.chosenFile ? card.saved(card.chosenFile)
              : card.tilde(card.chosenPath.slice(0, card.chosenPath.lastIndexOf("/")) || "/")
            color: card.foreground
            muted: true
            elide: Text.ElideMiddle
          }
        }
        Label {
          Layout.fillWidth: false
          text: "\u{F012C}"
          color: Commons.Color.accent
          font.pixelSize: Style.font.body * 1.2
          elide: Text.ElideNone
        }
      }
    }
    Label {
      visible: card.chosenPath === "" && card.flow.watching
      text: card.catalog.t("spotify.waiting")
      color: card.foreground
      muted: true
    }
    Label {
      visible: card.chosenPath === "" && !card.flow.watching
      text: card.flow.watchNote !== "" ? card.flow.watchNote : card.catalog.t("spotify.noExports")
      color: card.foreground
      muted: true
      wrapMode: Text.Wrap
    }
    Flow {
      visible: card.otherFiles.length > 0
      Layout.fillWidth: true
      spacing: Style.space(4)
      Label {
        width: implicitWidth
        height: Style.spacing.controlHeight
        verticalAlignment: Text.AlignVCenter
        text: card.catalog.t("spotify.alsoFound")
        color: card.foreground
        muted: true
        elide: Text.ElideNone
      }
      Repeater {
        model: card.otherFiles
        delegate: Action {
          id: other
          required property var modelData
          text: card.fill(card.catalog.t("spotify.alsoRow"), [card.shorten(other.modelData.name), card.count(other.modelData.tracks)])
          tooltipText: card.tilde(other.modelData.path)
          enabled: !card.flow.working
          onClicked: card.flow.selectFile(other.modelData.path)
        }
      }
    }
    // Earlier imports, listed only after the user asked for them; one opens as it was saved.
    Flow {
      visible: card.earlier && card.flow.sessions.length > 0
      Layout.fillWidth: true
      spacing: Style.space(4)
      Label {
        width: implicitWidth
        height: Style.spacing.controlHeight
        verticalAlignment: Text.AlignVCenter
        text: card.catalog.t("spotify.earlierFound")
        color: card.foreground
        muted: true
        elide: Text.ElideNone
      }
      Repeater {
        model: card.earlier ? card.flow.sessions : []
        delegate: Action {
          id: saved
          required property var modelData
          text: card.fill(card.catalog.t("spotify.alsoRow"), [card.shorten(saved.modelData.name), card.count(saved.modelData.count)])
          enabled: !card.flow.working
          onClicked: card.flow.openSession(saved.modelData.id)
        }
      }
    }
    Label {
      visible: card.earlier && card.flow.sessions.length === 0 && !card.flow.busy
      text: card.catalog.t("spotify.noEarlier")
      color: card.foreground
      muted: true
    }
    ColumnLayout {
      visible: card.picking || (card.chosenPath === "" && !card.flow.watching)
      Layout.fillWidth: true
      spacing: Style.space(4)
      FolderField {
        id: pathField
        Layout.fillWidth: true
        home: card.home
        foreground: card.foreground
        placeholder: card.catalog.t("spotify.filePlaceholder")
        // Typing or choosing a path selects a file or lists a folder. It never imports.
        onCommitted: path => card.picked(path)
        onEscaped: card.picking = false
      }
      Label { text: card.catalog.t("spotify.pickHint"); color: card.foreground; muted: true; wrapMode: Text.Wrap }
    }
    Label {
      visible: !card.flow.searchAvailable
      text: card.catalog.t("spotify.searchMissing")
      color: card.foreground
      wrapMode: Text.Wrap
    }
    // What the click on "Use this file" starts, said before it.
    Label {
      visible: card.flow.searchAvailable
      text: card.catalog.t("spotify.networkHint")
      color: card.foreground
      muted: true
      wrapMode: Text.Wrap
    }
    RowLayout {
      Layout.fillWidth: true
      Layout.topMargin: Style.space(4)
      spacing: Style.space(6)
      Action {
        visible: card.flow.searchAvailable
        primary: true
        enabled: card.chosenPath !== "" && !card.flow.working
        text: card.catalog.t("spotify.useFile")
        onClicked: card.flow.useFile(card.chosenPath)
      }
      Action {
        visible: !card.flow.searchAvailable
        primary: true
        text: card.catalog.t("spotify.openSettings")
        onClicked: card.settingsRequested()
      }
      Action {
        visible: !card.picking && card.chosenPath !== ""
        text: card.catalog.t("spotify.pickFile")
        onClicked: {
          card.picking = true
          pathField.focusField()
        }
      }
      Action {
        visible: card.flow.watching && card.chosenPath === ""
        text: card.catalog.t("spotify.exportifyStop")
        onClicked: card.flow.stopWatching()
      }
      Action {
        visible: !card.earlier
        enabled: !card.flow.working
        text: card.catalog.t("spotify.earlier")
        onClicked: {
          card.earlier = true
          card.flow.listSessions()
        }
      }
      Item { Layout.fillWidth: true }
      Action { text: card.catalog.t("spotify.cancel"); onClicked: card.cancelled() }
    }
  }

  // matching
  ColumnLayout {
    visible: card.phase === "matching"
    Layout.fillWidth: true
    spacing: Style.space(6)
    Rectangle {
      Layout.fillWidth: true
      implicitHeight: Style.space(4)
      radius: height / 2
      color: Qt.alpha(card.foreground, 0.15)
      Rectangle {
        height: parent.height
        radius: height / 2
        width: parent.width * Math.max(0, Math.min(1, card.flow.matchTotal > 0 ? card.flow.matchDone / card.flow.matchTotal : 0))
        color: Commons.Color.accent
      }
    }
    RowLayout {
      Layout.fillWidth: true
      spacing: Style.space(6)
      Label {
        color: card.foreground
        text: card.flow.matchTotal > 0
          ? card.catalog.t("spotify.matching").arg(card.count(card.flow.matchDone)).arg(card.count(card.flow.matchTotal))
          : card.catalog.t("spotify.stepImporting")
      }
      Action { text: card.catalog.t("spotify.cancel"); onClicked: card.cancelled() }
    }
  }

  // confirm (Spotify3)
  ColumnLayout {
    visible: card.phase === "confirm"
    Layout.fillWidth: true
    spacing: Style.space(6)
    RowLayout {
      Layout.fillWidth: true
      spacing: 0
      Rectangle {
        Layout.fillWidth: true
        implicitHeight: Style.space(4)
        radius: height / 2
        color: Qt.alpha(card.foreground, 0.15)
        clip: true
        Row {
          anchors.fill: parent
          Rectangle {
            height: parent.height
            width: card.flow.trackCount > 0 ? parent.width * card.flow.matchedCount / card.flow.trackCount : 0
            color: Commons.Color.accent
          }
          Rectangle {
            height: parent.height
            width: card.flow.trackCount > 0 ? parent.width * card.flow.reviewCount / card.flow.trackCount : 0
            color: Commons.Color.warning
          }
          Rectangle {
            height: parent.height
            width: card.flow.trackCount > 0 ? parent.width * card.flow.missingCount / card.flow.trackCount : 0
            color: Commons.Color.urgent
          }
        }
      }
    }
    RowLayout {
      Layout.fillWidth: true
      spacing: Style.space(8)
      Label {
        Layout.fillWidth: false
        text: card.catalog.t("spotify.matched").arg(card.count(card.flow.matchedCount))
        color: Commons.Color.accent
      }
      Label {
        Layout.fillWidth: false
        visible: card.flow.reviewCount > 0
        text: card.flow.reviewCount === 1 ? card.catalog.t("spotify.needReviewOne")
          : card.catalog.t("spotify.needReview").arg(card.count(card.flow.reviewCount))
        color: Commons.Color.warning
      }
      Label {
        Layout.fillWidth: false
        visible: card.flow.missingCount > 0
        text: card.catalog.t("spotify.notFound").arg(card.count(card.flow.missingCount))
        color: Commons.Color.urgent
      }
      Label {
        Layout.fillWidth: false
        visible: card.flow.unsearchedCount > 0
        text: card.catalog.t("spotify.notSearched").arg(card.count(card.flow.unsearchedCount))
        color: card.foreground
        muted: true
      }
      Item { Layout.fillWidth: true }
      // Tracks whose search failed or was never made: search them, on this click only.
      Action {
        visible: card.flow.unsearchedCount > 0 && card.flow.searchAvailable && !card.flow.matching
        enabled: !card.flow.working
        text: card.catalog.t("spotify.searchNow")
        onClicked: card.flow.retryMissing()
      }
    }
    Label {
      visible: card.flow.matching
      color: card.foreground
      muted: true
      text: card.flow.matchTotal > 0
        ? card.catalog.t("spotify.matching").arg(card.count(card.flow.matchDone)).arg(card.count(card.flow.matchTotal))
        : card.catalog.t("spotify.stepMatching")
    }
    RowLayout {
      Layout.fillWidth: true
      spacing: Style.space(6)
      Dropdown {
        id: format
        Layout.preferredWidth: Style.space(150)
        Layout.minimumWidth: 0
        foreground: card.foreground
        showLabel: false
        options: [{value: "keep", label: card.catalog.t("keep")}, "mp3", "m4a", "aac", "opus", "flac", "wav", "vorbis", "alac"]
        onChanged: value => card.changed("audio_format", value)
        Binding { target: format; property: "value"; value: String(card.options?.audio_format || "keep") }
      }
      Label {
        horizontalAlignment: Text.AlignRight
        elide: Text.ElideMiddle
        muted: true
        color: card.foreground
        text: card.catalog.t("spotify.savingTo").arg(card.tilde(card.flow.destination))
      }
      Action {
        selected: card.editingDest
        text: card.catalog.t("spotify.change")
        onClicked: {
          card.editingDest = !card.editingDest
          if (card.editingDest) destField.focusField()
        }
      }
    }
    FolderField {
      id: destField
      visible: card.editingDest
      Layout.fillWidth: true
      home: card.home
      foreground: card.foreground
      value: String(card.options?.dest || card.defaultDest || "")
      onCommitted: path => card.changed("dest", path)
      onEscaped: card.editingDest = false
    }
    // Sign-in or network options would go along with every track: ask first.
    RowLayout {
      visible: card.gated
      Layout.fillWidth: true
      spacing: Style.space(6)
      Label { text: card.catalog.t("spotify.authQueueHint"); color: card.foreground; wrapMode: Text.Wrap }
      Action {
        text: card.catalog.t("spotify.authConfirm")
        onClicked: card.flow.authConfirmed = true
      }
    }
    Label {
      visible: card.flow.queueing
      text: card.catalog.t("spotify.stepQueueing")
      color: card.foreground
      muted: true
    }
    RowLayout {
      Layout.fillWidth: true
      Layout.topMargin: Style.space(4)
      spacing: Style.space(6)
      Action {
        primary: true
        enabled: card.ready && !card.gated && !card.flow.working && card.flow.downloadCount > 0
        text: card.flow.downloadCount === 1 ? card.catalog.t("spotify.downloadOne")
          : card.catalog.t("spotify.download").arg(card.count(card.flow.downloadCount))
        onClicked: card.flow.confirm()
      }
      Action {
        visible: card.toReview > 0
        text: card.catalog.t("spotify.reviewFirst").arg(card.count(card.toReview))
        onClicked: card.reviewRequested()
      }
      Item { Layout.fillWidth: true }
      Action { text: card.catalog.t("spotify.cancel"); onClicked: card.cancelled() }
    }
  }
}
