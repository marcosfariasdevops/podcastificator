using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Shapes;
using System.Text.Json.Nodes;
using Windows.Foundation;
using Windows.Media.Core;
using Windows.Storage.Pickers;
using Windows.UI;
using WinRT.Interop;

namespace Podcastificator.Windows;

public sealed record ProjectRow(string Title, string Detail, string? Path);
public sealed record WordRow(int Index, string Label, string Description)
{
    public override string ToString() => Label;
}

public sealed partial class MainWindow : Window
{
    private readonly CliClient cli = new();
    private ProjectRow? current;
    private JsonObject? selection;
    private JsonObject? info;
    private bool dirty, refreshing;
    private string? displayedClip;
    private CancellationTokenSource? job;
    private string? previewFile;
    private JsonArray? timeline;
    private readonly EditHistory history = new();
    private JsonObject? savedEdit;
    private JsonObject? inspection;
    private bool playingExport;
    private double? pendingSeek;
    private int inspectGeneration;
    private readonly DispatcherTimer timer = new() { Interval = TimeSpan.FromMilliseconds(200) };

    public MainWindow()
    {
        App.StartupTrace("MainWindow.InitializeComponent: begin");
        InitializeComponent();
        App.StartupTrace("MainWindow.InitializeComponent: complete; creating media player");
        var media = new global::Windows.Media.Playback.MediaPlayer();
        media.MediaOpened += (_, _) => DispatcherQueue.TryEnqueue(ApplyPendingSeek);
        Player.SetMediaPlayer(media);
        App.StartupTrace("MainWindow: media player created");
        media.MediaFailed += (_, _) => DispatcherQueue.TryEnqueue(() => { pendingSeek = null; Report(playingExport ? "Export playback failed." : "Preview playback failed.", true); });
        timer.Tick += (_, _) => FollowPlayback();
        timer.Start();
        AppWindow.Closing += (_, args) =>
        {
            if (Busy.IsActive || dirty)
            {
                args.Cancel = true;
                Report(Busy.IsActive ? "Wait for the operation or cancel the job before closing." : "Save or undo unsaved cuts before closing.", true);
            }
        };
        Closed += (_, _) => { timer.Stop(); job?.Cancel(); StopPreview(); media.Dispose(); };
        _ = Execute(RefreshAsync);
    }

