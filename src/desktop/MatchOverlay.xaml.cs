using System.IO;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Controls.Primitives;
using System.Windows.Input;
using System.Windows.Interop;

namespace BrokenArrowElo;

public partial class MatchOverlay : Window
{
    readonly Settings settings;
    const int ExtendedStyle = -20, Transparent = 0x20, NoActivate = 0x08000000;
    [DllImport("user32.dll", EntryPoint = "GetWindowLongW")]
    static extern int StyleBits(IntPtr window, int index);
    [DllImport("user32.dll", EntryPoint = "SetWindowLongW")]
    static extern int SetBits(IntPtr window, int index, int bits);
    IntPtr HandleId => new WindowInteropHelper(this).Handle;
    internal bool ClickThrough => (StyleBits(HandleId, ExtendedStyle) & Transparent) != 0;

    internal MatchOverlay(MainWindow model)
    {
        settings = model.Preferences;
        InitializeComponent();
        DataContext = model;
        SourceInitialized += (_, _) => ApplyLock();
        SizeChanged += (_, _) => Place();
        Loaded += (_, _) => Place();
    }

    internal void ApplyLock()
    {
        if (HandleId == IntPtr.Zero) return;
        bool locked = settings.OverlayLocked;
        int bits = StyleBits(HandleId, ExtendedStyle) | NoActivate;
        SetBits(HandleId, ExtendedStyle, locked ? bits | Transparent : bits & ~Transparent);
        LockState.Text = locked ? "🔒  Ctrl+Shift+L" : "✥  Ctrl+Shift+L";
        Handle.Cursor = locked ? Cursors.Arrow : Cursors.SizeAll;
        Grip.Visibility = locked ? Visibility.Collapsed : Visibility.Visible;
    }

    internal void Place()
    {
        var area = SystemParameters.WorkArea;
        double x = settings.OverlayLeft ?? area.Right - ActualWidth - 20;
        double y = settings.OverlayTop ?? area.Top + 20;
        Left = Math.Clamp(x, SystemParameters.VirtualScreenLeft,
            Math.Max(SystemParameters.VirtualScreenLeft, SystemParameters.VirtualScreenLeft + SystemParameters.VirtualScreenWidth - ActualWidth));
        Top = Math.Clamp(y, SystemParameters.VirtualScreenTop,
            Math.Max(SystemParameters.VirtualScreenTop, SystemParameters.VirtualScreenTop + SystemParameters.VirtualScreenHeight - ActualHeight));
    }

    void MoveOverlay(object sender, MouseButtonEventArgs e)
    {
        if (settings.OverlayLocked || e.LeftButton != MouseButtonState.Pressed) return;
        DragMove();
        settings.OverlayLeft = Left;
        settings.OverlayTop = Top;
        Place();
        ((MainWindow)DataContext).SaveOverlayPosition();
    }

    void ResizeOverlay(object sender, DragDeltaEventArgs e)
    {
        settings.OverlayLeft = Left;
        settings.OverlayTop = Top;
        settings.OverlayWidth += e.HorizontalChange;
    }

    void HideOverlay(object sender, RoutedEventArgs e) => settings.OverlayEnabled = false;
    void ToggleStats(object sender, RoutedEventArgs e)
    {
        settings.OverlayStats = !settings.OverlayExpanded || !settings.OverlayStats;
        settings.OverlayExpanded = true;
    }

    void Expand(object sender, RoutedEventArgs e) => settings.OverlayExpanded = !settings.OverlayExpanded;
}

public partial class MainWindow
{
    static string RankedRate(IEnumerable<Rating> rows)
    {
        var players = rows.Where(r => r.HasRankedWins && r.PlayerId != "" &&
            (r.MatchType == "local roster ID" || r.MatchConfidence == 99))
            .DistinctBy(r => r.PlayerId).ToArray();
        long games = players.Sum(r => (long)r.RankedTotal!.Value);
        return Locale.T("WR") + (games == 0 ? " —" :
            $" {100.0 * players.Sum(r => (long)r.RankedWins!.Value) / games:0.0}% · {players.Length}/5");
    }

    public string OwnRankedRate => RankedRate(OwnRatings);
    public string EnemyRankedRate => RankedRate(Ratings);
    public GridLength OwnShare => new(OwnExpected ?? 0, GridUnitType.Star);
    public GridLength EnemyShare => new(OwnExpected is double p ? 100 - p : 0, GridUnitType.Star);

    MatchOverlay? overlay;
    HwndSource? keySource;
    const int ShowKey = 0x4D01, LockKey = 0x4D02;
    bool showRegistered, lockRegistered;
    [DllImport("user32.dll")]
    static extern bool RegisterHotKey(IntPtr hwnd, int id, uint modifiers, uint key);
    [DllImport("user32.dll")]
    static extern bool UnregisterHotKey(IntPtr hwnd, int id);

