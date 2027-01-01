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
    property bool portuguese: Qt.locale().name.startsWith("pt")
    property var formatRevision: null
    property string formatIdLoaded: ""
    property bool formatReady: false
    property string instructionRevision: ""
    property string instructionLoaded: ""
    property string instructionDefault: ""

    function tr(en, pt) { return portuguese ? pt : en }
    title: qsTr("Settings")

    function run(name, args, input) {
        if (runner.busy)
            return
        action = name
        response = ""
        runner.run(JSON.stringify(args), input || "", false)
    }

    Component.onCompleted: page.run("language", ["config", "get", "language_ui"])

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
            case "language":
                page.portuguese = data.value === "pt-BR" || ((!data.value || data.value === "system") && Qt.locale().name.startsWith("pt"))
                break
            case "get":
            case "set":
                settingValue.text = JSON.stringify(data.value)
                if (data.key === "language_ui")
                    page.portuguese = data.value === "pt-BR" || ((!data.value || data.value === "system") && Qt.locale().name.startsWith("pt"))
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
            case "format-list":
                formatIds.model = data.formats.map(row => row.id)
                break
            case "format-template":
            case "format-show":
            case "format-save":
                if (action === "format-show" || action === "format-save")
                    formatId.text = data.id
                page.formatIdLoaded = formatId.text
                page.formatRevision = data.revision
                page.formatReady = true
                formatYaml.text = data.yaml
                page.response = action === "format-save" ? page.tr("Format saved.", "Formato salvo.") : ""
                break
            case "instruction-show":
            case "instruction-save":
                page.instructionLoaded = data.feature
                page.instructionRevision = data.revision
                page.instructionDefault = data.default
                instructionText.text = data.instruction
                page.response = action === "instruction-save" ? page.tr("Instruction saved.", "Instrução salva.") : ""
                break
            case "provider":
                provider.currentIndex = Math.max(0, provider.model.indexOf(data.provider))
                aiModel.text = data.model || ""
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
                            {key: "language_ui", label: page.tr("Interface language (restart settings)", "Idioma da interface (reabra as configurações)")},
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
            title: page.tr("Show formats", "Formatos de programa")
            Layout.fillWidth: true
            enabled: !runner.busy
            ColumnLayout {
                anchors.fill: parent
                Controls.Label {
                    Layout.fillWidth: true
                    text: page.tr("Choose an existing ID or create one. YAML keeps every setting, including show language, vocabulary, transcription model and advanced AI overrides (ai.prompts).",
                                  "Escolha um ID existente ou crie um novo. O YAML preserva todos os campos, como idioma, vocabulário, modelo de transcrição e instruções de IA (ai.prompts).")
                    wrapMode: Text.Wrap
                }
                Flow {
                    Layout.fillWidth: true
                    spacing: Kirigami.Units.smallSpacing
                    Controls.ComboBox {
                        id: formatIds
                        Accessible.name: page.tr("Existing formats", "Formatos existentes")
                        model: []
                        onActivated: formatId.text = currentText
                    }
                    Controls.Button {
                        text: page.tr("List formats", "Listar formatos")
                        onClicked: page.run("format-list", ["formats"])
                    }
                }
                Controls.TextField {
                    id: formatId
                    Layout.fillWidth: true
                    Accessible.name: page.tr("Format ID", "ID do formato")
                    placeholderText: page.tr("Format ID, e.g. my-show", "ID do formato, ex.: meu-programa")
                    onTextChanged: {
                        if (page.formatReady && text !== page.formatIdLoaded)
                            page.formatReady = false
                    }
                }
                Flow {
                    Layout.fillWidth: true
                    spacing: Kirigami.Units.smallSpacing
                    Controls.Button {
                        text: page.tr("Read YAML", "Ler YAML")
                        enabled: formatId.text.trim().length > 0
                        onClicked: page.run("format-show", ["format", "show", formatId.text.trim()])
                    }
                    Controls.Button {
                        text: page.tr("New YAML template", "Novo modelo YAML")
                        enabled: formatId.text.trim().length > 0
                        onClicked: page.run("format-template", ["format", "template"])
                    }
                    Controls.Button {
                        text: page.tr("Save format", "Salvar formato")
                        enabled: page.formatReady && page.formatIdLoaded === formatId.text && formatYaml.text.length > 0
                        onClicked: page.run("format-save", ["format", "save", formatId.text.trim(), "-"],
                                           JSON.stringify({yaml: formatYaml.text, revision: page.formatRevision}))
                    }
                }
                Controls.ScrollView {
                    Layout.fillWidth: true
                    Layout.preferredHeight: Kirigami.Units.gridUnit * 12
                    Controls.TextArea {
                        id: formatYaml
                        readOnly: !page.formatReady
                        Accessible.name: page.tr("Show format YAML", "YAML do formato")
                        wrapMode: TextEdit.Wrap
                        selectByMouse: true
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
                        onActivated: aiModel.clear()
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

        Controls.GroupBox {
            title: page.tr("Advanced AI instructions", "Instruções avançadas de IA")
            Layout.fillWidth: true
            enabled: !runner.busy
            ColumnLayout {
                anchors.fill: parent
                Controls.Label {
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    text: page.tr("Edit one instruction at a time. Show-format ai.prompts overrides these instructions; restoring a default does not affect other features.",
                                  "Edite uma instrução por vez. As instruções ai.prompts do formato têm prioridade; restaurar o padrão não altera outros recursos.")
                }
                Controls.ComboBox {
                    id: instructionFeature
                    Accessible.name: page.tr("AI feature", "Recurso de IA")
                    textRole: "label"
                    valueRole: "key"
                    model: [
                        {key: "order", label: page.tr("Clip order", "Ordem dos clipes")},
                        {key: "retakes", label: page.tr("Retakes", "Regravações")},
                        {key: "fitcuts", label: page.tr("Cuts to fit", "Cortes para duração")},
                        {key: "eptext", label: page.tr("Episode text", "Texto do episódio")},
                        {key: "names", label: page.tr("Proper names", "Nomes próprios")},
                        {key: "review", label: page.tr("Transcript corrections", "Correções de transcrição")},
                        {key: "topics", label: page.tr("Split by topic", "Dividir por tópico")},
                        {key: "fillers", label: page.tr("Filler words", "Palavras de preenchimento")}
                    ]
                    onActivated: {
                        page.instructionLoaded = ""
                        instructionText.clear()
                    }
                }
                Controls.ScrollView {
                    Layout.fillWidth: true
                    Layout.preferredHeight: Kirigami.Units.gridUnit * 9
                    Controls.TextArea {
                        id: instructionText
                        readOnly: page.instructionLoaded !== instructionFeature.currentValue
                        Accessible.name: page.tr("AI instruction", "Instrução de IA")
                        wrapMode: TextEdit.Wrap
                        selectByMouse: true
                    }
                }
                Controls.Label {
                    Layout.fillWidth: true
                    visible: page.instructionLoaded === instructionFeature.currentValue
                    wrapMode: Text.Wrap
                    text: page.tr("Built-in default: ", "Padrão original: ") + page.instructionDefault
                }
                Flow {
                    Layout.fillWidth: true
                    spacing: Kirigami.Units.smallSpacing
                    Controls.Button {
                        text: page.tr("Read instruction", "Ler instrução")
                        onClicked: page.run("instruction-show", ["ai", "instruction", instructionFeature.currentValue])
                    }
                    Controls.Button {
                        text: page.tr("Save instruction", "Salvar instrução")
                        enabled: page.instructionLoaded === instructionFeature.currentValue && instructionText.text.trim().length > 0
                        onClicked: page.run("instruction-save", ["ai", "save-instruction", instructionFeature.currentValue, "-"],
                                            JSON.stringify({instruction: instructionText.text, revision: page.instructionRevision}))
                    }
                    Controls.Button {
                        text: page.tr("Restore default", "Restaurar padrão")
                        enabled: page.instructionLoaded === instructionFeature.currentValue
                        onClicked: page.run("instruction-save", ["ai", "save-instruction", instructionFeature.currentValue, "-"],
                                            JSON.stringify({instruction: null, revision: page.instructionRevision}))
                    }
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