    private void Report(string message, bool error = false)
    {
        Feedback.Message = message;
        Feedback.Severity = error ? InfoBarSeverity.Error : InfoBarSeverity.Informational;
    }
    private async Task Execute(Func<Task> action)
    {
        if (Busy.IsActive) return;
        Busy.IsActive = true;
        Projects.IsEnabled = false;
        Renders.IsEnabled = false;
        UpdateWordActions();
        try { await action(); }
        catch (OperationCanceledException) { Report("Job cancelled."); }
        catch (Exception ex) { Report(ex.Message, true); }
        finally { Busy.IsActive = false; Projects.IsEnabled = true; Renders.IsEnabled = true; UpdateWordActions(); }
    }
    private static JsonArray ArrayOf(JsonNode? node) => node as JsonArray ?? new JsonArray();
    private string PathOfProject => current?.Path ?? throw new CliException("Select an episode first.");
    private JsonObject Edit => selection ?? throw new CliException("Prepare the episode first.");
    private string Clip => Clips.SelectedItem as string ?? throw new CliException("Choose a clip.");
    private string Revision => Edit["revision"]!.ToString();
    private async Task<bool> Discard()
    {
        if (!dirty) return true;
        var dialog = new ContentDialog
        {
            XamlRoot = Root.XamlRoot, Title = "Unsaved transcript cuts",
            Content = "Discard unsaved changes?", PrimaryButtonText = "Discard", CloseButtonText = "Keep editing"
        };
        return await dialog.ShowAsync() == ContentDialogResult.Primary;
    }
    private async Task RefreshAsync()
    {
        var result = await cli.RunAsync(["project", "list"]);
        var rows = ArrayOf(result["projects"]).Select(p => new ProjectRow(p!["title"]!.ToString(),
            p["error"]?.ToString() ?? $"{p["date"]} · {p["stage"]}", p["path"]?.ToString())).ToList();
        var selected = rows.FirstOrDefault(p => p.Path != null && p.Path == current?.Path);
        if (current != null && selected == null && dirty)
            throw new CliException("The episode is missing from the library. Save or undo pending cuts before refreshing.");
        refreshing = true;
        try
        {
            Projects.ItemsSource = rows;
            Projects.SelectedItem = selected;
            if (current != null && selected == null)
            {
                current = null; info = null; selection = null; history.Clear(); ClearInspection(); StopPreview();
                Clips.ItemsSource = null; Words.ItemsSource = null; Renders.ItemsSource = null;
                EpisodeTitle.Text = ""; ClipStatus.Text = ""; Suggestions.Children.Clear();
            }
            else if (selected != null) current = selected;
        }
        finally { refreshing = false; }
        Report(rows.Count == 0 ? "No episodes yet. Create one to start." : $"{rows.Count} episodes");
    }
    private async void RefreshClicked(object sender, RoutedEventArgs e) => await Execute(async () =>
    {
        await RefreshAsync();
        // Reload external imports/preparation, but never overwrite pending edits.
        if (!dirty && current?.Path != null) await LoadEpisode();
    });
    private async void ProjectChanged(object sender, SelectionChangedEventArgs e)
    {
        if (refreshing || Busy.IsActive || Projects.SelectedItem is not ProjectRow row) return;
        await Execute(async () =>
        {
            if (!await Discard())
            {
                Projects.SelectedItem = current;
                return;
            }
            current = row; selection = null; dirty = false; history.Clear(); ClearInspection(); Suggestions.Children.Clear(); StopPreview();
            await LoadEpisode();
        });
    }
    private async Task LoadEpisode()
    {
        EpisodeTitle.Text = current?.Title ?? "";
        ClearInspection();
        selection = null; info = null; history.Clear(); Renders.ItemsSource = null; Clips.ItemsSource = null; Words.ItemsSource = null; ClipStatus.Text = "";
        if (current?.Path == null) { Report(current?.Detail ?? "Select an episode.", true); return; }
        info = (JsonObject)(await cli.RunAsync(["project", "info", PathOfProject]))["project"]!;
        Renders.ItemsSource = ArrayOf(info["renders"]).Select(r => $"{r!["name"]} · score {r["score"] ?? JsonValue.Create("—")}").ToList();
        var stage = info["stage"]!.ToString();
        if (stage is "edit" or "done") await LoadSelection();
        Report($"Episode stage: {stage}");
    }
    private async Task LoadSelection()
    {
        StopPreview(); Suggestions.Children.Clear();
        selection = await cli.RunAsync(["edit", "show", PathOfProject]);
        savedEdit = EditState(); history.Clear();
        dirty = false;
        RefreshClips();
    }
    private void RefreshClips()
    {
        var selected = Clips.SelectedItem as string;
        var order = ArrayOf(Edit["order"]).Select(c => c!.ToString()).ToList();
        Clips.ItemsSource = order;
        Clips.SelectedItem = order.Contains(selected ?? "") ? selected : order.FirstOrDefault();
        RefreshWords();
    }
    private void RefreshWords()
    {
        if (selection == null || Clips.SelectedItem is not string cid || selection["clips"]?[cid] == null)
        {
            displayedClip = null; Words.ItemsSource = null; UpdateWordActions(); return;
        }
        var selectedIndex = displayedClip == cid && Words.SelectedItem is WordRow selected ? selected.Index : -1;
        displayedClip = cid;
        var cut = ArrayOf(Edit["cut"]?[cid]).Select(i => i!.GetValue<int>()).ToHashSet();
        var clip = Edit["clips"]![cid]!;
        ClipStatus.Text = $"{clip["speaker"]} · {(ArrayOf(Edit["dropped"]).Any(d => d!.ToString() == cid) ? "Dropped" : "Included")}"
            + (dirty ? " · Unsaved changes" : "");
        var rows = ArrayOf(clip["words"]).Select((_, i) =>
        {
            var original = TranscriptWord.Original(Edit, cid, i);
            var spoken = TranscriptWord.Display(Edit, cid, i);
            bool corrected = spoken != original;
            string state = cut.Contains(i) ? "Excluded" : "Included";
            return new WordRow(i, (cut.Contains(i) ? "✂ " : "") + spoken + (corrected ? " ✎" : ""),
                $"{spoken}, {state}" + (corrected ? $", corrected from {original}" : ""));
        }).ToList();
        Words.ItemsSource = rows;
        if (selectedIndex >= 0 && selectedIndex < rows.Count) Words.SelectedIndex = selectedIndex;
        UpdateWordActions();
    }
    private void UpdateActionAvailability()
    {
        // SelectionChanged can run before InitializeComponent has finished.
        if (Suggestions == null || Busy == null) return;
        var order = ArrayOf(selection?["order"]);
        int clipIndex = order.ToList().FindIndex(n => n?.ToString() == (Clips.SelectedItem as string));
        var renders = ArrayOf(info?["renders"]);
        int renderIndex = Renders.SelectedIndex;
        bool hasRender = renderIndex >= 0 && renderIndex < renders.Count;
        var state = new ActionAvailability(Busy.IsActive, current?.Path != null && info != null,
            ArrayOf(info?["clips"]).Count > 0, selection != null, dirty, clipIndex, order.Count,
            renders.Count > 0, hasRender, hasRender && inspection?["url"] != null &&
                Inspection.Matches(inspection, renders[renderIndex]?["name"]?.ToString() ?? ""));
        RefreshAction.IsEnabled = NewEpisodeAction.IsEnabled = state.Idle;
        SettingsAction.IsEnabled = state.Settings;
        ImportAction.IsEnabled = state.Import;
        PrepareAction.IsEnabled = state.Prepare;
        ExportAction.IsEnabled = PreviewAction.IsEnabled = UndoAction.IsEnabled = state.Edit;
        MoveEarlierAction.IsEnabled = state.MoveEarlier;
        MoveLaterAction.IsEnabled = state.MoveLater;
        DropAction.IsEnabled = SplitAction.IsEnabled = state.Clip;
        InspectAction.IsEnabled = CheckAction.IsEnabled = state.Render;
        PlayExportAction.IsEnabled = state.PlayExport;
        RestoreAction.IsEnabled = state.Restore;
        OpenExportsAction.IsEnabled = state.OpenExports;
        SuggestAction.IsEnabled = Features.IsEnabled = state.Suggest;
        Clips.IsEnabled = Words.IsEnabled = state.Edit;
        Findings.IsEnabled = state.PlayExport;
    }
    private void UpdateWordActions()
    {
        UpdateActionAvailability();
        // SelectionChanged may fire while XAML is still creating the named controls.
        if (CutWord == null || CorrectWord == null || RestoreWord == null || WordSearch == null || FindWord == null || SelectedWordDetails == null || SaveEdits == null || RedoEdits == null) return;
        bool hasClip = !Busy.IsActive && selection != null && Clips.SelectedItem is string cid && selection["clips"]?[cid]?["words"] is JsonArray;
        bool allowed = hasClip && Words.SelectedItem is WordRow selected && displayedClip == Clip &&
            selected.Index >= 0 && selected.Index < ArrayOf(Edit["clips"]?[Clip]?["words"]).Count;
        CutWord.IsEnabled = CorrectWord.IsEnabled = RestoreWord.IsEnabled = allowed;
        WordSearch.IsEnabled = FindWord.IsEnabled = hasClip;
        SaveEdits.IsEnabled = !Busy.IsActive && selection != null && dirty;
        if (RedoEdits != null) RedoEdits.IsEnabled = !Busy.IsActive && selection != null && history.RedoCount > 0;
        SelectedWordDetails.Text = "";
        if (allowed && Words.SelectedItem is WordRow word)
        {
            SelectedWordDetails.Text = word.Description;
            CutWord.Content = ArrayOf(Edit["cut"]?[Clip]).Any(i => i!.GetValue<int>() == word.Index) ? "Restore word" : "Cut word";
            CorrectWord.IsEnabled = TranscriptWord.CanCorrect(TranscriptWord.Original(Edit, Clip, word.Index));
            RestoreWord.IsEnabled = TranscriptWord.Display(Edit, Clip, word.Index) != TranscriptWord.Original(Edit, Clip, word.Index);
        }
    }
    private void ClipChanged(object sender, SelectionChangedEventArgs e) => RefreshWords();
    private void WordSelectionChanged(object sender, SelectionChangedEventArgs e) => UpdateWordActions();
    private JsonObject EditState() => EditHistory.Snapshot(Edit);
    private void Remember()
    {
        if (selection == null) return;
        history.Remember(EditState());
    }
    private void ApplyEdit(JsonObject state)
    {
        foreach (var key in new[] { "cut", "text", "dropped", "order", "revision" })
            Edit[key] = state[key]?.DeepClone();
        dirty = savedEdit == null || EditState().ToJsonString() != savedEdit.ToJsonString();
        StopPreview(); RefreshClips();
    }
    private bool UndoPending()
    {
        // Undo is invoked inside Execute, which already owns the busy guard.
        if (selection == null) return false;
        var previous = history.Undo(EditState());
        if (previous == null) return false;
        ApplyEdit(previous); return true;
    }
    private bool RedoPending()
    {
        if (Busy.IsActive || selection == null) return false;
        var next = history.Redo(EditState());
        if (next == null) return false;
        ApplyEdit(next); return true;
    }
    private void Changed() { dirty = true; StopPreview(); RefreshWords(); }
    private void CutSelected()
    {
        if (Busy.IsActive || selection == null || Words.SelectedItem is not WordRow w) return;
        Remember();
        var cuts = (JsonObject)Edit["cut"]!;
        if (cuts[Clip] is not JsonArray arr) { arr = new JsonArray(); cuts[Clip] = arr; }
        int i = arr.ToList().FindIndex(n => n!.GetValue<int>() == w.Index);
        if (i >= 0) arr.RemoveAt(i); else arr.Add(w.Index);
        Changed();
    }
    private void CutWordClicked(object sender, RoutedEventArgs e) => CutSelected();
    private async Task EditSelectedWord()
    {
        if (selection == null || Words.SelectedItem is not WordRow word) return;
        var cid = Clip;
        var original = TranscriptWord.Original(Edit, cid, word.Index);
        StopPreview();
        var box = new TextBox { Header = "Corrected text", Text = TranscriptWord.Display(Edit, cid, word.Index) };
        var pane = new StackPanel { Spacing = 8 };
        pane.Children.Add(new TextBlock { Text = $"Original: {original}", TextWrapping = TextWrapping.Wrap });
        pane.Children.Add(box);
        var dialog = new ContentDialog { XamlRoot = Root.XamlRoot, Title = "Correct word", Content = pane,
            PrimaryButtonText = "Apply", CloseButtonText = "Cancel", DefaultButton = ContentDialogButton.Primary,
            IsPrimaryButtonEnabled = TranscriptWord.Normalize(box.Text) != null };
        box.TextChanged += (_, _) => dialog.IsPrimaryButtonEnabled = TranscriptWord.Normalize(box.Text) != null;
        dialog.Opened += (_, _) => { box.Focus(FocusState.Programmatic); box.SelectAll(); };
        if (await dialog.ShowAsync() == ContentDialogResult.Primary)
        {
            var before = EditState();
            if (TranscriptWord.Correct(Edit, cid, word.Index, box.Text)) { history.Remember(before); Changed(); }
        }
    }
    private async void CorrectWordClicked(object sender, RoutedEventArgs e) => await Execute(EditSelectedWord);
    private void RestoreWordClicked(object sender, RoutedEventArgs e)
    {
        if (Busy.IsActive || selection == null || Words.SelectedItem is not WordRow word) return;
        var before = EditState();
        if (TranscriptWord.Clear(Edit, Clip, word.Index)) { history.Remember(before); Changed(); }
    }
    private void FindNextWord()
    {
        if (Busy.IsActive || selection == null || Words.ItemsSource is not List<WordRow> rows || rows.Count == 0) return;
        var query = WordSearch.Text.Trim();
        if (query.Length == 0) return;
        int from = Words.SelectedIndex;
        for (int offset = 1; offset <= rows.Count; offset++)
        {
            var row = rows[(from + offset) % rows.Count];
            if (!TranscriptWord.Display(Edit, Clip, row.Index).Contains(query, StringComparison.CurrentCultureIgnoreCase) &&
                !TranscriptWord.Original(Edit, Clip, row.Index).Contains(query, StringComparison.CurrentCultureIgnoreCase)) continue;
            Words.SelectedItem = row; Words.ScrollIntoView(row);
            if (Words.ContainerFromItem(row) is Control container) container.Focus(FocusState.Programmatic);
            return;
        }
        Report("No matching word in this clip.");
    }
    private void FindWordClicked(object sender, RoutedEventArgs e) => FindNextWord();
    private void FindAcceleratorInvoked(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs e)
    {
        if (!WordSearch.IsEnabled) return;
        e.Handled = true; WordSearch.Focus(FocusState.Programmatic); WordSearch.SelectAll();
    }
    private void WordSearchKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == global::Windows.System.VirtualKey.Enter || e.Key == global::Windows.System.VirtualKey.F3) { e.Handled = true; FindNextWord(); }
    }
    private async void WordsKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (Busy.IsActive || selection == null) return;
        if (e.Key == global::Windows.System.VirtualKey.Delete)
        {
            e.Handled = true; CutSelected();
            if (Words.SelectedItem is WordRow row)
            {
                Words.ScrollIntoView(row);
                if (Words.ContainerFromItem(row) is Control container) container.Focus(FocusState.Programmatic);
                else Words.Focus(FocusState.Programmatic);
            }
        }
        else if (e.Key == global::Windows.System.VirtualKey.F2 && CorrectWord.IsEnabled)
        { e.Handled = true; await Execute(EditSelectedWord); }
        else if (e.Key == global::Windows.System.VirtualKey.F3) { e.Handled = true; FindNextWord(); }
    }
    private void Move(int delta)
    {
        if (Busy.IsActive || selection == null || Clips.SelectedItem is not string cid) return;
        var order = ArrayOf(Edit["order"]);
        int i = order.ToList().FindIndex(n => n!.ToString() == cid);
        if (i + delta < 0 || i + delta >= order.Count) return;
        Remember();
        order.RemoveAt(i); order.Insert(i + delta, JsonValue.Create(cid)); Changed(); RefreshClips();
    }
    private void UpClicked(object sender, RoutedEventArgs e) => Move(-1);
    private void DownClicked(object sender, RoutedEventArgs e) => Move(1);
    private void DropClicked(object sender, RoutedEventArgs e)
    {
        if (Busy.IsActive || selection == null || Clips.SelectedItem is not string cid) return;
        var dropped = ArrayOf(Edit["dropped"]);
        int i = dropped.ToList().FindIndex(n => n!.ToString() == cid);
        Remember();
        if (i >= 0) dropped.RemoveAt(i); else dropped.Add(cid);
        Changed();
    }
    private async void SplitClicked(object sender, RoutedEventArgs e) => await Execute(async () =>
    {
        var cid = Clip;
        var revision = Revision;
        var path = PathOfProject;
        StopPreview();
        var mode = new ComboBox { Header = "Split method", ItemsSource = new[] { "By pauses", "Manual times", "By topic (AI)" }, SelectedIndex = 0 };
        var count = new NumberBox { Header = "Number of pieces", Minimum = 2, Maximum = 100, Value = 2, SpinButtonPlacementMode = NumberBoxSpinButtonPlacementMode.Inline };
        var times = new TextBox { Header = "Split times (seconds or m:ss, separated by spaces)", PlaceholderText = "1:23  105.5", Visibility = Visibility.Collapsed };
        mode.SelectionChanged += (_, _) => {
            count.Visibility = mode.SelectedIndex != 1 ? Visibility.Visible : Visibility.Collapsed;
            times.Visibility = mode.SelectedIndex == 1 ? Visibility.Visible : Visibility.Collapsed;
        };
        var pane = new StackPanel { Spacing = 8 };
        pane.Children.Add(mode); pane.Children.Add(count); pane.Children.Add(times);
        var dialog = new ContentDialog { XamlRoot = Root.XamlRoot, Title = $"Split clip {cid}", Content = pane,
            PrimaryButtonText = "Preview", CloseButtonText = "Cancel" };
        if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;
        var args = new List<string> { "clip", "split", path, cid, "--no-fill", "--revision", revision };
        var previewArgs = new List<string>(args) { "--dry-run", "--selection", "-" };
        string[] labels = [];
        if (mode.SelectedIndex != 1)
        {
            if (double.IsNaN(count.Value) || count.Value != Math.Truncate(count.Value) || count.Value < 2 || count.Value > 100)
                throw new CliException("Enter a whole number of pieces from 2 to 100.");
            var number = ((int)count.Value).ToString(System.Globalization.CultureInfo.InvariantCulture);
            if (mode.SelectedIndex == 2)
            {
                var consent = new ContentDialog { XamlRoot = Root.XamlRoot, Title = "Suggest split topics with AI?",
                    Content = new TextBlock { Text = "The selected clip transcript, including corrections, may be sent to the configured cloud AI provider. Suggestions do not change audio or save edits. Continue?", TextWrapping = TextWrapping.Wrap },
                    PrimaryButtonText = "Continue", CloseButtonText = "Cancel" };
                if (await consent.ShowAsync() != ContentDialogResult.Primary) return;
                Report("Suggesting topic boundaries…");
                var topicResponse = await cli.RunAsync(["ai", "topics", path, cid, "--revision", revision,
                    "--pieces", number, "--selection", "-"], Edit);
                var topics = TopicSplit.Read(topicResponse, revision, cid, (int)count.Value);
                labels = topics.Labels;
                foreach (var cut in topics.Cuts)
                    previewArgs.AddRange(["--at", cut]);
            }
            else previewArgs.AddRange(["--pieces", number]);
        }
        else
        {
            var points = times.Text.Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries);
            if (points.Length == 0) throw new CliException("Enter at least one split time.");
            foreach (var point in points) previewArgs.AddRange(["--at", point]);
        }
        var preview = await cli.RunAsync(previewArgs, Edit);
        var pieces = ArrayOf(preview["pieces"]);
        if (pieces.Count < 2 || (labels.Length != 0 && labels.Length != pieces.Count))
            throw new CliException("Invalid split preview.");
        var description = string.Join("\n", pieces.Select((p, i) =>
            $"{p!["id"]}: {p["start"]!.GetValue<double>():0.00}–{p["end"]!.GetValue<double>():0.00} s"
            + (labels.Length > i && !string.IsNullOrWhiteSpace(labels[i]) ? " — " + labels[i] : "")));
        var warning = "The original audio is kept. Pieces are prepared again. Pending edits are saved before splitting. Manual edits are preserved only when the new words match unambiguously; otherwise the split stops.";
        var confirm = new ContentDialog { XamlRoot = Root.XamlRoot, Title = "Review split",
            Content = new ScrollViewer { MaxHeight = 380, Content = new TextBlock { Text = warning + "\n\n" + description, TextWrapping = TextWrapping.Wrap } },
            PrimaryButtonText = "Split", CloseButtonText = "Cancel" };
        if (await confirm.ShowAsync() != ContentDialogResult.Primary) return;
        if (dirty) await Save();
        args = new List<string> { "clip", "split", path, cid, "--no-fill", "--revision", Revision, "--selection", "-" };
        foreach (var piece in pieces.Skip(1))
            args.AddRange(["--at", piece!["start"]!.GetValue<double>().ToString("R", System.Globalization.CultureInfo.InvariantCulture)]);
        var result = await cli.RunAsync(args, Edit);
        dirty = false;
        await RefreshAsync(); await LoadEpisode();
        Clips.SelectedItem = ArrayOf(result["pieces"]).FirstOrDefault()?.ToString();
        Report("Clip split.");
    });
    private async void CreateClicked(object sender, RoutedEventArgs e) => await Execute(async () =>
    {
        if (!await Discard()) return;
        var formats = ArrayOf((await cli.RunAsync(["formats"]))["formats"]);
        var title = new TextBox { Header = "Episode title" };
        var format = new ComboBox { Header = "Show format", ItemsSource = formats.Select(f => f!["id"]!.ToString()).ToList(), SelectedIndex = 0 };
        var panel = new StackPanel { Spacing = 10 };
        panel.Children.Add(title); panel.Children.Add(format);
        var dialog = new ContentDialog { XamlRoot = Root.XamlRoot, Title = "New episode", Content = panel, PrimaryButtonText = "Create", CloseButtonText = "Cancel" };
        if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;
        if (string.IsNullOrWhiteSpace(title.Text) || format.SelectedItem is not string fmt) throw new CliException("Enter a title and format.");
        var created = await cli.RunAsync(["project", "create", title.Text, "-f", fmt]);
        current = new ProjectRow(title.Text, "", created["path"]!.ToString()); dirty = false;
        await RefreshAsync(); await LoadEpisode();
    });
    private async void ImportClicked(object sender, RoutedEventArgs e) => await Execute(async () =>
    {
        var path = PathOfProject;
        if (!await Discard()) return;
        var picker = new FileOpenPicker();
        InitializeWithWindow.Initialize(picker, WindowNative.GetWindowHandle(this));
        foreach (var ext in new[] { ".wav", ".mp3", ".m4a", ".ogg", ".opus", ".flac", ".aac", ".webm", ".mp4", ".amr", ".3gp" }) picker.FileTypeFilter.Add(ext);
        var files = await picker.PickMultipleFilesAsync();
        if (files.Count == 0) return;
        await cli.RunAsync(new[] { "project", "import", path }.Concat(files.Select(f => f.Path)));
        dirty = false; await RefreshAsync(); await LoadEpisode();
    });
    private async Task<JsonObject> Job(string task) => await JobArgs([task, PathOfProject]);
    private async Task<JsonObject> JobArgs(IEnumerable<string> args)
    {
        using var cancel = new CancellationTokenSource();
        job = cancel; Cancel.IsEnabled = true;
        try
        {
            return await cli.RunAsync(args, progress: message => DispatcherQueue.TryEnqueue(() => Report(message)), cancellation: cancel.Token);
        }
        finally { Cancel.IsEnabled = false; job = null; }
    }
    private void ClearInspection()
    {
        inspectGeneration++;
        inspection = null; pendingSeek = null;
        if (InspectionStatus != null) InspectionStatus.Text = "";
        if (Findings != null) Findings.ItemsSource = null;
        if (Waveform != null) Waveform.Children.Clear();
        if (playingExport) StopPreview();
    }
    private void RenderChanged(object sender, SelectionChangedEventArgs e)
    {
        // Invalidate in-flight requests too, even before they populate inspection.
        ClearInspection();
        UpdateActionAvailability();
    }
    private Brush ThemeBrush(string key, byte alpha = 255)
    {
        if (Application.Current.Resources.TryGetValue(key, out var value) && value is SolidColorBrush brush)
            return new SolidColorBrush(global::Windows.UI.Color.FromArgb(alpha, brush.Color.R, brush.Color.G, brush.Color.B));
        return new SolidColorBrush(global::Windows.UI.Color.FromArgb(alpha, 128, 128, 128));
    }
    private void ApplyPendingSeek()
    {
        if (!playingExport || pendingSeek == null || Player.MediaPlayer == null || !Player.MediaPlayer.PlaybackSession.CanSeek) return;
        double duration = inspection?["waveform"]?["duration"]?.GetValue<double>() ?? 0;
        Player.MediaPlayer.PlaybackSession.Position = TimeSpan.FromSeconds(Math.Clamp(pendingSeek.Value, 0, duration));
        pendingSeek = null;
    }
    private void CancelClicked(object sender, RoutedEventArgs e) { job?.Cancel(); Report("Cancellation requested…"); }
    private async void PrepareClicked(object sender, RoutedEventArgs e) => await Execute(async () =>
    {
        if (!await Discard()) return;
        StopPreview(); await Job("prepare"); dirty = false; await RefreshAsync(); await LoadEpisode();
    });
    private async Task Save()
    {
        var result = await cli.RunAsync(["edit", "apply", PathOfProject, "-"], Edit);
        Edit["revision"] = result["revision"]!.DeepClone(); savedEdit = EditState(); history.Clear(); dirty = false; RefreshWords(); Report("Transcript saved.");
    }
    private async void SaveClicked(object sender, RoutedEventArgs e) => await Execute(Save);
    private async void UndoClicked(object sender, RoutedEventArgs e) => await Execute(Undo);
    private void RedoClicked(object sender, RoutedEventArgs e) { if (RedoPending()) Report("Pending change restored."); }
    private void UndoAcceleratorInvoked(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs e)
    {
        if (Busy.IsActive || selection == null || WordSearch.FocusState != FocusState.Unfocused) return;
        e.Handled = true; _ = Execute(Undo);
    }
    private void RedoAcceleratorInvoked(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs e)
    {
        if (Busy.IsActive || selection == null || WordSearch.FocusState != FocusState.Unfocused) return;
        e.Handled = true; if (RedoPending()) Report("Pending change restored.");
    }
    private async Task Undo()
    {
        if (selection == null) return;
        if (UndoPending()) { Report("Pending change undone."); return; }
        if (!dirty) await cli.RunAsync(["edit", "undo", PathOfProject, "--revision", Revision]);
        await LoadSelection(); Report("Changes undone.");
    }
    private async void ExportClicked(object sender, RoutedEventArgs e) => await Execute(async () =>
    {
        if (dirty) await Save();
        StopPreview(); var result = await Job("render");
        await RefreshAsync(); await LoadEpisode();
        Report($"Exported {result["path"]} · score {result["score"]?["overall"]}");
    });
    private async void PreviewClicked(object sender, RoutedEventArgs e) => await Execute(async () =>
    {
        StopPreview();
        previewFile = System.IO.Path.Combine(System.IO.Path.GetTempPath(), Guid.NewGuid() + ".wav");
        var result = await cli.RunAsync(["edit", "listen", PathOfProject, "-", "--out", previewFile], Edit);
        timeline = ArrayOf(result["words"]);
        var file = await global::Windows.Storage.StorageFile.GetFileFromPathAsync(previewFile);
        Player.Source = MediaSource.CreateFromStorageFile(file);
        Player.MediaPlayer?.Play();
        playingExport = false;
        Report("Playing edited preview.");
    });
    private void StopPreview()
    {
        pendingSeek = null;
        Player.MediaPlayer?.Pause(); Player.Source = null; timeline = null; playingExport = false; PlayingWord.Text = "";
        if (previewFile != null) { try { File.Delete(previewFile); } catch (IOException) { } catch (UnauthorizedAccessException) { } previewFile = null; }
    }
    private void FollowPlayback()
    {
        if (playingExport)
        {
            ApplyPendingSeek();
            if (Player.MediaPlayer != null)
                PlayingWord.Text = "Playing published export at " + Clock(Player.MediaPlayer.PlaybackSession.Position.TotalSeconds);
            DrawWaveform();
            return;
        }
        if (timeline == null || Player.MediaPlayer == null || selection == null) return;
        double time = Player.MediaPlayer.PlaybackSession.Position.TotalSeconds;
        var entry = timeline.OfType<JsonArray>().FirstOrDefault(w => w[0]!.GetValue<double>() <= time && time <= w[1]!.GetValue<double>());
        if (entry == null) { PlayingWord.Text = ""; return; }
        string cid = entry[2]!.ToString(); int index = entry[3]!.GetValue<int>();
        Clips.SelectedItem = cid;
        PlayingWord.Text = "Now playing: " + (Edit["text"]?[cid]?[index.ToString()] ?? Edit["clips"]![cid]!["words"]![index]!["t"])!.ToString();
    }
    private string RenderName => Renders.SelectedIndex >= 0 ? ArrayOf(info?["renders"])[Renders.SelectedIndex]!["name"]!.ToString()
        : throw new CliException("Choose an export.");
    private static string Clock(double seconds)
    {
        var total = Math.Max(0, (int)Math.Floor(seconds));
        return $"{total / 60}:{total % 60:00}";
    }
    private static string FindingText(JsonNode finding)
    {
        var kind = finding["kind"]?.ToString();
        var start = finding["start"]?.GetValue<double>() ?? 0;
        return kind switch
        {
            "dead_air" => $"Dead air {Clock(start)}–{Clock(finding["end"]?.GetValue<double>() ?? start)}",
            "hard_cut" => $"Hard cut at {Clock(start)}",
            "filler" => $"Filler “{finding["text"]}” at {Clock(start)}",
            _ => $"Finding at {Clock(start)}"
        };
    }
    private void DrawWaveform()
    {
        Waveform.Children.Clear();
        if (inspection?["waveform"] is not JsonObject wave) return;
        double duration = wave["duration"]?.GetValue<double>() ?? 0;
        var mins = ArrayOf(wave["min"]); var maxs = ArrayOf(wave["max"]);
        double width = Waveform.ActualWidth > 0 ? Waveform.ActualWidth : 480;
        double height = Waveform.Height;
        if (duration <= 0 || mins.Count == 0 || mins.Count != maxs.Count) return;
        foreach (var gap in ArrayOf(wave["silences"]).OfType<JsonArray>())
        {
            double start = gap[0]!.GetValue<double>(), end = gap[1]!.GetValue<double>();
            var shade = new Rectangle { Width = Math.Max(2, (end - start) / duration * width), Height = height, Fill = ThemeBrush("ControlFillColorSecondaryBrush", 90) };
            Canvas.SetLeft(shade, start / duration * width);
            Waveform.Children.Add(shade);
        }
        var ink = ThemeBrush("TextFillColorPrimaryBrush");
        for (int px = 0; px < width; px++)
        {
            int a = (int)Math.Floor(px / width * mins.Count);
            int b = Math.Max(a + 1, (int)Math.Floor((px + 1) / width * mins.Count));
            double lo = 0, hi = 0;
            for (int k = a; k < b && k < mins.Count; k++)
            {
                lo = Math.Min(lo, mins[k]!.GetValue<double>());
                hi = Math.Max(hi, maxs[k]!.GetValue<double>());
            }
            double top = height / 2 - Math.Min(1, hi) * height / 2;
            double bot = height / 2 - Math.Max(-1, lo) * height / 2;
            var bar = new Rectangle { Width = 1, Height = Math.Max(1, bot - top), Fill = ink };
            Canvas.SetLeft(bar, px); Canvas.SetTop(bar, top);
            Waveform.Children.Add(bar);
        }
        if (playingExport && Player.MediaPlayer != null)
        {
            var cursor = new Rectangle { Width = 2, Height = height, Fill = ThemeBrush("AccentFillColorDefaultBrush") };
            Canvas.SetLeft(cursor, Player.MediaPlayer.PlaybackSession.Position.TotalSeconds / duration * width);
            Waveform.Children.Add(cursor);
        }
    }
    private async Task PlayExport(double? seconds = null)
    {
        if (inspection?["url"] == null) throw new CliException("Inspect an export first.");
        var generation = inspectGeneration;
        var uri = new Uri(inspection["url"]!.ToString());
        StopPreview();
        var file = await global::Windows.Storage.StorageFile.GetFileFromPathAsync(uri.LocalPath);
        if (generation != inspectGeneration || inspection == null) return;
        playingExport = true;
        pendingSeek = seconds;
        Player.Source = MediaSource.CreateFromStorageFile(file);
        Player.MediaPlayer?.Play();
        Report("Playing published export.");
    }
    private async void InspectClicked(object sender, RoutedEventArgs e) => await Execute(async () =>
    {
        var name = RenderName;
        ClearInspection();
        var generation = inspectGeneration;
        JsonObject result;
        try { result = await JobArgs(["project", "inspect-render", PathOfProject, name, "--max-points", "512"]); }
        catch
        {
            if (generation == inspectGeneration) ClearInspection();
            throw;
        }
        if (generation != inspectGeneration || current?.Path == null || Renders.SelectedIndex < 0 || RenderName != name || !Inspection.Matches(result, name)) return;
        inspection = result;
        var status = inspection["scoreStatus"]?.ToString() ?? "missing";
        InspectionStatus.Text = status == "current"
            ? $"Published export {inspection["name"]} · {Clock(inspection["waveform"]?["duration"]?.GetValue<double>() ?? 0)}"
            : $"Published export {inspection["name"]} has a {status} quality score. Check it before jumping to findings.";
        Findings.ItemsSource = status == "current"
            ? ArrayOf(inspection["findings"]).Select((finding, index) => $"{index + 1}. {FindingText(finding!)}").ToList()
            : new List<string>();
        DrawWaveform();
        Report(InspectionStatus.Text);
    });
    private async void PlayExportClicked(object sender, RoutedEventArgs e) => await Execute(() => PlayExport());
    private async void WaveformPressed(object sender, PointerRoutedEventArgs e)
    {
        if (inspection?["waveform"]?["duration"] == null || Waveform.ActualWidth <= 0) return;
        var point = e.GetCurrentPoint(Waveform).Position;
        await Execute(() => PlayExport(point.X / Waveform.ActualWidth * inspection["waveform"]!["duration"]!.GetValue<double>()));
    }
    private async void FindingClicked(object sender, ItemClickEventArgs e)
    {
        if (!Inspection.CanJump(inspection)) return;
        int index = Findings.Items.IndexOf(e.ClickedItem);
        var start = Inspection.FindingStart(inspection, index);
        if (start == null) return;
        await Execute(() => PlayExport(start));
    }
    private void WaveformSized(object sender, SizeChangedEventArgs e) => DrawWaveform();
    private async void CheckClicked(object sender, RoutedEventArgs e) => await Execute(async () =>
    {
        var name = RenderName;
        ClearInspection();
        var result = await cli.RunAsync(["check", PathOfProject, "--out", System.IO.Path.Combine(PathOfProject, "out", name)]);
        Report($"Score: {result["score"]?["overall"]}\n" + string.Join("\n", ArrayOf(result["warnings"]).Select(w => w?.ToString())));
    });
    private async void RestoreClicked(object sender, RoutedEventArgs e) => await Execute(async () =>
    {
        if (!await Discard()) return;
        await cli.RunAsync(["edit", "restore", PathOfProject, RenderName, "--revision", Revision]);
        await LoadSelection(); Report("Restored saved cuts.");
    });
    private async void OpenExportsClicked(object sender, RoutedEventArgs e) => await Execute(async () =>
    {
        var folder = await global::Windows.Storage.StorageFolder.GetFolderFromPathAsync(System.IO.Path.Combine(PathOfProject, "out"));
        await global::Windows.System.Launcher.LaunchFolderAsync(folder);
    });
    private async void SuggestClicked(object sender, RoutedEventArgs e) => await Execute(async () =>
    {
        if (dirty) throw new CliException("Save cuts before requesting AI suggestions.");
        var confirm = new ContentDialog { XamlRoot = Root.XamlRoot, Title = "AI suggestions", Content = "A configured cloud provider may receive the saved transcript.", PrimaryButtonText = "Continue", CloseButtonText = "Cancel" };
        if (await confirm.ShowAsync() != ContentDialogResult.Primary) return;
        var result = await cli.RunAsync(["ai", "suggest", PathOfProject, Features.SelectedItem!.ToString()!]);
        Suggestions.Children.Clear();
        if (result["result"] is JsonObject data)
        {
            foreach (var key in new[] { "proposals", "corrections" })
                foreach (var item in ArrayOf(data[key]).OfType<JsonObject>())
                {
                    var description = selection == null ? null : SuggestionText.Describe(selection, item, key == "corrections");
                    if (description == null)
                    {
                        Suggestions.Children.Add(new TextBlock { Text = "A suggestion could not be matched to the transcript. Reload before trying again.", TextWrapping = TextWrapping.Wrap });
                        continue;
                    }
                    var card = new StackPanel { Spacing = 4 };
                    card.Children.Add(new TextBlock { Text = description, TextWrapping = TextWrapping.Wrap });
                    var button = new Button { Content = key == "corrections" ? "Accept correction" : "Accept cut", HorizontalAlignment = HorizontalAlignment.Left };
                    Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(button, $"{button.Content}: {description}");
                    button.Click += (_, _) => {
                        if (Busy.IsActive || selection == null) return;
                        string cid = item["clip"]!.ToString();
                        if (Edit["clips"]?[cid] == null) return;
                        var before = EditState();
                        var indices = ArrayOf(item["words"]);
                        if (key == "corrections") {
                            var text = (JsonObject)Edit["text"]!;
                            if (text[cid] is not JsonObject words) { words = new JsonObject(); text[cid] = words; }
                            var values = ArrayOf(item["text"]);
                            for (int i = 0; i < Math.Min(indices.Count, values.Count); i++) words[indices[i]!.ToString()] = values[i]!.DeepClone();
                        } else {
                            var cut = (JsonObject)Edit["cut"]!;
                            if (cut[cid] is not JsonArray words) { words = new JsonArray(); cut[cid] = words; }
                            foreach (var index in indices) if (!words.Any(w => JsonNode.DeepEquals(w, index))) words.Add(index!.DeepClone());
                        }
                        if (!JsonNode.DeepEquals(before, EditState())) { history.Remember(before); Clips.SelectedItem = cid; Changed(); }
                        button.IsEnabled = false;
                    };
                    card.Children.Add(button);
                    Suggestions.Children.Add(card);
                }
            if (data["names"] is JsonArray names && names.Count > 0)
                Suggestions.Children.Add(new TextBlock { Text = "Suggested vocabulary: " + string.Join(", ", names.Select(n => n?.ToString())), TextWrapping = TextWrapping.Wrap });
            if (data["text"] is JsonValue summary)
                Suggestions.Children.Add(new TextBlock { Text = summary.ToString(), TextWrapping = TextWrapping.Wrap });
            if (data["notes"] is JsonArray notes)
                foreach (var note in notes)
                    Suggestions.Children.Add(new InfoBar { IsOpen = true, IsClosable = false, Severity = InfoBarSeverity.Warning, Message = note?.ToString() ?? "" });
        }
        else if (result["result"] != null)
            Suggestions.Children.Add(new TextBlock { Text = result["result"]!.ToString(), TextWrapping = TextWrapping.Wrap });
        if (Suggestions.Children.Count == 0) Suggestions.Children.Add(new TextBlock { Text = "No suggestions.", TextWrapping = TextWrapping.Wrap });
        Report("Suggestions ready.");
    });
    private async void SettingsClicked(object sender, RoutedEventArgs e) => await Execute(async () =>
    {
        if (dirty) throw new CliException("Save or undo transcript cuts before changing settings.");
        var pane = new StackPanel { Spacing = 10 };
        var key = new ComboBox { Header = "Setting", ItemsSource = new[] { "episodes", "language", "language_ui", "whisper_model", "ai_on", "ollama", "ai_after_prepare" }, SelectedIndex = 0 };
        var value = new TextBox { Header = "Value (JSON or text; null resets)" };
        var output = new TextBlock { TextWrapping = TextWrapping.Wrap };
        var backend = new ComboBox { Header = "Model backend", ItemsSource = new[] { "whisper", "ollama" }, SelectedIndex = 0 };
        var model = new TextBox { Header = "Model name" };
        var provider = new ComboBox { Header = "AI provider", ItemsSource = new[] { "ollama", "anthropic", "openai", "opencode" }, SelectedIndex = 0 };
        var providerModel = new TextBox { Header = "Provider model (optional)" };
        provider.SelectionChanged += (_, _) => providerModel.Text = "";
        bool running = false;
        var buttons = new List<Button>();
        void Add(string text, Func<Task<JsonObject>> action)
        {
            var button = new Button { Content = text };
            buttons.Add(button); pane.Children.Add(button);
            button.Click += async (_, _) =>
            {
                if (running) return;
                running = true; foreach (var control in pane.Children.OfType<Control>()) control.IsEnabled = false; foreach (var b in buttons) b.IsEnabled = false;
                try { output.Text = "Working…"; output.Text = (await action()).ToString(); }
                catch (Exception ex) { output.Text = ex.Message; }
                finally { running = false; foreach (var control in pane.Children.OfType<Control>()) control.IsEnabled = true; foreach (var b in buttons) b.IsEnabled = true; }
            };
        }
        pane.Children.Add(key); pane.Children.Add(value);
        Add("Read setting", async () => { var doc = await cli.RunAsync(["config", "get", key.SelectedItem!.ToString()!]); value.Text = doc["value"]?.ToJsonString() ?? "null"; return doc; });
        Add("Save setting", () => cli.RunAsync(["config", "set", key.SelectedItem!.ToString()!, value.Text]));
        Add("Installation diagnostics", () => cli.RunAsync(["doctor"]));
        pane.Children.Add(backend); pane.Children.Add(model);
        Add("List models", () => cli.RunAsync(["model", "list", "--backend", backend.SelectedItem!.ToString()!]));
        Add("Install model", () => cli.RunAsync(["model", "install", model.Text, "--backend", backend.SelectedItem!.ToString()!]));
        Add("Remove model", () => cli.RunAsync(["model", "remove", model.Text, "--backend", backend.SelectedItem!.ToString()!]));
        pane.Children.Add(provider); pane.Children.Add(providerModel);
        Add("Read provider", async () =>
        {
            var doc = await cli.RunAsync(["ai", "provider"]);
            provider.SelectedItem = doc["provider"]?.ToString();
            providerModel.Text = doc["model"]?.ToString() ?? "";
            return doc;
        });
        Add("Select provider", () => cli.RunAsync(new[] { "ai", "provider", provider.SelectedItem!.ToString()! }.Concat(string.IsNullOrWhiteSpace(providerModel.Text) ? Array.Empty<string>() : new[] { "--model", providerModel.Text })));
        pane.Children.Add(new TextBlock { Text = "Cloud providers use API key environment variables. Selecting a cloud provider may send transcripts off-device.", TextWrapping = TextWrapping.Wrap });
        var uiLanguage = (await cli.RunAsync(["config", "get", "language_ui"]))["value"]?.ToString();
        bool portuguese = uiLanguage == "pt-BR" || ((uiLanguage == null || uiLanguage == "system") &&
            System.Globalization.CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "pt");
        AddAdvancedSettings(pane, Add, portuguese);
        pane.Children.Add(output);
        var dialog = new ContentDialog { XamlRoot = Root.XamlRoot, Title = "Settings", Content = new ScrollViewer { Content = pane, MaxHeight = 520 }, CloseButtonText = "Done" };
        dialog.Closing += (_, args) => { if (running) args.Cancel = true; };
        await dialog.ShowAsync();
        await RefreshAsync();
    });
}
