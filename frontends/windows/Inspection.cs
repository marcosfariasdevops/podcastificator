using System.Text.Json.Nodes;

namespace Podcastificator.Windows;

public static class Inspection
{
    public static bool Matches(JsonObject? inspection, string? renderName) =>
        inspection != null && renderName != null && inspection["name"]?.ToString() == renderName;

    public static bool CanJump(JsonObject? inspection) =>
        inspection?["scoreStatus"]?.ToString() == "current";

    public static double? FindingStart(JsonObject? inspection, int index)
    {
        if (!CanJump(inspection) || inspection?["findings"] is not JsonArray findings) return null;
        if (index < 0 || index >= findings.Count) return null;
        return findings[index]?["start"]?.GetValue<double>();
    }
}
