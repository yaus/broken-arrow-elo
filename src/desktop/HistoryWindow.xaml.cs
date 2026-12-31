using System.Diagnostics;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Shapes;
using System.Windows.Media;

namespace BrokenArrowElo;

public partial class HistoryWindow : Window
{
    internal record Account(string Owner,string Name) { public string Label => $"{Name} · {Owner}"; }
    internal record Memo(string Player,string Note,int Starred);
    internal record Game(string Fight,double Stamp,string Map,string State,string Side,string Player,string Name,
                         string Team,double? Before,double? After)
    {
        public string Seat => $"{Team} · {Player}";
        public string Heading => $"{DateTimeOffset.FromUnixTimeSeconds((long)Stamp).LocalDateTime:g}  ·  {(Map.Length == 0 ? "#" + Fight : Map)}";
        public string Detail => $"{(Team == Side ? "Ally" : "Opponent")} · {Team} · " +
            (State == "ended" ? "Ended" : State == "likely_cancelled" ? "Likely cancelled" : "End unknown") +
            (After == null ? "" : $" · Elo {Before:0} → {After:0}");
    }
    internal record Snapshot(string Owner,Account[] Accounts,Game[] Rows,Memo[] Notes,Dictionary<string,string> Steam);
    record Person(string Id,string[] Names,Game[] Games,string SteamId,Memo Memo,bool Self)
    {
        public string Name => Names.FirstOrDefault() ?? "Unknown";
        public string Title => (Memo.Starred == 1 ? "★ " : "") + Name + (Self ? " · You" : "");
        public string Info => $"ID {Id}   ·   {Games.Length} matches";
    }
    readonly EngineClient client = new();
    string owner;
    string initial;
    Person[] people = [];
    bool loading, closing;
    double[] trend = [];
    internal HistoryWindow(string account,string player,bool preview=false)
    {
        InitializeComponent();
        owner = account;
        initial = player;
        client.Progress += message => Feedback.Text = message;
        if (!preview) Loaded += async (_,_) => await Load(false);
        Closed += (_,_) => { closing = true; client.Dispose(); };
    }
    async Task Load(bool import)
    {
        if (loading) return;
        loading = true;
        Accounts.IsEnabled = Body.IsEnabled = ImportButton.IsEnabled = false;
        Feedback.Text = import ? "Reading local game logs…" : "Opening history…";
        try
        {
            string summary = "";
            if (import)
            {
                var result = await client.Request("history_import");
                summary = $"{result.GetProperty("added")} new matches from {result.GetProperty("files")} logs. ";
            }
            var data = (await client.Request("history_read", new { owner })).Deserialize<Snapshot>(Wire.Options)!;
            if (closing) return;
            if (data.Accounts.Length > 0 && !data.Accounts.Any(a => a.Owner == data.Owner))
                data = (await client.Request("history_read")).Deserialize<Snapshot>(Wire.Options)!;
            Populate(data);
            Feedback.Text = summary + (people.Length == 0 ? "No matches yet. Import older logs or load a complete game roster." :
                $"{people.Length:N0} players · {data.Rows.Select(g => g.Fight).Distinct().Count():N0} matches · Local only");
        }
        catch (Exception ex)
        {
            people = [];
            Players.ItemsSource = null;
            ClearDetails();
            Feedback.Text = ex.Message;
        }
        finally { loading = false; Accounts.IsEnabled = ImportButton.IsEnabled = true; Body.IsEnabled = people.Length > 0; }
    }

    internal void Populate(Snapshot data)
    {
        owner = data.Owner;
        Accounts.ItemsSource = data.Accounts;
        Accounts.SelectedItem = data.Accounts.FirstOrDefault(a => a.Owner == owner);
        var notes = data.Notes.ToDictionary(m => m.Player);
        people = data.Rows.GroupBy(g => g.Player).Select(group => new Person(group.Key,
            group.Select(g => g.Name).Where(n => n.Length > 0).Distinct().ToArray(),group.ToArray(),
            data.Steam.GetValueOrDefault(group.Key,""),notes.GetValueOrDefault(group.Key,new(group.Key,"",0)),
            group.Key == owner)).ToArray();
        FilterPlayers(initial);
        initial = "";
    }

