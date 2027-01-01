using System.Text.Json;
using System.Windows;
using System.Windows.Controls;

namespace BrokenArrowElo;

public partial class MainWindow
{
    static readonly Dictionary<string,string> Permissions = new()
    {
        ["AutoAfterOcr"]="LookUpNewPlayersAutomatically", ["ThirdPartyApis"]="CommunityApis",
        ["WatchClipboard"]="PreviewNewClipboardImages",
        ["WatchNew"]="WatchNewSteamScreenshots", ["WatchLogs"]="ReadEnemyTeamsFromGameLogs",
        ["SaveHistory"]="SaveHistory", ["OverlayEnabled"]="Overlay", ["OverlayGameOnly"]="GameOnly"
    };

    string ConsentTitle(string name) => name == "OverlayGameOnly" ? Locale.Privacy("Outside") :
        (string)FindResource("Ui." + Permissions[name]);

    Window PrivacyDialog(string title, StackPanel body, int width, Window? owner = null)
    {
        var w = new Window { Owner=owner ?? this, Title=title, Width=width, SizeToContent=SizeToContent.Height,
            MaxHeight=SystemParameters.WorkArea.Height * .85, ShowInTaskbar=false,
            WindowStartupLocation=WindowStartupLocation.CenterOwner, ResizeMode=ResizeMode.NoResize,
            Content=new ScrollViewer { Content=body, VerticalScrollBarVisibility=ScrollBarVisibility.Auto } };
        w.SetResourceReference(BackgroundProperty,"Base");
        w.SetResourceReference(ForegroundProperty,"Ink");
        ((ScrollViewer)w.Content).SetResourceReference(BackgroundProperty,"Base");
        return w;
    }

    static Button PrivacyButton(string label) => new() { Content=label, Padding=new Thickness(12,6,12,6), Margin=new Thickness(4) };
    static TextBlock Paragraph(string label) => new() { Text=label, TextWrapping=TextWrapping.Wrap,
        FontSize=14, Margin=new Thickness(4,6,4,10) };

    bool AskPrivacy(string title, string message, Window? owner=null)
    {
        var body = new StackPanel { Margin=new Thickness(20) };
        var w = PrivacyDialog(title,body,500,owner);
        var heading = Paragraph(title);
        heading.FontSize=19;
        heading.SetResourceReference(ForegroundProperty,"Accent");
        body.Children.Add(heading);
        body.Children.Add(Paragraph(message));
        var actions = new WrapPanel { HorizontalAlignment=HorizontalAlignment.Right };
        var cancel = PrivacyButton((string)FindResource("Ui.Cancel"));
        cancel.IsCancel=true;
        cancel.IsDefault=true;
        cancel.Click += (_,_) => w.DialogResult=false;
        var agree = PrivacyButton(Locale.Privacy("Accept"));
        agree.Click += (_,_) => w.DialogResult=true;
        actions.Children.Add(cancel);
        actions.Children.Add(agree);
        body.Children.Add(actions);
        return w.ShowDialog() == true;
    }

    void PrivacyClick(object sender, RoutedEventArgs e)
    {
        if (Busy) return;
        Busy=true;
        try { BuildPrivacy().ShowDialog(); }
        finally { Busy=false; }
    }

    Window BuildPrivacy()
    {
        var body = new StackPanel { Margin=new Thickness(20) };
        var w = PrivacyDialog(Locale.Privacy("Title"),body,620);
        body.Children.Add(Paragraph(Locale.Privacy("Info")));
        void Section(string key)
        {
            var label = Paragraph(Locale.Privacy(key));
            label.FontWeight=FontWeights.SemiBold;
            label.SetResourceReference(ForegroundProperty,"Accent");
            body.Children.Add(label);
        }
        Section("Counters");
        var stats=engine.Activity;
        foreach (var provider in new[] { "Broken Arrow", "BATrace", "BattleGroup" })
        {
            var line = new DockPanel();
            string counts="0 / 0 / 0";
            if (stats.ValueKind==JsonValueKind.Object && stats.TryGetProperty(provider,out var values))
                counts=string.Join(" / ",new[] {"requests","failures","hits"}.Select(k=>values.GetProperty(k).GetInt32()));
            if (provider == "BATrace" && counts == "0 / 0 / 0") continue;
            var numbers=Paragraph(counts);
            DockPanel.SetDock(numbers,Dock.Right);
            line.Children.Add(numbers);
            line.Children.Add(Paragraph(provider));
            body.Children.Add(line);
        }
        Section("Permissions");
        var active=new StackPanel();
        body.Children.Add(active);
        void RefreshPermissions()
        {
            active.Children.Clear();
            foreach (string name in Permissions.Keys)
            {
                var prop=typeof(Settings).GetProperty(name)!;
                bool safe=name=="OverlayGameOnly";
                if ((bool)prop.GetValue(Preferences)! == safe) continue;
                var row=new DockPanel();
                var revoke=PrivacyButton(Locale.Privacy("Revoke"));
                revoke.Click+=(_,_)=> { prop.SetValue(Preferences,safe); RefreshPermissions(); };
                DockPanel.SetDock(revoke,Dock.Right);
                row.Children.Add(revoke);
                row.Children.Add(Paragraph(ConsentTitle(name)));
                active.Children.Add(row);
            }
            if (active.Children.Count==0) active.Children.Add(Paragraph(Locale.Privacy("Empty")));
        }
        RefreshPermissions();
        var buttons=new WrapPanel();
        body.Children.Add(buttons);
        var notice=Paragraph("");
        body.Children.Add(notice);
        bool erasing=false;
        w.Closing+=(_,args)=>args.Cancel=erasing;
        foreach (var key in new[] {"Profiles","History"})
        {
            var button=PrivacyButton(Locale.Privacy(key));
            buttons.Children.Add(button);
            button.Click+=async (_,_)=>{
                if (!AskPrivacy(Locale.Privacy(key),Locale.Privacy("Erase"+key),w)) return;
                erasing=true;
                body.IsEnabled=false;
                try
                {
                    journal?.Close();
                    if (journal!=null) throw new InvalidOperationException("Close player history first.");
                    if (key=="History") Preferences.SaveHistory=false;
                    await engine.Request(key=="History" ? "clear_history" : "clear_profiles");
                    ClearHistory();
                    SetResults([]);
                    SetOwnResults([]);
                    if (key=="Profiles")
                    {
                        mapRates.Clear(); factionBands.Clear();
                        nextMapFetch=factionExpiry=default;
                        NotifyMapRate(); NotifyGap();
                    }
                    notice.Text=Locale.Privacy(key)+" · "+Locale.Privacy("Done");
                }
                catch (Exception ex) { notice.Text=ex.Message; }
                finally { erasing=false; body.IsEnabled=true; RefreshPermissions(); }
            };
        }
        var close=PrivacyButton((string)FindResource("Ui.Close"));
        close.IsCancel=true;
        close.HorizontalAlignment=HorizontalAlignment.Right;
        close.Click+=(_,_)=>w.Close();
        body.Children.Add(close);
        return w;
    }
}
