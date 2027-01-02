using Podcastificator.Windows;
using System.Text.Json.Nodes;

if (args[0] == "fixture")
{
    if (args[1] == "bad") { Console.WriteLine("{\"version\":2}"); return; }
    string marker = args[Array.IndexOf(args, "--cancel-file") + 1];
    Console.WriteLine("{\"version\":1,\"task\":\"fixture\",\"event\":\"started\"}");
    Console.WriteLine("{\"version\":1,\"task\":\"fixture\",\"event\":\"progress\"}");
    while (!File.Exists(marker)) await Task.Delay(25);
    Console.WriteLine("{\"version\":1,\"task\":\"fixture\",\"event\":\"cancelled\"}");
    Environment.ExitCode = 130;
    return;
}
var fixture = new CliClient(Environment.ProcessPath!);
try { await fixture.RunAsync(["fixture", "bad"]); throw new Exception("Expected protocol rejection"); }
catch (CliException e) when (e.Code == "protocol") { }
using (var cancellation = new CancellationTokenSource(TimeSpan.FromSeconds(5)))
{
    try { await fixture.RunAsync(["fixture", "cancel"], progress: _ => cancellation.Cancel(), cancellation: cancellation.Token); throw new Exception("Expected cancellation"); }
    catch (OperationCanceledException) { }
}
var cli = new CliClient(args[0]);
static void Check(bool ok, string message) { if (!ok) throw new Exception(message); }
var emptyActions = new ActionAvailability(false, false, false, false, false, -1, 0, false, false, false);
Check(emptyActions.Idle && emptyActions.Settings && !emptyActions.Import && !emptyActions.Edit && !emptyActions.Render,
    "Empty library must only offer global actions");
var newEpisode = emptyActions with { HasProject = true };
Check(newEpisode.Import && !newEpisode.Prepare && !newEpisode.Edit && !newEpisode.OpenExports, "Empty episode must allow import, not prepare/export");
var imported = newEpisode with { HasRecordings = true };
Check(imported.Prepare && !imported.Edit, "Refreshed external import must permit preparation");
var prepared = imported with { HasSelection = true, ClipIndex = 0, ClipCount = 2, HasExports = true, HasRender = true };
Check(prepared.Prepare && prepared.Edit && prepared.Clip && !prepared.MoveEarlier && prepared.MoveLater &&
    prepared.Render && prepared.OpenExports && !prepared.PlayExport && prepared.Restore && prepared.Suggest, "Prepared episode actions are incorrect");
var dirtyActions = prepared with { Dirty = true, ClipIndex = 1, HasInspection = true };
Check(!dirtyActions.Settings && !dirtyActions.Import && !dirtyActions.Prepare && !dirtyActions.Suggest &&
    dirtyActions.Edit && dirtyActions.MoveEarlier && !dirtyActions.MoveLater && dirtyActions.PlayExport,
    "Dirty edits must remain saveable/exportable without allowing destructive actions");
var busyActions = dirtyActions with { Busy = true };
Check(!busyActions.Idle && !busyActions.Project && !busyActions.Edit && !busyActions.Render &&
    !busyActions.PlayExport && !busyActions.Restore, "Busy state still enables an operation");
Check(!(prepared with { ClipIndex = -1 }).Clip && !(prepared with { ClipIndex = 2 }).Clip,
    "Invalid clip indices must disable clip operations");
var transcript = (JsonObject)JsonNode.Parse("""
    {"clips":{"001":{"speaker":"Host","words":[{"t":" um "},{"t":" recording"}]}},"text":{"001":{"1":"episode"}}}
    """)!;
var proposal = (JsonObject)JsonNode.Parse("""{"clip":"001","words":[0,1],"why":"Retake"}""")!;
Check(SuggestionText.Describe(transcript, proposal, false) == "001 · Host: “um episode” — Retake", "AI proposal must show corrected spoken text and reason");
var correction = (JsonObject)JsonNode.Parse("""{"clip":"001","words":[1],"heard":"episode","text":["podcast"]}""")!;
Check(SuggestionText.Describe(transcript, correction, true) == "001 · Host: “episode” → “podcast”", "AI correction must show old and new text");
proposal["words"] = new JsonArray(JsonValue.Create(2));
Check(SuggestionText.Describe(transcript, proposal, false) == null, "Invalid proposal index accepted");
var wordsSnapshot = (JsonObject)JsonNode.Parse("""
    {"clips":{"001":{"words":[{"t":"olá","s":0.1,"e":0.4}]}},"text":{},"cut":{"001":[0]}}
    """)!;
