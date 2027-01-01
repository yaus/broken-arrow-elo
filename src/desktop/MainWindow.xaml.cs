using Microsoft.Win32;
using System.Collections.ObjectModel;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Input;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Shell;
using System.Windows.Threading;

namespace BrokenArrowElo;

public partial class MainWindow : Window, INotifyPropertyChanged
{
    readonly EngineClient engine = new();
    readonly EngineClient regionEngine = new();
    readonly string dataDir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "BrokenArrowElo");
    readonly DispatcherTimer iconTimer = new() { Interval = TimeSpan.FromMilliseconds(400) };
    readonly DispatcherTimer scanTimer = new() { Interval = TimeSpan.FromSeconds(3) };
    readonly DispatcherTimer clipboardTimer = new() { Interval = TimeSpan.FromMilliseconds(1500) };
    readonly string? selfTestReport;
    readonly bool liveTest;
    readonly string? testImage;
    SourceContext? current;
    PreviewWindow? preview;
    string lastRosterKey = "", lastShotSignature = "", pendingShotSignature = "";
    string? pendingImage;
    bool pendingImageAutomatic, pendingLobby;
    public GridLength ReviewSourceWidth => new(Editors.Any(row => row.Card != null) ? 200 : 88);
    public double ReviewHeight => Editors.Any(row => row.Card != null) ? 660 : 540;
    public bool LobbyMode => current?.Kind == "lobby";
    bool scanning, readingClipboard, forceClipboardNext, closed;
    uint lastClipboardSequence;
    Task<BitmapSource?>? clipboardRead;
    string lastPreviewDigest = "";
    TextBox? activeNameEditor;
    int activeEditorIndex = -1;
    bool singlePlayerLookup;
    int enemyDone, ownDone;
    string TeamProgress => $"{Locale.T("Checking profiles")}   •   {Locale.T("Enemy")} {enemyDone}/5   •   {Locale.T("Your team")} {ownDone}/5";
    bool refreshingResults;
    Rating[] refreshEnemy = [], refreshOwn = [];
    int partialUpdates;
    bool busy, showDetails;
    bool stopping, engineReady;
    string pageTitle = "Enemy overview", contextLabel = "Watching for your next match. Clipboard images open a preview first.";
    string status = "Starting the local engine…", averageLabel = "—", coverageLabel = "Waiting for players", sourceDescription = "No source loaded.";
    Rating? selectedRating;

    public event PropertyChangedEventHandler? PropertyChanged;
    void Changed([CallerMemberName] string? name = null) => PropertyChanged?.Invoke(this, new(name));
    public Settings Preferences { get; }
    public ObservableCollection<LanguageItem> Languages { get; } = [];
    public ObservableCollection<EditablePlayer> Editors { get; } = [];
    public ObservableCollection<Rating> Ratings { get; } = [];
    public ObservableCollection<Rating> OwnRatings { get; } = [];
    public bool OwnRatingsEmpty => OwnRatings.Count == 0;
    public bool Busy { get => busy; private set { busy = value; Changed(); Changed(nameof(Idle)); Changed(nameof(CanRefresh)); Changed(nameof(CanCheckTogether)); Changed(nameof(CanStop)); Changed(nameof(SearchingActive)); } }
    public bool Idle => !Busy;
    public bool CanRefresh => Idle && current != null;
    bool Stopping
    {
        get => stopping;
        set { stopping = value; Changed(nameof(CanStop)); Changed(nameof(SearchingActive)); }
    }
    public bool CanStop => engineReady && Busy && !Stopping;
    public bool SearchingActive => Busy && !Stopping;
    public bool Empty => Ratings.Count == 0;
    public bool Welcome => current == null && Empty;
    public bool HeaderCaptureVisible => !Welcome || OverviewPage.Visibility != Visibility.Visible;
    void UpdateDashboard()
    {
        Changed(nameof(Empty)); Changed(nameof(Welcome)); Changed(nameof(HeaderCaptureVisible));
        Changed(nameof(PageSubtitle));
    }
    public bool ShowDetails { get => showDetails; set { showDetails = value; Changed(); } }
    public string PageTitle { get => Locale.T(pageTitle); private set { pageTitle = value; Changed(); } }
    static string LogContext(SourceContext source) => $"{Locale.T("Match")} {source.FightId}   •   {Locale.T("Your team")}: {source.OwnTeam}   •   {Locale.T("Log time")}: {source.Timestamp}";
    public string ContextLabel { get => Locale.Summary(contextLabel); private set { contextLabel = value; Changed(); Changed(nameof(OverviewContextLabel)); Changed(nameof(PageSubtitle)); } }
    public string Status { get => Locale.T(status); private set { status = value; Changed(); } }
    TeamAverage ownAverage, enemyAverage;
    double? OwnExpected => ownAverage.ExpectedPercent(enemyAverage, ActiveBand?.EloOffset(OwnFaction) ?? 0);
    public string OwnWinEstimate => OwnExpected is double chance ? $"{chance:F1}%" : "—";
    public string EnemyWinEstimate => OwnExpected is double chance ? $"{100 - chance:F1}%" : "—";
    void NotifyGap()
    {
        Changed(nameof(WinBasis)); Changed(nameof(WinHelp));
        Changed(nameof(GapLabel));
        Changed(nameof(OwnShare)); Changed(nameof(EnemyShare));
        Changed(nameof(OwnRankedRate)); Changed(nameof(EnemyRankedRate));
        Changed(nameof(OwnWinEstimate));
        Changed(nameof(EnemyWinEstimate));
    }
    public string GapLabel => ownAverage.GapAgainst(enemyAverage);
    public string AverageLabel { get => averageLabel; private set { averageLabel = value; Changed(); } }
    public string CoverageLabel { get => Locale.Summary(coverageLabel); private set { coverageLabel = value; Changed(); } }
    bool cancelSuggested;
    public bool CancelSuggested
    {
        get => cancelSuggested;
        private set { cancelSuggested = value; Changed(); Changed(nameof(CancelExplanation)); }
    }
    public string CancelExplanation => current?.MatchState == "likely_cancelled" ? current.MatchStateReason : Locale.T("A player name is unreadable.");
    string ownAverageLabel = "—", ownCoverageLabel = "Use game log to estimate your team", ownTeamDetails = "";
    public string OwnAverageLabel { get => ownAverageLabel; private set { ownAverageLabel = value; Changed(); } }
    public string OwnCoverageLabel { get => Locale.Summary(ownCoverageLabel); private set { ownCoverageLabel = value; Changed(); } }
    public string OwnTeamDetails { get => ownTeamDetails; private set { ownTeamDetails = value; Changed(); } }
    string deserterLabel = "Deserter — · 0/5", ownDeserterLabel = "Deserter — · 0/5";
    string deserterDetails = "Ranked deserter history unavailable.", ownDeserterDetails = "Use game log to identify your team.";
    public string DeserterLabel { get => Locale.Summary(deserterLabel); private set { deserterLabel = value; Changed(); } }
    public string OwnDeserterLabel { get => Locale.Summary(ownDeserterLabel); private set { ownDeserterLabel = value; Changed(); } }
    public string DeserterDetails { get => deserterDetails; private set { deserterDetails = value; Changed(); } }
    public string OwnDeserterDetails { get => ownDeserterDetails; private set { ownDeserterDetails = value; Changed(); } }
    public string EnemyTeamTitle => TeamTitle(current?.OwnTeam == "Alpha" ? "Bravo" : current?.OwnTeam == "Bravo" ? "Alpha" : "", false);
    public string OwnTeamTitle => TeamTitle(current?.OwnTeam ?? "", true);
    public string EnemyMark => current?.OwnTeam switch { "Alpha" => "B", "Bravo" => "A", _ => "?" };
    public string OwnMark => current?.OwnTeam switch { "Alpha" => "A", "Bravo" => "B", _ => "?" };
    Brush TeamBrush(string side) => (Brush)FindResource(side switch { "A" => "Alpha", "B" => "Bravo", _ => "Muted" });
    public Brush EnemyTeamBrush => TeamBrush(EnemyMark);
    public Brush OwnTeamBrush => TeamBrush(OwnMark);
    static string TeamTitle(string team, bool own) => Locale.T(team == "Alpha" ? "TEAM A" : team == "Bravo" ? "TEAM B" : "TEAM") + " · " + Locale.T(own ? "YOUR TEAM" : "ENEMY");
    public string OverviewContextLabel => MapWinRateLabel == "" ? ContextLabel : $"{current?.MapName} · {MapWinRateLabel}   •   {ContextLabel}";
    public string PageSubtitle => SettingsPage.Visibility == Visibility.Visible
        ? Locale.T("Appearance, automatic capture and text recognition")
        : Welcome && OverviewPage.Visibility == Visibility.Visible
            ? Locale.T("Load a roster or press Ctrl+V to preview a screenshot.")
            : OverviewContextLabel;
    void UpdateMapLabels()
    {
        NotifyMapRate();
        Changed(nameof(EnemyTeamTitle)); Changed(nameof(OwnTeamTitle));
        Changed(nameof(EnemyMark)); Changed(nameof(OwnMark));
        Changed(nameof(EnemyTeamBrush)); Changed(nameof(OwnTeamBrush));
    }
    public string SourceDescription { get => Locale.T(sourceDescription); private set { sourceDescription = value; Changed(); } }
    public Rating? SelectedRating { get => selectedRating; set { selectedRating = value; Changed(); } }

    [DllImport("user32.dll")] static extern uint GetClipboardSequenceNumber();
    [DllImport("dwmapi.dll")] static extern int DwmSetWindowAttribute(IntPtr window, int attribute, ref int value, int size);

    protected override void OnSourceInitialized(EventArgs e)
    {
        base.OnSourceInitialized(e);
        var handle = new WindowInteropHelper(this).Handle;
        // Let DWM alone clip the outer corners and handle maximized edges.
        int rounded = 2, noBorder = unchecked((int)0xFFFFFFFE);
        ApplyTitleBar(this);
        if (OperatingSystem.IsWindowsVersionAtLeast(10, 0, 22000))
        {
            DwmSetWindowAttribute(handle, 33, ref rounded, sizeof(int));
            DwmSetWindowAttribute(handle, 34, ref noBorder, sizeof(int));
        }
    }

    public MainWindow(string? report, bool live, string? image = null)
    {
        selfTestReport = report; liveTest = live; testImage = image;
        lastClipboardSequence = GetClipboardSequenceNumber();
        if (report != null) ShowActivated = false;
        Directory.CreateDirectory(dataDir);
        var yamlStatus = LoadYamlThemes(report);
        Preferences = LoadSettings();
        if (report == null) Preferences.PrepareConsent(ConfirmRisk);
        engine.Offline = Preferences.Offline;
        engine.ThirdPartyApis = Preferences.ThirdPartyApis;
        engine.RecordHistory = report == null && Preferences.SaveHistory;
        if (report != null) Preferences.UiLanguage = "en";
        Locale.Apply(Preferences.UiLanguage);
        ApplyPalette();
        InitializeComponent();
        YamlStatus.Text = yamlStatus;
        LocalizeHeaders();
        // Bottom placement can already be right-aligned on pen/touch systems.
        // Define the two anchor points once, independent of Windows menu handedness.
        SchemePopup.CustomPopupPlacementCallback = (popup, button, offset) =>
        [
            new CustomPopupPlacement(new Point(button.Width - popup.Width, button.Height + offset.Y), PopupPrimaryAxis.Horizontal),
            new CustomPopupPlacement(new Point(button.Width - popup.Width, -popup.Height - offset.Y), PopupPrimaryAxis.Horizontal)
        ];
        var workArea = SystemParameters.WorkArea;
        Width = Math.Clamp(workArea.Width - 24, MinWidth, Width);
        Height = Math.Clamp(workArea.Height - 24, MinHeight, Height);
        ApplyMenu();
        DataContext = this;
        if (report != null) Preferences.WallpaperPath = "";
        LoadWallpaper();
        RefreshSimulation();
        WindowChrome.SetWindowChrome(this, new WindowChrome { CaptionHeight = 0, ResizeBorderThickness = new(6), GlassFrameThickness = new(0), CornerRadius = new(0) });
        engine.Progress += message => Dispatcher.BeginInvoke(() => { if (!closed && Busy && !Stopping) Status = message; });
        engine.PartialResults += data =>
        {
            void Update()
            {
                if (closed || !Busy || Stopping) return;
                if (singlePlayerLookup) return;
                if (data.TryGetProperty("team", out var team) && team.GetString() == "own")
                {
                    var incoming = JsonSerializer.Deserialize<Rating[]>(data.GetProperty("results"), Wire.Options) ?? [];
                    SetOwnResults(refreshingResults ? RatingMerge.Refresh(refreshOwn, incoming, true) : incoming);
                    ownDone = data.GetProperty("completed").GetInt32();
                    Status = TeamProgress;
                    return;
                }
                var enemies = JsonSerializer.Deserialize<Rating[]>(data.GetProperty("results"), Wire.Options) ?? [];
                SetResults(refreshingResults ? RatingMerge.Refresh(refreshEnemy, enemies, true) : enemies);
                partialUpdates++;
                enemyDone = data.GetProperty("completed").GetInt32();
                Status = current?.Kind == "log" && data.TryGetProperty("team", out _)
                    ? TeamProgress : $"Loading players   •   {enemyDone}/{data.GetProperty("total").GetInt32()} complete";
            }
            if (Dispatcher.CheckAccess()) Update(); else Dispatcher.BeginInvoke(Update);
        };
        for (int i = 0; i < 5; i++)
        {
            var editor = new EditablePlayer { Number = $"{i + 1:00}" };
            editor.PropertyChanged += (_, e) => { if (e.PropertyName == nameof(EditablePlayer.Name)) UpdateTeamAverage(); };
            Editors.Add(editor);
        }
        Preferences.PropertyChanged += PreferencesChanged;
        iconTimer.Tick += (_, _) => SyncDesktopIcon();
        scanTimer.Tick += async (_, _) => await ScanAsync();
        clipboardTimer.Tick += async (_, _) => { if (Preferences.WatchClipboard) await ReadClipboardAsync(false); };
        PreviewKeyDown += (_, e) =>
        {
            if (e.Key == Key.Escape && ShowDetails) { ShowDetails = false; e.Handled = true; return; }
            if (e.Key == Key.H && Keyboard.Modifiers == ModifierKeys.Control && !e.IsRepeat)
            { e.Handled = true; HistoryWindowClick(this, e); }
            if (e.Key == Key.T && Keyboard.Modifiers == ModifierKeys.Control && !e.IsRepeat)
            { e.Handled = true; AppearanceClick(this, e); }
            if (e.Key == Key.V && Keyboard.Modifiers.HasFlag(ModifierKeys.Control) && e.OriginalSource is not TextBoxBase)
            { e.Handled = true; _ = ReadClipboardAsync(true); }
        };
        SelectPage(0);
    }


    bool consentOpen;
    bool ConfirmRisk(string name)
    {
        if (consentOpen || closed) return false;
        consentOpen = true;
        try
        {
            return AskPrivacy(ConsentTitle(name), Locale.Privacy(name) + "\n\n" + Locale.Privacy("Responsibility"), null);
        }
        finally { consentOpen = false; }
    }

    Settings LoadSettings()
    {
        try
        {
            var path = Path.Combine(dataDir, "wpf-settings.json");
            if (!File.Exists(path)) path = Path.Combine(dataDir, "settings.json");
            return JsonSerializer.Deserialize<Settings>(File.ReadAllText(path), Wire.Options) ?? new();
        }
        catch { return new(); }
    }

    void SaveSettings()
    {
        try { File.WriteAllText(Path.Combine(dataDir, "wpf-settings.json"), JsonSerializer.Serialize(Preferences, Wire.Options)); }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
    }

    // DataGridColumn is outside the visual tree. Refresh its captions explicitly.
    void LocalizeHeaders()
    {
        string[] titles = ["PLAYER", "WIN RATE", "LEFT", "ELO", "LVL", "OCR LVL", "STATUS"];
        for (int i = 0; i < titles.Length; i++) PlayersTable.Columns[i].Header = Locale.T(titles[i]);
    }

    async void PreferencesChanged(object? sender, PropertyChangedEventArgs e)
    {
        if (selfTestReport == null) SaveSettings();
        if (e.PropertyName == nameof(Settings.DeserterWarningPercent))
        {
            foreach (var row in Ratings.Concat(OwnRatings))
            {
                row.WarningPercent = Preferences.DeserterWarningPercent;
                row.RefreshLabels();
            }
            RefreshSimulation();
        }
        if (e.PropertyName == nameof(Settings.WallpaperPath)) LoadWallpaper();
        if (e.PropertyName is nameof(Settings.WallpaperFit) or nameof(Settings.WallpaperOpacity)) UpdateWallpaper();
        if (e.PropertyName == nameof(Settings.OverlayLocked)) Simulation.SetLocked(Preferences.OverlayLocked);
        if (selfTestReport == null && e.PropertyName is (nameof(Settings.OverlayEnabled) or nameof(Settings.OverlayLocked) or nameof(Settings.OverlayGameOnly)))
            SyncOverlay();
        if (e.PropertyName == nameof(Settings.SaveHistory)) engine.RecordHistory = selfTestReport == null && Preferences.SaveHistory;
        if (e.PropertyName is nameof(Settings.ThirdPartyApis) or nameof(Settings.Offline))
        {
            engine.Offline = Preferences.Offline;
            engine.ThirdPartyApis = Preferences.ThirdPartyApis;
            Changed(nameof(CanCheckTogether));
            if (!Preferences.ThirdPartyApis)
            {
                mapRequest?.Cancel();
                factionRequest?.Cancel();
                mapRates.Clear();
                factionBands.Clear();
                nextMapFetch = factionExpiry = default;
                ClearHistory();
                ShowDetails = false;
                SetResults([]);
                SetOwnResults([]);
                NotifyMapRate();
                NotifyGap();
            }
            Status = "Refresh the roster to apply the new data sources.";
        }
        if (e.PropertyName == nameof(Settings.AutoDeck)) ApplyDeck(current, false);
        if (e.PropertyName == nameof(Settings.UiLanguage))
        {
            Locale.Apply(Preferences.UiLanguage);
            RefreshSimulation();
            LocalizeHeaders();
            if (current is { Kind: "log" } source)
                ContextLabel = LogContext(source);
            else if (current is { Kind: "image" })
                ContextLabel = $"{Locale.T("Screenshot")}   •   {Path.GetFileName(current.Path)}";
            foreach (var row in Ratings.Concat(OwnRatings)) row.RefreshLabels();
            Changed("");
        }
        if (e.PropertyName is nameof(Settings.Palette) or nameof(Settings.MatchIcon))
        {
            ApplyPalette();
            UpdateWallpaper();
            RefreshSimulation();
            if (selfTestReport == null)
            {
                // Wait until keyboard navigation through the gallery settles.
                iconTimer.Stop();
                iconTimer.Start();
            }
        }
        if (e.PropertyName == nameof(Settings.OcrLanguage) && current?.Kind == "image" && Idle)
            await ProcessImageAsync(current.Path);
    }

    async void WindowLoaded(object sender, RoutedEventArgs e)
    {
        if (selfTestReport == null)
        {
            iconTimer.Start();
            InitOverlayKeys();
            SyncOverlay();
        }
        try
        {
            Busy = true;
            var hello = await engine.Request("hello");
            engineReady = true; Changed(nameof(CanStop));
            foreach (var entry in hello.GetProperty("languages").EnumerateObject())
                Languages.Add(new(entry.Name, entry.Value.GetString()!));
            if (Languages.Count == 0)
            {
                OcrLanguagePicker.Visibility = OcrHint.Visibility = Visibility.Collapsed;
                OcrInstall.Visibility = Visibility.Visible;
            }
            else if (!Languages.Any(l => l.Code == Preferences.OcrLanguage)) Preferences.OcrLanguage = "auto";
            Busy = false;
            if (selfTestReport != null) { await SelfTestAsync(selfTestReport); return; }
            await ScanAsync(initial: true);
            scanTimer.Start(); clipboardTimer.Start();
            if (Environment.GetCommandLineArgs().Contains("--clipboard-preview")) await ReadClipboardAsync(true);
            if (Ratings.Count == 0 && !Busy && status == "Starting the local engine…") Status = "Ready. Load a roster or enable automatic capture in Settings.";
        }
        catch (Exception ex)
        {
            Busy = false; Status = ex.Message;
            if (selfTestReport != null)
            {
                Directory.CreateDirectory(Path.GetDirectoryName(Path.GetFullPath(selfTestReport))!);
                await File.WriteAllTextAsync(selfTestReport, JsonSerializer.Serialize(new { status = "failed", error = ex.ToString() }, Wire.Options));
                Application.Current.Shutdown(1);
            }
        }
    }

    async Task ScanAsync(bool initial = false, bool force = false)
    {
        if (scanning || Busy || Stopping || closed || activeNameEditor != null || (!force && !Preferences.WatchLogs && !Preferences.WatchNew)) return;
        scanning = true;
        try
        {
            var data = await engine.Request("scan", new { logs = force || Preferences.WatchLogs, screenshots = Preferences.WatchNew, automatic = !force });
            if (Busy || Stopping || closed || activeNameEditor != null) return;
            if (current != null && current.FightId != "" && data.TryGetProperty("match_status", out var matchStatus) &&
                matchStatus.ValueKind != JsonValueKind.Null && matchStatus.GetProperty("fight_id").GetString() == current.FightId &&
                matchStatus.GetProperty("timestamp_unix").ValueKind == JsonValueKind.Number &&
                (force || Recent(matchStatus.GetProperty("timestamp_unix").GetDouble())))
            {
                bool justEnded = current.MatchState != "ended" && matchStatus.GetProperty("state").GetString() == "ended";
                current.MatchState = matchStatus.GetProperty("state").GetString() ?? "";
                current.MatchStateReason = matchStatus.GetProperty("reason").GetString() ?? "";
                UpdateTeamAverage();
                if (justEnded && !force && current.Kind == "log" && Preferences.AutoAfterOcr &&
                    Editors.All(p => p.Enabled) && Editors.Select(p => p.Name).SequenceEqual(current.Names))
                {
                    await LookupAsync();
                    return;
                }
            }
            SourceContext? roster = data.GetProperty("roster").ValueKind == JsonValueKind.Null ? null :
                JsonSerializer.Deserialize<SourceContext>(data.GetProperty("roster"), Wire.Options);
            if (!force && roster != null && !Recent(roster.CapturedAtUnix)) roster = null;
            string key = data.GetProperty("roster_key").GetString() ?? "";
            var shot = data.GetProperty("screenshot");
            string signature = shot.ValueKind == JsonValueKind.Null ? "" : shot.GetProperty("signature").GetString()!;
            string? path = shot.ValueKind == JsonValueKind.Null ? null : shot.GetProperty("path").GetString();
            if (initial) lastShotSignature = signature;
            if ((Preferences.WatchLogs || force) && roster != null && (force || key != lastRosterKey))
            {
                lastRosterKey = key;
                ApplyContext(roster);
                if (force || Preferences.AutoAfterOcr) await LookupAsync();
                else
                {
                    SelectPage(1);
                    Status = "Enemy roster ready. Review the players or refresh ratings.";
                }
                return;
            }
            if (roster != null && current?.Kind == "log" && key == lastRosterKey)
            { current = roster; UpdateTeamAverage(); }
            if (Preferences.WatchNew && path != null && ((initial && current == null) || (Preferences.WatchNew && signature != lastShotSignature)))
            {
                if (initial || signature == pendingShotSignature)
                {
                    pendingShotSignature = ""; lastShotSignature = signature;
                    await ProcessImageAsync(path, automatic: true);
                }
                else pendingShotSignature = signature;
            }
            if (current == null && !Busy) Status = data.GetProperty("notice").GetString() ?? "Waiting for players.";
        }
        catch (Exception ex) { if (!closed) Status = ex.Message; }
        finally { scanning = false; }
    }

    void ApplyContext(SourceContext source)
    {
        if (source.Names.Length != 5) throw new InvalidDataException("The source did not contain five player slots.");
        var oldSource = current;
        ApplyDeck(source, oldSource?.Kind != "log" || source.Kind != "log" || source.FightId == "" ||
            oldSource.FightId != source.FightId || oldSource.OwnTeam != source.OwnTeam ||
            !oldSource.RowPlayerIds.SequenceEqual(source.RowPlayerIds));
        if (!SameHistory(source)) ClearHistory();
        if (oldSource?.Kind == "log" && source.Kind == "log" && source.FightId != "" && source.FightId == oldSource.FightId &&
            source.OwnTeam == oldSource.OwnTeam && source.OwnPlayerIds.SequenceEqual(oldSource.OwnPlayerIds) && source.RowPlayerIds.Length == 5 && source.RowPlayerIds.SequenceEqual(oldSource.RowPlayerIds))
        {
            current = source;
            for (int i = 0; i < 5; i++)
                if (Editors[i].Name == oldSource.Names[i]) Editors[i].Name = source.Names[i];
            ContextLabel = LogContext(source);
            SourceDescription = source.Path + "\nFive exact enemy IDs from the latest complete local roster.";
            UpdateTeamAverage(); Changed(nameof(CanRefresh)); Changed(nameof(CanCheckTogether));
            return;
        }
        current = source;
        Changed(nameof(LobbyMode));
        TeamColumn.MinWidth = LobbyMode ? 0 : 212;
        TeamColumn.Width = LobbyMode ? new GridLength(0) : new GridLength(.3, GridUnitType.Star);
        TeamSpacer.Width = new GridLength(LobbyMode ? 0 : 12);
        TeamPanel.Visibility = LobbyMode ? Visibility.Collapsed : Visibility.Visible;
        UpdateMapLabels();
        ownAverage = default; NotifyGap();
        OwnAverageLabel = "—";
        OwnCoverageLabel = source.Kind == "log" ? "Your team ratings pending" : "Use game log to estimate your team";
        OwnTeamDetails = "";
        OwnRatings.Clear(); Changed(nameof(OwnRatingsEmpty));
        (OwnDeserterLabel, OwnDeserterDetails) = DeserterStats.Team([]);
        if (source.Kind == "log") OwnDeserterDetails = "Your team ranked history pending.";
        if (source.Kind == "image")
        {
            var visible = source.OwnScreenshotElos.Where(v => v.HasValue).Select(v => v!.Value).ToArray();
            if (visible.Length > 0)
            {
                OwnAverageLabel = visible.Average().ToString("N2", System.Globalization.CultureInfo.CurrentCulture);
                OwnCoverageLabel = $"{visible.Length}/5 read from screenshot" + (visible.Length < 5 ? " · partial estimate" : "");
                OwnTeamDetails = string.Join("\n", source.OwnScreenshotElos.Select((v, i) => $"Player {i + 1}: {v?.ToString() ?? "unreadable"}"));
            }
            else OwnCoverageLabel = "Own Elo not readable in this screenshot";
        }
        Ratings.Clear(); SelectedRating = null; UpdateDashboard(); Changed(nameof(CanRefresh)); Changed(nameof(CanCheckTogether));
        AverageLabel = "—"; CoverageLabel = "Reading player ratings";
        for (int i = 0; i < 5; i++)
        {
            Editors[i].Name = source.Names[i];
            Editors[i].Level = source.Levels.ElementAtOrDefault(i)?.ToString() ?? "";
            Editors[i].Enabled = true;
            Editors[i].Card = source.Cards.Length > i ? ReadBitmap(Convert.FromBase64String(source.Cards[i])) : null;
        }
        Changed(nameof(ReviewSourceWidth)); Changed(nameof(ReviewHeight));
        ContextLabel = source.Kind == "log" ? LogContext(source) :
            $"{Locale.T("Screenshot")}   •   {Path.GetFileName(source.Path)}";
        SourceDescription = source.Path + "\n" + (source.Kind == "log" ? "Five exact enemy IDs from the latest complete local roster." :
            $"{source.Confirmed}/5 IDs confirmed against a matching roster. Edit uncertain names before lookup.");
        if (LobbyMode)
        {
            ContextLabel = "Overall ranked stats   •   Check names and optionally enter levels to resolve duplicates.";
            SourceDescription = source.Path + "\nReview the spelling against each crop. Leave unused slots empty.";
        }
        UpdateTeamAverage();
    }

    async Task LookupCoreAsync()
    {
        if (current == null) return;
        if (!Editors.Any(p => p.Enabled && (!LobbyMode || !string.IsNullOrWhiteSpace(p.Name)))) throw new InvalidOperationException("Select at least one player on the Review tab.");
        enemyDone = ownDone = 0;
        refreshEnemy = Ratings.Select(RatingMerge.Pending).ToArray();
        refreshOwn = OwnRatings.Select(RatingMerge.Pending).ToArray();
        refreshingResults = true;
        if (refreshEnemy.Length > 0) SetResults(refreshEnemy);
        if (refreshOwn.Length > 0) SetOwnResults(refreshOwn);
        var result = await engine.Request("lookup", new
        {
            both = current.Kind == "log", token = current.Token, names = Editors.Select(p => p.Name).ToArray(),
            levels = Editors.Select(p => string.IsNullOrWhiteSpace(p.Level) ? null : p.Level).ToArray(),
            enabled = Editors.Select(p => p.Enabled).ToArray()
        });
        CheckSearchStopped();
        SetResults(RatingMerge.Refresh(refreshEnemy, JsonSerializer.Deserialize<Rating[]>(result.GetProperty("results"), Wire.Options) ?? [], false));
        SelectPage(0);
        Status = $"{Ratings.Count(r => r.Elo != null)} {Locale.T("rating result(s)")}   •   {Ratings.Count(r => r.Status == "lookup_failed")} {Locale.T("failed lookup(s)")}   •   {Locale.T("Results saved")}";
        if (current.Kind == "log")
        {
            try
            {
                var own = result.TryGetProperty("own", out var combined) ? combined : await engine.Request("own_lookup", new { token = current.Token });
                CheckSearchStopped();
                SetOwnResults(RatingMerge.Refresh(refreshOwn, JsonSerializer.Deserialize<Rating[]>(own.GetProperty("results"), Wire.Options) ?? [], false));
                var all = Ratings.Concat(OwnRatings).ToArray();
                if (all.Length == 10 && all.All(r => r.MatchReportId == current.FightId && r.MatchEloAfter.HasValue))
                    Status = "Match report verified   •   Hover over Elo for before, after and change";
                else Status = $"{Locale.T("Both teams saved")}   •   {all.Count(r => r.Status == "current_elo")} {Locale.T("profile")}   •   {all.Count(r => r.Elo != null && r.Status != "current_elo")} {Locale.T("past or saved")}   •   {all.Count(r => r.Elo == null)} {Locale.T("missing")}";
            }
            catch (OperationCanceledException) { throw; }
            catch (Exception ex) { OwnCoverageLabel = "Own team lookup incomplete — retry Use game log"; Status = ex.Message; }
        }
        if (ProviderHealth.AccessDenied(Ratings.Concat(OwnRatings)))
            Status += "   •   Profile access denied (403)";
        CheckSearchStopped();
        await LoadMapRates();
        CheckSearchStopped();
        if (CrossFaction) await LoadFactionsAsync();
        CheckSearchStopped();
        if (Preferences.Offline) Status = Locale.Privacy("Offline");
    }

    void SetOwnResults(IEnumerable<Rating> rows)
    {
        var players = rows.ToArray();
        var view = (System.Windows.Data.ListCollectionView)System.Windows.Data.CollectionViewSource.GetDefaultView(OwnRatings);
        if (view.CustomSort != null) view.CustomSort = null;
        OwnRatings.Clear();
        foreach (var player in players.GroupBy(r => r.PlayerId == "" ? r.QueriedName : r.PlayerId).Select(g => g.First())) { player.WarningPercent = Preferences.DeserterWarningPercent; OwnRatings.Add(player); }
        UpdateChains();
        Changed(nameof(OwnRatingsEmpty));
        (OwnDeserterLabel, OwnDeserterDetails) = DeserterStats.Team(players);
        ownAverage = TeamAverage.Calculate(players, true);
        OwnAverageLabel = ownAverage.Display;
        OwnCoverageLabel = ownAverage.Description;
        if (ownAverage.Source != "Profile Elo" && ProviderHealth.AccessDenied(players)) OwnCoverageLabel += " · live blocked (403)";
        NotifyGap();
        OwnTeamDetails = string.Join("\n", players.Select(r => $"{r.Player}: {r.EloLabel} ({r.StatusLabel})"));
        UpdateMapLabels();
    }

    void SetResults(IEnumerable<Rating> rows)
    {
        string? previousSelection = SelectedRating?.PlayerId;
        var tableView = (System.Windows.Data.ListCollectionView)System.Windows.Data.CollectionViewSource.GetDefaultView(Ratings);
        if (tableView.CustomSort != null) tableView.CustomSort = null;
        Ratings.Clear(); foreach (var row in rows) { row.WarningPercent = Preferences.DeserterWarningPercent; Ratings.Add(row); }
        UpdateChains();
        UpdateTeamAverage();
        SelectedRating = Ratings.FirstOrDefault(r => previousSelection != null && r.PlayerId == previousSelection) ?? Ratings.FirstOrDefault();
        UpdateDashboard();
    }

    void UpdateTeamAverage()
    {
        UpdateMapLabels();
        (DeserterLabel, DeserterDetails) = DeserterStats.Team(Ratings);
        CancelSuggested = !LobbyMode && ((current != null && (current.MatchState == "likely_cancelled" || current.UnreadablePlayerIds.Length > 0 || Editors.Any(p => string.IsNullOrWhiteSpace(p.Name)))) ||
            Ratings.Any(r => r.Status == "name_unreadable"));
        enemyAverage = TeamAverage.Calculate(Ratings, false);
        AverageLabel = enemyAverage.Display;
        CoverageLabel = enemyAverage.Description;
        if (enemyAverage.Source != "Profile Elo" && ProviderHealth.AccessDenied(Ratings)) CoverageLabel += " · live blocked (403)";
        NotifyGap();
        if (CancelSuggested) CoverageLabel += current?.MatchState == "likely_cancelled" ? " · likely cancellation" : " · unreadable name";
    }

    void RemovePlayerClick(object sender, RoutedEventArgs e)
    {
        e.Handled = true;
        if (!Idle || sender is not Button { DataContext: Rating row }) return;
        CloseNameEditor();
        SetResults(Ratings.Where(item => item != row).ToArray());
        Status = $"Removed {row.Player}. Average updated. Refresh ratings to reload entries.";
    }

    int EditorIndex(Rating row)
    {
        if (current == null) return -1;
        if (row.PlayerId != "")
        {
            int byId = Array.IndexOf(current.RowPlayerIds, row.PlayerId);
            if (byId >= 0 && Editors[byId].Name == row.QueriedName) return byId;
        }
        var matches = Enumerable.Range(0, Editors.Count).Where(i => Editors[i].Name == row.QueriedName).ToArray();
        return matches.Length == 1 ? matches[0] : -1;
    }

    void BeginNameEdit(object sender, MouseButtonEventArgs e)
    {
        if (e.ClickCount != 2 || sender is not Grid grid) return;
        e.Handled = true;
        OpenNameEditor(grid);
    }

    void OpenNameEditor(Grid grid)
    {
        if (grid.DataContext is not Rating row || activeNameEditor != null) return;
        if (!Idle) { Status = "Stop or finish the current search before editing."; return; }
        int index = EditorIndex(row);
        if (index < 0) { Status = "This name has multiple possible player slots. Correct it on the Review tab."; return; }
        var editor = grid.Children.OfType<TextBox>().Single();
        grid.Children.OfType<FrameworkElement>().Single(child => child is not TextBox).Visibility = Visibility.Collapsed;
        activeNameEditor = editor; activeEditorIndex = index;
        editor.Text = editor.Name == "PlayerLevelEditor" ? Editors[index].Level : row.Player; editor.Visibility = Visibility.Visible;
        SelectedRating = row;
        editor.Focus(); editor.SelectAll();
    }

    void CloseNameEditor()
    {
        var editor = activeNameEditor;
        activeNameEditor = null; activeEditorIndex = -1;
        if (editor?.Parent is Grid grid)
        {
            editor.Visibility = Visibility.Collapsed;
            grid.Children.OfType<FrameworkElement>().Single(child => child is not TextBox).Visibility = Visibility.Visible;
        }
    }

    void NameEditorLostFocus(object sender, KeyboardFocusChangedEventArgs e)
    { if (sender == activeNameEditor) CloseNameEditor(); }

    async void NameEditorKeyDown(object sender, KeyEventArgs e)
    {
        if (sender is not TextBox editor || editor != activeNameEditor) return;
        if (e.Key == Key.Escape) { e.Handled = true; CloseNameEditor(); return; }
        if (e.Key != Key.Enter) return;
        e.Handled = true;
        string value = editor.Text.Trim();
        bool editingLevel = editor.Name == "PlayerLevelEditor";
        if (editingLevel)
        {
            if (value.Length != 0)
            {
                if (!value.All(char.IsAsciiDigit) || !int.TryParse(value, out int level) || level is < 1 or > 100)
                { Status = "Enter a level from 1 to 100, or clear the level."; return; }
                value = level.ToString();
            }
        }
        else if (value.Length == 0)
        { Status = "Enter a player name, or press Escape to cancel."; return; }

        int index = activeEditorIndex;
        var player = Editors[index];
        string oldName = player.Name, oldLevel = player.Level;
        CloseNameEditor();
        if (value == (editingLevel ? oldLevel : oldName)) return;
        var previous = Ratings.ToArray();
        var replaced = previous.Where(row => EditorIndex(row) == index).ToHashSet();
        if (editingLevel) player.Level = value;
        else player.Name = value;
        Busy = true; singlePlayerLookup = true; Status = $"Updating {player.Name}…";
        try
        {
            var result = await engine.Request("lookup", new
            {
                token = current!.Token, names = Editors.Select(p => p.Name).ToArray(),
                levels = Editors.Select(p => string.IsNullOrWhiteSpace(p.Level) ? null : p.Level).ToArray(),
                enabled = Enumerable.Range(0, 5).Select(i => i == index).ToArray()
            });
            CheckSearchStopped();
            var updated = JsonSerializer.Deserialize<Rating[]>(result.GetProperty("results"), Wire.Options) ?? [];
            if (updated.Length == 0 || updated.All(r => r.Status == "lookup_failed"))
                throw new IOException("The lookup failed. Previous results were kept; double-click to retry.");
            var merged = new List<Rating>();
            bool inserted = false;
            foreach (var row in previous)
                if (!replaced.Contains(row)) merged.Add(row);
                else if (!inserted) { merged.AddRange(updated); inserted = true; }
            if (!inserted) merged.AddRange(updated);
            SetResults(merged); SelectedRating = updated[0];
            Status = editingLevel ? $"Updated the level for {player.Name}." : $"Updated {player.Name}. Other player results kept.";
        }
        catch (Exception ex)
        {
            player.Name = oldName;
            player.Level = oldLevel;
            if (!closed) Status = ex.Message;
        }
        finally { singlePlayerLookup = false; await FinishBusyAsync(); }
    }

    async Task LookupAsync()
    {
        if (!Idle || current == null) return;
        Busy = true;
        try { await LookupCoreAsync(); }
        catch (Exception ex) { if (!closed) Status = ex.Message; }
        finally { await FinishBusyAsync(); }
    }

    static bool Recent(double? timestamp, double? now = null) => timestamp.HasValue &&
        Math.Abs((now ?? DateTimeOffset.UtcNow.ToUnixTimeMilliseconds() / 1000d) - timestamp.Value) <= 300;

    void DownloadOcrClick(object sender, RoutedEventArgs e) =>
        OpenSite(this, "https://github.com/yaus/broken-arrow-match-intel/releases/download/v3.3.15/BrokenArrow-OCR-win-x64.zip");

    async Task ProcessImageAsync(string path, bool automatic = false, bool lobby = false)
    {
        if (engineReady && Languages.Count == 0)
        {
            if (!automatic) Status = Locale.T("Settings") + " → " + Locale.Privacy("OcrPack");
            return;
        }
        if (Busy) { pendingLobby = lobby; pendingImage = path; pendingImageAutomatic = automatic; Status = "Approved image queued until the current operation finishes."; return; }
        Busy = true; Status = "Enhancing image and reading player names…";
        try
        {
            var data = await engine.Request("image", new { path, language = Preferences.OcrLanguage, automatic, lobby });
            CheckSearchStopped();
            ApplyContext(JsonSerializer.Deserialize<SourceContext>(data, Wire.Options)!);
            if (lobby) { SelectPage(1); Status = "Review lobby names, add levels if known, then choose Look up players. Blank rows are skipped."; }
            else if (Preferences.AutoAfterOcr) await LookupCoreAsync();
            else { SelectPage(1); Status = "Names ready. Review Edit players, then look up the players."; }
        }
        catch (Exception ex) { if (!closed) Status = ex.Message; }
        finally { await FinishBusyAsync(); }
    }

    async Task FinishBusyAsync()
    {
        refreshingResults = false; refreshEnemy = []; refreshOwn = [];
        Busy = false;
        if (Stopping) { Stopping = false; Status = "Stopped. Completed results kept."; }
        if (pendingImage != null && !closed)
        {
            var next = pendingImage; pendingImage = null;
            await ProcessImageAsync(next, pendingImageAutomatic, pendingLobby);
        }
    }

    void CheckSearchStopped()
    {
        if (Stopping || closed) throw new OperationCanceledException("Search stopped. Completed results were kept.");
    }

    async void StopSearchClick(object sender, RoutedEventArgs e)
    {
        mapRequest?.Cancel();
        if (!CanStop) return;
        Stopping = true; pendingImage = null;
        Status = "Stopping search… waiting for any in-flight web request. Completed results will be kept.";
        try { await engine.Control("stop"); }
        catch (Exception ex) { Status = "Could not stop search: " + ex.Message; Stopping = false; }
    }

    static BitmapSource ReadBitmap(byte[] bytes)
    {
        using var stream = new MemoryStream(bytes);
        var image = new BitmapImage(); image.BeginInit(); image.CacheOption = BitmapCacheOption.OnLoad;
        image.StreamSource = stream; image.EndInit(); image.Freeze(); return image;
    }

    static byte[] EncodeBitmap(BitmapSource image)
    {
        var encoder = new PngBitmapEncoder(); encoder.Frames.Add(BitmapFrame.Create(image));
        using var stream = new MemoryStream(); encoder.Save(stream); return stream.ToArray();
    }

    async Task ReadClipboardAsync(bool force)
    {
        if (readingClipboard) { forceClipboardNext |= force; return; }
        readingClipboard = true;
        try
        {
            uint sequence = GetClipboardSequenceNumber();
            if (!force && sequence == lastClipboardSequence) return;
            if (clipboardRead == null) clipboardRead = ClipboardImages.ReadAsync();
            var image = await clipboardRead.WaitAsync(TimeSpan.FromSeconds(3));
            clipboardRead = null;
            if (closed) return;
            if (image == null)
            { lastClipboardSequence = sequence; if (force) Status = "The clipboard has no image. Copy an image and try again."; return; }
            if (image.PixelWidth < 64 || image.PixelHeight < 64 || (long)image.PixelWidth * image.PixelHeight > 40_000_000)
            { if (force) Status = "Preview supports images from 64 × 64 up to 40 megapixels."; return; }
            var bytes = await Task.Run(() => EncodeBitmap(image));
            string digest = Convert.ToHexString(SHA256.HashData(bytes));
            if (!force && digest == lastPreviewDigest && preview is { IsLoaded: true })
            { lastClipboardSequence = sequence; return; }
            if (preview is { IsLoaded: true }) preview.SetImage(image, DateTime.Now);
            else
            {
                PreviewWindow? dialog = null;
                dialog = new PreviewWindow(this, image, DateTime.Now,
                    (selected, time) => SaveSelection(selected, time, dialog!.IsLobby)) { ShowActivated = force };
                preview = dialog;
                preview.Closed += (_, _) => preview = null;
                preview.Show();
            }
            if (force) { preview.Activate(); preview.Focus(); }
            lastClipboardSequence = sequence;
            lastPreviewDigest = digest;
            Status = "Clipboard image ready. Review the preview, then choose Process image.";
            var targetPreview = preview;
            _ = targetPreview.AutoTrimAsync(() => DetectPlayerAreaAsync(bytes));
        }
        catch (TimeoutException) { if (!closed) Status = "Clipboard is busy. Retrying when the image becomes available…"; }
        catch (Exception ex)
        { clipboardRead = null; if (!closed) Status = "Clipboard unavailable: " + ex.Message + " Try Use clipboard image again."; }
        finally
        {
            readingClipboard = false;
            if (forceClipboardNext && !closed) { forceClipboardNext = false; await ReadClipboardAsync(true); }
        }
    }

    async Task<Int32Rect?> DetectPlayerAreaAsync(byte[] bytes)
    {
        var result = await regionEngine.Request("regions", new { imageBase64 = Convert.ToBase64String(bytes) });
        var selection = result.GetProperty("selection");
        return selection.ValueKind == JsonValueKind.Null ? null : new Int32Rect(
            selection.GetProperty("x").GetInt32(), selection.GetProperty("y").GetInt32(),
            selection.GetProperty("width").GetInt32(), selection.GetProperty("height").GetInt32());
    }

    void ApplyTitleBar(Window window)
    {
        var handle = new WindowInteropHelper(window).Handle;
        if (handle == IntPtr.Zero) return;
        int dark = ColorScheme.Resolve(Preferences.Palette).Light ? 0 : 1;
        DwmSetWindowAttribute(handle, 20, ref dark, sizeof(int));
    }

    void SyncDesktopIcon()
    {
        iconTimer.Stop();
        if (selfTestReport == null) DesktopIcon.Sync(Preferences.MatchIcon ? ColorScheme.Resolve(Preferences.Palette) : ColorScheme.Universal);
    }

    void ApplyPalette()
    {
        ColorScheme.Resolve(Preferences.Palette).Apply(Preferences.MatchIcon);
        Changed(nameof(EnemyTeamBrush)); Changed(nameof(OwnTeamBrush));
        foreach (Window window in Application.Current.Windows) ApplyTitleBar(window);
    }

    void AppearanceClick(object sender, RoutedEventArgs e)
    {
        SchemePopup.IsOpen = !SchemePopup.IsOpen;
    }

    void SchemePopupOpened(object sender, EventArgs e)
    {
        QuickPicker.UpdateLayout();
        FocusSelectedScheme(QuickPicker);
    }

    static void FocusSelectedScheme(ListBox picker)
    {
        if (picker.ItemContainerGenerator.ContainerFromIndex(picker.SelectedIndex) is ListBoxItem item)
            item.Focus();
    }

    void SchemeKeyDown(object sender, KeyEventArgs e)
    {
        if (e.Key == Key.Escape || (e.Key == Key.Enter && QuickPicker.IsKeyboardFocusWithin))
        {
            SchemePopup.IsOpen = false;
            AppearanceButton.Focus();
            e.Handled = true;
        }
    }

    void GalleryClick(object sender, RoutedEventArgs e)
    {
        SchemePopup.IsOpen = false;
        SelectPage(2);
        SettingsPage.ScrollToTop();
        SettingsPage.UpdateLayout();
        FocusSelectedScheme(PalettePicker);
    }

    void SelectPage(int page)
    {
        OverviewPage.Visibility = page == 0 ? Visibility.Visible : Visibility.Collapsed;
        EditPage.Visibility = page == 1 ? Visibility.Visible : Visibility.Collapsed;
        SettingsPage.Visibility = page == 2 ? Visibility.Visible : Visibility.Collapsed;
        PageTitle = page switch { 1 => LobbyMode ? "Review lobby names" : "Review players", 2 => "Settings", _ => LobbyMode ? "Lobby win rates" : "Match dashboard" };
        Changed(nameof(PageSubtitle)); Changed(nameof(HeaderCaptureVisible));
        Button[] buttons = [OverviewNav, EditNav, SettingsNav];
        for (int i = 0; i < buttons.Length; i++)
            buttons[i].Tag = i == page ? "Selected" : null;
    }

    void PlayersViewportSizeChanged(object sender, SizeChangedEventArgs e)
    {
        // Border.CornerRadius does not clip its children. Keep headers, rows and
        // scrollbars inside the table's rounded inner edge at every window size.
        PlayersViewport.Clip = new RectangleGeometry(new Rect(e.NewSize), 11, 11);
        PlayersTable.RowHeight = Math.Clamp(Math.Floor((e.NewSize.Height - PlayersTable.ColumnHeaderHeight - 1) / 5), 48, 92);
        OwnPlayersList.Height = PlayersTable.RowHeight * 5;
        OwnPlayersList.VerticalAlignment = VerticalAlignment.Top;
    }

    void ToggleMenu(object sender, RoutedEventArgs e)
    {
        Preferences.CompactMenu = !Preferences.CompactMenu;
        ApplyMenu();
    }

    void ApplyMenu()
    {
        bool small = Preferences.CompactMenu;
        foreach (var caption in new FrameworkElement[] { BrandText, OverviewCaption, EditCaption, SettingsCaption })
            caption.Visibility = small ? Visibility.Collapsed : Visibility.Visible;
        foreach (var nav in new[] { OverviewNav, EditNav, SettingsNav })
        {
            nav.Padding = new Thickness(small ? 8 : 14, 0, small ? 8 : 14, 0);
            nav.Height = 57;
            nav.HorizontalContentAlignment = HorizontalAlignment.Center;
        }
        var label = small ? "Expand menu" : "Collapse menu";
        MenuToggle.ToolTip = label;
        System.Windows.Automation.AutomationProperties.SetName(MenuToggle, label);
    }

    void OverviewClick(object sender, RoutedEventArgs e) => SelectPage(0);
    void EditClick(object sender, RoutedEventArgs e) => SelectPage(1);
    public string VersionLink => $"v{typeof(MainWindow).Assembly.GetName().Version!.ToString(3)} · {Locale.T("History")}";
    public string HistoryTitle => VersionHistory.Visibility == Visibility.Visible ? Locale.T("Hide version history") : Locale.T("Show version history");
    void VersionClick(object sender, RoutedEventArgs e)
    {
        SelectPage(2);
        VersionHistory.Visibility = Visibility.Visible;
        SettingsPage.UpdateLayout();
        SettingsPage.ScrollToVerticalOffset(HistoryCard.TranslatePoint(new Point(), SettingsPage).Y + SettingsPage.VerticalOffset);
        Changed(nameof(HistoryTitle));
    }
    void HistoryClick(object sender, RoutedEventArgs e)
    {
        VersionHistory.Visibility = VersionHistory.Visibility == Visibility.Visible ? Visibility.Collapsed : Visibility.Visible;
        Changed(nameof(HistoryTitle));
    }
    void SettingsClick(object sender, RoutedEventArgs e)
    {
        SelectPage(2);
        SettingsPage.ScrollToTop();
    }
    async void SaveSelection(BitmapSource selected, DateTime time, bool lobby)
    {
        try
        {
            var encoded = await Task.Run(() => EncodeBitmap(selected));
            string key = Convert.ToHexString(SHA256.HashData(encoded))[..12];
            string directory = Path.Combine(dataDir, "captures");
            Directory.CreateDirectory(directory);
            string path = Path.Combine(directory, $"{time:yyyyMMddHHmmss}_{(lobby ? "lobby" : "clipboard")}_{key}.png");
            await File.WriteAllBytesAsync(path, encoded);
            await ProcessImageAsync(path, lobby: lobby);
        }
        catch (Exception ex) { if (!closed) Status = ex.Message; }
    }

    void LobbyFileClick(object sender, RoutedEventArgs e)
    {
        var file = new OpenFileDialog { Title = Locale.T("Lobby screenshot"), Filter = "Screenshots|*.png;*.jpg;*.jpeg;*.bmp;*.webp|All files|*.*" };
        if (file.ShowDialog(this) != true) return;
        try
        {
            var image = ReadBitmap(File.ReadAllBytes(file.FileName));
            new PreviewWindow(this, image, DateTime.Now, (selected, time) => SaveSelection(selected, time, true), true).ShowDialog();
        }
        catch (Exception ex) { Status = ex.Message; }
    }
    async void ClipboardClick(object sender, RoutedEventArgs e) => await ReadClipboardAsync(true);
    async void LookupEditedClick(object sender, RoutedEventArgs e) => await LookupAsync();
    async void UseGameLogClick(object sender, RoutedEventArgs e)
    {
        if (!Idle || closed) return;
        Busy = true;
        Status = "Reading the latest game log roster…";
        try
        {
            // An explicit log request can load an older match and never falls
            // back to OCR or changes the automatic watching preferences.
            var data = await engine.Request("scan", new { logs = true, screenshots = false, automatic = false });
            CheckSearchStopped();
            if (closed) return;
            if (data.GetProperty("roster").ValueKind == JsonValueKind.Null)
            {
                Status = "No complete enemy roster found in the game log. Join a match, then try again.";
                return;
            }
            var roster = JsonSerializer.Deserialize<SourceContext>(data.GetProperty("roster"), Wire.Options)!;
            ApplyContext(roster);
            lastRosterKey = data.GetProperty("roster_key").GetString() ?? "";
            if (Preferences.AutoAfterOcr) { await LookupCoreAsync(); return; }
            SelectPage(1);
            Status = "Enemy roster ready. Review the players or refresh ratings.";
        }
        catch (Exception ex) { if (!closed) Status = ex.Message; }
        finally { await FinishBusyAsync(); }
    }
    async void RefreshClick(object sender, RoutedEventArgs e)
    { if (current == null || current.Kind == "log") await ScanAsync(force: true); else await LookupAsync(); }
    async void OpenImageClick(object sender, RoutedEventArgs e)
    {
        var dialog = new OpenFileDialog { Title = Locale.T("Choose a game screenshot"), Filter = "Images|*.png;*.jpg;*.jpeg;*.bmp;*.webp|All files|*.*" };
        if (dialog.ShowDialog(this) == true) await ProcessImageAsync(dialog.FileName);
    }
    async void LatestImageClick(object sender, RoutedEventArgs e)
    {
        if (!Idle) return;
        Busy = true;
        string? path = null;
        try
        {
            var data = await engine.Request("scan", new { logs = false });
            CheckSearchStopped();
            var shot = data.GetProperty("screenshot");
            if (shot.ValueKind != JsonValueKind.Null)
            { path = shot.GetProperty("path").GetString(); lastShotSignature = shot.GetProperty("signature").GetString()!; }
            else Status = "No Steam screenshot found. Capture one with F12 or use a clipboard image.";
        }
        catch (Exception ex) { Status = ex.Message; }
        finally { await FinishBusyAsync(); }
        if (path != null) await ProcessImageAsync(path);
    }
    void OpenPath(string path)
    {
        if (Preferences.Offline && Uri.TryCreate(path, UriKind.Absolute, out var uri) && !uri.IsFile)
        { Status = Locale.Privacy("Offline"); return; }
        try { Process.Start(new ProcessStartInfo(path) { UseShellExecute = true }); }
        catch (Exception ex) { Status = ex.Message; }
    }
    void ApiSettingsClick(object sender, RoutedEventArgs e)
    {
        SelectPage(2);
        SettingsPage.UpdateLayout();
        ApiPanel.BringIntoView();
    }

    void MapStatsClick(object sender, RoutedEventArgs e) => OpenPath("https://battlegroup.website/en/meta/");
    void Born2BattleClick(object sender, RoutedEventArgs e)
    {
        const string tracker = "https://born2battle.net/en/broken-arrow/tracker/";
        var id = SelectedRating?.PlayerId;
        if (!string.IsNullOrEmpty(id) && id.All(char.IsAsciiDigit))
        {
            OpenPath(tracker + "player/" + id + "/");
            return;
        }
        Status = "Search by nickname on Born2Battle to look up a player without a game ID.";
        OpenPath(tracker);
    }

    void ProfileClick(object sender, RoutedEventArgs e)
    {
        if (!Preferences.ThirdPartyApis) return;
        if (activeNameEditor != null) { e.Handled = true; return; }
        if (SelectedRating != null && Uri.TryCreate(SelectedRating.ProfileUrl, UriKind.Absolute, out var uri) && uri.Scheme == "https") OpenPath(uri.AbsoluteUri);
    }
    void ViewSourceClick(object sender, RoutedEventArgs e)
    {
        if (current?.Kind == "log") { OpenPath(current.Path); return; }
        if (string.IsNullOrEmpty(current?.AnalysisPreview))
        {
            Status = "Analyze a screenshot to view its OCR regions.";
            return;
        }
        try
        {
            var previewImage = new Image { Source = ReadBitmap(File.ReadAllBytes(current.AnalysisPreview)), Stretch = Stretch.Uniform };
            var panel = new DockPanel { Margin = new Thickness(12) };
            var legend = new StackPanel { Orientation = Orientation.Horizontal, Margin = new Thickness(3, 3, 3, 14) };
            void Key(string name, string hex)
            {
                // These swatches match the outlines already embedded in the analysis PNG.
                var chip = new Border { Width = 14, Height = 14, CornerRadius = new CornerRadius(3),
                    Background = new SolidColorBrush((Color)ColorConverter.ConvertFromString(hex)), BorderThickness = new Thickness(1) };
                chip.SetResourceReference(Border.BorderBrushProperty, "ControlStroke");
                legend.Children.Add(chip);
                legend.Children.Add(new TextBlock { Text = name, Margin = new Thickness(7, 0, 24, 0) });
            }
            Key("Names", LobbyMode ? "#41F2E0" : "#57EAFF");
            if (!LobbyMode)
            {
                Key("Levels", "#FFD45D");
                Key("Your team’s Elo", "#72F3A0");
            }
            DockPanel.SetDock(legend, Dock.Top);
            panel.Children.Add(legend);
            panel.Children.Add(previewImage);
            var window = new Window { Owner = this, Title = Locale.T("Screenshot analysis"), Width = 1100, Height = 750,
                WindowStartupLocation = WindowStartupLocation.CenterOwner, Content = panel };
            window.SetResourceReference(IconProperty, "WindowIcon");
            window.SetResourceReference(BackgroundProperty, "Base");
            window.SetResourceReference(ForegroundProperty, "Ink");
            window.SourceInitialized += (_, _) => ApplyTitleBar(window);
            window.Show();
        }
        catch (IOException ex) { Status = "Could not open the analysis preview. " + ex.Message; }
    }
    void EnhancedClick(object sender, RoutedEventArgs e)
    {
        if (current != null && Directory.Exists(current.EnhancedFolder)) OpenPath(current.EnhancedFolder);
        else Status = "No enhanced strips for a game-log roster.";
    }
    void ResultsFolderClick(object sender, RoutedEventArgs e)
    { string path = Path.Combine(dataDir, "results"); Directory.CreateDirectory(path); OpenPath(path); }
    void DragWindowBackground(object sender, MouseButtonEventArgs e)
    {
        if (e.LeftButton != MouseButtonState.Pressed || e.OriginalSource is not DependencyObject source) return;
        // Template children (for example a button's text or border) must count
        // as part of their control. Inspect the whole ancestry before dragging.
        for (DependencyObject? element = source; element != null && element != this;)
        {
            if (element is Control || element is System.Windows.Documents.Hyperlink) return;
            element = element is ContentElement content
                ? ContentOperations.GetParent(content) ?? (content as FrameworkContentElement)?.Parent
                : element is Visual || element is System.Windows.Media.Media3D.Visual3D
                    ? VisualTreeHelper.GetParent(element)
                    : LogicalTreeHelper.GetParent(element);
        }
        e.Handled = true;
        if (e.ClickCount == 2) MaximizeClick(sender, e);
        else DragMove();
    }
    void MinimizeClick(object sender, RoutedEventArgs e) => WindowState = WindowState.Minimized;
    void MaximizeClick(object sender, RoutedEventArgs e) => WindowState = WindowState == WindowState.Maximized ? WindowState.Normal : WindowState.Maximized;
    void CloseClick(object sender, RoutedEventArgs e) => Close();
    void WindowClosing(object? sender, CancelEventArgs e)
    {
        closed = true;
        CloseOverlay();
        mapRequest?.Cancel(); scanTimer.Stop(); clipboardTimer.Stop(); preview?.Close();
        if (selfTestReport == null) SaveSettings();
        if (iconTimer.IsEnabled) SyncDesktopIcon();
        engine.Dispose(); regionEngine.Dispose();
    }

    async Task SelfTestAsync(string path)
    {
        var report = new Dictionary<string, object?> { ["ui"] = "C# WPF", ["live"] = liveTest };
        string directory = Path.GetDirectoryName(Path.GetFullPath(path))!;
        Directory.CreateDirectory(directory);
        Status = "Ready";
        await Dispatcher.InvokeAsync(() => { }, DispatcherPriority.Render);
        UpdateLayout();
        if (!WelcomePage.IsVisible || MatchPage.IsVisible || OpenLobby.IsVisible)
            throw new InvalidOperationException("The start screen displayed duplicate controls.");
        RenderContent(Path.Combine(directory, "welcome.png"));
        var start = (Width, Height, Preferences.Palette);
        Width = MinWidth; Height = MinHeight; Preferences.Palette = "Paper";
        await SettleLayout();
        RenderContent(Path.Combine(directory, "welcome-compact.png"));
        (Width, Height, Preferences.Palette) = start;
        await SettleLayout();
        await engine.Control("pause");
        var pausedRequest = engine.Request("hello");
        await Task.Delay(150);
        if (pausedRequest.IsCompleted) throw new InvalidOperationException("Paused search work was not held.");
        await engine.Control("resume");
        await pausedRequest.WaitAsync(TimeSpan.FromSeconds(5));
        await engine.Control("pause");
        var cancelledRequest = engine.Request("hello");
        await Task.Delay(150);
        await engine.Control("stop");
        bool cancelled = false;
        try { await cancelledRequest.WaitAsync(TimeSpan.FromSeconds(5)); }
        catch (OperationCanceledException) { cancelled = true; }
        if (!cancelled) throw new InvalidOperationException("Stopping a paused operation did not cancel it.");
        await engine.Request("hello");
        report["pause_resume_stop_and_worker_reuse_checked"] = true;
        var deserterRows = JsonSerializer.Deserialize<Rating[]>("""
            [{"player_id":"1","match_type":"local roster ID","ranked_games":10,"ranked_leaves":1},
             {"player_id":"2","match_confidence":99,"ranked_games":90,"ranked_leaves":0},
             {"player_id":"2","match_confidence":99,"ranked_games":90,"ranked_leaves":0},
             {"player_id":"3","match_type":"exact","ranked_games":10,"ranked_leaves":10},
             {"player_id":"4","match_type":"local roster ID","ranked_games":10},
             {"player_id":"5","match_type":"local roster ID","ranked_games":10,"ranked_leaves":11}]
            """, Wire.Options)!;
        var deserterSummary = DeserterStats.Team(deserterRows);
        if (!deserterSummary.Label.Contains("1.0%") || !deserterSummary.Label.Contains("2/5") ||
            !deserterSummary.Details.Contains("1/100") || DeserterStats.Team([]).Label.Contains("0.0%"))
            throw new InvalidOperationException("Deserter rates did not exclude unknown/ambiguous histories or pool and deduplicate counts correctly.");
        SetResults(deserterRows); SetOwnResults(deserterRows);
        if (DeserterLabel != OwnDeserterLabel || !OwnDeserterLabel.Contains("1.0%"))
            throw new InvalidOperationException("Both team deserter summaries did not update.");
        SetResults([]);
        report["both_team_deserter_weighting_coverage_and_wire_checked"] = true;
        if (new Rating { RankedGames = 100, RankedLeaves = 5 }.HighDeserterRate ||
            !new Rating { RankedGames = 100, RankedLeaves = 6 }.HighDeserterRate ||
            !new Rating { RankedGames = 999, RankedLeaves = 50 }.HighDeserterRate ||
            new Rating { RankedGames = 100 }.HighDeserterRate ||
            new Rating { RankedGames = 0, RankedLeaves = 1 }.HighDeserterRate)
            throw new InvalidOperationException("Player name warning must apply only to valid deserter rates strictly above 5%.");
        var originalWarning = Preferences.DeserterWarningPercent;
        var warningSample = new Rating { RankedGames=100, RankedLeaves=8 };
        SetResults([warningSample]);
        Preferences.DeserterWarningPercent = 8;
        if (warningSample.HighDeserterRate || WarningSlider.Value != 8)
            throw new InvalidOperationException("Warning threshold equality failed.");
        Preferences.DeserterWarningPercent = 7;
        if (!warningSample.HighDeserterRate || !warningSample.NameDetails.Contains("7%") ||
            JsonSerializer.Deserialize<Settings>(JsonSerializer.Serialize(Preferences, Wire.Options), Wire.Options)!.DeserterWarningPercent != 7)
            throw new InvalidOperationException("Warning refresh or persistence failed.");
        SetResults([]);
        Preferences.DeserterWarningPercent = originalWarning;
        report["deserter_name_warning_threshold_checked"] = true;
        if (Environment.GetCommandLineArgs().Contains("--check-clipboard"))
        {
            var clipboardImage = await ClipboardImages.ReadAsync().WaitAsync(TimeSpan.FromSeconds(10));
            if (clipboardImage == null) throw new InvalidOperationException("The clipboard image reader returned no image.");
            if (EncodeBitmap(clipboardImage).Length == 0) throw new InvalidOperationException("Clipboard image could not be encoded.");
            report["actual_clipboard_read_checked"] = true;
            report["clipboard_width"] = clipboardImage.PixelWidth;
            report["clipboard_height"] = clipboardImage.PixelHeight;
            Int32Rect? approvedArea = null;
            var autoPreview = new PreviewWindow(this, clipboardImage, DateTime.Now,
                (selected, _) => approvedArea = new Int32Rect(0, 0, selected.PixelWidth, selected.PixelHeight)) { ShowActivated = false };
            autoPreview.Show();
            await autoPreview.AutoTrimAsync(() => DetectPlayerAreaAsync(EncodeBitmap(clipboardImage)));
            var selectedArea = autoPreview.Selection;
            if (selectedArea == null) throw new InvalidOperationException($"Player area was not automatically selected ({clipboardImage.PixelWidth}x{clipboardImage.PixelHeight}): " + autoPreview.TrimStatus);
            if (autoPreview.PreviewPixelSize != new Size(selectedArea.Value.Width, selectedArea.Value.Height))
                throw new InvalidOperationException("The preview did not display the cropped image.");
            autoPreview.RestoreOriginal();
            if (autoPreview.PreviewPixelSize != new Size(clipboardImage.PixelWidth, clipboardImage.PixelHeight))
                throw new InvalidOperationException("Use whole image did not restore the original image.");
            await autoPreview.AutoTrimAsync(() => Task.FromResult(selectedArea));
            autoPreview.Approve();
            if (approvedArea?.Width != selectedArea.Value.Width || approvedArea?.Height != selectedArea.Value.Height)
                throw new InvalidOperationException("Preview processing did not pass the automatically cropped image.");
            report["automatic_trim_preview_and_processing_checked"] = true;
            report["cropped_preview_and_restore_checked"] = true;
            report["automatic_trim_area"] = selectedArea;
        }
        double now = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds() / 1000d;
        if (!Recent(now - 300, now) || Recent(now - 300.001, now) || Recent(null, now) || Recent(now + 301, now))
            throw new InvalidOperationException("The automatic timestamp freshness boundary is incorrect.");
        report["freshness_boundary_checked"] = true;
        var automaticScan = await engine.Request("scan", new { automatic = true });
        if (automaticScan.GetProperty("roster").ValueKind != JsonValueKind.Null)
        {
            var automaticRoster = JsonSerializer.Deserialize<SourceContext>(automaticScan.GetProperty("roster"), Wire.Options)!;
            if (!Recent(automaticRoster.CapturedAtUnix)) throw new InvalidOperationException("A stale roster passed the automatic source filter.");
        }
        report["automatic_timestamp_filter_checked"] = true;
        var scan = await engine.Request("scan");
        if (scan.GetProperty("roster").ValueKind != JsonValueKind.Null)
            ApplyContext(JsonSerializer.Deserialize<SourceContext>(scan.GetProperty("roster"), Wire.Options)!);
        if (testImage != null)
        {
            var imageContext = await engine.Request("image", new { path = testImage, language = "auto" });
            ApplyContext(JsonSerializer.Deserialize<SourceContext>(imageContext, Wire.Options)!);
            report["ocr_names"] = current!.Names;
            report["ocr_levels"] = current.Levels;
            report["ocr_preview_cards"] = current.Cards.Length;
            if (current.Cards.Length != 5) throw new InvalidOperationException("Image recognition did not provide five preview cards.");
        }
        if (liveTest)
        {
            if (current == null) throw new InvalidOperationException("No complete log roster for the live check.");
            await LookupAsync();
            if (Ratings.Count != 5 || Ratings.Any(r => r.Status == "lookup_failed")) throw new InvalidOperationException("Live rating check failed.");
        }
        else
        {
            string[] names = testImage != null && current != null ? current.Names : ["★彡玩家彡★", "Viking", "Игрок・玩家", "𝔸ce ♛", "RexFury"];
            current ??= new SourceContext { Names = names };
            if (Environment.GetEnvironmentVariable("BROKEN_ARROW_MAP_TEST_FILE") is string mapFixture)
            {
                var parsed = MapSides.Parse(File.ReadAllText(mapFixture));
                if (parsed.Count == 0) throw new InvalidOperationException("No valid map rows.");
                report["map_fixture_count"] = parsed.Count;
            }
            mapRates = MapSides.Parse("""[{"map":"Airport","sides":[{"side":"Bravo","wr":51.5},{"side":"Alpha","wr":46.4},{"side":"Neutral","wr":2.0}]},{"map":"Incomplete","sides":[{"side":"Bravo","wr":51.5}]}]""");
            if (mapRates.Count != 1 || !mapRates.ContainsKey("AIRPORT")) throw new InvalidOperationException("Invalid map data accepted.");
            current.MapName = "Airport"; current.OwnTeam = "Alpha";
            SetResults(names.Select((name, i) => new Rating { MatchedName = name, QueriedName = name, PlayerId = (100 + i).ToString(),
                RetrievedAt = DateTimeOffset.UtcNow.ToString("O"), Elo = 1900 + i * 100, TrackerLevel = 40 + i * 10, MatchType = "local roster ID", Status = "current_elo", LevelMatch = "not checked",
                RankedTotal = 100 + i * 50, RankedWins = 55 + i * 28, RankedGames = 100 + i * 50, RankedLeaves = i == 4 ? 18 : i + 1 }));
            SetOwnResults(Ratings);
            if (!EnemyTeamTitle.StartsWith("TEAM B") || !OwnTeamTitle.StartsWith("TEAM A") || !MapWinRateLabel.Contains($"TEAM A {46.4:0.0}% · TEAM B {51.5:0.0}% · Neutral {2.0:0.0}%"))
                throw new InvalidOperationException("Team A/B identity or map win-rate label is incorrect.");
            current.OwnTeam = "Bravo"; UpdateMapLabels();
            if (!EnemyTeamTitle.StartsWith("TEAM A") || !OwnTeamTitle.StartsWith("TEAM B"))
                throw new InvalidOperationException("Team A/B labels did not follow the local team's side.");
            current.OwnTeam = "Alpha"; UpdateMapLabels();
            current.MapName = "Unknown";
            if (MapWinRateLabel != "Map win rates unavailable") throw new InvalidOperationException("Previous map rate leaked.");
            current.MapName = "Airport";
            report["team_alpha_bravo_identity_and_map_rate_checked"] = true;
            if (new Rating { MapWins = 20, MapLosses = 10, MapHistorySample = 30 }.HasRankedWins)
                throw new InvalidOperationException("Map history was presented as a ranked win rate.");
            ContextLabel = "Design verification   •   Unicode player names   •   Five confirmed IDs";
        }
        SelectPage(0);
        Status = "All five player rows are ready. Clipboard images open a preview before processing.";
        await Dispatcher.InvokeAsync(() => { }, DispatcherPriority.Render);
        UpdateLayout();

        current ??= new SourceContext { Names = Ratings.Select(r => r.QueriedName).ToArray() };
        string previousMatchState = current.MatchState, previousMatchReason = current.MatchStateReason;
        current.MatchState = ""; current.MatchStateReason = "";
        for (int i = 0; i < Math.Min(Editors.Count, Ratings.Count); i++) Editors[i].Name = Ratings[i].QueriedName;
        var savedRows = Ratings.ToArray();
        string savedAverage = AverageLabel;
        SetResults(savedRows.Select(r => new Rating { QueriedName = r.QueriedName, MatchedName = r.MatchedName,
            PlayerId = r.PlayerId, MatchType = r.MatchType, Elo = r.Elo, Status = "historical_fallback" }));
        if (AverageLabel != savedAverage || !CoverageLabel.Contains("Past match Elo"))
            throw new InvalidOperationException("Historical fallback ratings were not explained in the average bar.");
        SetResults(savedRows);
        report["historical_provider_fallback_explained"] = true;
        var savedOwnRows = OwnRatings.ToArray();
        var refreshUpdates = new[] {
            new Rating { PlayerId = savedRows[0].PlayerId, Elo = 2500, Status = "current_elo", MatchType = "local roster ID" },
            new Rating { PlayerId = savedRows[1].PlayerId, Status = "lookup_failed", Note = "Network unavailable" }
        };
        var stale = new Rating { Status = "current_elo", Elo = 2000, RetrievedAt = DateTimeOffset.UtcNow.AddHours(-25).ToString("O") };
        if (RatingMerge.Pending(stale).Elo != null || stale.Elo != 2000)
            throw new InvalidOperationException("Expired profile retained or source mutated.");
        stale.Status = "saved_elo";
        foreach (var stamp in new[] { stale.RetrievedAt, "", "bad", DateTimeOffset.UtcNow.AddHours(1).ToString("O") })
        {
            stale.RetrievedAt = stamp;
            if (RatingMerge.Refresh([], [stale], false)[0].Elo != null)
                throw new InvalidOperationException("Invalid saved timestamp accepted.");
        }
        report["saved_expiry_checked"] = true;
        var partialMerge = RatingMerge.Refresh(savedRows, refreshUpdates, true);
        if (partialMerge.Count(r => r.Status == "current_elo") != 1)
            throw new InvalidOperationException("Pending profiles counted as refreshed.");
        var partialAverage = TeamAverage.Calculate(partialMerge, false);
        if (partialAverage.Mean != 2500 || partialAverage.Excluded != 4 || !partialAverage.Description.Contains("4 older excluded"))
            throw new InvalidOperationException("Partial coverage did not explain excluded profiles.");
        report["partial_coverage_checked"] = true;
        report["saved_preview_checked"] = true;
        var finalMerge = RatingMerge.Refresh(savedRows, refreshUpdates, false);
        if (partialMerge.Length != 5 || finalMerge.Length != 2 || finalMerge[0].Elo != 2500 ||
            finalMerge[1].Elo != savedRows[1].Elo || finalMerge[1].Status != "saved_elo" ||
            savedRows[1].Status != "current_elo" || finalMerge[1].WinrateWins != null ||
            !finalMerge[1].StatusHint.Contains("refresh failed", StringComparison.OrdinalIgnoreCase))
            throw new InvalidOperationException("Refresh did not retain pending/completed results with honest saved-state labels.");
        var wrongId = RatingMerge.Refresh(savedRows,
            [new Rating { PlayerId = "different", QueriedName = savedRows[0].QueriedName, Status = "lookup_failed" }], false);
        if (wrongId[0].Elo != null) throw new InvalidOperationException("A refresh merged different player IDs based on name alone.");
        SetResults(finalMerge.Where(r => r.Status == "saved_elo"));
        if (AverageLabel == "—" || !CoverageLabel.Contains("Saved Elo"))
            throw new InvalidOperationException("Saved ratings were mislabeled as current profile averages.");
        SetResults(savedRows);
        var priorContext = current;
        string priorContextLabel = ContextLabel, priorSourceDescription = SourceDescription;
        var priorNames = Editors.Select(p => p.Name).ToArray();
        var priorLevels = Editors.Select(p => p.Level).ToArray();
        bool savedAutoDeck = Preferences.AutoDeck;
        Preferences.AutoDeck = true;
        var refreshContext = new SourceContext { Kind = "log", FightId = "refresh-test", OwnTeam = "Alpha",
            BattleDeck = "RU_Test", DeckFaction = "RUS",
            Names = savedRows.Select(r => r.QueriedName).ToArray(), RowPlayerIds = savedRows.Select(r => r.PlayerId).ToArray() };
        ApplyContext(refreshContext); SetResults(savedRows); SetOwnResults(savedOwnRows);
        if (OwnFaction != "RUS" || EnemyFaction != "" || OwnFactionCaption != "From deck")
            throw new InvalidOperationException("Deck inference failed.");
        Preferences.AutoDeck = false;
        if (OwnFaction != "") throw new InvalidOperationException("Disabled deck inference still applied.");
        Preferences.AutoDeck = true;
        OwnFaction = "USA";
        Editors[0].Name = "Manual correction";
        ApplyContext(JsonSerializer.Deserialize<SourceContext>(JsonSerializer.Serialize(refreshContext, Wire.Options), Wire.Options)!);
        if (OwnFaction != "USA" || Ratings.Count != 5 || OwnRatings.Count != 5 || Editors[0].Name != "Manual correction")
            throw new InvalidOperationException("Reloading the same roster discarded results or manual name corrections.");
        var nextContext = JsonSerializer.Deserialize<SourceContext>(JsonSerializer.Serialize(refreshContext, Wire.Options), Wire.Options)!;
        nextContext.FightId = "different-match";
        nextContext.DeckFaction = nextContext.BattleDeck = "";
        ApplyContext(nextContext);
        if (OwnFaction != "" || EnemyFaction != "") throw new InvalidOperationException("Stale faction.");
        Preferences.AutoDeck = savedAutoDeck;
        report["deck_inference_checked"] = true;
        if (Ratings.Count != 0 || OwnRatings.Count != 0) throw new InvalidOperationException("Results leaked into a different match.");
        current = priorContext;
        ContextLabel = priorContextLabel; SourceDescription = priorSourceDescription;
        for (int i = 0; i < 5; i++) { Editors[i].Name = priorNames[i]; Editors[i].Level = priorLevels[i]; }
        SetResults(savedRows); SetOwnResults(savedOwnRows);
        report["refresh_merge_saved_labels_and_match_isolation_checked"] = true;
        report["profile_match_saved_rating_explanations_checked"] = savedRows[0].StatusLabel == "Profile Elo" && finalMerge[1].StatusLabel == "Saved Elo";
        var deniedRows = savedRows.Select(r => new Rating { QueriedName = r.QueriedName, MatchedName = r.MatchedName,
            PlayerId = r.PlayerId, MatchType = "local roster ID", Elo = r.Elo, Status = "historical_fallback",
            Note = "Current Elo unavailable: battlegroup.website: HTTP 403 for /players/search" }).ToArray();
        SetResults(deniedRows); SetOwnResults(deniedRows);
        if (AverageLabel != savedAverage || OwnAverageLabel != savedAverage || GapLabel != "Even" || !CoverageLabel.Contains("Past match Elo") ||
            !CoverageLabel.Contains("403") || !OwnCoverageLabel.Contains("403") ||
            !DeserterDetails.Contains("403") || !OwnDeserterDetails.Contains("403") ||
            !deniedRows[0].DeserterDetails.Contains("403"))
            throw new InvalidOperationException("Provider access denial was hidden or historical ratings were presented as current.");
        await Dispatcher.InvokeAsync(() => { }, DispatcherPriority.Render); UpdateLayout();
        RenderContent(Path.Combine(directory, "provider-denied.png"));
        SetResults(deniedRows.Take(4).Append(deniedRows[0]));
        if (GapLabel != "" || !CoverageLabel.Contains("4/5 partial")) throw new InvalidOperationException("Duplicate counted in gap.");
        SetResults(savedRows);
        if (GapLabel != "") throw new InvalidOperationException("Compared profile and historical teams.");
        SetResults(deniedRows);
        deniedRows[0].Elo += 50;
        SetOwnResults(deniedRows);
        if (GapLabel != "+10.00") throw new InvalidOperationException("Incorrect team gap.");
        deniedRows[0].Elo -= 50;
        SetOwnResults(deniedRows);
        report["team_gap_checked"] = true;
        var baseline = new TeamAverage(1800, 5, "Profile Elo", 0);
        if (baseline.ExpectedPercent(baseline) != 50 ||
            (baseline with { Mean = 1900 }).ExpectedPercent(baseline) != 64 ||
            (baseline with { Mean = 1700 }).ExpectedPercent(baseline) != 36 ||
            (baseline with { Count = 4 }).ExpectedPercent(baseline) != null ||
            (baseline with { Source = "Past match Elo" }).ExpectedPercent(baseline) != null ||
            (baseline with { Mean = double.NaN }).ExpectedPercent(baseline) != null)
            throw new InvalidOperationException("Elo win estimate calculation failed.");
        report["elo_win_estimates_checked"] = true;
        factionBands = [new(0, 10000, 55, 45)];
        OwnFaction = "USA";
        if (ActiveBand != null) throw new InvalidOperationException("Unknown faction changed estimate.");
        EnemyFaction = "RUS";
        if (OwnExpected != 55) throw new InvalidOperationException("Faction direction error.");
        OwnFaction = "RUS";
        if (OwnExpected != 50) throw new InvalidOperationException("Mirror matchup changed estimate.");
        EnemyFaction = "USA";
        if (OwnExpected != 45) throw new InvalidOperationException("Faction reversal error.");
        OwnFaction = EnemyFaction = "";
        factionBands.Clear();
        report["faction_estimates_checked"] = true;
        SetResults(savedRows.Take(1).Concat(deniedRows.Skip(1)));
        if (AverageLabel != savedRows[0].Elo!.Value.ToString("N2", System.Globalization.CultureInfo.CurrentCulture))
            throw new InvalidOperationException("Historical and current ratings were mixed in the current team average.");
        SetResults(savedRows); SetOwnResults(savedOwnRows);
        report["provider_denial_and_historical_averages_explained"] = true;
        var alternateRows = savedRows.Select(r => new Rating { QueriedName = r.QueriedName, MatchedName = r.MatchedName,
            PlayerId = r.PlayerId, MatchType = "local roster ID", Elo = r.Elo, Status = "current_elo", Provider = "BattleGroup" }).ToArray();
        SetResults(alternateRows); SetOwnResults(alternateRows);
        if (AverageLabel != savedAverage || OwnAverageLabel != savedAverage ||
            !DeserterDetails.Contains("BattleGroup") || !OwnDeserterDetails.Contains("BattleGroup") ||
            !alternateRows[0].DeserterDetails.Contains("no ranked leave counts"))
            throw new InvalidOperationException("Alternate API ratings or missing deserter counts were not presented correctly.");
        SetResults(savedRows); SetOwnResults(savedOwnRows);
        report["alternate_api_rating_and_missing_leave_counts_checked"] = true;
        current.MatchState = "likely_cancelled"; current.MatchStateReason = "Match ended after 115 seconds with initial points.";
        UpdateTeamAverage();
        if (!CancelSuggested || AverageLabel != savedAverage || !CoverageLabel.Contains("likely cancellation"))
            throw new InvalidOperationException("An early match end did not display Elo plus the cancellation indication.");
        current.MatchState = ""; current.MatchStateReason = "";
        UpdateTeamAverage();
        report["early_match_end_cancel_display_checked"] = true;
        var previousUnreadableIds = current.UnreadablePlayerIds;
        current.UnreadablePlayerIds = ["900002"];
        UpdateTeamAverage();
        if (!CancelSuggested || AverageLabel != savedAverage)
            throw new InvalidOperationException("A missing teammate name did not show CANCEL alongside Elo.");
        current.UnreadablePlayerIds = [];
        UpdateTeamAverage();
        report["missing_teammate_name_cancel_checked"] = true;
        var estimatedRow = new Rating { QueriedName = savedRows[4].QueriedName, MatchedName = savedRows[4].MatchedName,
            PlayerId = savedRows[4].PlayerId, MatchType = "exact", MatchConfidence = 99,
            Elo = savedRows[4].Elo, Status = "current_elo", LevelMatch = "match" };
        SetResults(savedRows.Take(4).Append(estimatedRow));
        if (AverageLabel != savedAverage || !CoverageLabel.Contains("estimated") || !estimatedRow.Identity.Contains("99%"))
            throw new InvalidOperationException("Name-and-level estimated matches were not displayed and averaged correctly.");
        SetResults(savedRows);
        report["estimated_name_and_level_match_display_checked"] = true;
        var removedRow = savedRows[4];
        RemovePlayerClick(new Button { DataContext = removedRow }, new RoutedEventArgs(Button.ClickEvent));
        var remainingValues = savedRows.Take(4).Where(r => r.Status == "current_elo" && r.Elo != null)
            .GroupBy(r => r.PlayerId).Select(g => g.First().Elo!.Value).ToArray();
        string remainingAverage = remainingValues.Length == 0 ? "—" : remainingValues.Average().ToString("N2", System.Globalization.CultureInfo.CurrentCulture);
        if (Ratings.Count != 4 || Ratings.Contains(removedRow) || AverageLabel != remainingAverage)
            throw new InvalidOperationException("Removing a player entry did not update the table and average.");
        SetResults(savedRows);
        report["remove_entry_and_average_checked"] = true;
        string savedName = Editors[0].Name;
        Editors[0].Name = "  ";
        if (!CancelSuggested || AverageLabel != savedAverage)
            throw new InvalidOperationException("Unreadable source name did not retain Elo alongside CANCEL.");
        Editors[0].Name = savedName;
        SetResults(savedRows.Take(4).Append(new Rating { Status = "name_unreadable" }));
        if (!CancelSuggested || AverageLabel is "CANCEL" or "—") throw new InvalidOperationException("Unreadable lookup result did not show Elo alongside CANCEL.");
        await Dispatcher.InvokeAsync(() => { }, DispatcherPriority.Render); UpdateLayout();
        RenderContent(Path.Combine(directory, "cancel.png"));
        SetResults(savedRows);
        if (CancelSuggested || AverageLabel != savedAverage)
            throw new InvalidOperationException("Correcting an unreadable name did not clear CANCEL and retain the average.");
        report["unreadable_name_cancel_and_recovery_checked"] = true;
        await Dispatcher.InvokeAsync(() => { }, DispatcherPriority.Render); UpdateLayout();
        Grid? FindEditorGrid(DependencyObject parent, string editorName)
        {
            if (parent is Grid candidate && candidate.Children.OfType<TextBox>().Any(t => t.Name == editorName)) return candidate;
            for (int i = 0; i < VisualTreeHelper.GetChildrenCount(parent); i++)
                if (FindEditorGrid(VisualTreeHelper.GetChild(parent, i), editorName) is Grid found) return found;
            return null;
        }
        var nameGrid = FindEditorGrid(PlayersTable, "PlayerNameEditor") ?? throw new InvalidOperationException("Inline player editor is missing.");
        OpenNameEditor(nameGrid);
        if (activeNameEditor == null) throw new InvalidOperationException("Could not open the inline player editor: " + Status);
        string originalName = Editors[activeEditorIndex].Name;
        NameEditorKeyDown(activeNameEditor, new KeyEventArgs(Keyboard.PrimaryDevice, PresentationSource.FromVisual(this), Environment.TickCount, Key.Escape) { RoutedEvent = Keyboard.PreviewKeyDownEvent });
        if (activeNameEditor != null || !Editors.Any(p => p.Name == originalName)) throw new InvalidOperationException("Cancelling the inline name editor changed player data.");
        report["inline_name_edit_and_cancel_checked"] = true;
        OpenNameEditor(FindEditorGrid(PlayersTable, "PlayerLevelEditor") ??
            throw new InvalidOperationException("Inline detected level editor is missing."));
        var levelEditor = activeNameEditor ?? throw new InvalidOperationException("Could not edit the detected level.");
        string originalLevel = Editors[activeEditorIndex].Level;
        levelEditor.Text = "101";
        NameEditorKeyDown(levelEditor, new KeyEventArgs(Keyboard.PrimaryDevice, PresentationSource.FromVisual(this), Environment.TickCount, Key.Enter) { RoutedEvent = Keyboard.PreviewKeyDownEvent });
        if (activeNameEditor != levelEditor || Editors[activeEditorIndex].Level != originalLevel)
            throw new InvalidOperationException("An invalid level correction was accepted.");
        CloseNameEditor();
        report["inline_detected_level_validation_checked"] = true;
        Status = "Results ready. Double-click a player name or OCR level to correct it.";
        foreach (var sample in new[] { ("short", "Expand menu"), ("details", Ratings[0].Details) })
        {
            var tip = new ToolTip { Content = sample.Item2, PlacementTarget = MenuToggle };
            try
            {
                tip.IsOpen = true;
                await Dispatcher.InvokeAsync(() => { }, DispatcherPriority.Render);
                tip.UpdateLayout();
                if (tip.Template.FindName("TipText", tip) is not TextBlock label || label.Text != sample.Item2 ||
                    label.Foreground != FindResource("Ink") || tip.Background != FindResource("Panel") || tip.ActualWidth > 421)
                    throw new InvalidOperationException("Tooltip text or contrast check failed.");
                RenderVisual(tip, Path.Combine(directory, $"tooltip-{sample.Item1}.png"));
            }
            finally { tip.IsOpen = false; }
        }
        report["tooltip_contrast_checked"] = true;
        RenderContent(Path.Combine(directory, "overview.png"));
        var originalSource = current;
        var originalRows = Ratings.ToArray();
        var originalOwn = OwnRatings.ToArray();
        current = new SourceContext { Kind = "log", FightId = "chains", OwnPlayerIds=["6","7","8","9","10"], RowPlayerIds = ["1","2","3","4","5"] };
        historyKey = HistoryKey(current);
        history = JsonSerializer.Deserialize<JsonElement>("""{"own":{"links":[{"ids":["6","8","10"],"score":78,"count":9}]},"links":[{"ids":["1","3","4"],"score":85,"count":25},{"ids":["2","5"],"score":72,"count":7}]}""");
        SetOwnResults(current.OwnPlayerIds.Select(id => new Rating { PlayerId=id, MatchedName="Ally " + id, MatchType="local roster ID", Status="current_elo", Elo=1810 }));
        SetResults(current.RowPlayerIds.Select(id => new Rating { PlayerId=id, MatchedName="Player " + id, MatchType="local roster ID", Status="current_elo", Elo=1800 }));
        await SettleLayout();
        if (ownChains.Count != 1 || OwnChainCanvas.Children.Count != 2 || OwnRatings[2].QueueScore != 78 ||
            !OwnPlayersList.Items.Cast<Rating>().Select(r=>r.PlayerId).SequenceEqual(new[]{"6","8","10","7","9"}) ||
            !OwnRatings.Select(r=>r.PlayerId).SequenceEqual(current.OwnPlayerIds))
            throw new InvalidOperationException("Own team chain or slot order failed.");
        var groupSource = new SourceContext { OwnTeam="Alpha", FightId="1234", OwnPlayerIds=current.OwnPlayerIds, RowPlayerIds=current.RowPlayerIds,
            OwnNames=OwnRatings.Select(r=>r.Player).ToArray(), Names=Ratings.Select(r=>r.Player).ToArray() };
        object DemoSide(string[] ids) => new { total=5, failed=Array.Empty<string>(), coverage=ids.ToDictionary(id=>id,_=>5),
            links=new[]{new { ids=ids.Take(2), count=4, score=80 }}, groups=Array.Empty<object>(),
            pairs=new[]{new { ids=ids.Take(2), games=new[]{"101","102","103","104"}, opposed=0 }} };
        var demo = JsonSerializer.SerializeToElement(new { own=DemoSide(current.OwnPlayerIds), total=0, links=Array.Empty<object>(),
            failed=current.RowPlayerIds, coverage=current.RowPlayerIds.ToDictionary(id=>id,_=>0), groups=Array.Empty<object>(), pairs=Array.Empty<object>() });
        var beforeLoad=TogetherWindow(null,groupSource);
        beforeLoad.ShowActivated=false;
        beforeLoad.Show();
        await SettleLayout();
        RenderVisual((FrameworkElement)beforeLoad.Content,Path.Combine(directory,"before-batrace.png"));
        beforeLoad.Close();
        var teamWindow = TogetherWindow(demo, groupSource);
        teamWindow.ShowActivated=false;
        teamWindow.Show();
        await SettleLayout();
        var sidePanel = (StackPanel)((ScrollViewer)teamWindow.Content).Content;
        var teamTabs = (WrapPanel)sidePanel.Children[1];
        if (sidePanel.Children.Count != 3 || sidePanel.Children[0] is not TextBlock) throw new InvalidOperationException("Unexpected history controls.");
        report["local_history_only"]=true;
        RenderVisual((FrameworkElement)teamWindow.Content, Path.Combine(directory, "own-together.png"));
        var sideBody=(StackPanel)sidePanel.Children[2];
        var ownContent=sideBody.Children[0];
        ((Button)teamTabs.Children[1]).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        if (sideBody.Children[0]==ownContent) throw new InvalidOperationException("Team report did not switch.");
        ((Button)teamTabs.Children[0]).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        if (((StackPanel)sideBody.Children[0]).Children.Count!=((StackPanel)ownContent).Children.Count)
            throw new InvalidOperationException("Could not return to own matches.");
        teamWindow.Close();
        var priorHistory=history;
        history=JsonSerializer.SerializeToElement(new { links=Array.Empty<object>(), own=new { local=true, skipped=1, total=1,
            links=new[]{new { ids=current.OwnPlayerIds, count=1, score=(int?)null }} } });
        UpdateChains();
        await SettleLayout();
        if (OwnChainCanvas.Children.Count!=4 || OwnRatings.Any(r=>r.QueueScore!=null))
            throw new InvalidOperationException("Local five-player chain failed.");
        RenderContent(Path.Combine(directory,"local-stack.png"));
        history=priorHistory;
        UpdateChains();
        await SettleLayout();
        report["local_stack_checked"]=true;
        report["own_queue_chains_checked"] = true;
        if (chains.Count != 2 || ChainCanvas.Children.Count != 3 || Ratings[2].QueueScore != 85)
            throw new InvalidOperationException("Group chains did not span the correct rows.");
        if (!PlayersTable.Items.Cast<Rating>().Select(r => r.PlayerId).SequenceEqual(new[]{"1","3","4","2","5"}) ||
            !Ratings.Select(r => r.PlayerId).SequenceEqual(current.RowPlayerIds))
            throw new InvalidOperationException("Groups are separated or source slots were reordered.");
        report["adjacent_queue_groups_checked"] = true;
        RenderContent(Path.Combine(directory, "queue-chains.png"));
        RenderContent(Path.Combine(directory, "elo-estimate.png"));
        if (Environment.GetEnvironmentVariable("BROKEN_ARROW_FACTION_FILE") is string factionFile)
        {
            factionBands = FactionBand.Parse(File.ReadAllText(factionFile));
            OwnFaction = "USA"; EnemyFaction = "RUS";
            await SettleLayout();
            if (ActiveBand == null) throw new InvalidOperationException("No matching live Elo bracket.");
            report["faction_brackets"] = factionBands.Count;
            RenderContent(Path.Combine(directory, "faction-estimate.png"));
            OwnFaction = EnemyFaction = "";
            factionBands.Clear();
        }
        SetResults(Ratings.Skip(1).ToArray());
        await SettleLayout();
        if (chains.Count != 1 || ChainCanvas.Children.Count != 1 || Ratings[2].QueueScore != null)
            throw new InvalidOperationException("Chain survived removal of its partner.");
        ClearHistory();
        current = originalSource;
        SetOwnResults(originalOwn);
        SetResults(originalRows);
        report["queue_chains_checked"] = true;
        if (Environment.GetEnvironmentVariable("BROKEN_ARROW_PAIR_TEST_FILE") is string fixture)
        {
            using var json = JsonDocument.Parse(File.ReadAllText(fixture));
            var comparison = TogetherWindow(json.RootElement.GetProperty("result"),
                json.RootElement.GetProperty("source").Deserialize<SourceContext>(Wire.Options)!);
            comparison.ShowActivated = false;
            comparison.Show();
            await SettleLayout();
            RenderVisual((FrameworkElement)comparison.Content, Path.Combine(directory, "played-together.png"));
            comparison.Close();
        }
        SelectPage(2); await Dispatcher.InvokeAsync(() => { }, DispatcherPriority.Render); UpdateLayout();
        if (Math.Abs(LocaleCaption.TranslatePoint(new Point(0, LocaleCaption.ActualHeight / 2), LocalePicker).Y - LocalePicker.ActualHeight / 2) > 1)
            throw new InvalidOperationException("Interface language label is off center.");
        RenderContent(Path.Combine(directory, "settings.png"));
        VersionClick(this, new RoutedEventArgs());
        UpdateLayout();
        if (!VersionHistory.IsVisible || !VersionLink.StartsWith("v3.3.15") || !OwnRatings.Any(r => r.TeammateRating != "—"))
            throw new InvalidOperationException("Version history or teammate ratings unavailable.");
        RenderContent(Path.Combine(directory, "version-history.png"));
        HistoryClick(this, new RoutedEventArgs());
        report["history_and_teammates"] = VersionHistory.Visibility == Visibility.Collapsed;
        SelectPage(1); await Dispatcher.InvokeAsync(() => { }, DispatcherPriority.Render); UpdateLayout();
        RenderContent(Path.Combine(directory, "edit-players.png"));
        var drawing = new DrawingVisual();
        using (var dc = drawing.RenderOpen())
        {
            dc.DrawRectangle(new SolidColorBrush(Color.FromRgb(20, 38, 53)), null, new Rect(0, 0, 1600, 900));
            dc.DrawRectangle(new SolidColorBrush(Color.FromRgb(94, 227, 194)), null, new Rect(100, 50, 1280, 720));
            dc.DrawRectangle(new SolidColorBrush(Color.FromRgb(25, 49, 64)), null, new Rect(110, 60, 1260, 700));
            var text = new FormattedText("CLIPBOARD PREVIEW", System.Globalization.CultureInfo.InvariantCulture,
                FlowDirection.LeftToRight, new Typeface("Segoe UI"), 48, Brushes.White, 1);
            dc.DrawText(text, new Point(190, 150));
        }
        var image = new RenderTargetBitmap(1600, 900, 96, 96, PixelFormats.Pbgra32); image.Render(drawing); image.Freeze();
        bool approved = false;
        var previewTest = new PreviewWindow(this, image, DateTime.Now, (selected, _) =>
        {
            if (selected.PixelWidth != 1280 || selected.PixelHeight != 720) throw new InvalidOperationException("Clipboard selection lost source pixels.");
            approved = true;
        }) { ShowActivated = false };
        previewTest.Show(); previewTest.SetSelection(new Int32Rect(100, 50, 1280, 720));
        await Dispatcher.InvokeAsync(() => { }, DispatcherPriority.Render); previewTest.UpdateLayout();
        RenderVisual((FrameworkElement)previewTest.Content, Path.Combine(directory, "clipboard-preview.png"));
        if (approved) throw new InvalidOperationException("Clipboard capture was processed before approval.");
        previewTest.Approve();
        if (!approved) throw new InvalidOperationException("Clipboard approval did not pass the selected image.");
        SelectPage(0); Width = 980; Height = 680;
        await Dispatcher.InvokeAsync(() => { }, DispatcherPriority.Render); UpdateLayout();
        await Dispatcher.InvokeAsync(() => { }, DispatcherPriority.ApplicationIdle); UpdateLayout();
        void CheckFiveVisibleRows()
        {
            ScrollViewer? FindTableScroll(DependencyObject parent)
            {
                if (parent is ScrollViewer viewer) return viewer;
                for (int j = 0; j < VisualTreeHelper.GetChildrenCount(parent); j++)
                    if (FindTableScroll(VisualTreeHelper.GetChild(parent, j)) is { } found) return found;
                return null;
            }
            var tableScroll = FindTableScroll(PlayersTable);
            if (tableScroll?.ComputedHorizontalScrollBarVisibility == Visibility.Visible ||
                tableScroll?.ComputedVerticalScrollBarVisibility == Visibility.Visible)
                throw new InvalidOperationException("The split enemy table requires scrolling at minimum window size.");
            for (int i = 0; i < 5; i++)
            {
                if (PlayersTable.ItemContainerGenerator.ContainerFromIndex(i) is not DataGridRow row)
                    throw new InvalidOperationException($"Player {i + 1} requires scrolling at minimum window size.");
                var bounds = row.TransformToAncestor(PlayersViewport).TransformBounds(new Rect(row.RenderSize));
                if (bounds.Top < 35 || bounds.Bottom > PlayersViewport.ActualHeight + .5)
                    throw new InvalidOperationException($"Player {i + 1} is clipped at minimum window size.");
            }
            var tableBounds = PlayersViewport.TransformToAncestor(this).TransformBounds(new Rect(PlayersViewport.RenderSize));
            if (tableBounds.Bottom > ActualHeight - 45)
                throw new InvalidOperationException("The player table extends below the window status bar.");
        }
        CheckFiveVisibleRows();
        ShowDetails = true; UpdateLayout(); CheckFiveVisibleRows(); ShowDetails = false;
        report["five_players_visible_without_scrolling_at_minimum_size"] = true;
        if (!liveTest)
        {
            if (OwnRatings.Count != 5) throw new InvalidOperationException("Own-team panel did not retain five teammates.");
            for (int i = 0; i < 5; i++)
            {
                if (OwnPlayersList.ItemContainerGenerator.ContainerFromIndex(i) is not FrameworkElement teammate)
                    throw new InvalidOperationException("Own-team player row was not rendered.");
                var bounds = teammate.TransformToAncestor(OwnPlayersViewport).TransformBounds(new Rect(teammate.RenderSize));
                if (bounds.Top < 35 || bounds.Bottom > OwnPlayersViewport.ActualHeight + .5)
                    throw new InvalidOperationException("Own-team panel clipped a teammate at minimum size.");
            }
            report["five_teammates_and_deserter_rates_visible_in_split_panel"] = true;
        }
        report["compact_player_row_height"] = PlayersTable.RowHeight;
        report["compact_enemy_columns"] = PlayersTable.Columns.Where(c => c.Visibility == Visibility.Visible).Select(c => new { header = c.Header, width = c.ActualWidth }).ToArray();
        await CheckAppearance(directory, report, CheckFiveVisibleRows, image);
        await CheckOverlay(directory, report);
        await CheckLocalHistory(directory, report);
        RenderContent(Path.Combine(directory, "compact.png"));
        var originalMenu = Preferences.CompactMenu;
        Preferences.CompactMenu = false; ApplyMenu(); UpdateLayout();
        double beforeWidth = OverviewNav.ActualWidth;
        ToggleMenu(this, new RoutedEventArgs()); UpdateLayout();
        if (OverviewNav.ActualWidth >= beforeWidth || !MenuLogo.IsVisible ||
            !JsonSerializer.Deserialize<Settings>(JsonSerializer.Serialize(Preferences, Wire.Options), Wire.Options)!.CompactMenu)
            throw new InvalidOperationException("Compact navigation failed.");
        RenderContent(Path.Combine(directory, "collapsed.png"));
        var menuItems = new[] { OverviewNav, EditNav, SettingsNav };
        for (int i = 0; i < menuItems.Length; i++)
        {
            SelectPage(i);
            var nav = menuItems[i];
            nav.Focus();
            UpdateLayout();
            var glyph = (TextBlock)((StackPanel)nav.Content).Children[0];
            Point origin = glyph.TranslatePoint(new Point(), nav);
            if (origin.X < 5 || origin.Y < 5 || origin.X + glyph.ActualWidth > nav.ActualWidth - 5 ||
                origin.Y + glyph.ActualHeight > nav.ActualHeight - 5)
                throw new InvalidOperationException("Collapsed navigation icon lacks clearance.");
        }
        SelectPage(0);
        report["compact_icon_clearance"] = true;
        ToggleMenu(this, new RoutedEventArgs()); UpdateLayout();
        if (OverviewNav.ActualWidth != beforeWidth || !MenuLogo.IsVisible) throw new InvalidOperationException("Menu did not expand.");
        Point[]? baselineIcons = null;
        for (int i = 0; i < menuItems.Length; i++)
        {
            SelectPage(i);
            menuItems[i].Focus();
            UpdateLayout();
            var positions = menuItems.Select(nav => ((StackPanel)nav.Content).Children[0]
                .TranslatePoint(new Point(), MenuPanel)).ToArray();
            baselineIcons ??= positions;
            if (positions.Any(pos => pos.Y != positions[0].Y) || !positions.SequenceEqual(baselineIcons))
                throw new InvalidOperationException("Expanded navigation icons shifted.");
        }
        SelectPage(0); OverviewNav.Focus(); UpdateLayout();
        RenderContent(Path.Combine(directory, "expanded-menu.png"));
        report["expanded_alignment_checked"] = true;
        Preferences.CompactMenu = originalMenu; ApplyMenu();
        report["menu_checked"] = true;
        foreach (var caption in new[] { MinimizeCaption, MaximizeCaption, CloseCaption })
            if (caption.ActualWidth != 46 || caption.ActualHeight != 32 || caption.FontSize != 10)
                throw new InvalidOperationException("Caption button sizing mismatch.");
        report["caption_sizes_checked"] = true;
        var fit = ImageSelection.Fit(new Size(800, 600), 1600, 900);
        if (fit.Width != 800 || fit.Height != 450 || fit.Y != 75) throw new InvalidOperationException("Image preview scale check failed.");
        report["status"] = "passed"; report["players"] = Ratings.Count; report["average"] = AverageLabel;
        report["languages"] = Languages.Count; report["preview_scale_checked"] = true;
        report["clipboard_approval_and_crop_checked"] = approved;
        report["incremental_player_updates"] = partialUpdates;
        if (liveTest && partialUpdates == 0) throw new InvalidOperationException("No incremental player results were received.");
        current.UnreadablePlayerIds = previousUnreadableIds;
        current.MatchState = previousMatchState; current.MatchStateReason = previousMatchReason;
        report["source"] = current;
        report["results"] = Ratings.ToArray();
        ApplyContext(new SourceContext { Kind = "lobby", Names = ["Alpha", "Bravo", "", "", ""] });
        SetResults([new Rating { QueriedName = "Alpha", MatchedName = "Alpha", RankedWins = 25, RankedTotal = 44 },
                    new Rating { QueriedName = "Bravo", Status = "ambiguous" }]);
        SelectPage(0); UpdateLayout();
        await Dispatcher.InvokeAsync(() => { }, DispatcherPriority.ApplicationIdle);
        UpdateLayout();
        if (CancelSuggested || TeamPanel.IsVisible || Ratings.Count != 2 || Ratings[0].WinValue == "—" || Ratings[1].WinValue != "—")
            throw new InvalidOperationException("Partial lobby display failed.");
        if (Math.Abs(PlayersTable.Columns.Sum(column => column.ActualWidth) - PlayersViewport.ActualWidth) > 3)
            throw new InvalidOperationException("Lobby columns did not expand when the team panel closed.");
        RenderContent(Path.Combine(directory, "lobby-results.png"));
        report["partial_lobby_checked"] = true;
        await File.WriteAllTextAsync(path, JsonSerializer.Serialize(report, Wire.Options));
        Application.Current.Shutdown(0);
    }

    void RenderContent(string path)
    {
        // Render this app's own WPF visual tree, not the Windows desktop.
        RenderVisual((FrameworkElement)Content, path);
    }

    static void RenderVisual(FrameworkElement visual, string path)
    {
        var bitmap = new RenderTargetBitmap((int)Math.Ceiling(visual.ActualWidth), (int)Math.Ceiling(visual.ActualHeight), 96, 96, PixelFormats.Pbgra32);
        bitmap.Render(visual);
        File.WriteAllBytes(path, EncodeBitmap(bitmap));
    }
}
