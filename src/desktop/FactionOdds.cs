using System.Net.Http;
using System.Text.Json;

namespace BrokenArrowElo;

internal sealed record FactionBand(int Low, int High, double Usa, double Russia)
{
    public static List<FactionBand> Parse(string json)
    {
        using var doc = JsonDocument.Parse(json);
        var bands = new List<FactionBand>();
        static bool Rate(JsonElement entry, string nation, out double rate)
        {
            rate = 0;
            return entry.TryGetProperty(nation, out var stats) && stats.ValueKind == JsonValueKind.Object &&
                stats.TryGetProperty("games", out var games) && games.ValueKind == JsonValueKind.Number &&
                games.TryGetInt32(out var count) && count > 0 &&
                stats.TryGetProperty("wr", out var wr) && wr.ValueKind == JsonValueKind.Number &&
                wr.TryGetDouble(out rate) && rate is > 0 and < 100;
        }
        if (doc.RootElement.ValueKind != JsonValueKind.Array) return bands;
        foreach (var entry in doc.RootElement.EnumerateArray())
        {
            if (entry.ValueKind != JsonValueKind.Object || !entry.TryGetProperty("bracket", out var range)
                || range.ValueKind != JsonValueKind.String || range.GetString()!.Split('-') is not [var a, var b]
                || !int.TryParse(a, out int low) || !int.TryParse(b, out int high) || low < 0 || high <= low ||
                !Rate(entry, "usa", out var usa) || !Rate(entry, "russia", out var ru)) continue;
            bands.Add(new(low, high, usa, ru));
        }
        return bands;
    }

    // Center both faction rates on a neutral matchup in log-odds space.
    public double EloOffset(string own)
    {
        static double LogOdds(double rate) => Math.Log10(rate / (100 - rate));
        return (own == "USA" ? 1 : -1) * 200 * (LogOdds(Usa) - LogOdds(Russia));
    }
}

public partial class MainWindow
{
    public static LanguageItem[] FactionChoices { get; } = [new("—", ""), new("USA", "USA"), new("RUS", "RUS")];
    string ownFaction = "", enemyFaction = "";
    bool manualFaction;
    string observedDeck = "";
    public string OwnFactionCaption => observedDeck.Length > 0 && !manualFaction
        ? Locale.T("From deck") : Locale.T("Faction");
    public string OwnFactionHint => (observedDeck.Length > 0 ? $"{Locale.T("From deck")} · {observedDeck}\n" : "") +
        Locale.T("Select the faction for this match. Leave unknown or mixed teams blank.");
    public string OwnFaction
    {
        get => ownFaction;
        set
        {
            if (value == ownFaction) return;
            manualFaction = true;
            SetFaction(ref ownFaction, value, nameof(OwnFaction));
            Changed(nameof(OwnFactionCaption));
        }
    }

    void ApplyDeck(SourceContext? source, bool newMatch)
    {
        if (newMatch)
        {
            EnemyFaction = "";
            manualFaction = false;
        }
        bool detected = Preferences.AutoDeck && source is { Kind: "log", DeckFaction: "USA" or "RUS" }
            && !string.IsNullOrWhiteSpace(source.BattleDeck);
        observedDeck = detected ? source!.BattleDeck : "";
        if (!manualFaction)
            SetFaction(ref ownFaction, detected ? source!.DeckFaction : "", nameof(OwnFaction));
        Changed(nameof(OwnFactionCaption));
        Changed(nameof(OwnFactionHint));
    }
    public string EnemyFaction { get => enemyFaction; set => SetFaction(ref enemyFaction, value, nameof(EnemyFaction)); }
    bool CrossFaction => ownFaction.Length > 0 && enemyFaction.Length > 0 && ownFaction != enemyFaction;
    List<FactionBand> factionBands = [];
    bool factionLoading;
    DateTimeOffset factionExpiry;

    void SetFaction(ref string field, string? value, string property)
    {
        value = value is "USA" or "RUS" ? value : "";
        if (field == value) return;
        field = value;
        Changed(property);
        NotifyGap();
        if (CrossFaction) _ = LoadFactionsAsync();
    }

    CancellationTokenSource? factionRequest;
    async Task LoadFactionsAsync()
    {
        if (!Preferences.ThirdPartyApis || closed || selfTestReport != null || factionLoading || DateTimeOffset.UtcNow < factionExpiry) return;
        using var request = new CancellationTokenSource();
        factionRequest = request;
        factionLoading = true;
        factionBands.Clear();
        NotifyGap();
        try
        {
            var json = await mapClient.GetStringAsync("https://battlegroup.website/cgi-bin/api.py/meta/elo-winrate", request.Token);
            request.Token.ThrowIfCancellationRequested();
            factionBands = FactionBand.Parse(json);
        }
        catch (Exception ex) when (ex is HttpRequestException or OperationCanceledException or JsonException) { }
        finally
        {
            factionRequest = null;
            factionExpiry = request.IsCancellationRequested ? default : DateTimeOffset.UtcNow.AddMinutes(factionBands.Count == 0 ? 2 : 720);
            factionLoading = false;
            if (!closed) NotifyGap();
        }
    }

    FactionBand? ActiveBand
    {
        get
        {
            if (!CrossFaction || ownAverage.ExpectedPercent(enemyAverage) == null) return null;
            var midpoint = (ownAverage.Mean + enemyAverage.Mean) / 2;
            return factionBands.FirstOrDefault(b => midpoint >= b.Low && midpoint < b.High);
        }
    }

    public string WinBasis => Locale.T("EST. WIN") + (ActiveBand != null ? " · Elo + " + Locale.T("Faction") : " · Elo");
    public string WinHelp => ActiveBand is { } band
        ? $"BattleGroup · {band.Low}–{band.High} Elo\nUSA {band.Usa:F1}%  ·  RUS {band.Russia:F1}%\n{Locale.T("Elo adjustment")} {band.EloOffset(OwnFaction):+0.0;-0.0;0}"
        : (CrossFaction ? (factionLoading ? "BattleGroup…" : "BattleGroup · " + Locale.T("Unavailable")) + "\n" : "") +
          Locale.T("Estimate from average Elo only (400-point scale, no draws). Requires five comparable ratings per team.");
}
