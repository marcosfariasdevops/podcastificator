import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import dev.marcosfarias.podcastificator

Kirigami.ScrollablePage {
    id: page
    required property Operation runner
    signal libraryChanged()
    property string action: ""
    property string response: ""
    property bool failed: false
    property var models: []
    title: qsTr("Settings")

    function run(name, args) {
        if (runner.busy)
            return
        action = name
        response = ""
        runner.run(JSON.stringify(args), "", false)
    }

    Connections {
        target: runner
        function onFinished(json, error) {
            const action = page.action
            if (!action)
                return
            page.action = ""
            page.failed = error.length > 0
            if (error) {
                page.response = error
                return
            }
            const data = JSON.parse(json)
            switch (action) {
            case "get":
            case "set":
                settingValue.text = JSON.stringify(data.value)
                page.response = data.override
                    ? qsTr("Environment override: %1").arg(data.override)
                    : (action === "set" ? qsTr("Setting saved.") : "")
                if (action === "set" && data.key === "episodes")
                    page.libraryChanged()
                break
            case "models":
                page.models = data.models
                break
            case "install":
            case "remove":
                page.run("models", ["model", "list", "--backend", backend.currentText])
                break
            case "provider":
                provider.currentIndex = Math.max(0, provider.model.indexOf(data.provider))
                page.response = qsTr("Active AI provider: %1").arg(data.provider)
                break
            case "doctor":
                page.failed = !data.ok
                page.response = [
                    qsTr("FFmpeg: %1").arg(data.ffmpeg || qsTr("missing")),
                    qsTr("ffprobe: %1").arg(data.ffprobe || qsTr("missing")),
                    qsTr("Episode folder: %1").arg(data.storage.writable ? qsTr("writable") : qsTr("unwritable")),
                    qsTr("Whisper: %1").arg(data.transcription.whisper ? qsTr("available") : qsTr("missing")),
                    qsTr("TinyASR: %1").arg(data.transcription.tinyasr ? qsTr("available") : qsTr("unavailable"))
                ].join("\n")
                break
            }
        }
    }

    ColumnLayout {
        spacing: Kirigami.Units.largeSpacing

        Kirigami.InlineMessage {
            Layout.fillWidth: true
            visible: page.response !== ""
            text: page.response
            type: page.failed ? Kirigami.MessageType.Error : Kirigami.MessageType.Information
        }
        Controls.BusyIndicator {
            running: runner.busy && page.action !== ""
            visible: running
            Accessible.name: qsTr("Applying settings")
        }

        Controls.GroupBox {
            title: qsTr("Application settings")
            Layout.fillWidth: true
            enabled: !runner.busy
            ColumnLayout {
                anchors.fill: parent
                Flow {
                    Layout.fillWidth: true
                    spacing: Kirigami.Units.smallSpacing
                    Controls.ComboBox {
                        id: setting
                        Accessible.name: qsTr("Setting")
                        textRole: "label"
                        valueRole: "key"
                        model: [{key: "episodes", label: qsTr("Episodes folder")},
                            {key: "language", label: qsTr("Spoken language")},
                            {key: "whisper_model", label: qsTr("Whisper model")},
                            {key: "ai_on", label: qsTr("Enable AI")},
                            {key: "ollama", label: qsTr("Ollama instance")},
                            {key: "ai_after_prepare", label: qsTr("AI after preparation")}]
                        onActivated: settingValue.clear()
                    }
                    Controls.Button {
                        text: qsTr("Read")
                        onClicked: page.run("get", ["config", "get", setting.currentValue])
                    }
                    Controls.Button {
                        text: qsTr("Save")
                        enabled: settingValue.text.length > 0
                        onClicked: page.run("set", ["config", "set", setting.currentValue, settingValue.text])
                    }
                }
                Controls.TextField {
                    id: settingValue
                    Layout.fillWidth: true
                    Accessible.name: qsTr("Setting value")
                    placeholderText: qsTr("Value, true, false or null to reset")
                }
                Controls.Button {
                    text: qsTr("Check installation")
                    onClicked: page.run("doctor", ["doctor"])
                }
            }
        }

        Controls.GroupBox {
            title: qsTr("Models")
            Layout.fillWidth: true
            enabled: !runner.busy
            ColumnLayout {
                anchors.fill: parent
                Flow {
                    Layout.fillWidth: true
                    spacing: Kirigami.Units.smallSpacing
                    Controls.ComboBox {
                        id: backend
                        Accessible.name: qsTr("Model backend")
                        model: ["whisper", "tinyasr", "ollama"]
                        onActivated: page.models = []
                    }
                    Controls.Button {
                        text: qsTr("List")
                        onClicked: page.run("models", ["model", "list", "--backend", backend.currentText])
                    }
                    Controls.Button {
                        text: qsTr("Install")
                        enabled: modelName.text.trim().length > 0
                        onClicked: page.run("install", ["model", "install", modelName.text.trim(), "--backend", backend.currentText])
                    }
                    Controls.Button {
                        text: qsTr("Remove")
                        enabled: modelName.text.trim().length > 0
                        onClicked: removeDialog.open()
                    }
                }
                Controls.TextField {
                    id: modelName
                    Layout.fillWidth: true
                    Accessible.name: qsTr("Model name")
                    placeholderText: qsTr("Model name or TinyASR language code")
                }
                Repeater {
                    model: page.models
                    Controls.ItemDelegate {
                        required property var modelData
                        Layout.fillWidth: true
                        text: modelData.name + ((modelData.installed || modelData.bytes || modelData.size)
                            ? qsTr(" • Installed") : "")
                        onClicked: modelName.text = modelData.name
                    }
                }
            }
        }

        Controls.GroupBox {
            title: qsTr("AI provider")
            Layout.fillWidth: true
            enabled: !runner.busy
            ColumnLayout {
                anchors.fill: parent
                Flow {
                    Layout.fillWidth: true
                    spacing: Kirigami.Units.smallSpacing
                    Controls.ComboBox {
                        id: provider
                        Accessible.name: qsTr("AI provider")
                        model: ["ollama", "anthropic", "openai", "opencode"]
                    }
                    Controls.Button {
                        text: qsTr("Read provider")
                        onClicked: page.run("provider", ["ai", "provider"])
                    }
                    Controls.Button {
                        text: qsTr("Use provider")
                        onClicked: page.run("provider", ["ai", "provider", provider.currentText].concat(
                            aiModel.text.trim() ? ["--model", aiModel.text.trim()] : []))
                    }
                }
                Controls.TextField {
                    id: aiModel
                    Layout.fillWidth: true
                    Accessible.name: qsTr("AI model name")
                    placeholderText: qsTr("Model name (optional)")
                }
                Controls.Label {
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    text: qsTr("Set cloud credentials through the provider’s environment variables or existing configuration. Cloud suggestions send transcript text to the selected provider.")
                }
            }
        }
    }

    Kirigami.PromptDialog {
        id: removeDialog
        title: qsTr("Remove model?")
        subtitle: qsTr("Remove %1 from the selected backend?").arg(modelName.text.trim())
        standardButtons: Kirigami.Dialog.Ok | Kirigami.Dialog.Cancel
        onAccepted: page.run("remove", ["model", "remove", modelName.text.trim(), "--backend", backend.currentText])
    }
}
