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
        Tools.Visibility = WidthGrip.Visibility = Grip.Visibility = locked ? Visibility.Collapsed : Visibility.Visible;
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

    internal void ScaleOverlay(object sender, DragDeltaEventArgs e)
    {
        if (settings.OverlayLocked) return;
        settings.OverlayLeft = Left;
        settings.OverlayTop = Top;
        // DragDelta is measured in the scaled thumb's local coordinates.
        double width = settings.OverlayWidth, height = ActualHeight / settings.OverlayScale;
        double delta = (e.HorizontalChange * width + e.VerticalChange * height) / (width * width + height * height);
        settings.OverlayScale *= 1 + delta;
    }

    void ResizeOverlay(object sender, DragDeltaEventArgs e)
    {
        settings.OverlayLeft = Left;
        settings.OverlayTop = Top;
        settings.OverlayWidth += e.HorizontalChange;
    }

    void HideOverlay(object sender, RoutedEventArgs e) => settings.OverlayEnabled = false;
    void CycleMode(object sender, RoutedEventArgs e) => settings.OverlayMode = (settings.OverlayMode + 1) % 4;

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
    const int ShowKey = 0x4D01, LockKey = 0x4D02, ModeKey = 0x4D03;
    bool showRegistered, lockRegistered, modeRegistered;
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
        modeRegistered = RegisterHotKey(keySource.Handle, ModeKey, modifiers, 'M');
        OverlayKeys.Text = "Ctrl+Shift+O  Show/hide" + (showRegistered ? "" : " (unavailable)") +
            "   ·   Ctrl+Shift+L  Lock" + (lockRegistered ? "" : " (unavailable)") +
            "   ·   Ctrl+Shift+M  Layout" + (modeRegistered ? "" : " (unavailable)");
    }

    IntPtr OverlayKey(IntPtr hwnd, int msg, IntPtr id, IntPtr data, ref bool handled)
    {
        if (msg != 0x0312 || closed) return IntPtr.Zero;
        if (id == ShowKey) Preferences.OverlayEnabled = !Preferences.OverlayEnabled;
        else if (id == ModeKey && Preferences.OverlayEnabled) Preferences.OverlayMode = (Preferences.OverlayMode + 1) % 4;
        else if (id == LockKey && Preferences.OverlayEnabled) Preferences.OverlayLocked = !Preferences.OverlayLocked;
        else return IntPtr.Zero;
        handled = true;
        return IntPtr.Zero;
    }

    readonly System.Windows.Threading.DispatcherTimer gameWatch = new() { Interval = TimeSpan.FromMilliseconds(150) };
    void UpdateGameOverlay(object? sender, EventArgs e)
    {
        if (closed || !Preferences.OverlayEnabled || !Preferences.OverlayGameOnly) return;
        var game = GameWindow.Active();
        if (game == null)
        {
            if (overlay?.IsVisible == true) overlay.Hide();
            return;
        }
        if (overlay == null || sender == null) ShowOverlay();
        if (overlay != null)
        {
            bool fits = GameWindow.Fit(overlay, game.Value);
            if (!fits && overlay.IsVisible) overlay.Hide();
            else if (fits && !overlay.IsVisible) overlay.Show();
        }
    }

    void SyncOverlay()
    {
        gameWatch.Stop();
        gameWatch.Tick -= UpdateGameOverlay;
        if (!Preferences.OverlayEnabled || closed)
        {
            overlay?.Close();
            overlay = null;
            return;
        }
        overlay?.ApplyLock();
        if (Preferences.OverlayGameOnly)
        {
            gameWatch.Tick += UpdateGameOverlay;
            gameWatch.Start();
            UpdateGameOverlay(null, EventArgs.Empty);
            return;
        }
        ShowOverlay();
    }

    void ShowOverlay()
    {
        if (overlay == null)
        {
            var view = new MatchOverlay(this);
            overlay = view;
            view.Closed += (_, _) =>
            {
                overlay = null;
                if (!closed && Preferences.OverlayEnabled) Preferences.OverlayEnabled = false;
            };
        }
        if (!overlay.IsVisible) overlay.Show();
        overlay.ApplyLock();
    }

    internal void SaveOverlayPosition()
    {
        if (selfTestReport == null) SaveSettings();
    }

    void ResetOverlay(object sender, RoutedEventArgs e)
    {
        Preferences.OverlayLeft = Preferences.OverlayTop = null;
        Preferences.OverlayWidth = 454;
        Preferences.OverlayScale = 1.1;
        Preferences.OverlayFontScale = 1;
        overlay?.Place();
        SaveOverlayPosition();
    }

    void CloseOverlay()
    {
        gameWatch.Stop();
        if (keySource != null)
        {
            if (showRegistered) UnregisterHotKey(keySource.Handle, ShowKey);
            if (modeRegistered) UnregisterHotKey(keySource.Handle, ModeKey);
            if (lockRegistered) UnregisterHotKey(keySource.Handle, LockKey);
            keySource.RemoveHook(OverlayKey);
        }
        overlay?.Close();
    }

    async Task CheckOverlay(string directory, Dictionary<string, object?> report)
    {
        if (!new Settings().OverlayGameOnly || !GameWindow.IsGame("BrokenArrow") ||
            GameWindow.IsGame("BrokenArrowElo") || GameWindow.IsGame("EACLauncher") ||
            GameWindow.Clamp(new(-1920, 30, 1920, 1080), new(200, 100, 500, 250)) != new Int32Rect(-500, 100, 500, 250))
            throw new InvalidOperationException("Game-only overlay check failed.");
        report["game_window_checked"] = true;
        Preferences.OverlayGameOnly = false;
        if (new Settings().OverlayEnabled) throw new InvalidOperationException("Overlay must be opt-in.");
        Preferences.OverlayEnabled = false;
        bool handled = false;
        OverlayKey(IntPtr.Zero, 0x0312, ShowKey, IntPtr.Zero, ref handled);
        if (!handled || !Preferences.OverlayEnabled) throw new InvalidOperationException("Overlay shortcut failed.");
        Preferences.OverlayLocked = true;
        Preferences.OverlayExpanded = true;
        Preferences.OverlayMinimal = false;
        Preferences.OverlayFontScale = 1;
        Preferences.OverlayStats = false;
        Preferences.OverlayWidth = 454;
        Preferences.OverlayScale = 1;
        Preferences.OverlayOpacity = .35;
        SyncOverlay();
        var view = overlay!;
        await SettleLayout();
        view.UpdateLayout();
        if (Math.Abs(view.ActualWidth - 454) > 2)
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
        double scoreSize = view.OwnScore.FontSize;
        Preferences.OverlayFontScale = 1.25;
        await SettleLayout();
        view.UpdateLayout();
        if (view.OwnScore.FontSize <= scoreSize || Math.Abs(view.ActualWidth - 454) > 2)
            throw new InvalidOperationException("Text size changed the panel width or failed to apply.");
        Preferences.OverlayFontScale = 1;
        for (int mode = 0; mode < 4; mode++)
        {
            OverlayKey(IntPtr.Zero, 0x0312, ModeKey, IntPtr.Zero, ref handled);
            await SettleLayout();
            view.UpdateLayout();
            if (Preferences.OverlayMode != mode || view.Roster.IsVisible != (mode >= 2) ||
                view.OwnSummary.IsVisible != (mode != 0))
                throw new InvalidOperationException($"Overlay mode {mode} failed.");
            RenderVisual((FrameworkElement)view.Content, Path.Combine(directory, $"layout-{mode}.png"));
        }
        Preferences.OverlayWidth = 370;
        Preferences.OverlayFontScale = 1.45;
        await SettleLayout();
        view.UpdateLayout();
        if (Math.Abs(view.ActualWidth - 370) > 2 || view.OwnScore.ActualWidth < 120)
            throw new InvalidOperationException("Narrow overlay did not fit the large team rating.");
        RenderVisual((FrameworkElement)view.Content, Path.Combine(directory, "overlay-narrow.png"));
        Preferences.OverlayWidth = 454;
        Preferences.OverlayFontScale = 1;
        report["overlay_modes_and_font_checked"] = true;
        var savedPalette = Preferences.Palette;
        var root = (System.Windows.Controls.Grid)view.Content;
        Preferences.OverlayOpacity = 0;
        foreach (string name in new[] { "Daylight", "Cyber" })
        {
            Preferences.Palette = name;
            await SettleLayout();
            bool light = ColorScheme.Resolve(name).Light;
            var expected = light ? System.Windows.Media.Colors.White : System.Windows.Media.Colors.Black;
            if (view.Readout.Effect is not System.Windows.Media.Effects.DropShadowEffect outline ||
                view.Halo.Effect is not System.Windows.Media.Effects.DropShadowEffect halo ||
                outline.Color != expected || halo.Color != expected || view.Plate.Opacity != 0)
                throw new InvalidOperationException("Overlay contrast failed for " + name);
            root.Background = light ? System.Windows.Media.Brushes.Black : System.Windows.Media.Brushes.White;
            await SettleLayout();
            RenderVisual(root, Path.Combine(directory, $"overlay-{name}.png"));
        }
        root.Background = null;
        Preferences.Palette = "Dune";
        await SettleLayout();
        RenderVisual(root, Path.Combine(directory, "overlay-Dune.png"));
        Preferences.OverlayScale = 1.25;
        await SettleLayout();
        view.UpdateLayout();
        if (Math.Abs(view.ActualWidth - 454 * 1.25) > 2)
            throw new InvalidOperationException($"Overlay scale failed at {view.ActualWidth}.");
        Preferences.OverlayScale = 1;
        Preferences.Palette = savedPalette;
        report["overlay_contrast_checked"] = true;
        OverlayKey(IntPtr.Zero, 0x0312, LockKey, IntPtr.Zero, ref handled);
        Preferences.OverlayWidth = 480;
        Preferences.OverlayOpacity = 0;
        Preferences.OverlayExpanded = false;
        SyncOverlay();
        await SettleLayout();
        if (Math.Abs(view.ActualWidth - 480) > 2 || view.ClickThrough || view.Plate.Opacity != 0 || view.OwnRows.IsVisible)
            throw new InvalidOperationException("Overlay edit mode failed.");
        if (!view.Grip.IsVisible || !view.WidthGrip.IsVisible)
            throw new InvalidOperationException("Resize handles unavailable.");
        view.ScaleOverlay(view.Grip, new DragDeltaEventArgs(48, 20));
        await SettleLayout();
        if (view.ActualWidth <= 480 || Preferences.OverlayScale <= 1)
            throw new InvalidOperationException("Corner scaling failed.");
        report["overlay_resize_checked"] = true;
        Preferences.OverlayEnabled = false;
        SyncOverlay();
        if (view.IsVisible || overlay != null) throw new InvalidOperationException("Overlay did not close.");
        report["overlay_checked"] = true;
    }
}
