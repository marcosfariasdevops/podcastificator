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

    readonly property string libraryState: library.state
    readonly property var projects: library.projectsJson ? JSON.parse(library.projectsJson) : []
    readonly property int projectCount: projects.length
    readonly property bool episodeLoaded: pageStack.currentItem instanceof EpisodePage
        && pageStack.currentItem.selection !== null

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
                    case "empty": return qsTr("Create an episode with the Podcastificator CLI, then refresh.")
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
