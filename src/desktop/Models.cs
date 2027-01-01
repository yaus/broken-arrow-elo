using System.Collections.ObjectModel;
using System.ComponentModel;
using System.Globalization;
using System.Runtime.CompilerServices;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Windows.Media;

namespace BrokenArrowElo;

public class Notify : INotifyPropertyChanged
{
    public event PropertyChangedEventHandler? PropertyChanged;
    protected bool Set<T>(ref T field, T value, [CallerMemberName] string? name = null)
    {
        if (EqualityComparer<T>.Default.Equals(field, value)) return false;
        field = value;
        Changed(name);
        return true;
    }
    protected void Changed([CallerMemberName] string? name = null) => PropertyChanged?.Invoke(this, new(name));
}

public static class Wire
{
    public static readonly JsonSerializerOptions Options = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
        PropertyNameCaseInsensitive = true,
        WriteIndented = false
    };
}

public class Settings : Notify
{
    string wallpaperPath = "";
    double wallpaperOpacity = .35;
    bool wallpaperFit;
    public string WallpaperPath { get => wallpaperPath; set => Set(ref wallpaperPath, value ?? ""); }
    public double WallpaperOpacity { get => wallpaperOpacity; set => Set(ref wallpaperOpacity, Math.Clamp(value, 0, .65)); }
    public bool WallpaperFit { get => wallpaperFit; set => Set(ref wallpaperFit, value); }

    bool offline;
    public bool Offline
    {
        get => offline;
        set
        {
            if (!Set(ref offline, value)) return;
            if (offline) AutoAfterOcr = AutoTogether = ThirdPartyApis = false;
            Changed(nameof(Online));
        }
    }
    [JsonIgnore] public bool Online => !offline;
    public int ConsentVersion { get; set; }
    internal Func<string, bool>? ConfirmRisk { get; set; }

    internal void PrepareConsent(Func<string, bool> confirm)
    {
        // Older settings recorded preferences without a per-feature decision.
        if (ConsentVersion is not (1 or 2))
        {
            saveHistory = overlayEnabled = thirdPartyApis = autoTogether = false;
            logs = screenshots = clipboard = automatic = false;
            gameOnly = true;
        }
        autoTogether = false; // Ignore legacy online group lookup consent.
        ConsentVersion = 2;
        ConfirmRisk = confirm;
    }

    void SetProtected(ref bool field, bool value, [CallerMemberName] string name = "")
    {
        if (field == value) return;
        if (offline && value && name is (nameof(AutoAfterOcr) or nameof(ThirdPartyApis) or nameof(AutoTogether))) return;
        bool risky = name == nameof(OverlayGameOnly) ? !value : value;
        if (risky && ConfirmRisk != null && !ConfirmRisk(name)) return;
        Set(ref field, value, name);
    }

    bool saveHistory;
    public bool SaveHistory { get => saveHistory; set => SetProtected(ref saveHistory, value); }
    bool gameOnly = true;
    public bool OverlayGameOnly { get => gameOnly; set => SetProtected(ref gameOnly, value); }
    double fontScale = 1;
    public double OverlayFontScale
    {
        get => fontScale;
        set
        {
            if (!Set(ref fontScale, Math.Clamp(value, .85, 1.45))) return;
            Changed(nameof(OverlayBody)); Changed(nameof(OverlayMetric)); Changed(nameof(OverlaySmall)); Changed(nameof(OverlayRate));
        }
    }
    [JsonIgnore] public double OverlayBody => 14 * fontScale;
    [JsonIgnore] public double OverlayMetric => 26 * fontScale;
    [JsonIgnore] public double OverlayRate => Math.Max(10, 10.5 * fontScale);
    [JsonIgnore] public double OverlaySmall => 12 * fontScale;

