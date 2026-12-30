using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Data;
using System.Windows.Shapes;

namespace BrokenArrowElo;

public partial class MainWindow
{
    sealed record QueueGroup(Rating[] Players, int Score, int Count);
    readonly List<QueueGroup> chains = new();
    Point[] chainPositions = [];

    void UpdateChains()
    {
        chains.Clear();
        chainPositions = [];
        ChainCanvas.Children.Clear();
        foreach (var row in Ratings) row.QueueScore = null;
        if (history is JsonElement report && current != null && SameHistory(current))
        {
            foreach (var group in report.GetProperty("links").EnumerateArray())
            {
                var ids = group.GetProperty("ids").EnumerateArray().Select(x => x.GetString()).ToHashSet();
                var members = Ratings.Where(r => r.MatchType == "local roster ID" && ids.Contains(r.PlayerId)).ToArray();
                if (members.Length < 2 || members.Length != ids.Count || members.Select(r => r.PlayerId).Distinct().Count() != ids.Count) continue;
                var score = group.GetProperty("score").GetInt32();
                foreach (var member in members) member.QueueScore = score;
                chains.Add(new(members, score, group.GetProperty("count").GetInt32()));
            }
        }
        // Sort only the dashboard view. Keep Ratings, editor slots and
        // the original ID order intact for partial results and corrections.
        var view = (ListCollectionView)CollectionViewSource.GetDefaultView(Ratings);
        var selected = SelectedRating;
        PlayersTable.CanUserSortColumns = chains.Count == 0;
        if (chains.Count == 0) view.CustomSort = null;
        else
        {
            var order = new Dictionary<Rating, int>();
            foreach (var row in Ratings)
            {
                if (order.ContainsKey(row)) continue;
                var group = chains.FirstOrDefault(g => g.Players.Contains(row));
                foreach (var member in group?.Players ?? [row]) order.TryAdd(member, order.Count);
            }
            foreach (var column in PlayersTable.Columns) column.SortDirection = null;
            view.CustomSort = Comparer<Rating>.Create((a, b) => order[a].CompareTo(order[b]));
        }
        if (selected != null && Ratings.Contains(selected)) SelectedRating = selected;
        ChainCanvas.InvalidateArrange();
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
        if (chains.Count == 0 || !ChainCanvas.IsVisible || !PlayersTable.IsArrangeValid) return;
        var positions = new List<Point>();
        foreach (var group in chains)
        foreach (var player in group.Players)
        {
            if (PlayersTable.ItemContainerGenerator.ContainerFromItem(player) is not DataGridRow row || !row.IsArrangeValid ||
                FindAvatar(row) is not Border avatar || !avatar.IsArrangeValid)
            {
                chainPositions = [];
                if (ChainCanvas.Children.Count > 0) ChainCanvas.Children.Clear();
                return;
            }
            positions.Add(avatar.TranslatePoint(new Point(avatar.ActualWidth / 2, avatar.ActualHeight / 2), ChainCanvas));
        }
        if (positions.SequenceEqual(chainPositions)) return;
        chainPositions = positions.ToArray();
        ChainCanvas.Children.Clear();
        int offset = 0;
        for (int lane = 0; lane < chains.Count; lane++)
        {
            var group = chains[lane];
            var centers = positions.Skip(offset).Take(group.Players.Length).OrderBy(p => p.Y).ToArray();
            offset += centers.Length;
            string color = lane == 0 ? "Alpha" : "Bravo";
            string tip = string.Join("  ·  ", group.Players.Select(p => p.Player)) +
                $"\n{Locale.T("Queue score")} {group.Score}/100   ·   {Locale.T("Same side")} {group.Count}\n" +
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
                ChainCanvas.Children.Add(icon);
            }
        }
    }
}
