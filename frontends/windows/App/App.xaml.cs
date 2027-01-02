using Microsoft.UI.Xaml;

namespace Podcastificator.Windows;

public partial class App : Application
{
    private Window? window;
    public App()
    {
        StartupTrace("App.InitializeComponent: begin");
        try { InitializeComponent(); }
        catch (Exception error) { StartupTrace("App.InitializeComponent: failed", error); throw; }
        StartupTrace("App.InitializeComponent: complete");
    }

    // Opt-in startup-only trace for the installed smoke test. Never log episode content or settings.
    internal static void StartupTrace(string stage, Exception? error = null)
    {
        var path = Environment.GetEnvironmentVariable("PODCASTIFICATOR_STARTUP_LOG");
        if (string.IsNullOrWhiteSpace(path)) return;
        try
        {
            string detail = error == null ? "" : $" | {error.GetType().FullName} | 0x{error.HResult:X8} | {error.Message}";
            File.AppendAllText(path, stage + detail + Environment.NewLine);
        }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
        catch (ArgumentException) { }
        catch (NotSupportedException) { }
        catch (System.Security.SecurityException) { }
    }
    protected override void OnLaunched(LaunchActivatedEventArgs args)
    {
        StartupTrace("OnLaunched: begin");
        try
        {
            window = new MainWindow();
            StartupTrace("OnLaunched: window constructed");
            window.Activate();
            StartupTrace("OnLaunched: activated");
        }
        catch (Exception error) { StartupTrace("OnLaunched: failed", error); throw; }
    }
}
