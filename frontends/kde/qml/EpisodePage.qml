import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Dialogs
import QtQuick.Layouts
import QtMultimedia
import org.kde.kirigami as Kirigami
import dev.marcosfarias.podcastificator

Kirigami.ScrollablePage {
    id: page
    required property var project
    required property Operation runner
    signal libraryChanged()
    property var info: project
    property var selection: null
    property string activeClip: ""
    property string action: ""
    property string feedback: ""
    property bool failed: false
    property bool dirty: false
    property var timeline: []
    property var score: null
    property var suggestions: null
    readonly property var clip: selection && activeClip ? selection.clips[activeClip] : null
    readonly property bool available: !!project.path && !project.error
    readonly property int currentWord: wordAt(player.position / 1000)

    title: project.title

    function wordAt(position) {
        const spans = timeline
        let low = 0
        let high = spans.length
        while (low < high) {
            const mid = (low + high) >> 1
            if (spans[mid][0] <= position)
                low = mid + 1
            else
                high = mid
        }
        const word = low > 0 ? spans[low - 1] : null
        return word && word[2] === activeClip && position <= word[1] ? word[3] : -1
    }

    function run(name, args, body, events) {
        if (runner.busy)
            return
        action = name
        feedback = ""
        failed = false
        runner.run(JSON.stringify(args), body ? JSON.stringify(body) : "", !!events)
    }

    function reload() {
        run("info", ["project", "info", project.path])
    }

    function loadSelection() {
        player.stop()
        timeline = []
        run("show", ["edit", "show", project.path])
    }

    function toggleWord(index) {
        const data = selection
        const cut = data.cut[activeClip] || []
        data.cut[activeClip] = cut.includes(index) ? cut.filter(i => i !== index) : cut.concat(index)
        selection = Object.assign({}, data)
        dirty = true
    }

    function moveClip(delta) {
        const order = selection.order.slice()
        const index = order.indexOf(activeClip)
        const target = index + delta
        if (target < 0 || target >= order.length)
            return
        const item = order.splice(index, 1)[0]
        order.splice(target, 0, item)
        selection = Object.assign({}, selection, { order: order })
        dirty = true
    }

    Component.onCompleted: {
        if (available)
            reload()
    }

    Connections {
        target: page.runner
        function onFinished(json, error) {
            const action = page.action
            if (!action)
                return
            page.action = ""
            if (error) {
                page.feedback = error
                page.failed = true
                return
            }
            const result = JSON.parse(json)
            switch (action) {
            case "info":
                page.info = result.project
                if (["edit", "done"].includes(page.info.stage) && !page.dirty)
                    page.loadSelection()
                break
            case "show":
                page.selection = result
                page.activeClip = result.order.includes(page.activeClip) ? page.activeClip : (result.order[0] || "")
                page.dirty = false
                break
            case "save":
                page.selection = Object.assign({}, page.selection, { revision: result.revision })
                page.dirty = false
                page.feedback = qsTr("Transcript saved.")
                break
            case "undo":
            case "restore":
                page.loadSelection()
                break
            case "import":
            case "prepare":
                page.selection = null
                page.libraryChanged()
                page.reload()
                break
            case "render":
                page.score = result.score
                page.libraryChanged()
                page.reload()
                break
            case "listen":
                page.timeline = result.words
                player.source = result.url
                player.play()
                break
            case "check":
                page.score = result.score
                page.feedback = result.warnings.join("\n") || qsTr("Quality check complete.")
                break
            case "ai":
                page.suggestions = result.result
                break
            }
        }
    }

    MediaPlayer {
        id: player
        audioOutput: AudioOutput {}
        onErrorOccurred: function(error, errorString) {
            page.feedback = errorString
            page.failed = true
        }
    }

    FileDialog {
        id: importDialog
        title: qsTr("Import recordings")
        fileMode: FileDialog.OpenFiles
        nameFilters: [qsTr("Audio files (*.wav *.mp3 *.m4a *.ogg *.opus *.flac *.aac *.webm *.mp4 *.amr *.3gp)"), qsTr("All files (*)")]
        onAccepted: {
            const paths = selectedFiles.map(url => {
                const text = url.toString()
                if (text.startsWith("file:///"))
                    return decodeURIComponent(text.substring(7))
                return ""
            })
            if (paths.some(path => !path)) {
                page.feedback = qsTr("Select local audio files.")
                page.failed = true
                return
            }
            page.run("import", ["project", "import", page.project.path].concat(paths))
        }
    }

    ColumnLayout {
        spacing: Kirigami.Units.largeSpacing

        Controls.Label {
            Layout.fillWidth: true
            text: page.info.error || [page.info.format, page.info.date].filter(Boolean).join(" • ")
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            visible: text.length > 0
        }

        Flow {
            Layout.fillWidth: true
            spacing: Kirigami.Units.smallSpacing
            enabled: page.available && !runner.busy
            Controls.Button {
                objectName: "importAudio"
                text: qsTr("Import")
                icon.name: "document-import"
                enabled: !page.dirty
                onClicked: importDialog.open()
            }
            Controls.Button {
                objectName: "prepareEpisode"
                text: qsTr("Prepare")
                icon.name: "media-record"
                enabled: !page.dirty && (page.info.clips || []).length > 0
                onClicked: page.run("prepare", ["prepare", page.project.path], null, true)
            }
            Controls.Button {
                objectName: "renderEpisode"
                text: qsTr("Export")
                icon.name: "document-export"
                enabled: page.selection !== null && !page.dirty
                onClicked: page.run("render", ["render", page.project.path], null, true)
            }
        }

        Controls.Label {
            Layout.fillWidth: true
            text: qsTr("%1 recordings").arg((page.info.clips || []).length)
            visible: page.available
        }
        RowLayout {
            visible: runner.busy && page.action.length > 0
            Layout.fillWidth: true
            Controls.BusyIndicator { running: parent.visible; implicitWidth: Kirigami.Units.gridUnit * 2 }
            Controls.Label {
                Layout.fillWidth: true
                text: runner.progress || qsTr("Working…")
                wrapMode: Text.Wrap
                textFormat: Text.PlainText
            }
            Controls.Button {
                objectName: "cancelOperation"
                text: qsTr("Cancel")
                visible: runner.cancellable
                onClicked: runner.cancel()
            }
        }
        Kirigami.InlineMessage {
            Layout.fillWidth: true
            visible: page.feedback.length > 0
            text: page.feedback
            type: page.failed ? Kirigami.MessageType.Error : Kirigami.MessageType.Information
        }

        Controls.GroupBox {
            title: qsTr("Transcript")
            visible: page.selection !== null
            Layout.fillWidth: true
            ColumnLayout {
                anchors.fill: parent
                Flow {
                    Layout.fillWidth: true
                    spacing: Kirigami.Units.smallSpacing
                    enabled: !runner.busy
                    Controls.ComboBox {
                        id: clips
                        Accessible.name: qsTr("Clip")
                        model: page.selection ? page.selection.order : []
                        currentIndex: model.indexOf(page.activeClip)
                        onActivated: page.activeClip = currentText
                    }
                    Controls.Button {
                        text: qsTr("Earlier")
                        enabled: clips.currentIndex > 0
                        onClicked: page.moveClip(-1)
                    }
                    Controls.Button {
                        text: qsTr("Later")
                        enabled: clips.currentIndex >= 0 && clips.currentIndex < clips.count - 1
                        onClicked: page.moveClip(1)
                    }
                    Controls.CheckBox {
                        text: qsTr("Drop clip")
                        checked: page.selection ? page.selection.dropped.includes(page.activeClip) : false
                        enabled: !!page.clip
                        onToggled: {
                            const values = page.selection.dropped
                            page.selection = Object.assign({}, page.selection, { dropped:
                                checked ? values.concat(page.activeClip) : values.filter(x => x !== page.activeClip) })
                            page.dirty = true
                        }
                    }
                }
                Flow {
                    Layout.fillWidth: true
                    spacing: Kirigami.Units.smallSpacing / 2
                    enabled: !runner.busy
                    Repeater {
                        model: page.clip ? page.clip.words : []
                        Controls.Button {
                            required property var modelData
                            required property int index
                            readonly property bool cut: page.selection
                                ? (page.selection.cut[page.activeClip] || []).includes(index) : false
                            text: page.selection
                                ? ((page.selection.text[page.activeClip] || {})[index] || modelData.t) : modelData.t
                            font.strikeout: cut
                            flat: page.currentWord !== index
                            highlighted: page.currentWord === index
                            Accessible.description: cut ? qsTr("Excluded") : qsTr("Included")
                            onClicked: page.toggleWord(index)
                        }
                    }
                }
                Flow {
                    Layout.fillWidth: true
                    spacing: Kirigami.Units.smallSpacing
                    enabled: !runner.busy
                    Controls.Button {
                        objectName: "saveEdits"
                        text: qsTr("Save edits")
                        enabled: page.dirty
                        onClicked: page.run("save", ["edit", "apply", page.project.path, "-"], page.selection)
                    }
                    Controls.Button {
                        objectName: "undoEdits"
                        text: qsTr("Undo")
                        onClicked: {
                            if (page.dirty) page.loadSelection()
                            else page.run("undo", ["edit", "undo", page.project.path, "--revision", page.selection.revision])
                        }
                    }
                    Controls.Button {
                        objectName: "playPreview"
                        text: player.playbackState === MediaPlayer.PlayingState ? qsTr("Stop preview") : qsTr("Play preview")
                        onClicked: {
                            if (player.playbackState === MediaPlayer.PlayingState) {
                                player.stop()
                                return
                            }
                            player.source = ""
                            const path = runner.previewPath()
                            if (path)
                                page.run("listen", ["edit", "listen", page.project.path, "-", "--out", path], page.selection)
                        }
                    }
                }
                Controls.Slider {
                    Layout.fillWidth: true
                    visible: player.duration > 0
                    to: Math.max(1, player.duration)
                    value: player.position
                    enabled: player.seekable
                    Accessible.name: qsTr("Preview position")
                    onMoved: player.position = value
                }
            }
        }

        Controls.GroupBox {
            Layout.fillWidth: true
            title: qsTr("Export history")
            visible: (page.info.renders || []).length > 0
            ColumnLayout {
                anchors.fill: parent
                Repeater {
                    model: page.info.renders || []
                    RowLayout {
                        id: exportRow
                        required property var modelData
                        Layout.fillWidth: true
                        Controls.Label {
                            Layout.fillWidth: true
                            text: exportRow.modelData.name + (exportRow.modelData.score === null ? "" :
                                qsTr(" • Score %1").arg(exportRow.modelData.score))
                            textFormat: Text.PlainText
                            elide: Text.ElideRight
                        }
                        Controls.Button {
                            objectName: "checkExport"
                            text: qsTr("Check")
                            enabled: !runner.busy
                            onClicked: page.run("check", ["check", page.project.path, "--out",
                                page.project.path + "/out/" + exportRow.modelData.name])
                        }
                        Controls.Button {
                            text: qsTr("Restore cuts")
                            enabled: !runner.busy && !!page.selection && !page.dirty
                            onClicked: page.run("restore", ["edit", "restore", page.project.path,
                                exportRow.modelData.name, "--revision", page.selection.revision])
                        }
                    }
                }
                Controls.Label {
                    Layout.fillWidth: true
                    visible: page.score !== null
                    text: page.score ? qsTr("Quality score %1/100").arg(page.score.overall) : ""
                    wrapMode: Text.Wrap
                }
            }
        }

        Controls.GroupBox {
            Layout.fillWidth: true
            title: qsTr("AI suggestions")
            visible: page.selection !== null
            ColumnLayout {
                anchors.fill: parent
                RowLayout {
                    Controls.ComboBox {
                        id: feature
                        Accessible.name: qsTr("Suggestion type")
                        textRole: "label"
                        valueRole: "key"
                        model: [{key: "retakes", label: qsTr("Retakes")}, {key: "fillers", label: qsTr("Fillers")},
                            {key: "corrections", label: qsTr("Corrections")}, {key: "names", label: qsTr("Names")},
                            {key: "fit-cuts", label: qsTr("Cuts to fit")}, {key: "summary", label: qsTr("Episode notes")}]
                    }
                    Controls.Button {
                        text: qsTr("Generate")
                        enabled: !runner.busy && !page.dirty
                        onClicked: page.run("ai", ["ai", "suggest", page.project.path, feature.currentValue])
                    }
                }
                Controls.Label {
                    Layout.fillWidth: true
                    visible: page.suggestions !== null
                    text: page.suggestions ? (page.suggestions.text || JSON.stringify(page.suggestions, null, 2)) : ""
                    textFormat: Text.PlainText
                    wrapMode: Text.WrapAnywhere
                }
            }
        }
    }
}
