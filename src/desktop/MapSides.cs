using System.Net.Http;
using System.Text.Json;

namespace BrokenArrowElo;

internal sealed record MapSides(double Alpha, double Bravo, double? Neutral)
{
    internal static string Key(string name) => string.Concat(name.Where(char.IsLetterOrDigit)).ToUpperInvariant();

    internal static Dictionary<string, MapSides> Parse(string json)
    {
        using var document = JsonDocument.Parse(json);
        Dictionary<string, MapSides> result = new();
        if (document.RootElement.ValueKind != JsonValueKind.Array) return result;
        foreach (var entry in document.RootElement.EnumerateArray())
        {
            if (entry.ValueKind != JsonValueKind.Object || !entry.TryGetProperty("map", out var name)
                || name.ValueKind != JsonValueKind.String || !entry.TryGetProperty("sides", out var sides)
                || sides.ValueKind != JsonValueKind.Array) continue;
            var key = Key(name.GetString()!);
            Dictionary<string, double> rates = new();
            foreach (var side in sides.EnumerateArray())
            {
                if (side.ValueKind != JsonValueKind.Object || !side.TryGetProperty("side", out var id)
                    || id.ValueKind != JsonValueKind.String || !side.TryGetProperty("wr", out var value)
                    || value.ValueKind != JsonValueKind.Number || !value.TryGetDouble(out double wr)
                    || wr is < 0 or > 100 || !rates.TryAdd(id.GetString()!, wr))
                { rates.Clear(); break; }
            }
            if (key.Length == 0 || !rates.TryGetValue("Alpha", out var a) || !rates.TryGetValue("Bravo", out var b)
                || a + b > 100.2) continue;
            double? neutral = rates.TryGetValue("Neutral", out var n) ? n : null;
            if (neutral.HasValue && Math.Abs(a + b + n - 100) > 0.2) continue;
            result[key] = new(a, b, neutral);
        }
        return result;
    }
}

public partial class MainWindow
{
    static readonly HttpClient mapClient = new() { Timeout = TimeSpan.FromSeconds(8), MaxResponseContentBufferSize = 256000 };
    Dictionary<string, MapSides> mapRates = new();
    DateTimeOffset nextMapFetch;
    CancellationTokenSource? mapRequest;

    async Task LoadMapRates()
    {
        if (!Preferences.ThirdPartyApis || closed || selfTestReport != null || mapRequest != null || Stopping ||
            string.IsNullOrWhiteSpace(current?.MapName) || DateTimeOffset.UtcNow < nextMapFetch) return;
        using var request = new CancellationTokenSource();
        mapRequest = request;
        mapRates.Clear();
        try
        {
            string json = await mapClient.GetStringAsync("https://battlegroup.website/cgi-bin/api.py/meta/map-sides", request.Token);
            request.Token.ThrowIfCancellationRequested();
            mapRates = MapSides.Parse(json);
        }
        catch (Exception ex) when (ex is HttpRequestException or OperationCanceledException or JsonException)
        {
            // Map statistics are optional. Player lookups continue independently.
        }
        finally
        {
            mapRequest = null;
            nextMapFetch = request.IsCancellationRequested ? default :
                DateTimeOffset.UtcNow.AddMinutes(mapRates.Count == 0 ? 2 : 720);
            if (!closed) NotifyMapRate();
        }
    }

    void NotifyMapRate()
    {
        Changed(nameof(MapWinRateLabel)); Changed(nameof(OverviewContextLabel)); Changed(nameof(PageSubtitle));
    }

    public string MapWinRateLabel
    {
        get
        {
            if (string.IsNullOrWhiteSpace(current?.MapName)) return "";
            if (!mapRates.TryGetValue(MapSides.Key(current.MapName), out var rates))
                return Locale.T(mapRequest != null ? "Loading map win rates…" : "Map win rates unavailable");
            var neutral = rates.Neutral is double n ? $" · {Locale.T("Neutral")} {n:0.0}%" : "";
            return $"{Locale.T("Map win rate")} · {Locale.T("TEAM A")} {rates.Alpha:0.0}% · {Locale.T("TEAM B")} {rates.Bravo:0.0}%{neutral} · BattleGroup";
        }
    }
}
