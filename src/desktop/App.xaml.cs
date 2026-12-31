using System.Windows;

namespace BrokenArrowElo;

public partial class App : Application
{
    // Local limits the activation signal to this Windows session. The user SID
    // keeps separate accounts independent even if launched with Run As.
    EventWaitHandle? activation;
    RegisteredWaitHandle? listener;

    bool FirstLaunch()
    {
        using var user = System.Security.Principal.WindowsIdentity.GetCurrent();
        activation = new EventWaitHandle(false, EventResetMode.AutoReset,
            $@"Local\BrokenArrowMatchIntel.Activate.{user.User}", out bool first);
        if (!first)
        {
            activation.Set();
            return false;
        }
        listener = ThreadPool.RegisterWaitForSingleObject(activation, (_, _) =>
        {
            Dispatcher.InvokeAsync(() =>
            {
                if (MainWindow is not { } window || Dispatcher.HasShutdownStarted) return;
                if (!window.IsVisible) window.Show();
                if (window.WindowState == WindowState.Minimized) window.WindowState = WindowState.Normal;
                window.Activate();
            });
        }, null, Timeout.Infinite, false);
        return true;
    }

    protected override void OnExit(ExitEventArgs e)
    {
        listener?.Unregister(null);
        activation?.Dispose();
        base.OnExit(e);
    }

    protected override void OnStartup(StartupEventArgs e)
    {
        base.OnStartup(e);
        var reportIndex = Array.IndexOf(e.Args, "--self-test");
        string? report = reportIndex >= 0 && reportIndex + 1 < e.Args.Length ? e.Args[reportIndex + 1] : null;
        if (report == null && !FirstLaunch())
        {
            Shutdown();
            return;
        }
        int imageIndex = Array.IndexOf(e.Args, "--image");
        string? image = imageIndex >= 0 && imageIndex + 1 < e.Args.Length ? e.Args[imageIndex + 1] : null;
        var window = new MainWindow(report, e.Args.Contains("--live"), image);
        MainWindow = window;
        window.Show();
    }
}
