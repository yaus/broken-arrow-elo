using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;

namespace BrokenArrowElo;

public partial class MainWindow
{
    public bool CanCheckTogether => Preferences.ThirdPartyApis && Idle && current is { Kind: "log", RowPlayerIds.Length: 5, Names.Length: 5 };

    string? historyKey;
    JsonElement? history;
    static string HistoryKey(SourceContext source) => $"{source.FightId}:{string.Join(",", source.RowPlayerIds)}:{string.Join(",", source.OwnPlayerIds)}";
    bool SameHistory(SourceContext source) => source.Kind == "log" && historyKey == HistoryKey(source);
    void ClearHistory()
    {
        historyKey = null;
        history = null;
        UpdateChains();
    }

    static bool CompleteSide(JsonElement side) => side.GetProperty("failed").GetArrayLength() == 0 && side.GetProperty("total").GetInt32() > 0;
    static string TogetherSummary(JsonElement result, string field)
    {
        int Count(JsonElement side) => field == "links" ? side.GetProperty(field).GetArrayLength() : side.GetProperty(field).GetInt32();
        var enemy = $"{Locale.T("ENEMY")} {Count(result)}";
        return result.TryGetProperty("own", out var own) ? $"{Locale.T("YOUR TEAM")} {Count(own)}  ·  {enemy}" : enemy;
    }

    async Task<JsonElement> LoadHistoryAsync(SourceContext source, bool manual)
    {
        if (SameHistory(source) && history is JsonElement cached &&
            (!manual || (CompleteSide(cached) && (!cached.TryGetProperty("own", out var own) || CompleteSide(own)))))
            return cached;
        var result = await engine.Request("teammates", new { token = source.Token });
        CheckSearchStopped();
        if (current == null || HistoryKey(current) != HistoryKey(source)) throw new OperationCanceledException();
        historyKey = HistoryKey(source);
        history = result.Clone();
        UpdateChains();
        return result;
    }

    async Task AutoTogetherAsync(SourceContext source)
    {
        if (closed || Stopping || selfTestReport != null || SameHistory(source)) return;
        var prior = Status;
        Status = "Checking earlier matches…";
        try
        {
            var report = await LoadHistoryAsync(source, false);
            bool both = report.TryGetProperty("own", out var own);
            Status = prior + $"   •   {Locale.T("Likely groups")} · {TogetherSummary(report, "links")}";
            if (report.GetProperty("total").GetInt32() == 0 && (!both || own.GetProperty("total").GetInt32() == 0))
                Status = prior + "   •   " + Locale.T("No usable history.");
            else if (!CompleteSide(report) || (both && !CompleteSide(own)))
                Status += "   •   " + Locale.T("Some player histories were unavailable.");
        }
        catch (OperationCanceledException) { throw; }
        catch (Exception ex) { if (!closed) Status = prior + "   •   " + ex.Message; }
    }

    async void TogetherClick(object sender, RoutedEventArgs e)
    {
        if (!CanCheckTogether || current is not { } source) return;
        Busy = true;
        Status = "Checking earlier matches…";
        try
        {
            var report = await LoadHistoryAsync(source, true);
            CheckSearchStopped();
            TogetherWindow(report, source).Show();
            Status = $"{Locale.T("Previous matches")} · {TogetherSummary(report, "total")} · BATrace";
        }
        catch (Exception ex) { if (!closed) Status = ex.Message; }
        finally { await FinishBusyAsync(); }
    }

