using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Input;

namespace BrokenArrowElo;

public partial class OverlayFace : Grid
{
    public OverlayFace() => InitializeComponent();

    internal void SetLocked(bool locked)
    {
        LockState.Text = locked ? "🔒  Ctrl+Shift+L" : "✥  Ctrl+Shift+L";
        Handle.Cursor = locked ? Cursors.Arrow : Cursors.SizeAll;
        Tools.Visibility = WidthGrip.Visibility = Grip.Visibility = locked ? Visibility.Collapsed : Visibility.Visible;
    }

    MatchOverlay? Host => Window.GetWindow(this) as MatchOverlay;
    void MoveOverlay(object sender, MouseButtonEventArgs e) => Host?.MoveOverlay(sender,e);
    void ResizeOverlay(object sender, DragDeltaEventArgs e) => Host?.ResizeOverlay(sender,e);
    void ScaleOverlay(object sender, DragDeltaEventArgs e) => Host?.ScaleOverlay(sender,e);
    void CycleMode(object sender, RoutedEventArgs e) => Host?.CycleMode(sender,e);
    void HideOverlay(object sender, RoutedEventArgs e) => Host?.HideOverlay(sender,e);
}

public partial class MainWindow
{
    void RefreshSimulation()
    {
        Rating[] Team(string[] names, int average) => names.Select((name,i) => new Rating {
            WarningPercent=Preferences.DeserterWarningPercent, MatchedName=name, QueriedName=name, Elo=average+80-i*40, Status="current_elo",
            RankedWins=56-i*2, RankedTotal=100, RankedGames=100, RankedLeaves=i+1,
            TrackerLevel=i switch { 0=>100, 4=>9, _=>90-i*8 }
        }).ToArray();
        Simulation.DataContext = new
        {
            Preferences, OwnTeamTitle=TeamTitle("Alpha",true), EnemyTeamTitle=TeamTitle("Bravo",false),
            OwnTeamBrush=TeamBrush("A"), EnemyTeamBrush=TeamBrush("B"),
            OwnAverageLabel="2140", AverageLabel="2080", OwnWinEstimate="59%", EnemyWinEstimate="41%",
            OwnShare=new GridLength(59,GridUnitType.Star), EnemyShare=new GridLength(41,GridUnitType.Star),
            GapLabel="+60", OwnRankedRate=Locale.T("WR")+" 52%", EnemyRankedRate=Locale.T("WR")+" 52%",
            OwnDeserterLabel=Locale.T("Deserter")+" 3%", DeserterLabel=Locale.T("Deserter")+" 3%",
            OwnRatings=Team(["Kite","Echo","Reef","Flint","Sable North"],2140),
            Ratings=Team(["Pine","Rook","Mica","Iris","Vale"],2080)
        };
        Simulation.SetLocked(Preferences.OverlayLocked);
    }
}