    // Keep legacy preferences readable and preserve the last roster format on collapse.
    bool minimal;
    public bool OverlayMinimal { get => minimal; set { if (Set(ref minimal, value)) Changed(nameof(OverlayMode)); } }
    [JsonIgnore] public int OverlayMode
    {
        get => OverlayMinimal ? 0 : !OverlayExpanded ? 1 : OverlayStats ? 3 : 2;
        set
        {
            if (value is < 0 or > 3 || value == OverlayMode) return;
            minimal = value == 0;
            overlayExpanded = value >= 2;
            if (overlayExpanded) overlayStats = value == 3;
            Changed(nameof(OverlayMode)); Changed(nameof(OverlayMinimal));
            Changed(nameof(OverlayExpanded)); Changed(nameof(OverlayStats));
        }
    }
    bool overlayStats;
    public bool OverlayStats { get => overlayStats; set { if (Set(ref overlayStats, value)) Changed(nameof(OverlayMode)); } }
    bool overlayEnabled, overlayExpanded, overlayLocked = true;
    double overlayScale = 1.1;
    public double OverlayScale { get => overlayScale; set => Set(ref overlayScale, Math.Clamp(value, .9, 1.6)); }
    double overlayOpacity = .8, overlayWidth = 454;
    public bool OverlayEnabled { get => overlayEnabled; set => SetProtected(ref overlayEnabled, value); }
    public bool OverlayLocked { get => overlayLocked; set => Set(ref overlayLocked, value); }
    public bool OverlayExpanded { get => overlayExpanded; set { if (Set(ref overlayExpanded, value)) Changed(nameof(OverlayMode)); } }
    public double OverlayOpacity { get => overlayOpacity; set => Set(ref overlayOpacity, Math.Clamp(value, 0, 1)); }
    int deserterWarningPercent = 5;
    public int DeserterWarningPercent
    {
        get => deserterWarningPercent;
        set => Set(ref deserterWarningPercent, Math.Clamp(value, 0, 100));
    }
    public double OverlayWidth { get => overlayWidth; set => Set(ref overlayWidth, Math.Clamp(value, 370, 740)); }
    public double? OverlayLeft { get; set; }
    public double? OverlayTop { get; set; }
    bool thirdPartyApis;
    public bool ThirdPartyApis { get => thirdPartyApis; set => SetProtected(ref thirdPartyApis, value); }
    string uiLanguage = "auto";
    public string UiLanguage
    {
        get => uiLanguage;
        set => Set(ref uiLanguage, Locale.Choices.Any(item => item.Code == value) ? value : "auto");
    }
    string palette = "Cyber";
    public string Palette { get => palette; set => Set(ref palette, ColorScheme.Resolve(value).Name); }
    bool autoDeck = true;
    public bool AutoDeck { get => autoDeck; set => Set(ref autoDeck, value); }
    bool autoTogether;
    public bool AutoTogether { get => autoTogether; set => SetProtected(ref autoTogether, value); }
    bool matchIcon = true;
    public bool MatchIcon { get => matchIcon; set => Set(ref matchIcon, value); }
    bool compactMenu;
    public bool CompactMenu { get => compactMenu; set => Set(ref compactMenu, value); }
    bool logs, screenshots, clipboard, automatic;
    string language = "auto";
    public bool WatchLogs { get => logs; set => SetProtected(ref logs, value); }
    public bool WatchNew { get => screenshots; set => SetProtected(ref screenshots, value); }
    public bool WatchClipboard { get => clipboard; set => SetProtected(ref clipboard, value); }
    public bool AutoAfterOcr { get => automatic; set => SetProtected(ref automatic, value); }
    public string OcrLanguage { get => language; set => Set(ref language, value); }
    public string LastClipboardDigest { get; set; } = "";
}

public record LanguageItem(string Label, string Code);