    Window TogetherWindow(JsonElement report, SourceContext source)
    {
        var panel = new StackPanel { Margin = new Thickness(22, 16, 22, 22) };
        var tabs = new WrapPanel();
        var details = new StackPanel();
        panel.Children.Add(tabs);
        panel.Children.Add(details);
        void SelectSide(JsonElement side, string[] idsForSide, string[] namesForSide)
        {
            details.Children.Clear();
            details.Children.Add(TogetherSide(side, source, idsForSide, namesForSide));
        }
        if (report.TryGetProperty("own", out var own))
        {
            var enemyButton = new Button { Content=TeamTitle(source.OwnTeam=="Alpha" ? "Bravo" : "Alpha", false), Padding=new Thickness(14,7,14,7) };
            var ownButton = new Button { Content=TeamTitle(source.OwnTeam,true), Padding=new Thickness(14,7,14,7), Margin=new Thickness(0,0,8,0) };
            void ShowSide(bool mine)
            {
                ownButton.SetResourceReference(BackgroundProperty, mine ? "SelectedFill" : "Field");
                enemyButton.SetResourceReference(BackgroundProperty, mine ? "Field" : "SelectedFill");
                ownButton.SetResourceReference(ForegroundProperty, mine ? "Accent" : "Ink");
                enemyButton.SetResourceReference(ForegroundProperty, mine ? "Ink" : "Accent");
                if (mine) SelectSide(own, source.OwnPlayerIds, source.OwnNames);
                else SelectSide(report, source.RowPlayerIds, source.Names);
            }
            ownButton.Click += (_,_)=>ShowSide(true);
            enemyButton.Click += (_,_)=>ShowSide(false);
            tabs.Children.Add(ownButton);
            tabs.Children.Add(enemyButton);
            ShowSide(true);
        }
        else SelectSide(report, source.RowPlayerIds, source.Names);
        var window = new Window { Owner = this, Title = Locale.T("Played together"), Width = 760,
            Height = Math.Min(740, SystemParameters.WorkArea.Height - 24), MinWidth = 540,
            WindowStartupLocation = WindowStartupLocation.CenterOwner,
            Content = new ScrollViewer { Content = panel, VerticalScrollBarVisibility = ScrollBarVisibility.Auto } };
        window.SetResourceReference(IconProperty, "WindowIcon");
        window.SetResourceReference(BackgroundProperty, "Base");
        window.SetResourceReference(ForegroundProperty, "Ink");
        window.SourceInitialized += (_, _) => ApplyTitleBar(window);
        return window;
    }
    StackPanel TogetherSide(JsonElement report, SourceContext source, string[] idsForSide, string[] namesForSide)
    {
        var panel = new StackPanel { Margin = new Thickness(0,12,0,0) };
        var names = idsForSide.Zip(namesForSide).ToDictionary(x => x.First,
            x => string.IsNullOrWhiteSpace(x.Second) ? "#" + x.First : x.Second);
        var repeated = names.Values.GroupBy(x => x).Where(g => g.Count() > 1).Select(g => g.Key).ToHashSet();
        string Name(string id) => repeated.Contains(names[id]) ? $"{names[id]} #{id}" : names[id];
        TextBlock Label(string text, double size = 13, string color = "Ink") => new()
        {
            Text = text, FontSize = size, Foreground = (Brush)FindResource(color),
            VerticalAlignment = VerticalAlignment.Center, TextWrapping = TextWrapping.Wrap
        };
        void Heading(string title)
        {
            var block = Label(Locale.T(title), 16);
            block.FontWeight = FontWeights.SemiBold;
            block.Margin = new Thickness(0, 16, 0, 6);
            panel.Children.Add(block);
        }
        void Row(string title, string same, string opposite, bool header = false, string tip = "")
        {
            var grid = new Grid { Margin = new Thickness(10, 6, 10, 6) };
            grid.ColumnDefinitions.Add(new ColumnDefinition());
            for (int i = 0; i < 2; i++) grid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(116) });
            int col = 0;
            foreach (string text in new[] { title, same, opposite })
            {
                var block = Label(text, header ? 12 : 13, header ? "Muted" : col == 1 && same != "0" ? "Accent" : "Ink");
                if (col > 0) block.TextAlignment = TextAlignment.Center;
                if (col == 1 && !header) block.FontWeight = FontWeights.Bold;
                Grid.SetColumn(block, col++);
                grid.Children.Add(block);
            }
            if (tip.Length > 0) grid.ToolTip = tip;
            panel.Children.Add(new Border { Child = grid, BorderBrush = (Brush)FindResource("Edge"), BorderThickness = new Thickness(0,0,0,1) });
        }
        var total = report.GetProperty("total").GetInt32();
        panel.Children.Add(Label($"{Locale.T("Match")} {source.FightId}   ·   BATrace   ·   {Locale.T("Previous matches")} {total}", 16));
        panel.Children.Add(Label(Locale.T("Up to 30 reports per player. Same side does not confirm a party."), 13, "Muted"));
        if (total == 0) Heading("No usable history.");
        else if (report.GetProperty("pairs").GetArrayLength() == 0) Heading("No shared games found in available reports.");
        if (report.GetProperty("links").GetArrayLength() > 0)
        {
            Heading("Likely groups");
            panel.Children.Add(Label(Locale.T("Possible shared queue for this match. The score measures repeat teaming, not a verified party probability."), 12, "Muted"));
            Row(Locale.T("Players"), Locale.T("Same side"), Locale.T("Queue score"), true);
            foreach (var link in report.GetProperty("links").EnumerateArray())
                Row(string.Join("  ·  ", link.GetProperty("ids").EnumerateArray().Select(id => Name(id.GetString()!))),
                    link.GetProperty("count").ToString(), $"{link.GetProperty("score").GetInt32()}/100");
        }
        foreach (string key in new[] { "groups", "pairs" })
        {
            var rows = report.GetProperty(key);
            if (rows.GetArrayLength() == 0) continue;
            bool pair = key == "pairs";
            Heading(pair ? "Player pairs" : "Shared lineups");
            Row(Locale.T("Players"), Locale.T("Same side"), pair ? Locale.T("Opposite sides") : Locale.T("Match IDs"), true);
            foreach (var row in rows.EnumerateArray())
            {
                var ids = row.GetProperty("ids").EnumerateArray().Select(x => x.GetString()!).ToArray();
                var games = row.GetProperty("games").EnumerateArray().Select(x => x.GetString()!).ToArray();
                Row(string.Join("  ·  ", ids.Select(Name)), games.Length.ToString(),
                    pair ? row.GetProperty("opposed").ToString() : string.Join(", ", games.Take(2)) + (games.Length > 2 ? "…" : ""),
                    tip: string.Join(" · ", ids) + (games.Length == 0 ? "" : $"\n{Locale.T("Same side")} · {Locale.T("Match IDs")}\n" + string.Join(", ", games)));
            }
        }
        Heading("Complete earlier games per player");
        var failed = report.GetProperty("failed").EnumerateArray().Select(x => x.GetString()).ToHashSet();
        foreach (var item in report.GetProperty("coverage").EnumerateObject())
            panel.Children.Add(Label($"{Name(item.Name)}   ·   #{item.Name}   ·   {(failed.Contains(item.Name) ? Locale.T("Unavailable") : item.Value.ToString())}", 13, "Muted"));
        return panel;
    }
}
