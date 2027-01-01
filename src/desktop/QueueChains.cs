using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Data;
using System.Windows.Shapes;

namespace BrokenArrowElo;

public partial class MainWindow
{
    sealed record QueueGroup(Rating[] Players, int? Score, int Count);
    readonly List<QueueGroup> chains = new();
    Point[] chainPositions = [];

    readonly List<QueueGroup> ownChains = new();
    Point[] ownPositions = [];

    void UpdateChains()
    {
        var selected = SelectedRating;
        chainPositions = ownPositions = [];
        JsonElement? enemy = current != null && SameHistory(current) ? history : current?.SessionHistory;
        UpdateSide(Ratings, chains, ChainCanvas, enemy);
        UpdateSide(OwnRatings, ownChains, OwnChainCanvas,
            enemy is JsonElement data && data.TryGetProperty("own", out var own) ? own : null);
        PlayersTable.CanUserSortColumns = chains.Count == 0;
        if (chains.Count > 0)
            foreach (var column in PlayersTable.Columns) column.SortDirection = null;
        if (selected != null && Ratings.Contains(selected)) SelectedRating = selected;
    }

    static void UpdateSide(IList<Rating> rows, List<QueueGroup> groups, Canvas canvas, JsonElement? side)
    {
        groups.Clear();
        canvas.Children.Clear();
        foreach (var row in rows) row.QueueScore = null;
        if (side is JsonElement report)
        {
            foreach (var group in report.GetProperty("links").EnumerateArray())
            {
                var ids = group.GetProperty("ids").EnumerateArray().Select(x => x.GetString()).ToHashSet();
                var members = rows.Where(r => r.MatchType == "local roster ID" && ids.Contains(r.PlayerId)).ToArray();
                if (members.Length < 2 || members.Length != ids.Count || members.Select(r => r.PlayerId).Distinct().Count() != ids.Count) continue;
                int? score = group.GetProperty("score").ValueKind==JsonValueKind.Number ? group.GetProperty("score").GetInt32() : null;
                foreach (var member in members) member.QueueScore = score;
                groups.Add(new(members, score, group.GetProperty("count").GetInt32()));
            }
        }
        // Preserve original roster slots for lookups and edits.
        var view = (ListCollectionView)CollectionViewSource.GetDefaultView(rows);
        if (groups.Count == 0) view.CustomSort = null;
        else
        {
            var order = new Dictionary<Rating, int>();
            foreach (var row in rows)
            {
                if (order.ContainsKey(row)) continue;
                var group = groups.FirstOrDefault(g => g.Players.Contains(row));
                foreach (var member in group?.Players ?? [row]) order.TryAdd(member, order.Count);
            }
            view.CustomSort = Comparer<Rating>.Create((a, b) => order[a].CompareTo(order[b]));
        }
        canvas.InvalidateArrange();
    }

    static Border? FindAvatar(DependencyObject root)
    {
        if (root is Border { Name: "PlayerAvatar" } avatar) return avatar;
        for (int i = 0; i < VisualTreeHelper.GetChildrenCount(root); i++)
            if (FindAvatar(VisualTreeHelper.GetChild(root, i)) is Border found) return found;
        return null;
    }

    void ChainLayoutUpdated(object? sender, EventArgs args)
    {
        DrawSide(PlayersTable, ChainCanvas, chains, ref chainPositions);
        DrawSide(OwnPlayersList, OwnChainCanvas, ownChains, ref ownPositions);
    }

    static void DrawSide(ItemsControl list, Canvas canvas, List<QueueGroup> chains, ref Point[] chainPositions)
    {
        if (chains.Count == 0 || !canvas.IsVisible || !list.IsArrangeValid) return;
        var positions = new List<Point>();
        foreach (var group in chains)
        foreach (var player in group.Players)
        {
            var row = list.ItemContainerGenerator.ContainerFromItem(player) as FrameworkElement;
            var target = row is DataGridRow gridRow ? FindAvatar(gridRow) : row;
            if (target == null || !target.IsArrangeValid)
            {
                chainPositions = [];
                if (canvas.Children.Count > 0) canvas.Children.Clear();
                return;
            }
            positions.Add(target.TranslatePoint(new Point(list is DataGrid ? target.ActualWidth / 2 : 11, target.ActualHeight / 2), canvas));
        }
        if (positions.SequenceEqual(chainPositions)) return;
        chainPositions = positions.ToArray();
        canvas.Children.Clear();
        int offset = 0;
        for (int lane = 0; lane < chains.Count; lane++)
        {
            var group = chains[lane];
            var centers = positions.Skip(offset).Take(group.Players.Length).OrderBy(p => p.Y).ToArray();
            offset += centers.Length;
            string color = lane == 0 ? "Alpha" : "Bravo";
            string tip = string.Join("  ·  ", group.Players.Select(p => p.Player)) +
                (group.Score.HasValue ? $"\n{Locale.T("Queue score")} {group.Score}/100" : $"\n{Locale.Privacy("RepeatFive")}") +
                $"   ·   {Locale.T("Same side")} {group.Count}\n" +
                Locale.T("Possible shared queue for this match. The score measures repeat teaming, not a verified party probability.");
            for (int i = 1; i < centers.Length; i++)
            {
                var a = centers[i - 1];
                var b = centers[i];
                double size = Math.Clamp(b.Y - a.Y - 34, 14, 20);
                var link = new Path
                {
                    Data = Geometry.Parse("M7,10 V7 A5,5 0 0 1 17,7 V10 A5,5 0 0 1 14,14.58 " +
                                          "M17,14 V17 A5,5 0 0 1 7,17 V14 A5,5 0 0 1 10,9.42 M12,8 V16"),
                    StrokeThickness = 2.4, StrokeStartLineCap = PenLineCap.Round, StrokeEndLineCap = PenLineCap.Round
                };
                link.SetResourceReference(Shape.StrokeProperty, color);
                var frame = new Grid { Width = 24, Height = 24, Background = Brushes.Transparent };
                frame.Children.Add(link);
                var icon = new Viewbox { Width = size, Height = size, Child = frame, ToolTip = tip };
                System.Windows.Automation.AutomationProperties.SetName(icon, tip);
                Canvas.SetLeft(icon, (a.X + b.X - size) / 2);
                Canvas.SetTop(icon, (a.Y + b.Y - size) / 2);
                canvas.Children.Add(icon);
            }
        }
    }
}
