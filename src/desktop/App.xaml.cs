using System.Windows;

namespace BrokenArrowElo;

public partial class App : Application
{
    protected override void OnStartup(StartupEventArgs e)
    {
        base.OnStartup(e);
        var reportIndex = Array.IndexOf(e.Args, "--self-test");
        string? report = reportIndex >= 0 && reportIndex + 1 < e.Args.Length ? e.Args[reportIndex + 1] : null;
        int imageIndex = Array.IndexOf(e.Args, "--image");
        string? image = imageIndex >= 0 && imageIndex + 1 < e.Args.Length ? e.Args[imageIndex + 1] : null;
        var window = new MainWindow(report, e.Args.Contains("--live"), image);
        MainWindow = window;
        window.Show();
    }
}
