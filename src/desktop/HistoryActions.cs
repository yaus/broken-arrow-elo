using System.Diagnostics;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;

namespace BrokenArrowElo;

public partial class MainWindow
{
    HistoryWindow? journal;

    void HistoryWindowClick(object sender, RoutedEventArgs e)
    {
        if (journal == null)
        {
            journal = new HistoryWindow(current?.LocalAccount ?? "", SelectedRating?.PlayerId ?? "") { Owner=this };
            journal.Closed += (_,_) => journal=null;
            journal.Show();
        }
        else
        {
            if (journal.WindowState == WindowState.Minimized) journal.WindowState = WindowState.Normal;
            journal.Activate();
        }
    }

    void TermsClick(object sender, RoutedEventArgs e) => ShowTerms(this);

    internal static void OpenSite(Window owner, string url)
    {
        if (Application.Current.MainWindow is MainWindow main && main.Preferences.Offline)
        { MessageBox.Show(owner, Locale.Privacy("Offline")); return; }
        try { Process.Start(new ProcessStartInfo(url) { UseShellExecute=true }); }
        catch (Exception ex) { MessageBox.Show(owner,ex.Message); }
    }

    internal static void ShowTerms(Window owner) => BuildTerms(owner).ShowDialog();

    static Window BuildTerms(Window owner)
    {
        var panel = new StackPanel { Margin=new Thickness(23) };
        var dialog = new Window { Owner=owner, Title=Locale.T("API terms and privacy"), Width=650, Height=620,
            WindowStartupLocation=WindowStartupLocation.CenterOwner, ShowInTaskbar=false,
            Content=new ScrollViewer { Content=panel, VerticalScrollBarVisibility=ScrollBarVisibility.Auto } };
        dialog.SetResourceReference(BackgroundProperty,"Base");
        ((ScrollViewer)dialog.Content).SetResourceReference(Control.BackgroundProperty,"Base");
        dialog.SetResourceReference(ForegroundProperty,"Ink");
        void Section(string title,string body,params (string Text,string Url)[] sites)
        {
            var heading = new TextBlock { Text=title, FontSize=17, FontWeight=FontWeights.SemiBold };
            heading.SetResourceReference(ForegroundProperty,"Accent");
            panel.Children.Add(heading);
            panel.Children.Add(new TextBlock { Text=body, TextWrapping=TextWrapping.Wrap, Margin=new Thickness(0,6,0,8) });
            var links = new WrapPanel { Margin=new Thickness(0,0,0,16) };
            foreach (var site in sites)
            {
                var link = new Button { Content=site.Text+" ↗", ToolTip=site.Url, Padding=new Thickness(10,5,10,5),
                    Margin=new Thickness(0,0,6,4) };
                link.Click += (_,_) => OpenSite(dialog,site.Url);
                links.Children.Add(link);
            }
            panel.Children.Add(links);
        }
        Section("Local player history", "Log rosters, IDs, names, maps, match status, verified rating changes and notes are stored in history.sqlite3 under %LOCALAPPDATA%/BrokenArrowElo. No chat or images are stored in this database. Turning off local recording stops new automatic entries. Import is manual.");
        Section("Steam · Valve", "Steam screenshots are read locally. Opening a profile sends its Steam ID to Steam in your browser. This build makes no Steam Web API calls and includes no API key. Steam is a trademark of Valve Corporation.",
            ("Web API terms","https://steamcommunity.com/dev/apiterms"),("Subscriber agreement","https://store.steampowered.com/subscriber_agreement/"),("Privacy","https://store.steampowered.com/privacy_agreement/"));
        Section("Broken Arrow · game services", "The app may send match IDs to s3.brokenarrowgame.tech and known Steam IDs to api.brokenarrowgame.tech, even when community APIs are off. The game EULA and publisher terms are references. We could not verify a public API license for these endpoints.",
            ("Game EULA","https://store.steampowered.com/eula/1604270_eula_0"),("Slitherine terms","https://www.slitherine.com/terms-of-use"));
        Section("Optional third-party services", "Off by default. BATrace provides name and player searches. BattleGroup supplies profiles, maps and faction statistics. Requests may include names, game IDs, Steam IDs and match IDs. Born2Battle opens in your browser and may receive the selected game ID. These are provider sites. We could not verify public API licenses. Check each provider’s current terms before use.",
            ("BATrace","https://dash.batrace.top/"),("BattleGroup","https://battlegroup.website/en/"),("Born2Battle","https://born2battle.net/en/"));
        Section("Independent companion", "No affiliation or endorsement by Valve, the game publisher or any tracker. No rights to provider data are granted by this app. External links open only when selected.");
        return dialog;
    }

    async Task CheckLocalHistory(string directory, Dictionary<string, object?> report)
    {
        var history = new HistoryWindow("99","100",true) { Owner=this, ShowActivated=false };
        var terms = BuildTerms(this);
        terms.ShowActivated = false;
        try
        {
            history.Show();
            var games = Enumerable.Range(0,3).SelectMany(i => Enumerable.Range(0,10).Select(j =>
                new HistoryWindow.Game((300-i).ToString(),1780000000-i*86400,"Harbor","ended","Alpha",
                    (99+j).ToString(),j==1 ? (i==2 ? "Old alias" : "Pilot ★") : "Player "+j,
                    j<5 ? "Alpha" : "Bravo",1940-i*15,1955-i*15))).ToArray();
            history.Populate(new("99",[new("99","Player 0")],games,[new("100","Remember this player",1)],new()));
            await SettleLayout();
            history.UpdateLayout();
            if (history.Players.TranslatePoint(new Point(), history).X >= history.Matches.TranslatePoint(new Point(), history).X ||
                history.Matches.TranslatePoint(new Point(), history).X >= history.Roster.TranslatePoint(new Point(), history).X)
                throw new InvalidOperationException("History panels overlap.");
            if (history.Roster.Items.Count != 10 || history.Matches.Items.Count != 3 || history.Star.IsChecked != true)
                throw new InvalidOperationException("History selection failed.");
            RenderVisual((FrameworkElement)history.Content,System.IO.Path.Combine(directory,"history.png"));
            foreach (var query in new[] { "Old alias", "100", "Pilot ★" })
            {
                history.Filter.Text = query;
                if (history.Players.Items.Count != 1 || !history.Who.Text.Contains("Pilot"))
                    throw new InvalidOperationException("Local history search failed.");
            }
            terms.Show();
            await SettleLayout();
            terms.UpdateLayout();
            RenderVisual((FrameworkElement)terms.Content,System.IO.Path.Combine(directory,"terms.png"));
            report["local_history_and_terms_checked"] = true;
        }
        finally { terms.Close(); history.Close(); }
    }
}
