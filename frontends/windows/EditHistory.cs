using System.Text.Json.Nodes;

namespace Podcastificator.Windows;

// Local undo for unsaved transcript edits. Snapshots are taken before a mutation.
public sealed class EditHistory
{
    private readonly List<JsonObject> undo = [];
    private readonly List<JsonObject> redo = [];
    public int UndoCount => undo.Count;
    public int RedoCount => redo.Count;

    public void Clear()
    {
        undo.Clear();
        redo.Clear();
    }

    public void Remember(JsonObject state)
    {
        undo.Add(Clone(state));
        redo.Clear();
    }

    public void ForgetLast()
    {
        if (undo.Count > 0) undo.RemoveAt(undo.Count - 1);
    }

    public JsonObject? Undo(JsonObject current)
    {
        if (undo.Count == 0) return null;
        redo.Add(Clone(current));
        var previous = undo[^1];
        undo.RemoveAt(undo.Count - 1);
        return Clone(previous);
    }

    public JsonObject? Redo(JsonObject current)
    {
        if (redo.Count == 0) return null;
        undo.Add(Clone(current));
        var next = redo[^1];
        redo.RemoveAt(redo.Count - 1);
        return Clone(next);
    }

    public static JsonObject Snapshot(JsonObject edit) => new()
    {
        ["cut"] = edit["cut"]?.DeepClone(),
        ["text"] = edit["text"]?.DeepClone(),
        ["dropped"] = edit["dropped"]?.DeepClone(),
        ["order"] = edit["order"]?.DeepClone(),
        ["revision"] = edit["revision"]?.DeepClone()
    };

    private static JsonObject Clone(JsonObject state) => (JsonObject)state.DeepClone();
}