public class SourceContext
{
    public string Token { get; set; } = "";
    public string Path { get; set; } = "";
    public string Kind { get; set; } = "image";
    public string[] Names { get; set; } = [];
    public int?[] Levels { get; set; } = [];
    public string[] Cards { get; set; } = [];
    public string FightId { get; set; } = "";
    public string Timestamp { get; set; } = "";
    public double? CapturedAtUnix { get; set; }
    public string LocalAccount { get; set; } = "";
    public string OwnTeam { get; set; } = "";
    public string BattleDeck { get; set; } = "";
    public string DeckFaction { get; set; } = "";
    public string MapName { get; set; } = "";
    public int?[] OwnScreenshotElos { get; set; } = [];
    public JsonElement? SessionHistory { get; set; }
    public string[] OwnPlayerIds { get; set; } = [];
    public string[] OwnNames { get; set; } = [];
    public string[] RowPlayerIds { get; set; } = [];
    public string[] UnreadablePlayerIds { get; set; } = [];
    public string MatchState { get; set; } = "";
    public string MatchStateReason { get; set; } = "";
    public int Confirmed { get; set; }
    public string AnalysisPreview { get; set; } = "";
    public string EnhancedFolder { get; set; } = "";
}

public class EditablePlayer : Notify
{
    string name = "", level = "";
    bool enabled = true;
    ImageSource? card;
    public string Number { get; set; } = "01";
    public string Name { get => name; set => Set(ref name, value); }
    public string Level { get => level; set => Set(ref level, value); }
    public bool Enabled { get => enabled; set => Set(ref enabled, value); }
    public ImageSource? Card { get => card; set => Set(ref card, value); }
}