    void InitOverlayKeys()
    {
        keySource = (HwndSource)PresentationSource.FromVisual(this)!;
        keySource.AddHook(OverlayKey);
        const uint modifiers = 0x4000 | 2 | 4; // no repeat, Ctrl, Shift
        showRegistered = RegisterHotKey(keySource.Handle, ShowKey, modifiers, 'O');
        lockRegistered = RegisterHotKey(keySource.Handle, LockKey, modifiers, 'L');
        OverlayKeys.Text = "Ctrl+Shift+O  Show/hide" + (showRegistered ? "" : " (unavailable)") +
            "   ·   Ctrl+Shift+L  Lock" + (lockRegistered ? "" : " (unavailable)");
    }

    IntPtr OverlayKey(IntPtr hwnd, int msg, IntPtr id, IntPtr data, ref bool handled)
    {
        if (msg != 0x0312 || closed) return IntPtr.Zero;
        if (id == ShowKey) Preferences.OverlayEnabled = !Preferences.OverlayEnabled;
        else if (id == LockKey && Preferences.OverlayEnabled) Preferences.OverlayLocked = !Preferences.OverlayLocked;
        else return IntPtr.Zero;
        handled = true;
        return IntPtr.Zero;
    }

    void SyncOverlay()
    {
        if (!Preferences.OverlayEnabled || closed)
        {
            overlay?.Close();
            overlay = null;
            return;
        }
        if (overlay == null)
        {
            var view = new MatchOverlay(this);
            overlay = view;
            view.Closed += (_, _) =>
            {
                overlay = null;
                if (!closed && Preferences.OverlayEnabled) Preferences.OverlayEnabled = false;
            };
            view.Show();
        }
        overlay?.ApplyLock();
    }

    internal void SaveOverlayPosition()
    {
        if (selfTestReport == null) SaveSettings();
    }

    void ResetOverlay(object sender, RoutedEventArgs e)
    {
        Preferences.OverlayLeft = Preferences.OverlayTop = null;
        Preferences.OverlayWidth = 408;
        overlay?.Place();
        SaveOverlayPosition();
    }

    void CloseOverlay()
    {
        if (keySource != null)
        {
            if (showRegistered) UnregisterHotKey(keySource.Handle, ShowKey);
            if (lockRegistered) UnregisterHotKey(keySource.Handle, LockKey);
            keySource.RemoveHook(OverlayKey);
        }
        overlay?.Close();
    }

    async Task CheckOverlay(string directory, Dictionary<string, object?> report)
    {
        if (new Settings().OverlayEnabled) throw new InvalidOperationException("Overlay must be opt-in.");
        Preferences.OverlayEnabled = false;
        bool handled = false;
        OverlayKey(IntPtr.Zero, 0x0312, ShowKey, IntPtr.Zero, ref handled);
        if (!handled || !Preferences.OverlayEnabled) throw new InvalidOperationException("Overlay shortcut failed.");
        Preferences.OverlayLocked = true;
        Preferences.OverlayExpanded = true;
        Preferences.OverlayStats = false;
        Preferences.OverlayWidth = 408;
        Preferences.OverlayOpacity = .35;
        SyncOverlay();
        var view = overlay!;
        await SettleLayout();
        view.UpdateLayout();
        if (Math.Abs(view.ActualWidth - 408) > 2)
            throw new InvalidOperationException($"Overlay width was {view.ActualWidth}.");
        if (!view.ClickThrough || !view.Topmost || view.Opacity != 1 || Math.Abs(view.Plate.Opacity - .35) > .001 ||
            !view.OwnRows.IsVisible || view.OwnRows.Items.Count != OwnRatings.Count || view.EnemyRows.Items.Count != Ratings.Count)
            throw new InvalidOperationException("Overlay layout or opacity failed.");
        RenderVisual(view.Content as FrameworkElement ?? throw new InvalidOperationException(), Path.Combine(directory, "overlay.png"));
        double compactHeight = view.ActualHeight;
        Preferences.OverlayStats = true;
        await SettleLayout();
        view.UpdateLayout();
        if (view.ActualHeight <= compactHeight || view.OwnRows.ItemTemplate != view.Resources["DetailedPlayer"] ||
            view.EnemyRows.ItemTemplate != view.Resources["DetailedPlayer"])
            throw new InvalidOperationException("Detailed player stats failed.");
        RenderVisual((FrameworkElement)view.Content, Path.Combine(directory, "overlay-stats.png"));
        report["overlay_player_stats_checked"] = true;
        OverlayKey(IntPtr.Zero, 0x0312, LockKey, IntPtr.Zero, ref handled);
        Preferences.OverlayWidth = 480;
        Preferences.OverlayOpacity = 0;
        Preferences.OverlayExpanded = false;
        SyncOverlay();
        await SettleLayout();
        if (Math.Abs(view.ActualWidth - 480) > 2 || view.ClickThrough || view.Plate.Opacity != 0 || view.OwnRows.IsVisible)
            throw new InvalidOperationException("Overlay edit mode failed.");
        Preferences.OverlayEnabled = false;
        SyncOverlay();
        if (view.IsVisible || overlay != null) throw new InvalidOperationException("Overlay did not close.");
        report["overlay_checked"] = true;
    }
}
