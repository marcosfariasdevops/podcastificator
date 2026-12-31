using Microsoft.UI.Xaml;
using System.Text.Json.Nodes;

namespace Podcastificator.Windows;

public sealed record ProjectRow(string Title, string Detail, string? Path);
public sealed partial class MainWindow : Window
{
    private readonly CliClient cli = new();
    public MainWindow()
    {
        InitializeComponent();
        _ = RefreshAsync();
    }
    private async void RefreshClicked(object sender, RoutedEventArgs e) => await RefreshAsync();
    private async Task RefreshAsync()
    {
        if (Busy.IsActive) return;
        Busy.IsActive = true;
        Status.Text = "Loading projects…";
        try
        {
            var result = await cli.RunAsync(["project", "list"]);
            var rows = ((JsonArray)result["projects"]!).Select(p => new ProjectRow(
                p!["title"]!.ToString(), p["error"]?.ToString() ?? $"{p["date"]} · {p["stage"]}", p["path"]?.ToString())).ToList();
            Projects.ItemsSource = rows;
            Status.Text = rows.Count == 0 ? "No projects yet." : $"{rows.Count} projects";
        }
        catch (Exception ex) { Status.Text = ex.Message; }
        finally { Busy.IsActive = false; }
    }
}
