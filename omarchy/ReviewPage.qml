pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as Controls
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// Sub-page "Review matches" (mock-up Review): the tracks of the Spotify import
// that still need a decision. It shows the panel's SpotifyFlow and calls its
// review functions (choose, chooseLink, clearChoice, skip, listen, openTrack,
// retryMissing, exportList, queueChosen); it owns only which track is open,
// whether all tracks show and the export row.
//
// INTERFACE
//   in   catalog               the panel's Translations
//        flow: SpotifyFlow     the panel's instance (session, tracks, reviewTracks, chosenCount)
//        foreground: color
//   sig  closed()              Done: the panel returns to the main page
//
// The panel draws the sub-header in its fixed header (Back, "Review matches",
// "<playlist> · n left" from flow.playlistName and flow.reviewTracks.length);
// this page is the body under it. Esc reaches the panel, which leaves the page;
// no control in here accepts Escape.
ColumnLayout {
  id: page

  required property var catalog
  required property var flow
  property color foreground: Commons.Color.popups.text

  signal closed()

  readonly property var tracks: flow?.tracks || []
  readonly property var lookup: {
    const map = {}
    for (const track of tracks) map[track.index] = track
    return map
  }
  readonly property int chosen: flow?.chosenCount || 0
  readonly property bool gated: !!flow?.needsAuthConfirm && !flow.authConfirmed
  readonly property bool canRetry: !!flow?.searchAvailable
    && tracks.some(track => !track.queued && !track.skipped && ["missing", "error", "none"].includes(track.outcome))
  property bool all: false
  property int expanded: -1
  property bool openQueued: false   // the open track was already queued when it was opened
  property bool exporting: false
  property string format: "csv"

  spacing: Style.space(10)

  function needs(track) {
    return !track.chosen && !track.skipped && !track.queued && ["uncertain", "missing", "error", "none"].includes(track.outcome)
  }
  // Keeps the rows in step with the tracks without rebuilding the list, so
  // the place in a long list is kept when one track changes.
  function sync() {
    const wanted = []
    for (const track of tracks)
      if (all || needs(track) || track.index === expanded) wanted.push(track.index)
    const keep = new Set(wanted)
    let at = 0
    for (const index of wanted) {
      while (at < rowsModel.count && !keep.has(rowsModel.get(at).row)) rowsModel.remove(at)
      if (at < rowsModel.count && rowsModel.get(at).row === index) { at += 1; continue }
      let found = -1
      for (let look = at + 1; look < rowsModel.count; look++) if (rowsModel.get(look).row === index) { found = look; break }
      if (found >= 0) rowsModel.move(found, at, 1)
      else rowsModel.insert(at, {row: index})
      at += 1
    }
    if (rowsModel.count > at) rowsModel.remove(at, rowsModel.count - at)
  }
  function openFirst() {
    const first = tracks.find(track => page.needs(track))
    expanded = first ? first.index : -1
  }
  // Fills %1, %2… in one pass, so a "%1" inside a path stays as it is.
  function fill(template, values) {
    return String(template).replace(/%([1-9])/g, (whole, digit) => Number(digit) <= values.length ? String(values[Number(digit) - 1]) : whole)
  }
  function clock(seconds) {
    const total = Math.max(0, Math.round(Number(seconds) || 0))
    return Math.floor(total / 60) + ":" + String(total % 60).padStart(2, "0")
  }
  function percent(score) { return Commons.I18n.formatNumber(Math.max(0, Math.min(100, Math.round(Number(score || 0) * 100)))) }
  function count(value) { return Commons.I18n.formatNumber(Number(value) || 0) }
  function statusText(track, scored) {
    if (!track) return ""
    if (track.queued) return catalog.t("spotify.statusQueued")
    if (track.skipped) return catalog.t("spotify.statusSkipped")
    if (track.chosen) return catalog.t("review.chosen")
    const name = track.outcome === "matched" ? catalog.t("spotify.statusMatched")
      : track.outcome === "uncertain" ? catalog.t("spotify.statusUncertain")
      : track.outcome === "missing" ? catalog.t("spotify.statusMissing")
      : track.outcome === "error" ? catalog.t("spotify.statusError") : catalog.t("spotify.statusNone")
    return scored && track.score > 0 && (track.outcome === "matched" || track.outcome === "uncertain")
      ? catalog.t("review.scored").arg(name).arg(percent(track.score)) : name
  }
  function statusColor(track) {
    if (!track || track.queued || track.skipped || track.chosen) return foreground
    if (track.outcome === "error" || track.outcome === "missing") return Commons.Color.urgent
    if (track.outcome === "uncertain") return Commons.Color.warning
    return foreground
  }

  // Read from `tracks`: `lookup` may not have followed the change yet when a handler runs.
  function isQueued(index) { return index >= 0 && tracks.some(track => track.index === index && track.queued) }
  onTracksChanged: {
    if (expanded >= 0 && !tracks.some(track => track.index === expanded)) expanded = -1
    // The open track was just queued: go on to the next one that needs a decision.
    if (expanded >= 0 && !openQueued && isQueued(expanded) && visible) openFirst()
    if (expanded < 0 && visible) openFirst()
    openQueued = isQueued(expanded)
    sync()
  }
  onAllChanged: sync()
  onExpandedChanged: { openQueued = isQueued(expanded); sync() }
  onVisibleChanged: if (visible) { all = false; exporting = false; openFirst(); sync() }
  Component.onCompleted: sync()

  ListModel { id: rowsModel }

  RowLayout {
    visible: page.tracks.length > 0
    Layout.fillWidth: true
    spacing: Style.space(6)
    Action {
      selected: page.all
      text: page.catalog.t("review.all")
      onClicked: page.all = !page.all
    }
    Label {
      visible: page.flow.matching
      muted: true
      color: page.foreground
      text: page.flow.matchTotal > 0
        ? page.catalog.t("spotify.matching").arg(page.count(page.flow.matchDone)).arg(page.count(page.flow.matchTotal))
        : page.catalog.t("spotify.stepMatching")
    }
    Item { visible: !page.flow.matching; Layout.fillWidth: true }
    Action {
      visible: page.flow.matching
      text: page.catalog.t("spotify.cancel")
      onClicked: page.flow.stopWork()
    }
    Action {
      visible: page.canRetry && !page.flow.matching
      enabled: !page.flow.working
      text: page.catalog.t("review.retry")
      onClicked: page.flow.retryMissing()
    }
    Action {
      visible: !page.flow.matching
      selected: page.exporting
      text: page.catalog.t("review.export")
      onClicked: {
        page.exporting = !page.exporting
        if (page.exporting) target.forceActiveFocus()
      }
    }
  }

  // The match list as a file: written once by the backend, never over an existing file.
  RowLayout {
    visible: page.exporting && page.tracks.length > 0
    Layout.fillWidth: true
    spacing: Style.space(6)
    Action { text: page.catalog.t("review.exportCsv"); selected: page.format === "csv"; onClicked: page.format = "csv" }
    Action { text: page.catalog.t("review.exportJson"); selected: page.format === "json"; onClicked: page.format = "json" }
    Action { text: page.catalog.t("review.exportLinks"); selected: page.format === "links"; onClicked: page.format = "links" }
    TextField {
      id: target
      Layout.fillWidth: true
      Layout.minimumWidth: 0
      foreground: page.foreground
      maximumLength: 4096
      placeholderText: page.catalog.t("review.exportPath")
      onAccepted: if (save.enabled) save.clicked()
    }
    Action {
      id: save
      enabled: !page.flow.working && /^(?:\/|~\/)./.test(target.text.trim())
      text: page.catalog.t("review.exportSave")
      onClicked: page.flow.exportList(page.format, target.text.trim())
    }
  }
  Label {
    visible: page.exporting && !!page.flow.exported
    Layout.fillWidth: true
    color: page.foreground
    muted: true
    wrapMode: Text.WrapAnywhere
    maximumLineCount: 3
    text: page.flow.exported ? page.fill(page.catalog.t("review.exported"),
      [page.count(page.flow.exported.rows), page.flow.exported.path]) : ""
  }

  EmptyState {
    visible: rowsModel.count === 0
    icon: "\u{F012C}"
    text: page.catalog.t("review.empty")
  }

  ListView {
    id: list
    Layout.fillWidth: true
    Layout.preferredHeight: Math.min(contentHeight, Style.space(470))
    visible: count > 0
    clip: true
    boundsBehavior: Flickable.StopAtBounds
    spacing: Style.space(2)
    model: rowsModel
    Controls.ScrollBar.vertical: Controls.ScrollBar {}
    delegate: Item {
      id: line
      required property int row
      readonly property var track: page.lookup[row] || null
      readonly property bool open: page.expanded === row
      function toggle() { page.expanded = open ? -1 : row }
      width: ListView.view.width
      height: (open ? detail.implicitHeight : summary.implicitHeight) + Style.space(open ? 0 : 12)

      // Collapsed: one row that opens the track.
      Rectangle {
        visible: !line.open
        anchors.fill: parent
        radius: Style.cornerRadius
        color: Qt.alpha(page.foreground, summaryArea.activeFocus ? 0.12 : pointer.containsMouse ? 0.06 : 0)
        Rectangle {
          anchors.bottom: parent.bottom
          width: parent.width
          height: 1
          color: Qt.alpha(page.foreground, 0.1)
        }
      }
      Item {
        id: summaryArea
        visible: !line.open
        anchors.fill: parent
        activeFocusOnTab: true
        Accessible.role: Accessible.Button
        Accessible.name: line.track?.title || ""
        Keys.onReturnPressed: line.toggle()
        Keys.onEnterPressed: line.toggle()
        Keys.onSpacePressed: line.toggle()
        MouseArea {
          id: pointer
          anchors.fill: parent
          hoverEnabled: true
          cursorShape: Qt.PointingHandCursor
          onClicked: { summaryArea.forceActiveFocus(); line.toggle() }
        }
        RowLayout {
          id: summary
          anchors.left: parent.left
          anchors.right: parent.right
          anchors.verticalCenter: parent.verticalCenter
          anchors.rightMargin: Style.space(10)
          spacing: Style.space(8)
          ColumnLayout {
            Layout.fillWidth: true
            spacing: Style.space(2)
            Label { text: line.track?.title || ""; color: page.foreground; font.bold: true }
            Label {
              color: page.foreground
              muted: true
              text: line.track ? [line.track.artist, line.track.duration > 0 ? page.clock(line.track.duration) : "",
                page.statusText(line.track, true)].filter(part => part !== "").join(" · ") : ""
            }
          }
          Label {
            Layout.fillWidth: false
            text: Commons.I18n.rightToLeft ? "\u{F0141}" : "\u{F0142}"
            color: page.foreground
            muted: true
            font.pixelSize: Style.font.body
            elide: Text.ElideNone
          }
        }
      }

      // Open: the track with its candidates.
      Loader {
        id: detail
        active: line.open && !!line.track
        visible: active
        anchors.left: parent.left
        anchors.right: parent.right
        sourceComponent: Card {
          id: sheet
          foreground: page.foreground
          readonly property var track: line.track
          RowLayout {
            Layout.fillWidth: true
            spacing: Style.space(8)
            Label {
              Layout.fillWidth: false
              Layout.alignment: Qt.AlignTop
              text: page.count(line.row + 1)
              color: page.foreground
              muted: true
              elide: Text.ElideNone
            }
            ColumnLayout {
              Layout.fillWidth: true
              spacing: Style.space(2)
              Label { text: String(sheet.track.title || ""); color: page.foreground; font.bold: true }
              Label {
                color: page.foreground
                muted: true
                text: [sheet.track.artist, sheet.track.duration > 0 ? page.clock(sheet.track.duration) : ""]
                  .filter(part => part !== "").join(" · ")
              }
            }
            Label {
              Layout.fillWidth: false
              text: page.statusText(sheet.track, false)
              color: page.statusColor(sheet.track)
              elide: Text.ElideNone
            }
            IconAction {
              visible: !!sheet.track.spotifyId
              iconText: "\u{F03CC}"
              tooltipText: page.catalog.t("spotify.trackLink")
              onClicked: page.flow.openTrack(line.row)
            }
          }
          Label {
            visible: !!sheet.track.error
            Layout.leftMargin: Style.space(20)
            text: String(sheet.track.error || "")
            color: Commons.Color.urgent
            wrapMode: Text.Wrap
            maximumLineCount: 3
          }
          Label {
            visible: sheet.track.candidates.length === 0
            Layout.leftMargin: Style.space(20)
            text: page.catalog.t("spotify.noCandidates")
            color: page.foreground
            muted: true
          }
          Repeater {
            model: sheet.track.candidates
            delegate: RowLayout {
              id: option
              required property var modelData
              readonly property bool current: option.modelData.id !== "" && sheet.track.selected === option.modelData.id
              Layout.fillWidth: true
              Layout.leftMargin: Style.space(20)
              spacing: Style.space(6)
              Label {
                color: page.foreground
                font.bold: option.current
                text: [option.modelData.title, option.modelData.artist !== sheet.track.artist ? option.modelData.artist : "",
                  option.modelData.duration > 0 ? page.clock(option.modelData.duration) : ""].filter(part => part !== "").join(" · ")
              }
              Label {
                Layout.fillWidth: false
                text: page.catalog.t("review.percent").arg(page.percent(option.modelData.score))
                color: page.foreground
                muted: true
                elide: Text.ElideNone
              }
              Action {
                selected: option.current
                enabled: option.modelData.id !== "" && !page.flow.working && !sheet.track.queued
                text: option.current ? page.catalog.t("review.chosen") : page.catalog.t("spotify.use")
                onClicked: if (!option.current) page.flow.choose(line.row, option.modelData.id)
              }
              Action {
                enabled: option.modelData.id !== ""
                text: page.catalog.t("review.listen")
                onClicked: page.flow.listen(line.row, option.modelData.id)
              }
            }
          }
          RowLayout {
            Layout.fillWidth: true
            Layout.leftMargin: Style.space(20)
            spacing: Style.space(6)
            TextField {
              id: manual
              Layout.fillWidth: true
              Layout.minimumWidth: 0
              foreground: page.foreground
              maximumLength: 2048
              enabled: !sheet.track.queued
              placeholderText: page.catalog.t("review.paste")
              onAccepted: {
                if (text.trim() === "" || page.flow.working) return
                page.flow.chooseLink(line.row, text.trim())
                text = ""
              }
            }
            Action {
              visible: manual.text.trim() !== ""
              enabled: !page.flow.working
              text: page.catalog.t("spotify.use")
              onClicked: manual.accepted()
            }
            Action {
              visible: !!sheet.track.corrected && !sheet.track.queued
              enabled: !page.flow.working
              text: page.catalog.t("review.clear")
              onClicked: page.flow.clearChoice(line.row)
            }
            Action {
              enabled: !sheet.track.queued
              text: sheet.track.skipped ? page.catalog.t("review.include") : page.catalog.t("review.skip")
              onClicked: {
                const index = line.row, was = sheet.track.skipped
                page.flow.skip(index)
                if (!was) page.openFirst()
              }
            }
          }
        }
      }
    }
  }

  // Sign-in or network options would go along with every track: ask first.
  RowLayout {
    visible: page.gated && page.chosen > 0
    Layout.fillWidth: true
    spacing: Style.space(6)
    Label { text: page.catalog.t("spotify.authQueueHint"); color: page.foreground; wrapMode: Text.Wrap }
    Action {
      text: page.catalog.t("spotify.authConfirm")
      onClicked: page.flow.authConfirmed = true
    }
  }
  RowLayout {
    Layout.fillWidth: true
    spacing: Style.space(6)
    Action {
      visible: page.chosen > 0 || page.flow.queueing
      primary: true
      enabled: page.chosen > 0 && !page.gated && !page.flow.working && page.flow.ready
      text: page.chosen === 1 ? page.catalog.t("review.downloadOne")
        : page.catalog.t("review.download").arg(page.count(page.chosen))
      onClicked: page.flow.queueChosen()
    }
    Label {
      visible: page.flow.queueing
      text: page.catalog.t("spotify.stepQueueing")
      color: page.foreground
      muted: true
    }
    Item { visible: !page.flow.queueing; Layout.fillWidth: true }
    Action { text: page.catalog.t("review.done"); onClicked: page.closed() }
  }
}