public class Rating : Notify
{
    int? queueScore;
    [JsonIgnore] public int? QueueScore
    {
        get => queueScore;
        set { if (Set(ref queueScore, value)) Changed(nameof(DashboardIdentity)); }
    }
    [JsonIgnore] public string DashboardIdentity => QueueScore is int score
        ? $"{Locale.T("Queue score")} {score}/100" : Identity;
    internal void RefreshLabels() => Changed("");
    public string QueriedName { get; set; } = "";
    public string MatchedName { get; set; } = "";
    public int PreviousGames { get; set; }
    public bool Watched { get; set; }
    [JsonIgnore] public string HistoryBadge => (Watched ? "★ " : "") + (PreviousGames > 0 ? $"↺{PreviousGames} " : "");
    public string PlayerId { get; set; } = "";
    public string SteamId { get; set; } = "";
    public string MatchType { get; set; } = "";
    public double? Elo { get; set; }
    public string Status { get; set; } = "";
    public string MatchReportId { get; set; } = "";
    public double? MatchEloBefore { get; set; }
    public double? MatchEloAfter { get; set; }
    [JsonIgnore] public string MatchChange => MatchEloBefore is double before && MatchEloAfter is double after
        ? $"Match {MatchReportId}  ·  {before:N2} → {after:N2}  ({after-before:+0.00;-0.00;0.00})\n" : "";
    public string HistoryEvidence { get; set; } = "";
    public string Provider { get; set; } = "";
    public string DataTimestamp { get; set; } = "";
    public string RetrievedAt { get; set; } = "";
    public string ProfileUrl { get; set; } = "";
    public string Note { get; set; } = "";
    public int? ScreenshotLevel { get; set; }
    public int? TrackerLevel { get; set; }
    public string LevelMatch { get; set; } = "";
    public int? MatchConfidence { get; set; }
    public string ConfidenceBasis { get; set; } = "";
    public int? RankedWins { get; set; }
    public int? RankedTotal { get; set; }
    public string RankedSource { get; set; } = "";
    public bool HasRankedWins => RankedTotal > 0 && RankedWins >= 0 && RankedWins <= RankedTotal;
    public string WinValue => HasRankedWins ? $"{100.0 * RankedWins / RankedTotal:0.0}%" : "—";
    public string LeaveValue => HasDeserterStats ? $"{100.0 * RankedLeaves / RankedGames:0.0}%" : "—";
    public string RankedWinLabel => HasRankedWins ? $"{Locale.T("WR")} {100.0 * RankedWins / RankedTotal:0.0}%" : Locale.T("WR") + " —";
    static string Join(string separator, params string?[] parts) =>
        string.Join(separator, parts.Where(part => !string.IsNullOrWhiteSpace(part)).Select(part => part!.Trim()));
    static string Field(string label, string? value) => string.IsNullOrWhiteSpace(value) ? "" : $"{label} {value}";
    static string TimeLabel(string? value) =>
        value != null && value.Contains('T') && DateTimeOffset.TryParse(value, CultureInfo.InvariantCulture, DateTimeStyles.None, out var timestamp)
            ? timestamp.ToLocalTime().ToString("g", CultureInfo.CurrentCulture) + timestamp.ToLocalTime().ToString(" zzz", CultureInfo.CurrentCulture)
            : value ?? "";
    public string RankedSummary => HasRankedWins
        ? Join("   ·   ", $"Ranked wins {RankedWins}/{RankedTotal} ({WinValue})", RankedSource) : "";
    public string PlayerSummary => $"{RankedWinLabel} · {Identity}";
    public string AllyRates => $"{RankedWinLabel} · {DeserterLabel}";
    public int? RankedGames { get; set; }
    public int? RankedLeaves { get; set; }
    public string DeserterNote { get; set; } = "";
    public string MapName { get; set; } = "";
    public int? MapWins { get; set; }
    public int? MapLosses { get; set; }
    public int MapUnknown { get; set; }
    public int MapHistorySample { get; set; }
    public string MapHistoryNote { get; set; } = "";
    public string WinrateSource { get; set; } = "";
    public int WinrateDays { get; set; } = 30;
    public int? WinrateWins { get; set; }
    public int? WinrateLosses { get; set; }
    public string WinrateNote { get; set; } = "";
    public bool HasDeserterStats => RankedGames is > 0 && RankedLeaves is >= 0 && RankedLeaves <= RankedGames;
    internal int WarningPercent { get; set; } = 5;
    public bool HighDeserterRate => HasDeserterStats && 100L * RankedLeaves!.Value > (long)RankedGames!.Value * WarningPercent;
    public string DeserterWarning => $"{Locale.Privacy("WarnAbove")} {WarningPercent}%";
    public string DeserterLabel => HasDeserterStats
        ? $"{Locale.T("Deserter")} {100.0 * RankedLeaves!.Value / RankedGames!.Value:0.0}%"
        : Locale.T("Deserter") + " —";
    public string DeserterDetails => HasDeserterStats
        ? $"Ranked games left: {RankedLeaves}/{RankedGames} ({100.0 * RankedLeaves!.Value / RankedGames!.Value:0.0}%)" +
            (Status == "saved_elo" ? $" · saved history, originally retrieved {RetrievedAt}" : "") +
            (DeserterNote == "" ? "" : "\n" + DeserterNote)
        : DeserterNote != "" ? DeserterNote
        : ProviderHealth.AccessDenied([this]) ? "Provider denied access (HTTP 403). Deserter statistics unavailable; historical Elo does not supply leave counts."
        : Provider == "BattleGroup" ? "BattleGroup supplies Elo, level and ranked games, but no ranked leave counts. Deserter rate unavailable."
        : "Ranked deserter history unavailable";
    public string Player => string.IsNullOrEmpty(MatchedName) ? (string.IsNullOrEmpty(QueriedName) ? "Unreadable name" : QueriedName) : MatchedName;
    public string Initial => StringInfo.GetNextTextElement(Player);
    public string TeammateRating => Elo == null ? "—" : Status switch
    {
        "current_elo" => EloLabel,
        "saved_elo" => $"Saved {EloLabel}",
        _ => $"Past {EloLabel}"
    };
    public string EloLabel => Elo?.ToString("N0", CultureInfo.CurrentCulture) ?? "—";
    public string LevelLabel => TrackerLevel?.ToString() ?? "—";
    public string OverlayLevel => TrackerLevel.HasValue ? $"{Locale.T("LVL")} {LevelLabel}" :
        ScreenshotLevel.HasValue ? $"OCR {ScreenshotLevel}" : $"{Locale.T("LVL")} —";
    public string DetectedLevelLabel => ScreenshotLevel?.ToString() ?? "—";
    public string LevelDetails => $"Screenshot level: {ScreenshotLevel?.ToString() ?? "—"}\nTracker level: {TrackerLevel?.ToString() ?? "—"}\nDouble-click to correct the screenshot level.";
    public bool AiSuggested { get; set; }
    public string Identity => Locale.T(AiSuggested ? "AI suggestion · verify name" : MatchConfidence == 99 ? "Name + level · 99% estimate" : MatchType switch
    {
        "local roster ID" => "Verified ID", "exact" => "Name match", "prefix (truncated)" => "Name prefix",
        "OCR alternative" => "OCR spelling", "approximate" => "Approximate", _ => "Unconfirmed"
    });
    string SourceName => QueriedName != Player ? Field("Entered name", QueriedName) : "";
    public string NameDetails => Join("\n", Player, SourceName, ConfidenceBasis,
        HighDeserterRate ? $"{DeserterWarning} — {DeserterDetails}" : "",
        Locale.T("Double-click to correct this name. Press Enter to update the player."));
    public string StatusLabel => Locale.T(Status switch
    {
        "current_elo" => "Profile Elo", "historical_fallback" => "Match Elo", "saved_elo" => "Saved Elo", "lookup_failed" => "Lookup failed",
        "no_recorded_history" => "No history", "name_unreadable" => "Unreadable", "no_matches" => "No match",
        "limited" => "Limited", "ambiguous" => "Ambiguous", "" => "—", _ => Status.Replace('_', ' ')
    });
    public string StatusHint => Join("\n", MatchChange, RankedSummary, Status switch
    {
        "current_elo" => Join("\n", Join("   ·   ", StatusLabel, Provider),
            string.IsNullOrWhiteSpace(DataTimestamp) ? "Snapshot time unavailable. The profile may be cached." : Field("Provider snapshot", TimeLabel(DataTimestamp)),
            Field("Retrieved", TimeLabel(RetrievedAt)), DeserterDetails),
        "historical_fallback" => Join("\n", "Rating after a recorded match.", Field("Match time", TimeLabel(DataTimestamp)),
            Field("Source", Provider), HistoryEvidence, DeserterDetails, Note),
        "saved_elo" => Join("\n", "Saved rating", Field("Source", Provider), Field("Snapshot or match time", TimeLabel(DataTimestamp)),
            Field("Originally retrieved", TimeLabel(RetrievedAt)), Note),
        _ => Join("\n", StatusLabel, Note)
    });
    public string LevelCheck => LevelMatch switch { "match" => "Same level", "possible match" => "Possible match", "mismatch" => "Different level", _ => "Not checked" };
    [JsonIgnore] public string Tone => Status switch
    {
        "current_elo" => "Positive",
        "saved_elo" => "Secondary",
        "lookup_failed" or "name_unreadable" => "Danger",
        _ => "Neutral"
    };
    [JsonIgnore] public int AvatarVariant => Player[0] % 4;
    [JsonIgnore] public string DetailBody => Join("\n",
        Join("   ·   ", Elo.HasValue ? $"Elo {Elo.Value.ToString("N2", CultureInfo.CurrentCulture)}" : "", Identity,
            Field("Tracker level", TrackerLevel?.ToString()), Field("OCR level", ScreenshotLevel?.ToString()),
            ScreenshotLevel.HasValue && TrackerLevel.HasValue ? LevelCheck : ""),
        SourceName, MatchChange, RankedSummary, DeserterDetails,
        Join("   ·   ", Field("Game ID", PlayerId), Field("Steam ID", SteamId)),
        Join("   ·   ", Provider, HistoryEvidence),
        Join("   ·   ", Field("Updated", TimeLabel(DataTimestamp)), Field("Retrieved", TimeLabel(RetrievedAt))), Note);
    public string Details => Join("\n", Player, DetailBody);
}