var immutableClips = wordsSnapshot["clips"]!.ToJsonString();
var immutableCuts = wordsSnapshot["cut"]!.ToJsonString();
Check(TranscriptWord.Correct(wordsSnapshot, "001", 0, "  bom  dia "), "Manual correction did not change");
Check(TranscriptWord.Display(wordsSnapshot, "001", 0) == "bom dia", "Correction whitespace not normalized");
Check(wordsSnapshot["clips"]!.ToJsonString() == immutableClips && wordsSnapshot["cut"]!.ToJsonString() == immutableCuts,
    "Correction changed timestamps or cut state");
Check(TranscriptWord.Normalize("~bad") == null && TranscriptWord.Normalize("   ") == null, "Invalid correction accepted");
Check(TranscriptWord.Correct(wordsSnapshot, "001", 0, "olá") && wordsSnapshot["text"]!["001"] == null, "Original not restored");
var marked = (JsonObject)JsonNode.Parse("""
    {"clips":{"001":{"words":[{"t":"<olá>"}]}},"text":{},"cut":{"001":[0]}}
    """)!;
Check(TranscriptWord.Correct(marked, "001", 0, "olá"), "Original markup incorrectly blocks correction");
Check(TranscriptWord.Clear(marked, "001", 0) && TranscriptWord.Display(marked, "001", 0) == "<olá>", "Original markup could not be restored");
var history = new EditHistory();
var beforeSuggestion = (JsonObject)JsonNode.Parse("""{"revision":"r1","cut":{},"text":{},"dropped":[],"order":["001"]}""")!;
history.Remember(EditHistory.Snapshot(beforeSuggestion));
beforeSuggestion["text"] = new JsonObject { ["001"] = new JsonObject { ["0"] = "corrected" } };
var undone = history.Undo(EditHistory.Snapshot(beforeSuggestion));
Check(undone != null && undone["text"]!.ToJsonString() == "{}", "Suggestion undo did not restore the previous text");
var redone = history.Redo(undone!);
Check(redone != null && redone["text"]!["001"]!["0"]!.ToString() == "corrected", "Suggestion redo lost the accepted correction");
var noOp = (JsonObject)JsonNode.Parse("""{"clips":{"001":{"words":[{"t":"original"}]}},"text":{},"cut":{},"revision":"r1","dropped":[],"order":["001"]}""")!;
history.Clear();
history.Remember(EditHistory.Snapshot(noOp));
Check(TranscriptWord.Correct(noOp, "001", 0, "corrected"), "Correction setup failed");
var noOpUndo = history.Undo(EditHistory.Snapshot(noOp));
noOp["text"] = noOpUndo!["text"]!.DeepClone();
var beforeNoOp = EditHistory.Snapshot(noOp);
if (TranscriptWord.Correct(noOp, "001", 0, "original")) history.Remember(beforeNoOp);
Check(history.RedoCount == 1 && history.Redo(EditHistory.Snapshot(noOp))?["text"]?["001"]?["0"]?.ToString() == "corrected", "No-op correction discarded redo");
history.Clear();
Check(history.UndoCount == 0 && history.RedoCount == 0 && history.Undo(EditHistory.Snapshot(beforeSuggestion)) == null,
    "Cleared history still undid a lifecycle change");
history.Remember(EditHistory.Snapshot(beforeSuggestion));
Check(history.UndoCount == 1, "Failed-split history was not retained");
var currentInspection = (JsonObject)JsonNode.Parse("""{"name":"ep-v1.mp3","scoreStatus":"current","findings":[{"kind":"hard_cut","start":1.5}]}""")!;
Check(Inspection.Matches(currentInspection, "ep-v1.mp3") && Inspection.CanJump(currentInspection) && Inspection.FindingStart(currentInspection, 0) == 1.5,
    "Current inspection helpers failed");