    void FilterPlayers(string id)
    {
        string q = Filter.Text.Trim();
        var list = people.Where(p => (StarFilter.IsChecked != true || p.Memo.Starred == 1) &&
            (p.Id.Contains(q) || p.SteamId.Contains(q) || p.Names.Any(n => n.Contains(q,StringComparison.OrdinalIgnoreCase))))
            .OrderByDescending(p => q.Length > 0 && (p.Id == q || p.SteamId == q)).ToArray();
        Players.ItemsSource = list;
        Players.SelectedItem = list.FirstOrDefault(p => p.Id == id) ?? list.FirstOrDefault();
        if (Players.SelectedItem != null) Players.ScrollIntoView(Players.SelectedItem);
        else ClearDetails();
    }
    void ClearDetails()
    {
        Who.Text = "No matching players";
        Aliases.Text = Totals.Text = TrendLabel.Text = Fight.Text = Note.Text = "";
        Matches.ItemsSource = Roster.ItemsSource = null;
        Star.IsChecked = false;
        Steam.Visibility = Visibility.Collapsed;
        trend = [];
        DrawChart();
    }
    void FilterChanged(object sender,RoutedEventArgs e) => FilterPlayers("");
    async void ChangeAccount(object sender,SelectionChangedEventArgs e)
    {
        if (loading || Accounts.SelectedItem is not Account a || a.Owner == owner) return;
        owner = a.Owner;
        Filter.Clear();
        StarFilter.IsChecked = false;
        await Load(false);
    }
    void ChoosePlayer(object sender,SelectionChangedEventArgs e)
    {
        if (Players.SelectedItem is not Person p) return;
        Who.Text = p.Title;
        Who.ToolTip = p.Name;
        Aliases.Text = $"ID {p.Id}" + (p.Names.Length > 1 ? " · " + string.Join(" / ",p.Names.Skip(1)) : "");
        Aliases.ToolTip = Aliases.Text;
        Steam.Visibility = p.SteamId.Length == 17 ? Visibility.Visible : Visibility.Collapsed;
        Steam.ToolTip = p.SteamId;
        Star.IsChecked = p.Memo.Starred == 1;
        Note.Text = p.Memo.Note;
        var done = p.Games.Where(g => g.State == "ended").ToArray();
        Totals.Text = p.Self ? $"{done.Length} completed matches" :
            $"{done.Count(g => g.Team == g.Side)} as ally    ·    {done.Count(g => g.Team != g.Side)} as opponent    ·    completed";
        trend = done.Where(g => g.After.HasValue).Take(30).Reverse().Select(g => g.After!.Value).ToArray();
        TrendLabel.Text = trend.Length == 0 ? "No verified post-match Elo yet" :
            $"Elo · last {trend.Length} reports     {trend[0]:0} → {trend[^1]:0}";
        DrawChart();
        Matches.ItemsSource = p.Games;
        Matches.SelectedIndex = 0;
    }
    void ChartChanged(object sender,SizeChangedEventArgs e) => DrawChart();
    void DrawChart()
    {
        Chart.Children.Clear();
        Chart.Visibility = trend.Length == 0 ? Visibility.Collapsed : Visibility.Visible;
        if (trend.Length == 0 || Chart.ActualWidth < 10) return;
        var line = new Polyline { Stroke = (Brush)FindResource("Accent"), StrokeThickness = 2 };
        Chart.Children.Add(line);
        double low = trend.Min(), range = trend.Max()-low;
        for (int i=0;i<trend.Length;i++)
        {
            double x = 5+(Chart.ActualWidth-10)*i/Math.Max(1,trend.Length-1);
            double y = range == 0 ? 27 : 49-44*(trend[i]-low)/range;
            line.Points.Add(new Point(x,y));
            var dot = new Ellipse { Width=6, Height=6, Fill=line.Stroke, ToolTip=$"Elo {trend[i]:0}" };
            Canvas.SetLeft(dot,x-3); Canvas.SetTop(dot,y-3); Chart.Children.Add(dot);
        }
    }
    void ChooseMatch(object sender,SelectionChangedEventArgs e)
    {
        if (Matches.SelectedItem is not Game game) return;
        Fight.Text = $"MATCH  #{game.Fight}";
        Roster.ItemsSource = people.SelectMany(p => p.Games).Where(g => g.Fight == game.Fight).OrderBy(g => g.Team).ToArray();
    }
    void Jump(object sender,SelectionChangedEventArgs e)
    {
        if (Roster.SelectedItem is not Game g) return;
        Filter.Clear(); StarFilter.IsChecked = false; FilterPlayers(g.Player);
        Matches.SelectedItem = g;
    }
    async void Save(object sender,RoutedEventArgs e)
    {
        if (Players.SelectedItem is not Person p || loading) return;
        var memo = new Memo(p.Id,Note.Text,Star.IsChecked == true ? 1 : 0);
        Body.IsEnabled = ImportButton.IsEnabled = Accounts.IsEnabled = false;
        try
        {
            await client.Request("history_note",new { owner,player=p.Id,note=memo.Note,starred=memo.Starred==1 });
            people[Array.IndexOf(people,p)] = p with { Memo=memo };
            FilterPlayers(p.Id);
            Feedback.Text = "Saved locally. Refresh the game roster to update watchlist marks.";
        }
        catch (Exception ex) { Feedback.Text = ex.Message; }
        finally { Body.IsEnabled = ImportButton.IsEnabled = Accounts.IsEnabled = true; }
    }
    void OpenSteam(object sender,RoutedEventArgs e)
    {
        if (Players.SelectedItem is Person p && p.SteamId.Length == 17 && p.SteamId.All(char.IsAsciiDigit))
            MainWindow.OpenSite(this,"https://steamcommunity.com/profiles/"+p.SteamId);
    }
    async void Import(object sender,RoutedEventArgs e) => await Load(true);
    void Terms(object sender,RoutedEventArgs e) => MainWindow.ShowTerms(this);
}