public static class DeserterStats
{
    public static (string Label, string Details) Team(IEnumerable<Rating> rows)
    {
        var allRows = rows.ToArray();
        var players = allRows.Where(r => r.PlayerId != "" &&
                (r.MatchType == "local roster ID" || r.MatchConfidence == 99))
            .GroupBy(r => r.PlayerId)
            .Select(g => g.OrderByDescending(r => r.MatchType == "local roster ID")
                .ThenByDescending(r => r.HasDeserterStats).First())
            .Where(r => r.HasDeserterStats).ToArray();
        if (players.Length == 0) return ("Deserter — · 0/5", ProviderHealth.AccessDenied(allRows)
            ? "Provider denied access (HTTP 403). Neither team’s deserter statistics can be loaded. Historical Elo supplies no leave counts."
            : allRows.Any(r => r.Provider == "BattleGroup") ? "BattleGroup supplies current profile Elo but no ranked leave counts. Deserter rates remain unavailable."
            : "Ranked deserter history unavailable. Use game log to identify both teams.");
        long games = players.Sum(r => (long)r.RankedGames!.Value);
        long leaves = players.Sum(r => (long)r.RankedLeaves!.Value);
        return ($"Deserter {100.0 * leaves / games:0.0}% · {players.Length}/5",
            $"Historical ranked games left: {leaves}/{games}. Pooled across {players.Length}/5 identified players; missing histories excluded.\n" +
            "This is a past leave rate, not the chance this match will be cancelled.\n" +
            string.Join("\n", players.Select(r => $"{r.Player}: {r.DeserterDetails}")));
    }
}

