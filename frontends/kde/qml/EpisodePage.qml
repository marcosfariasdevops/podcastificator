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
    property int selectedWord: -1
    onActiveClipChanged: selectedWord = -1
    readonly property bool wordSelected: !!clip && selectedWord >= 0 && selectedWord < clip.words.length
    readonly property bool selectedCut: wordSelected && (selection.cut[activeClip] || []).includes(selectedWord)
    readonly property string selectedOriginal: wordSelected ? clip.words[selectedWord].t : ""
    readonly property string selectedText: wordSelected ? wordText(selectedWord) : ""
    property string action: ""
    property string feedback: ""
    property bool failed: false
    property bool dirty: false
    property var undoStack: []
    property var redoStack: []
    property var savedEdit: null
    property var timeline: []
    property var score: null
    property var inspection: null
    property string inspectingName: ""
    property real pendingSeek: -1
    property var suggestions: null
    property var splitPlan: null
    property var splitLabels: []
    property string splitClip: ""
    property string splitRevision: ""
    readonly property var clip: selection && activeClip ? selection.clips[activeClip] : null
    readonly property bool available: !!project.path && !project.error
    readonly property var playingWord: wordAt(player.position / 1000)
    readonly property int currentWord: playingWord && playingWord[2] === activeClip ? playingWord[3] : -1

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
        return word && position <= word[1] ? word : null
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
        suggestions = null
        run("show", ["edit", "show", project.path])
    }

    function editState(data) {
        return JSON.parse(JSON.stringify({
            cut: data.cut || {}, text: data.text || {}, dropped: data.dropped || [],
            order: data.order || [], revision: data.revision
        }))
    }

    function sameEdit(a, b) {
        return JSON.stringify(a) === JSON.stringify(b)
    }

    function resetHistory() {
        undoStack = []
        redoStack = []
        savedEdit = selection ? editState(selection) : null
    }

    function remember() {
        if (!selection)
            return
        undoStack = undoStack.concat([editState(selection)])
        redoStack = []
    }

    function applyEdit(state) {
        player.stop()
        timeline = []
        selection = Object.assign({}, selection, state)
        dirty = !savedEdit || !sameEdit(editState(selection), savedEdit)
    }

    function undoPending() {
        if (runner.busy || !selection)
            return false
        if (undoStack.length) {
            redoStack = redoStack.concat([editState(selection)])
            const previous = undoStack[undoStack.length - 1]
            undoStack = undoStack.slice(0, -1)
            applyEdit(previous)
            return true
        }
        return false
    }

    function redoPending() {
        if (runner.busy || !selection || !redoStack.length)
            return false
        undoStack = undoStack.concat([editState(selection)])
        const next = redoStack[redoStack.length - 1]
        redoStack = redoStack.slice(0, -1)
        applyEdit(next)
        return true
    }

    function changed(data) {
        if (!selection || sameEdit(editState(selection), editState(data)))
            return
        remember()
        player.stop()
        timeline = []
        selection = data
        dirty = !savedEdit || !sameEdit(editState(selection), savedEdit)
    }

    function wordText(index) {
        return (selection.text[activeClip] || {})[index] || clip.words[index].t
    }

    function chooseWord(index, focus) {
        if (!clip || index < 0 || index >= clip.words.length)
            return
        selectedWord = index
        if (focus) {
            const item = wordRepeater.itemAt(index)
            if (item)
                item.forceActiveFocus()
        }
    }

    function normalizedCorrection(text) {
        return text.trim().replace(/\s+/g, " ")
    }

    function hasLexicalText(text) {
        // Qt's JS engine version can vary; use Unicode properties when supported.
        try {
            const word = new RegExp("[\\p{L}\\p{N}_]", "u")
            if (word.test("á") && word.test("中") && !word.test("."))
                return word.test(text)
        } catch (error) {
            // Fall back to letters with case, digits and common uncased scripts.
        }
        return Array.from(text).some(c => /[A-Za-z0-9_]/.test(c) ||
            c.toUpperCase() !== c.toLowerCase() ||
            /[\u05d0-\u05ea\u0620-\u064a\u0660-\u0669\u3041-\u30fa\u3400-\u9fff\uac00-\ud7af]/.test(c))
    }

    function validCorrection(text) {
        const normalized = normalizedCorrection(text)
        return hasLexicalText(normalized) && !/[~{}<>]/.test(normalized)
    }

    function correctWord(index, text) {
        if (runner.busy || !clip || index < 0 || index >= clip.words.length || !hasLexicalText(clip.words[index].t) || !validCorrection(text))
            return
        const normalized = normalizedCorrection(text)
        if (normalized === wordText(index))
            return
        const all = Object.assign({}, selection.text)
        const words = Object.assign({}, all[activeClip] || {})
        if (normalized === clip.words[index].t)
            delete words[index]
        else
            words[index] = normalized
        if (Object.keys(words).length)
            all[activeClip] = words
        else
            delete all[activeClip]
        changed(Object.assign({}, selection, { text: all }))
    }

    function clearCorrection(index) {
        if (runner.busy || !clip || index < 0 || index >= clip.words.length)
            return
        const all = Object.assign({}, selection.text)
        const words = Object.assign({}, all[activeClip] || {})
        if (!(index in words))
            return
        delete words[index]
        if (Object.keys(words).length)
            all[activeClip] = words
        else
            delete all[activeClip]
        changed(Object.assign({}, selection, { text: all }))
    }

    function openCorrection() {
        if (!wordSelected || runner.busy || !hasLexicalText(selectedOriginal))
            return
        player.stop()
        correctionDialog.clipId = activeClip
        correctionDialog.wordIndex = selectedWord
        correctionDialog.revision = selection.revision
        correctionText.text = selectedText
        correctionDialog.open()
    }

    function findWord() {
        if (!clip || !clip.words.length || runner.busy)
            return
        const query = wordSearch.text.trim().toLocaleLowerCase()
        if (!query.length)
            return
        for (let offset = 1; offset <= clip.words.length; ++offset) {
            const i = (selectedWord + offset) % clip.words.length
            if (wordText(i).toLocaleLowerCase().includes(query) ||
                    clip.words[i].t.toLocaleLowerCase().includes(query)) {
                chooseWord(i, true)
                feedback = ""
                return
            }
        }
        feedback = qsTr("No matching word in this clip.")
        failed = false
    }

    function toggleWord(index) {
        if (runner.busy || !clip || index < 0 || index >= clip.words.length)
            return
        const data = Object.assign({}, selection.cut)
        const cut = data[activeClip] || []
        data[activeClip] = cut.includes(index) ? cut.filter(i => i !== index) : cut.concat(index)
        changed(Object.assign({}, selection, { cut: data }))
    }

    function acceptSuggestion(item, correction) {
        if (!selection.clips[item.clip])
            return
        if (correction) {
            const text = Object.assign({}, selection.text)
            const words = Object.assign({}, text[item.clip] || {})
            item.words.forEach((index, offset) => words[index] = item.text[offset])
            text[item.clip] = words
            changed(Object.assign({}, selection, { text: text }))
        } else {
            const cut = Object.assign({}, selection.cut)
            cut[item.clip] = Array.from(new Set((cut[item.clip] || []).concat(item.words)))
            changed(Object.assign({}, selection, { cut: cut }))
        }
        activeClip = item.clip
        if (suggestions) {
            const remaining = Object.assign({}, suggestions)
            const key = correction ? "corrections" : "proposals"
            remaining[key] = (remaining[key] || []).filter(entry => entry !== item)
            suggestions = remaining
        }
    }

    function clock(seconds) {
        const total = Math.max(0, Math.floor(seconds || 0))
        const minutes = Math.floor(total / 60)
        const rest = total % 60
        return minutes + ":" + (rest < 10 ? "0" : "") + rest
    }

    function findingText(finding) {
        if (!finding)
            return ""
        if (finding.kind === "dead_air")
            return qsTr("Dead air %1–%2").arg(clock(finding.start)).arg(clock(finding.end))
        if (finding.kind === "hard_cut")
            return qsTr("Hard cut at %1").arg(clock(finding.start))
        if (finding.kind === "filler")
            return qsTr("Filler “%1” at %2").arg(finding.text).arg(clock(finding.start))
        return qsTr("Finding at %1").arg(clock(finding.start))
    }

    function clearInspection() {
        inspection = null
        inspectingName = ""
        pendingSeek = -1
        exportPlayer.stop()
        exportPlayer.source = ""
    }

    function inspectExport(name) {
        player.stop()
        clearInspection()
        inspectingName = name
        run("inspect", ["project", "inspect-render", project.path, name, "--max-points", "512"], null, true)
    }

    function playExport() {
        if (!inspection || !inspection.url)
            return
        player.stop()
        exportPlayer.source = inspection.url
        exportPlayer.play()
        applyPendingSeek()
    }

    function applyPendingSeek() {
        if (pendingSeek < 0 || !inspection)
            return
        if (!exportPlayer.seekable)
            return
        exportPlayer.position = Math.max(0, Math.min(inspection.waveform.duration, pendingSeek)) * 1000
        pendingSeek = -1
    }

    function seekExport(seconds) {
        if (!inspection)
            return
        pendingSeek = seconds
        playExport()
    }

    function previewSplit() {
        splitLabels = []
        if (splitMode.currentIndex === 2) {
            topicConsent.open()
            return
        }
        const args = ["clip", "split", project.path, splitClip, "--no-fill",
                      "--revision", splitRevision, "--dry-run"]
        if (splitMode.currentIndex === 0)
            args.push("--pieces", String(splitCount.value))
        else {
            const times = splitTimes.text.trim().split(/\s+/).filter(Boolean)
            if (!times.length) {
                feedback = qsTr("Enter at least one split time.")
                failed = true
                return
            }
            for (const time of times)
                args.push("--at", time)
        }
        args.push("--selection", "-")
        run("split-preview", args, selection)
    }

    function suggestTopics() {
        run("split-topics", ["ai", "topics", project.path, splitClip,
            "--revision", splitRevision, "--pieces", String(splitCount.value),
            "--selection", "-"], selection)
    }

    function reviewTopics(data) {
        const proposal = data.result
        if (!selection || data.revision !== splitRevision || selection.revision !== splitRevision ||
                !proposal || proposal.clip !== splitClip || !Array.isArray(proposal.cuts) ||
                !Array.isArray(proposal.labels) || proposal.cuts.length !== splitCount.value - 1 ||
                proposal.labels.length !== splitCount.value ||
                proposal.labels.some(label => typeof label !== "string") ||
                proposal.cuts.some((cut, i) => typeof cut !== "number" || !Number.isFinite(cut) ||
                    cut <= (i === 0 ? 0 : proposal.cuts[i - 1]))) {
            feedback = qsTr("Invalid or stale topic split preview.")
            failed = true
            return
        }
        splitLabels = proposal.labels.slice()
        const args = ["clip", "split", project.path, splitClip, "--no-fill",
                      "--revision", splitRevision, "--dry-run", "--selection", "-"]
        for (const cut of proposal.cuts)
            args.push("--at", String(cut))
        // Run the regular guarded preview before offering destructive confirmation.
        run("split-preview", args, selection)
    }

    function applySplit() {
        if (!splitPlan || !selection || selection.revision !== splitRevision)
            return
        if (dirty) {
            run("split-save", ["edit", "apply", project.path, "-"], selection)
            return
        }
        const args = ["clip", "split", project.path, splitClip, "--no-fill",
                      "--revision", splitRevision, "--selection", "-"]
        for (let i = 1; i < splitPlan.pieces.length; ++i)
            args.push("--at", String(splitPlan.pieces[i].start))
        run("split-apply", args, selection)
    }

    function moveClip(delta) {
        const order = selection.order.slice()
        const index = order.indexOf(activeClip)
        const target = index + delta
        if (target < 0 || target >= order.length)
            return
        const item = order.splice(index, 1)[0]
        order.splice(target, 0, item)
        changed(Object.assign({}, selection, { order: order }))
    }

    Shortcut {
        sequence: StandardKey.Save
        enabled: page.visible && page.dirty && !!page.selection && !runner.busy && !correctionDialog.visible && !splitDialog.visible && !confirmSplit.visible && !topicConsent.visible
        onActivated: page.run("save", ["edit", "apply", page.project.path, "-"], page.selection)
    }
    Shortcut {
        sequence: StandardKey.Find
        enabled: page.visible && !!page.clip && !runner.busy && !correctionDialog.visible && !splitDialog.visible && !confirmSplit.visible && !topicConsent.visible
        onActivated: { wordSearch.forceActiveFocus(); wordSearch.selectAll() }
    }
    Shortcut {
        sequence: StandardKey.Undo
        enabled: page.visible && !!page.selection && !runner.busy && !correctionDialog.visible && !splitDialog.visible && !confirmSplit.visible && !topicConsent.visible && !wordSearch.activeFocus
        onActivated: {
            if (!page.undoPending() && !page.dirty)
                page.run("undo", ["edit", "undo", page.project.path, "--revision", page.selection.revision])
        }
    }
    Shortcut {
        sequences: [StandardKey.Redo, "Ctrl+Y"]
        enabled: page.visible && !!page.selection && page.redoStack.length > 0 && !runner.busy && !correctionDialog.visible && !splitDialog.visible && !confirmSplit.visible && !topicConsent.visible && !wordSearch.activeFocus
        onActivated: page.redoPending()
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
                if (action === "inspect")
                    page.clearInspection()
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
                page.selectedWord = -1
                page.activeClip = result.order.includes(page.activeClip) ? page.activeClip : (result.order[0] || "")
                page.resetHistory()
                page.dirty = false
                break
            case "save":
                page.selection = Object.assign({}, page.selection, { revision: result.revision })
                page.resetHistory()
                page.dirty = false
                page.feedback = qsTr("Transcript saved.")
                break
            case "split-topics":
                page.reviewTopics(result)
                break
            case "split-preview":
                if (page.splitLabels.length && page.splitLabels.length !== result.pieces.length) {
                    page.feedback = qsTr("Topic labels do not match the split preview.")
                    page.failed = true
                    break
                }
                page.splitPlan = result
                confirmSplit.open()
                break
            case "split-save":
                page.selection = Object.assign({}, page.selection, { revision: result.revision })
                page.splitRevision = result.revision
                page.resetHistory()
                page.dirty = false
                page.applySplit()
                break
            case "split-apply":
                page.splitPlan = null
                page.dirty = false
                page.selection = null
                page.resetHistory()
                page.activeClip = result.pieces[0]
                page.libraryChanged()
                page.reload()
                break
            case "undo":
            case "restore":
                page.loadSelection()
                break
            case "import":
            case "prepare":
                player.stop()
                page.timeline = []
                page.selection = null
                page.resetHistory()
                page.suggestions = null
                page.libraryChanged()
                page.reload()
                break
            case "render":
                page.score = result.score
                page.libraryChanged()
                page.reload()
                break
            case "listen":
                page.pendingSeek = -1
                exportPlayer.stop()
                page.timeline = result.words
                player.source = result.url
                player.play()
                break
            case "inspect":
                if (result.name !== page.inspectingName)
                    break
                page.inspection = result
                page.feedback = result.scoreStatus === "current"
                    ? qsTr("Inspecting published export %1.").arg(result.name)
                    : qsTr("Published export %1 has a %2 quality score. Check it before jumping to findings.")
                        .arg(result.name).arg(result.scoreStatus)
                page.failed = false
                waveCanvas.requestPaint()
                break
            case "check":
                page.clearInspection()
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
        onPositionChanged: {
            const word = page.playingWord
            if (word && playbackState === MediaPlayer.PlayingState)
                page.activeClip = word[2]
        }
        onErrorOccurred: function(error, errorString) {
            page.feedback = errorString
            page.failed = true
        }
    }

    MediaPlayer {
        id: exportPlayer
        audioOutput: AudioOutput {}
        onPositionChanged: waveCanvas.requestPaint()
        onSeekableChanged: page.applyPendingSeek()
        onErrorOccurred: function(error, errorString) {
            page.pendingSeek = -1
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

    Controls.Dialog {
        id: correctionDialog
        parent: Controls.Overlay.overlay
        anchors.centerIn: parent
        modal: true
        property string clipId: ""
        property int wordIndex: -1
        property string revision: ""
        title: qsTr("Correct word")
        width: Math.min(parent.width, Kirigami.Units.gridUnit * 22)
        standardButtons: Controls.Dialog.Ok | Controls.Dialog.Cancel
        onOpened: {
            const button = correctionDialog.standardButton(Controls.Dialog.Ok)
            if (button)
                button.enabled = page.validCorrection(correctionText.text)
            correctionText.forceActiveFocus()
            correctionText.selectAll()
        }
        onAccepted: {
            if (page.selection && page.activeClip === clipId && page.selection.revision === revision)
                page.correctWord(wordIndex, correctionText.text)
        }
        ColumnLayout {
            Controls.Label {
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                textFormat: Text.PlainText
                text: page.clip && correctionDialog.wordIndex >= 0 && correctionDialog.wordIndex < page.clip.words.length
                    ? qsTr("Original: %1").arg(page.clip.words[correctionDialog.wordIndex].t) : ""
            }
            Controls.TextField {
                id: correctionText
                Layout.fillWidth: true
                Accessible.name: qsTr("Corrected text")
                onTextChanged: {
                    const button = correctionDialog.standardButton(Controls.Dialog.Ok)
                    if (button)
                        button.enabled = page.validCorrection(text)
                }
                onAccepted: if (page.validCorrection(text)) correctionDialog.accept()
            }
            Controls.Label {
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                visible: !page.validCorrection(correctionText.text)
                text: qsTr("Enter text without transcript markup (~ { } < >).")
                textFormat: Text.PlainText
            }
        }
    }

    Controls.Dialog {
        id: splitDialog
        parent: Controls.Overlay.overlay
        anchors.centerIn: parent
        modal: true
        title: qsTr("Split clip %1").arg(page.splitClip)
        standardButtons: Controls.Dialog.Ok | Controls.Dialog.Cancel
        onAccepted: page.previewSplit()
        ColumnLayout {
            Controls.ComboBox {
                id: splitMode
                Accessible.name: qsTr("Split method")
                model: [qsTr("By pauses"), qsTr("Manual times"), qsTr("By topic (AI)")]
            }
            Controls.SpinBox {
                id: splitCount
                Accessible.name: qsTr("Number of pieces")
                from: 2
                to: 100
                value: 2
                visible: splitMode.currentIndex !== 1
            }
            Controls.TextField {
                id: splitTimes
                Accessible.name: qsTr("Split times")
                placeholderText: qsTr("e.g. 1:23  105.5")
                visible: splitMode.currentIndex === 1
            }
            Controls.Label {
                text: qsTr("Preview first; no audio or edit changes are written.")
                wrapMode: Text.Wrap
                Layout.preferredWidth: Kirigami.Units.gridUnit * 16
            }
        }
    }
    Controls.Dialog {
        id: topicConsent
        parent: Controls.Overlay.overlay
        anchors.centerIn: parent
        modal: true
        title: qsTr("Suggest split topics with AI?")
        width: Math.min(parent.width, Kirigami.Units.gridUnit * 20)
        standardButtons: Controls.Dialog.Ok | Controls.Dialog.Cancel
        onAccepted: page.suggestTopics()
        Controls.Label {
            width: topicConsent.availableWidth
            wrapMode: Text.Wrap
            text: qsTr("The selected clip transcript, including corrections, may be sent to the configured cloud AI provider. Suggestions do not change audio or save edits. Continue?")
        }
    }
    Controls.Dialog {
        id: confirmSplit
        parent: Controls.Overlay.overlay
        anchors.centerIn: parent
        modal: true
        title: qsTr("Review split")
        width: Math.min(parent.width, Kirigami.Units.gridUnit * 22)
        standardButtons: Controls.Dialog.Ok | Controls.Dialog.Cancel
        onAccepted: page.applySplit()
        onRejected: page.splitPlan = null
        ColumnLayout {
            Controls.Label {
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                text: qsTr("The original audio is kept. Pieces are prepared again. Pending edits are saved before splitting. Manual edits are preserved only when the new words match unambiguously; otherwise the split stops.")
            }
            Controls.ScrollView {
                id: splitReviewScroll
                Layout.fillWidth: true
                Layout.preferredHeight: Math.min(contentHeight, Kirigami.Units.gridUnit * 12)
                contentWidth: availableWidth
                Controls.Label {
                    width: splitReviewScroll.availableWidth
                    wrapMode: Text.Wrap
                    textFormat: Text.PlainText
                    text: page.splitPlan ? page.splitPlan.pieces.map((p, i) =>
                        qsTr("%1: %2–%3 s").arg(p.id).arg(p.start.toFixed(2)).arg(p.end.toFixed(2)) +
                        (page.splitLabels[i] ? " — " + page.splitLabels[i] : "")).join("\n") : ""
                }
            }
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
                    Controls.Button {
                        objectName: "splitClip"
                        text: qsTr("Split clip")
                        enabled: !!page.clip
                        onClicked: {
                            player.stop()
                            page.splitClip = page.activeClip
                            page.splitRevision = page.selection.revision
                            page.splitPlan = null
                            page.splitLabels = []
                            splitDialog.open()
                        }
                    }
                    Controls.CheckBox {
                        text: qsTr("Drop clip")
                        checked: page.selection ? page.selection.dropped.includes(page.activeClip) : false
                        enabled: !!page.clip
                        onToggled: {
                            const values = page.selection.dropped
                            page.changed(Object.assign({}, page.selection, { dropped:
                                checked ? values.concat(page.activeClip) : values.filter(x => x !== page.activeClip) }))
                        }
                    }
                }
                Flow {
                    Layout.fillWidth: true
                    spacing: Kirigami.Units.smallSpacing / 2
                    enabled: !runner.busy
                    Repeater {
                        id: wordRepeater
                        model: page.clip ? page.clip.words : []
                        Controls.Button {
                            required property var modelData
                            required property int index
                            readonly property bool cut: page.selection
                                ? (page.selection.cut[page.activeClip] || []).includes(index) : false
                            text: page.selection
                                ? ((page.selection.text[page.activeClip] || {})[index] || modelData.t) : modelData.t
                            readonly property bool corrected: text !== modelData.t
                            font.strikeout: cut
                            font.italic: corrected
                            flat: page.currentWord !== index && page.selectedWord !== index
                            highlighted: page.currentWord === index
                            Accessible.description: (cut ? qsTr("Excluded") : qsTr("Included")) +
                                (corrected ? qsTr(", corrected from %1").arg(modelData.t) : "") +
                                (page.selectedWord === index ? qsTr(", selected") : "")
                            onClicked: page.chooseWord(index, false)
                            onActiveFocusChanged: if (activeFocus) page.chooseWord(index, false)
                            Keys.onPressed: function(event) {
                                if (event.key === Qt.Key_Delete) {
                                    page.toggleWord(index)
                                    event.accepted = true
                                } else if (event.key === Qt.Key_F2) {
                                    page.chooseWord(index, false)
                                    page.openCorrection()
                                    event.accepted = true
                                } else if (event.key === Qt.Key_F3) {
                                    page.findWord()
                                    event.accepted = true
                                } else if (event.key === Qt.Key_Left || event.key === Qt.Key_Right) {
                                    page.chooseWord(index + (event.key === Qt.Key_Left ? -1 : 1), true)
                                    event.accepted = true
                                }
                            }
                        }
                    }
                }
                Controls.Label {
                    Layout.fillWidth: true
                    visible: page.wordSelected
                    textFormat: Text.PlainText
                    wrapMode: Text.Wrap
                    text: (page.selectedCut ? qsTr("Excluded") : qsTr("Included")) +
                        (page.selectedText !== page.selectedOriginal
                            ? qsTr(" · %1 → %2").arg(page.selectedOriginal).arg(page.selectedText) : qsTr(" · %1").arg(page.selectedText))
                }
                Flow {
                    Layout.fillWidth: true
                    spacing: Kirigami.Units.smallSpacing
                    enabled: !runner.busy
                    Controls.Button {
                        objectName: "cutWord"
                        text: page.selectedCut ? qsTr("Restore word") : qsTr("Cut word")
                        enabled: page.wordSelected
                        onClicked: page.toggleWord(page.selectedWord)
                    }
                    Controls.Button {
                        objectName: "correctWord"
                        text: qsTr("Correct word")
                        enabled: page.wordSelected && page.hasLexicalText(page.selectedOriginal)
                        onClicked: page.openCorrection()
                    }
                    Controls.Button {
                        objectName: "originalWord"
                        text: qsTr("Original text")
                        enabled: page.wordSelected && page.selectedText !== page.selectedOriginal
                        onClicked: page.clearCorrection(page.selectedWord)
                    }
                }
                Flow {
                    Layout.fillWidth: true
                    spacing: Kirigami.Units.smallSpacing
                    enabled: !runner.busy && !!page.clip
                    Controls.TextField {
                        id: wordSearch
                        placeholderText: qsTr("Find in clip")
                        Accessible.name: qsTr("Find in clip")
                        onAccepted: page.findWord()
                    }
                    Controls.Button {
                        text: qsTr("Find next")
                        enabled: wordSearch.text.trim().length > 0
                        onClicked: page.findWord()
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
                            if (!page.undoPending() && !page.dirty)
                                page.run("undo", ["edit", "undo", page.project.path, "--revision", page.selection.revision])
                        }
                    }
                    Controls.Button {
                        objectName: "redoEdits"
                        text: qsTr("Redo")
                        enabled: page.redoStack.length > 0
                        onClicked: page.redoPending()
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
                            objectName: "inspectExport"
                            text: qsTr("Inspect")
                            enabled: !runner.busy
                            Accessible.name: qsTr("Inspect published export %1").arg(exportRow.modelData.name)
                            onClicked: page.inspectExport(exportRow.modelData.name)
                        }
                        Controls.Button {
                            objectName: "checkExport"
                            text: qsTr("Check")
                            enabled: !runner.busy
                            onClicked: {
                                page.clearInspection()
                                page.run("check", ["check", page.project.path, "--out",
                                    page.project.path + "/out/" + exportRow.modelData.name])
                            }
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
                Controls.Label {
                    Layout.fillWidth: true
                    visible: page.inspection !== null
                    text: page.inspection
                        ? qsTr("Published export %1 · %2 · score %3")
                            .arg(page.inspection.name)
                            .arg(page.clock(page.inspection.waveform.duration))
                            .arg(page.inspection.scoreStatus)
                        : ""
                    wrapMode: Text.Wrap
                    textFormat: Text.PlainText
                }
                Canvas {
                    id: waveCanvas
                    Layout.fillWidth: true
                    Layout.preferredHeight: 72
                    visible: page.inspection !== null
                    Accessible.name: qsTr("Export waveform")
                    Accessible.description: qsTr("Click to play the published export from that time.")
                    onPaint: {
                        const ctx = getContext("2d")
                        ctx.reset()
                        if (!page.inspection)
                            return
                        const wave = page.inspection.waveform
                        const n = wave.max.length
                        if (!n || wave.duration <= 0)
                            return
                        const mid = height / 2
                        ctx.fillStyle = "#d0d0d0"
                        for (const gap of wave.silences)
                            ctx.fillRect(gap[0] / wave.duration * width, 0,
                                         Math.max(2, (gap[1] - gap[0]) / wave.duration * width), height)
                        ctx.fillStyle = Kirigami.Theme.textColor
                        for (let px = 0; px < width; ++px) {
                            const a = Math.floor(px / width * n)
                            const b = Math.max(a + 1, Math.floor((px + 1) / width * n))
                            let lo = 0
                            let hi = 0
                            for (let k = a; k < b && k < n; ++k) {
                                if (wave.min[k] < lo) lo = wave.min[k]
                                if (wave.max[k] > hi) hi = wave.max[k]
                            }
                            const top = mid - Math.min(1, hi) * mid
                            const bot = mid - Math.max(-1, lo) * mid
                            ctx.fillRect(px, top, 1, Math.max(1, bot - top))
                        }
                        if (exportPlayer.playbackState !== MediaPlayer.StoppedState) {
                            ctx.fillStyle = Kirigami.Theme.highlightColor
                            ctx.fillRect(exportPlayer.position / 1000 / wave.duration * width, 0, 2, height)
                        }
                    }
                    MouseArea {
                        anchors.fill: parent
                        enabled: !runner.busy && page.inspection !== null
                        onClicked: mouse => page.seekExport(mouse.x / width * page.inspection.waveform.duration)
                    }
                    onWidthChanged: requestPaint()
                    onVisibleChanged: if (visible) requestPaint()
                }
                RowLayout {
                    Layout.fillWidth: true
                    visible: page.inspection !== null
                    Controls.Button {
                        text: exportPlayer.playbackState === MediaPlayer.PlayingState
                            ? qsTr("Pause export") : qsTr("Play export")
                        enabled: !runner.busy && page.inspection !== null
                        onClicked: {
                            if (exportPlayer.playbackState === MediaPlayer.PlayingState)
                                exportPlayer.pause()
                            else
                                page.playExport()
                        }
                    }
                    Controls.Slider {
                        Layout.fillWidth: true
                        visible: page.inspection !== null
                        from: 0
                        to: page.inspection ? Math.max(1, page.inspection.waveform.duration * 1000) : 1
                        value: exportPlayer.position
                        enabled: exportPlayer.seekable
                        Accessible.name: qsTr("Export position")
                        onMoved: exportPlayer.position = value
                    }
                }
                Repeater {
                    model: page.inspection && page.inspection.scoreStatus === "current" ? page.inspection.findings : []
                    Controls.Button {
                        Layout.fillWidth: true
                        required property var modelData
                        text: page.findingText(modelData)
                        Accessible.name: page.findingText(modelData)
                        enabled: !runner.busy
                        onClicked: page.seekExport(modelData.start)
                    }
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
                Repeater {
                    model: page.suggestions ? (page.suggestions.corrections || page.suggestions.proposals || []) : []
                    RowLayout {
                        id: suggestion
                        required property var modelData
                        Layout.fillWidth: true
                        readonly property bool correction: Array.isArray(modelData.text)
                        Controls.Label {
                            Layout.fillWidth: true
                            textFormat: Text.PlainText
                            wrapMode: Text.Wrap
                            text: suggestion.correction
                                ? qsTr("%1 → %2").arg(suggestion.modelData.heard).arg(suggestion.modelData.text.join(" "))
                                : qsTr("Clip %1: %2").arg(suggestion.modelData.clip)
                                    .arg(suggestion.modelData.words.map(i =>
                                        page.selection.clips[suggestion.modelData.clip].words[i].t).join(" "))
                        }
                        Controls.Button {
                            text: suggestion.correction ? qsTr("Accept correction") : qsTr("Exclude words")
                            enabled: !runner.busy
                            onClicked: page.acceptSuggestion(suggestion.modelData, suggestion.correction)
                        }
                    }
                }
                Controls.Label {
                    Layout.fillWidth: true
                    visible: page.suggestions !== null
                    text: page.suggestions ? (page.suggestions.text ||
                        (page.suggestions.names || []).join(", ") ||
                        (page.suggestions.notes || []).join("\n")) : ""
                    textFormat: Text.PlainText
                    wrapMode: Text.WrapAnywhere
                }
            }
        }
    }
}
