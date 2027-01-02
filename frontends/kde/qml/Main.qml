import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import dev.marcosfarias.podcastificator

Kirigami.ApplicationWindow {
    id: window

    title: qsTr("Podcastificator")
    width: 940
    height: 640
    minimumWidth: 360
    minimumHeight: 320
    visible: true

    property string libraryAction: ""
    property string operationError: ""
    readonly property string libraryState: library.state
    readonly property var projects: library.projectsJson ? JSON.parse(library.projectsJson) : []
    readonly property int projectCount: projects.length
    readonly property bool episodeLoaded: pageStack.currentItem instanceof EpisodePage
        && pageStack.currentItem.selection !== null

    // Exercised only by the installed Flatpak's --smoke test with a prepared two-word fixture.
    function verifyFirstEpisodeEdit() {
        const episode = pageStack.currentItem
        if (!episodeLoaded || !episode.clip || episode.clip.words.length < 2 ||
                episode.validCorrection("...") || !episode.validCorrection("Café"))
            return false
        const before = JSON.stringify(episode.selection.clips)
        episode.chooseWord(0, false)
        const original = episode.selectedOriginal
        episode.toggleWord(0)
        if (!episode.dirty || !episode.undoPending() || episode.dirty)
            return false
        if (!episode.redoPending() || !episode.dirty || !episode.undoPending() || episode.dirty)
            return false
        episode.toggleWord(0)
        const cuts = JSON.stringify(episode.selection.cut)
        episode.correctWord(0, "corrected")
        if (episode.selectedText !== "corrected" || JSON.stringify(episode.selection.clips) !== before ||
                JSON.stringify(episode.selection.cut) !== cuts)
            return false
        episode.clearCorrection(0)
        if (episode.selectedText !== original || JSON.stringify(episode.selection.cut) !== cuts
                || episode.clock(65) !== "1:05"
                || episode.findingText({kind: "hard_cut", start: 65}).indexOf("1:05") < 0)
            return false
        const suggestion = {clip: episode.activeClip, words: [1], text: ["everyone"]}
        episode.suggestions = {corrections: [suggestion], proposals: []}
        episode.acceptSuggestion(suggestion, true)
        // Overlapping AI proposals can be accepted twice. A no-op must not erase redo.
        episode.toggleWord(0)
        if (!episode.undoPending() || !episode.redoStack.length)
            return false
        const undoCount = episode.undoStack.length
        const redoCount = episode.redoStack.length
        const dirtyBefore = episode.dirty
        const noOp = {clip: episode.activeClip, words: [1], text: ["everyone"]}
        episode.suggestions = {corrections: [noOp], proposals: []}
        episode.acceptSuggestion(noOp, true)
        if (episode.undoStack.length !== undoCount || episode.redoStack.length !== redoCount ||
                episode.dirty !== dirtyBefore)
            return false
        if (episode.wordText(1) !== "everyone" || !episode.undoPending() || episode.wordText(1) === "everyone")
            return false
        if (!episode.redoPending() || episode.wordText(1) !== "everyone" || !episode.undoPending())
            return false
        const kept = episode.selection
        episode.selection = null
        episode.resetHistory()
        if (episode.undoStack.length || episode.redoStack.length || episode.undoPending() || episode.redoPending())
            return false
        episode.selection = kept
        episode.resetHistory()
        if (episode.undoStack.length !== 0)
            return false
        episode.inspection = {name: "smoke.mp3", url: "file:///tmp/smoke.mp3", scoreStatus: "current",
            waveform: {duration: 1, min: [-0.2], max: [0.2], silences: []},
            findings: [{kind: "hard_cut", start: 0.2}]}
        episode.seekExport(0.2)
        if (episode.pendingSeek !== 0.2)
            episode.applyPendingSeek()
        episode.clearInspection()
        return episode.inspection === null && episode.pendingSeek < 0
    }

    function openFirstEpisode() {
        if (projects.length > 0)
            pageStack.push(detailsPage, { project: projects[0], runner: runner })
    }

    onClosing: function(close) {
        if (runner.busy) {
            close.accepted = false
            closeWarning.open()
        }
    }

    Operation { id: runner }

    Connections {
        target: runner
        function onFinished(json, error) {
            const action = window.libraryAction
            window.libraryAction = ""
            window.operationError = error
            if (error || !action)
                return
            const data = JSON.parse(json)
            if (action === "formats") {
                formats.model = data.formats
                newEpisode.open()
            } else if (action === "create") {
                library.refresh()
                window.pageStack.push(detailsPage, { project: data, runner: runner })
            }
        }
    }

    footer: Controls.ToolBar {
        visible: runner.busy || !!window.operationError
        height: visible ? implicitHeight : 0
        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: Kirigami.Units.largeSpacing
            anchors.rightMargin: Kirigami.Units.largeSpacing
            Controls.BusyIndicator {
                running: runner.busy
                visible: running
                implicitWidth: Kirigami.Units.gridUnit * 2
                Accessible.name: qsTr("Operation in progress")
            }
            Controls.Label {
                Layout.fillWidth: true
                text: runner.busy ? (runner.progress || qsTr("Working…")) : window.operationError
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
            }
            Controls.Button {
                objectName: "cancelOperation"
                text: qsTr("Cancel")
                visible: runner.cancellable
                onClicked: runner.cancel()
            }
            Controls.Button {
                text: qsTr("Dismiss")
                visible: !runner.busy
                onClicked: window.operationError = ""
            }
        }
    }

    Kirigami.Dialog {
        id: newEpisode
        title: qsTr("New episode")
        standardButtons: Kirigami.Dialog.Cancel
        ColumnLayout {
            Controls.TextField {
                id: episodeTitle
                Layout.fillWidth: true
                Accessible.name: qsTr("Episode title")
                placeholderText: qsTr("Episode title")
            }
            Controls.ComboBox {
                id: formats
                Layout.fillWidth: true
                textRole: "title"
                valueRole: "id"
                Accessible.name: qsTr("Show format")
            }
            Controls.Button {
                text: qsTr("Create")
                enabled: !runner.busy && episodeTitle.text.trim().length > 0 && formats.currentIndex >= 0
                onClicked: {
                    window.libraryAction = "create"
                    runner.run(JSON.stringify(["project", "create", episodeTitle.text.trim(), "-f", formats.currentValue]), "", false)
                    newEpisode.close()
                    episodeTitle.clear()
                }
            }
        }
    }

    Kirigami.PromptDialog {
        id: closeWarning
        title: qsTr("Operation in progress")
        subtitle: qsTr("Wait for the current operation to finish, or cancel it when available.")
        standardButtons: Kirigami.Dialog.Ok
    }

    Library {
        id: library
        Component.onCompleted: refresh()
    }

    function stageLabel(stage) {
        switch (stage) {
        case "audio": return qsTr("Waiting for recordings")
        case "prepare": return qsTr("Needs preparation")
        case "edit": return qsTr("Ready to edit")
        case "done": return qsTr("Exported")
        default: return qsTr("Unknown stage")
        }
    }

    pageStack.initialPage: Kirigami.ScrollablePage {
        id: libraryPage
        title: qsTr("Episodes")

        actions: [
            Kirigami.Action {
                text: qsTr("New episode")
                icon.name: "document-new"
                enabled: !runner.busy
                onTriggered: {
                    window.libraryAction = "formats"
                    runner.run(JSON.stringify(["formats"]), "", false)
                }
            },
            Kirigami.Action {
                text: qsTr("Refresh")
                icon.name: "view-refresh"
                enabled: library.state !== "loading" && !runner.busy
                onTriggered: library.refresh()
            },
            Kirigami.Action {
                text: qsTr("Settings")
                icon.name: "settings-configure"
                enabled: !runner.busy
                onTriggered: window.pageStack.push(setupPage, { runner: runner })
            }
        ]

        ListView {
            id: list
            model: library.state === "ready" ? window.projects : []
            clip: true
            keyNavigationEnabled: true
            delegate: Controls.ItemDelegate {
                id: row
                required property var modelData
                width: ListView.view.width
                Accessible.name: heading.text
                Accessible.description: subtitle.text
                contentItem: ColumnLayout {
                    spacing: Kirigami.Units.smallSpacing / 2
                    Controls.Label {
                        id: heading
                        Layout.fillWidth: true
                        text: row.modelData.title
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                        font.bold: true
                    }
                    Controls.Label {
                        id: subtitle
                        Layout.fillWidth: true
                        text: row.modelData.error
                            ? qsTr("Project unavailable • %1").arg(row.modelData.name)
                            : [window.stageLabel(row.modelData.stage), row.modelData.format,
                               row.modelData.date].filter(Boolean).join(" • ")
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                    }
                }
                enabled: !runner.busy
                onClicked: window.pageStack.push(detailsPage, { project: row.modelData, runner: runner })
            }

            Kirigami.PlaceholderMessage {
                anchors.centerIn: parent
                width: Math.min(parent.width - Kirigami.Units.largeSpacing * 2, Kirigami.Units.gridUnit * 26)
                visible: library.state !== "loading" && library.state !== "ready"
                icon.name: library.state === "empty" ? "folder-music" : "dialog-warning"
                text: {
                    switch (library.state) {
                    case "empty": return qsTr("No episodes yet")
                    case "missing": return qsTr("Podcastificator CLI is missing")
                    case "incompatible": return qsTr("Incompatible CLI protocol")
                    case "invalid": return qsTr("Invalid response from the CLI")
                    case "timeout": return qsTr("The library took too long to load")
                    default: return qsTr("Could not load episodes")
                    }
                }
                explanation: {
                    switch (library.state) {
                    case "empty": return qsTr("Create an episode, then import your recordings.")
                    case "missing": return qsTr("Install the Podcastificator CLI and make it available on PATH.")
                    case "incompatible": return qsTr("This frontend expects version 1. The CLI returned version %1.").arg(library.detail)
                    default: return qsTr("Check the episode folder and refresh.")
                    }
                }
            }

            Controls.BusyIndicator {
                anchors.centerIn: parent
                running: library.state === "loading"
                visible: running
                Accessible.name: qsTr("Loading episodes")
            }
        }
    }

    Component {
        id: detailsPage
        EpisodePage { onLibraryChanged: library.refresh() }
    }

    Component {
        id: setupPage
        SetupPage { onLibraryChanged: library.refresh() }
    }
}
