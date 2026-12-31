using System.Diagnostics;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace Podcastificator.Windows;

public sealed class CliException(string message, string code = "protocol") : Exception(message)
{
    public string Code { get; } = code;
}

// The only transport boundary: no shell, UTF-8, one document or versioned NDJSON.
public sealed class CliClient
{
    private readonly string executable;
    public CliClient(string? executable = null)
    {
        this.executable = executable ?? Environment.GetEnvironmentVariable("PODCASTIFICATOR_CLI")
            ?? Path.Combine(AppContext.BaseDirectory, "cli", "podcastificator-cli.exe");
    }

    public async Task<JsonObject> RunAsync(IEnumerable<string> args, JsonObject? input = null,
        Action<string>? progress = null, CancellationToken cancellation = default)
    {
        bool events = progress != null;
        cancellation.ThrowIfCancellationRequested();
        string? marker = events ? Path.Combine(Path.GetTempPath(), Guid.NewGuid() + ".cancel") : null;
        var start = new ProcessStartInfo(executable)
        {
            UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true,
            RedirectStandardError = true, RedirectStandardInput = true,
            StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8,
            StandardInputEncoding = new UTF8Encoding(false)
        };
        foreach (var arg in args) start.ArgumentList.Add(arg);
        start.ArgumentList.Add(events ? "--events" : "--json");
        if (marker != null)
        {
            start.ArgumentList.Add("--cancel-file");
            start.ArgumentList.Add(marker);
        }
        using var process = new Process { StartInfo = start };
        try { process.Start(); }
        catch (System.ComponentModel.Win32Exception ex) { throw new CliException($"Podcastificator CLI could not be started (Windows error {ex.NativeErrorCode}). Check installation.", "missing_runtime"); }
        try
        {
            // Drain stderr without exposing raw diagnostics (which can contain credentials).
            var drain = process.StandardError.BaseStream.CopyToAsync(Stream.Null);
            using var registration = marker == null ? default : cancellation.Register(() =>
            {
                try { File.WriteAllText(marker, ""); }
                catch (IOException) { }
                catch (UnauthorizedAccessException) { }
            });
            if (input != null) await process.StandardInput.WriteAsync(input.ToJsonString()).ConfigureAwait(false);
            process.StandardInput.Close();
            JsonObject? result = null;
            CliException? protocolError = null;
            bool started = false, terminal = false;
            string? line;
            while ((line = await process.StandardOutput.ReadLineAsync().ConfigureAwait(false)) != null)
            {
                try
                {
                    var doc = JsonNode.Parse(line) as JsonObject ?? throw new CliException("Expected a JSON object.");
                    if (doc["version"]?.GetValue<int>() != 1) throw new CliException("Incompatible CLI protocol.");
                    if (terminal) throw new CliException("Unexpected record after terminal response.");
                    if (!events) { result = doc; terminal = true; continue; }
                    var kind = doc["event"]?.GetValue<string>();
                    switch (kind)
                    {
                        case "started" when !started: started = true; break;
                        case "progress" when started: progress!(doc["message"]?.ToString() ?? "Working…"); break;
                        case "completed" when started: result = doc["result"] as JsonObject; terminal = true; break;
                        case "failed": result = doc; terminal = true; break;
                        case "cancelled" when started: terminal = true; break;
                        default: throw new CliException("Invalid CLI job event.");
                    }
                }
                catch (Exception ex) when (ex is JsonException or InvalidOperationException or CliException)
                { protocolError ??= new CliException("Malformed or incompatible CLI response."); }
            }
            await process.WaitForExitAsync().ConfigureAwait(false);
            await drain.ConfigureAwait(false);
            if (protocolError != null) throw protocolError;
            if (process.ExitCode == 130 && terminal) throw new OperationCanceledException("Job cancelled.");
            if (!terminal || result == null) throw new CliException("CLI exited without a complete response.");
            if (result["error"] is JsonObject error)
                throw new CliException(error["message"]?.ToString() ?? "Operation failed.", error["code"]?.ToString() ?? "failed");
            // doctor reports a valid diagnostic document with exit 1 when checks fail.
            if (process.ExitCode != 0 && !(args.FirstOrDefault() == "doctor" && result["ok"]?.GetValue<bool>() == false))
                throw new CliException($"CLI exited with code {process.ExitCode}.");
            return result;
        }
        finally
        {
            if (marker != null) File.Delete(marker);
        }
    }
}