currentInspection["scoreStatus"] = "stale";
Check(!Inspection.CanJump(currentInspection) && Inspection.FindingStart(currentInspection, 0) == null, "Stale inspection still allowed finding jumps");
var topic = (JsonObject)JsonNode.Parse("""{"revision":"rev","result":{"clip":"001","cuts":[5.25],"labels":["Opening","Discussion"]}}""")!;
var topicPreview = TopicSplit.Read(topic, "rev", "001", 2);
Check(topicPreview.Cuts.SequenceEqual(new[] { "5.25" }) && topicPreview.Labels[1] == "Discussion", "Topic boundaries or labels lost");
try { TopicSplit.Read(topic, "stale", "001", 2); throw new Exception("Expected stale topic rejection"); }
catch (CliException e) when (e.Code == "protocol") { }
topic["result"]!["cuts"] = new JsonArray(JsonValue.Create(0));
try { TopicSplit.Read(topic, "rev", "001", 2); throw new Exception("Expected invalid cut rejection"); }
catch (CliException e) when (e.Code == "protocol") { }
var doctor = await cli.RunAsync(["doctor"]);
Check(doctor["ok"]!.GetValue<bool>(), "Missing runtime");
var empty = await cli.RunAsync(["project", "list"]);
Check(((JsonArray)empty["projects"]!).Count == 0, "Expected isolated empty library");
var created = await cli.RunAsync(["project", "create", "Café — episódio", "-f", "solo"]);
var project = await cli.RunAsync(["project", "info", created["path"]!.ToString()]);
Check(project["project"]!["title"]!.ToString() == "Café — episódio", "UTF-8 title lost");
var list = await cli.RunAsync(["project", "list"]);
Check(((JsonArray)list["projects"]!).Count == 1, "Project missing");
try { await new CliClient("missing-podcastificator.exe").RunAsync(["project", "list"]); throw new Exception("Expected failure"); }
catch (CliException e) when (e.Code == "missing_runtime") { }
try { await cli.RunAsync(["project", "info", Path.Combine(Path.GetTempPath(), Guid.NewGuid().ToString())]); throw new Exception("Expected structured error"); }
catch (CliException e) when (e.Code != "protocol") { }
if (args.Length > 1)
{
    var episode = created["path"]!.ToString();
    await cli.RunAsync(["project", "import", episode, args[1]]);
    var progress = new List<string>();
    await cli.RunAsync(["prepare", episode], progress: progress.Add);
    Check(progress.Count > 0, "Missing job progress");
    var snapshot = await cli.RunAsync(["edit", "show", episode]);
    var id = snapshot["order"]![0]!.ToString();
    Check(((JsonArray)snapshot["clips"]![id]!["words"]!).Count > 1, "Whisper did not transcribe speech");
    ((JsonObject)snapshot["cut"]!)[id] = new JsonArray(JsonValue.Create(0));
    var wav = Path.Combine(Path.GetTempPath(), Guid.NewGuid() + ".wav");
    try
    {
        var preview = await cli.RunAsync(["edit", "listen", episode, "-", "--out", wav], snapshot);
        Check(File.Exists(wav) && ((JsonArray)preview["words"]!).Count > 0, "Preview failed");
    }
    finally { File.Delete(wav); }
    var applied = await cli.RunAsync(["edit", "apply", episode, "-"], snapshot);
    await cli.RunAsync(["edit", "undo", episode, "--revision", applied["revision"]!.ToString()]);
    var rendered = await cli.RunAsync(["render", episode], progress: progress.Add);
    Check(File.Exists(rendered["path"]!.ToString()), "Missing rendered audio");
    var inspected = await cli.RunAsync(["project", "inspect-render", episode, Path.GetFileName(rendered["path"]!.ToString()), "--max-points", "64"]);
    Check(inspected["kind"]!.ToString() == "render" && inspected["scoreStatus"]!.ToString() == "current", "Render inspection missing a current score");
    Check(((JsonArray)inspected["waveform"]!["min"]!).Count > 0, "Render inspection returned no waveform");
    Check(Inspection.Matches(inspected, Path.GetFileName(rendered["path"]!.ToString())) && Inspection.CanJump(inspected),
        "Inspection helpers rejected a current export");
    using (var cancellation = new CancellationTokenSource())
    {
        cancellation.Cancel();
        try
        {
            await cli.RunAsync(["project", "inspect-render", episode, Path.GetFileName(rendered["path"]!.ToString())],
                progress: _ => { }, cancellation: cancellation.Token);
            throw new Exception("Expected inspection cancellation");
        }
        catch (OperationCanceledException) { }
    }
    var scorePath = rendered["path"]!.ToString();
    scorePath = scorePath[..scorePath.LastIndexOf('.')] + ".score.json";
    if (File.Exists(scorePath))
    {
        var stale = JsonNode.Parse(File.ReadAllText(scorePath))!.AsObject();
        stale.Remove("render_source");
        File.WriteAllText(scorePath, stale.ToJsonString());
        var restaled = await cli.RunAsync(["project", "inspect-render", episode, Path.GetFileName(rendered["path"]!.ToString())]);
        Check(restaled["scoreStatus"]!.ToString() == "stale" && !Inspection.CanJump(restaled), "Stale score still offered finding jumps");
    }
    var score = await cli.RunAsync(["check", episode]);
    Check(score["score"]!["overall"]!.GetValue<int>() >= 0, "Missing score");
}
Console.WriteLine("Windows CLI transport smoke passed");
