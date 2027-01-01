using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using System.Text.Json.Nodes;

namespace Podcastificator.Windows;

public sealed partial class MainWindow
{
    // These operations are serialized by the enclosing Settings dialog. Keep the
    // raw YAML/instruction in the editor, not in the generic diagnostic output.
    private void AddAdvancedSettings(StackPanel pane, Action<string, Func<Task<JsonObject>>> add, bool portuguese)
    {
        string L(string en, string pt) => portuguese ? pt : en;
        JsonObject Status(string en, string pt) => new() { ["status"] = L(en, pt) };
        void Heading(string text) => pane.Children.Add(new TextBlock { Text = text, FontSize = 20, TextWrapping = TextWrapping.Wrap });
        void Hint(string text) => pane.Children.Add(new TextBlock { Text = text, TextWrapping = TextWrapping.Wrap });

        Heading(L("Show formats", "Formatos de programa"));
        Hint(L("Choose an ID and edit its YAML. All show settings remain in the existing file, including language, vocabulary, transcription model and ai.prompts.",
               "Escolha um ID e edite o YAML. Todos os campos são preservados no arquivo, incluindo idioma, vocabulário, modelo de transcrição e ai.prompts."));
        var formats = new ComboBox { Header = L("Existing formats", "Formatos existentes") };
        var id = new TextBox { Header = L("Format ID", "ID do formato"), PlaceholderText = "my-show" };
        var yaml = new TextBox { Header = L("Show format YAML", "YAML do formato"), AcceptsReturn = true,
            TextWrapping = TextWrapping.Wrap, Height = 220, IsReadOnly = true };
        string? loadedId = null, formatRevision = null;
        formats.SelectionChanged += (_, _) =>
        {
            if (formats.SelectedItem is string value) id.Text = value;
        };
        id.TextChanged += (_, _) =>
        {
            if (id.Text.Trim() == loadedId) return;
            loadedId = null;
            yaml.IsReadOnly = true;
        };
        void ReadFormat(JsonObject doc)
        {
            id.Text = doc["id"]?.ToString() ?? id.Text.Trim();
            loadedId = id.Text.Trim();
            formatRevision = doc["revision"]?.ToString();
            yaml.Text = doc["yaml"]?.ToString() ?? "";
            yaml.IsReadOnly = false;
        }
        string FormatId() => !string.IsNullOrWhiteSpace(id.Text) ? id.Text.Trim() :
            throw new CliException(L("Enter a format ID.", "Informe o ID do formato."));
        pane.Children.Add(formats);
        add(L("List formats", "Listar formatos"), async () =>
        {
            formats.ItemsSource = ArrayOf((await cli.RunAsync(["formats"]))["formats"])
                .Select(row => row?["id"]?.ToString() ?? "").Where(s => s.Length > 0).ToList();
            return Status("Formats listed.", "Formatos listados.");
        });
        pane.Children.Add(id);
        add(L("Read YAML", "Ler YAML"), async () =>
        {
            ReadFormat(await cli.RunAsync(["format", "show", FormatId()]));
            return Status("Format loaded.", "Formato carregado.");
        });
        add(L("New YAML template", "Novo modelo YAML"), async () =>
        {
            var format = FormatId();
            var doc = await cli.RunAsync(["format", "template"]);
            doc["id"] = format;
            ReadFormat(doc);
            return Status("New format template. Save to create.", "Novo modelo. Salve para criar.");
        });
        pane.Children.Add(yaml);
        add(L("Save format", "Salvar formato"), async () =>
        {
            if (loadedId != FormatId() || yaml.IsReadOnly)
                throw new CliException(L("Read or create a template before saving.", "Leia ou crie um modelo antes de salvar."));
            var doc = await cli.RunAsync(["format", "save", loadedId!, "-"],
                new JsonObject { ["yaml"] = yaml.Text, ["revision"] = formatRevision });
            ReadFormat(doc);
            return Status("Format saved.", "Formato salvo.");
        });

        Heading(L("Advanced AI instructions", "Instruções avançadas de IA"));
        Hint(L("Edit one feature at a time. A show-format ai.prompts override takes precedence over this app-wide instruction.",
               "Edite um recurso por vez. A instrução ai.prompts do formato tem prioridade sobre a instrução geral."));
        string[] features = ["order", "retakes", "fitcuts", "eptext", "names", "review", "topics", "fillers"];
        var feature = new ComboBox { Header = L("AI feature", "Recurso de IA"),
            ItemsSource = new[] { L("Clip order", "Ordem dos clipes"), L("Retakes", "Regravações"),
            L("Cuts to fit", "Cortes para duração"), L("Episode text", "Texto do episódio"), L("Proper names", "Nomes próprios"),
            L("Transcript corrections", "Correções de transcrição"), L("Split by topic", "Dividir por tópico"),
            L("Filler words", "Palavras de preenchimento") }, SelectedIndex = 0 };
        var instruction = new TextBox { Header = L("AI instruction", "Instrução de IA"), AcceptsReturn = true,
            TextWrapping = TextWrapping.Wrap, Height = 150, IsReadOnly = true };
        var builtIn = new TextBlock { TextWrapping = TextWrapping.Wrap };
        string? loadedFeature = null, instructionRevision = null;
        string Feature() => feature.SelectedIndex >= 0 ? features[feature.SelectedIndex] :
            throw new CliException(L("Choose an AI feature.", "Escolha um recurso de IA."));
        feature.SelectionChanged += (_, _) =>
        {
            loadedFeature = null;
            instruction.IsReadOnly = true;
            instruction.Text = "";
            builtIn.Text = "";
        };
        void ReadInstruction(JsonObject doc)
        {
            loadedFeature = doc["feature"]?.ToString();
            instructionRevision = doc["revision"]?.ToString();
            instruction.Text = doc["instruction"]?.ToString() ?? "";
            builtIn.Text = L("Built-in default: ", "Padrão original: ") + doc["default"]?.ToString();
            instruction.IsReadOnly = loadedFeature != Feature();
        }
        pane.Children.Add(feature);
        add(L("Read instruction", "Ler instrução"), async () =>
        {
            ReadInstruction(await cli.RunAsync(["ai", "instruction", Feature()]));
            return Status("Instruction loaded.", "Instrução carregada.");
        });
        pane.Children.Add(instruction);
        pane.Children.Add(builtIn);
        async Task<JsonObject> SaveInstruction(string? text)
        {
            if (loadedFeature != Feature() || instructionRevision == null)
                throw new CliException(L("Read this feature before saving.", "Leia este recurso antes de salvar."));
            ReadInstruction(await cli.RunAsync(["ai", "save-instruction", loadedFeature!, "-"],
                new JsonObject { ["instruction"] = text, ["revision"] = instructionRevision }));
            return Status("Instruction saved.", "Instrução salva.");
        }
        add(L("Save instruction", "Salvar instrução"), () => SaveInstruction(instruction.Text));
        add(L("Restore default", "Restaurar padrão"), () => SaveInstruction(null));
    }
}