public static class ProviderHealth
{
    public static bool AccessDenied(IEnumerable<Rating> rows) => rows.Any(r =>
        r.Note.Contains("HTTP 403") || r.WinrateNote.Contains("HTTP 403"));

}

public readonly record struct TeamAverage(double? Mean, int Count, string Source, int Estimated, int Excluded = 0)
{
    public string Display => Mean?.ToString("N2", CultureInfo.CurrentCulture) ?? "—";
    public string Description => Count == 0 ? "No eligible Elo · 0/5" :
        $"{Source} · {Count}/5" + (Count < 5 ? " partial" : "") +
        (Estimated > 0 ? $" · {Estimated} estimated" : " verified") +
        (Excluded > 0 ? $" · {Excluded} older excluded" : "");

    public static TeamAverage Calculate(IEnumerable<Rating> rows, bool own)
    {
        var eligible = rows.Where(r => r.Elo is double value && double.IsFinite(value) &&
            !string.IsNullOrWhiteSpace(r.PlayerId) && (r.MatchType == "local roster ID" || (!own && r.MatchConfidence == 99)) &&
            r.Status is "current_elo" or "historical_fallback" or "saved_elo").ToArray();
        bool live = eligible.Any(r => r.Status == "current_elo");
        var selected = eligible.Where(r => (r.Status == "current_elo") == live)
            .GroupBy(r => r.PlayerId).Select(g => g.OrderByDescending(r => r.MatchType == "local roster ID")
                .ThenByDescending(r => r.Status == "historical_fallback").First()).ToArray();
        if (selected.Length == 0) return default;
        string source = live ? "Profile Elo" : selected.All(r => r.Status == "historical_fallback") ? "Past match Elo" :
            selected.All(r => r.Status == "saved_elo") ? "Saved Elo" : "Past + saved Elo";
        return new(selected.Average(r => r.Elo!.Value), selected.Length, source,
            selected.Count(r => r.MatchType != "local roster ID"),
            eligible.Select(r => r.PlayerId).Distinct().Count() - selected.Length);
    }

    double? Difference(TeamAverage enemy)
    {
        if (Count != 5 || enemy.Count != 5 || Source != enemy.Source ||
            Source is not ("Profile Elo" or "Past match Elo") || Mean is not double a || enemy.Mean is not double b ||
            !double.IsFinite(a - b)) return null;
        return a - b;
    }

    // Standard Elo expected score, interpreting the match as a two-outcome game.
    public double? ExpectedPercent(TeamAverage enemy, double adjustment = 0) => Difference(enemy) is double gap
        ? Math.Round(100 / (1 + Math.Pow(10, -(gap + adjustment) / 400)), 1) : null;

    public string GapAgainst(TeamAverage enemy)
    {
        if (Difference(enemy) is not double gap) return "";
        return Math.Abs(gap) < 0.005 ? Locale.T("Even") : gap.ToString("+0.00;-0.00", CultureInfo.CurrentCulture);
    }
}