// Translate protocol proposals into reviewable transcript context without changing the selection.
public static class SuggestionText
{
    public static string? Describe(JsonObject selection, JsonObject item, bool correction)
    {
        var cid = item["clip"]?.ToString();
        if (cid == null || selection["clips"]?[cid] is not JsonObject clip ||
            clip["words"] is not JsonArray words || item["words"] is not JsonArray indices || indices.Count == 0)
            return null;

        var said = new List<string>();
        foreach (var index in indices)
        {
            if (index is not JsonValue value || !value.TryGetValue<int>(out int i) || i < 0 || i >= words.Count)
                return null;
            var word = selection["text"]?[cid]?[i.ToString()] ?? words[i]?["t"];
            if (word == null) return null;
            said.Add(word.ToString().Trim());
        }
        string spoken = string.Join(" ", said);
        string speaker = clip["speaker"]?.ToString() ?? cid;
        string prefix = $"{cid} · {speaker}";
        if (correction)
        {
            if (item["text"] is not JsonArray replacements || replacements.Count != indices.Count ||
                replacements.Any(x => x is not JsonValue v || !v.TryGetValue<string>(out _)))
                return null;
            string replacement = string.Join(" ", replacements.Select(x => x!.ToString().Trim()));
            return $"{prefix}: “{spoken}” → “{replacement}”";
        }
        string reason = item["why"]?.ToString() ?? "";
        return $"{prefix}: “{spoken}”" + (string.IsNullOrWhiteSpace(reason) ? "" : $" — {reason}");
    }
}


// Validate AI suggestions before putting them into the regular guarded split preview.
public sealed record TopicSplit(string[] Cuts, string[] Labels)
{
    public static TopicSplit Read(JsonObject response, string revision, string clip, int count)
    {
        if (response["revision"]?.ToString() != revision || response["result"] is not JsonObject result ||
            result["clip"]?.ToString() != clip || result["cuts"] is not JsonArray cuts ||
            result["labels"] is not JsonArray labels || cuts.Count != count - 1 || labels.Count != count)
            throw new CliException("Invalid or stale topic split preview.");
        var boundaries = new List<string>();
        double previous = 0;
        foreach (var cut in cuts)
        {
            if (cut is not JsonValue value || !value.TryGetValue<double>(out double seconds) ||
                !double.IsFinite(seconds) || seconds <= previous)
                throw new CliException("Invalid topic split time.");
            boundaries.Add(seconds.ToString("R", System.Globalization.CultureInfo.InvariantCulture));
            previous = seconds;
        }
        var titles = new List<string>();
        foreach (var label in labels)
        {
            if (label is not JsonValue value || !value.TryGetValue<string>(out var title) || title == null)
                throw new CliException("Invalid topic label.");
            titles.Add(title);
        }
        return new TopicSplit(boundaries.ToArray(), titles.ToArray());
    }
}

    
public static class TranscriptWord
{
    public static string Original(JsonObject snapshot, string clip, int index)
    {
        if (snapshot["clips"]?[clip]?["words"] is not JsonArray words ||
            index < 0 || index >= words.Count || words[index]?["t"] is not JsonValue token ||
            !token.TryGetValue<string>(out var text))
            throw new CliException("Select a word from the current transcript.");
        return text.Trim();
    }

    public static string Display(JsonObject snapshot, string clip, int index) =>
        snapshot["text"]?[clip]?[index.ToString()]?.ToString() ?? Original(snapshot, clip, index);

    public static bool CanCorrect(string original) => System.Text.RegularExpressions.Regex.IsMatch(original, @"[\p{L}\p{N}_]");

    // Returns null for invalid text; the CLI remains the authoritative validator.
    public static string? Normalize(string text)
    {
        string normalized = System.Text.RegularExpressions.Regex.Replace(text.Trim(), @"\s+", " ");
        if (normalized.IndexOfAny(['~', '{', '}', '<', '>']) >= 0 ||
            !CanCorrect(normalized))
            return null;
        return normalized;
    }

    public static bool Correct(JsonObject snapshot, string clip, int index, string value)
    {
        var original = Original(snapshot, clip, index);
        string? replacement = Normalize(value);
        if (replacement == null || !CanCorrect(original))
            throw new CliException("Enter words without transcript markup (~ { } < >).");
        if (replacement == Display(snapshot, clip, index)) return false;
        if (snapshot["text"] is not JsonObject corrections) throw new CliException("Invalid transcript selection.");
        if (corrections[clip] is not JsonObject words) { words = new JsonObject(); corrections[clip] = words; }
        if (replacement == original) return Clear(snapshot, clip, index);
        words[index.ToString()] = replacement;
        return true;
    }

    public static bool Clear(JsonObject snapshot, string clip, int index)
    {
        _ = Original(snapshot, clip, index);
        if (snapshot["text"] is not JsonObject corrections || corrections[clip] is not JsonObject words || !words.Remove(index.ToString()))
            return false;
        if (words.Count == 0) corrections.Remove(clip);
        return true;
    }
}