public static class RatingMerge
{
    public static Rating Pending(Rating old)
    {
        if (old.Status is not ("current_elo" or "saved_elo") || old.Elo == null) return old;
        var now = DateTimeOffset.UtcNow;
        bool fresh = DateTimeOffset.TryParse(old.RetrievedAt, CultureInfo.InvariantCulture, DateTimeStyles.None, out var stamp)
            && stamp <= now && stamp >= now.AddHours(-24);
        if (old.Status == "saved_elo" && fresh) return old;
        var copy = JsonSerializer.Deserialize<Rating>(JsonSerializer.Serialize(old, Wire.Options), Wire.Options)!;
        copy.Status = "saved_elo";
        copy.RankedGames = copy.RankedLeaves = copy.RankedWins = copy.RankedTotal = null;
        copy.WinrateWins = copy.WinrateLosses = null;
        copy.Note = "Previous profile. Not refreshed yet.";
        if (!fresh)
        {
            copy.Elo = null;
            copy.Status = "rating_unavailable";
            copy.Note = "Saved profile outside the 24-hour window.";
        }
        return copy;
    }

    public static Rating[] Refresh(IEnumerable<Rating> previous, IEnumerable<Rating> incoming, bool keepPending)
    {
        var baseline = previous.Select(Pending).ToArray();
        var updates = incoming.Select(r => r.Status == "saved_elo" ? Pending(r) : r).ToArray();
        Rating KeepGood(Rating row)
        {
            if (row.PlayerId == "" || row.Elo != null || row.Status is not ("lookup_failed" or "rating_unavailable")) return row;
            var old = baseline.FirstOrDefault(r => r.PlayerId == row.PlayerId && r.Elo != null &&
                (row.SteamId == "" || r.SteamId == "" || row.SteamId == r.SteamId));
            if (old == null) return row;
            var kept = JsonSerializer.Deserialize<Rating>(JsonSerializer.Serialize(old, Wire.Options), Wire.Options)!;
            if (old.Status != "historical_fallback") kept.Status = "saved_elo";
            const string marker = "\nRefresh failed; previous result retained. ";
            int priorFailure = old.Note.IndexOf(marker, StringComparison.Ordinal);
            kept.Note = (priorFailure < 0 ? old.Note : old.Note[..priorFailure]) + marker + row.Note;
            kept.WinrateWins = kept.WinrateLosses = null;
            kept.WinrateNote = row.WinrateNote == "" ? old.WinrateNote : row.WinrateNote;
            return kept;
        }
        var results = updates.Select(KeepGood).ToList();
        if (keepPending)
            foreach (var old in baseline)
                if (!updates.Any(r => r.PlayerId != "" && r.PlayerId == old.PlayerId ||
                        (r.PlayerId == "" || old.PlayerId == "") && r.QueriedName == old.QueriedName)) results.Add(old);
        // Keep roster order while results arrive on parallel workers.
        return !keepPending ? results.ToArray() : results.OrderBy(r => {
            int i = Array.FindIndex(baseline, old => old.PlayerId != "" && old.PlayerId == r.PlayerId);
            return i < 0 ? int.MaxValue : i;
        }).ToArray();
    }
}
