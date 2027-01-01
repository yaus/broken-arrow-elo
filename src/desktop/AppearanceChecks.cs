using System.IO;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Input;
using System.Windows.Media.Imaging;
using System.Windows.Threading;

namespace BrokenArrowElo;

public partial class MainWindow
{
    // Compare the actual WPF brush colors, including fills derived from a palette's seed.
    static double Contrast(SolidColorBrush first, SolidColorBrush second)
    {
        static double Linear(byte channel)
        {
            double value = channel / 255d;
            return value <= .04045 ? value / 12.92 : Math.Pow((value + .055) / 1.055, 2.4);
        }
        static double Luminance(Color c) => .2126 * Linear(c.R) + .7152 * Linear(c.G) + .0722 * Linear(c.B);
        double x = Luminance(first.Color), y = Luminance(second.Color);
        return (Math.Max(x, y) + .05) / (Math.Min(x, y) + .05);
    }

    internal static double CheckTextContrast(ColorScheme scheme)
    {
        double minimum = double.MaxValue;
        void Check(string foreground, string background)
        {
            double ratio = Contrast(scheme[foreground], scheme[background]);
            if (ratio < 4.5)
                throw new InvalidOperationException($"{scheme.Name} {foreground}/{background} contrast is {ratio:F2}.");
            minimum = Math.Min(minimum, ratio);
        }
        foreach (var fill in new[] { "Base", "Sidebar", "Panel", "Field", "Stripe", "Header", "SelectedFill", "Hover", "ControlFill" })
            foreach (var text in new[] { "Ink", "Muted", "Accent", "Danger", "Positive", "Secondary" })
                Check(text, fill);
        foreach (var role in new[] { "Danger", "Secondary", "Positive", "Alpha", "Bravo" })
        {
            Check(role, role + "Fill");
            Check("Muted", role + "Fill");
        }
        Check("OnAccent", "Accent");
        return Math.Round(minimum, 2);
    }

    async Task SettleLayout()
    {
        await Dispatcher.InvokeAsync(() => { }, DispatcherPriority.ApplicationIdle);
        UpdateLayout();
    }

    async Task CheckAppearance(string directory, Dictionary<string, object?> report, Action checkFiveRows, BitmapSource sample)
    {
        var defaults = JsonSerializer.Deserialize<Settings>("{}", Wire.Options)!;
        if (defaults.ThirdPartyApis || new EngineClient().ThirdPartyApis)
            throw new InvalidOperationException("Community APIs must be opt-in.");
        defaults.ThirdPartyApis = true;
        if (!JsonSerializer.Deserialize<Settings>(JsonSerializer.Serialize(defaults, Wire.Options), Wire.Options)!.ThirdPartyApis)
            throw new InvalidOperationException("API preference was lost.");
        report["third_party_default_off"] = true;
        var legacy = JsonSerializer.Deserialize<Settings>("""{"auto_after_ocr":true,"watch_logs":true,"watch_new":true,"watch_clipboard":true,"save_history":true,"third_party_apis":true,"auto_together":true,"overlay_enabled":true,"overlay_game_only":false}""", Wire.Options)!;
        int prompts = 0;
        bool accept = false;
        legacy.PrepareConsent(_ => { prompts++; return accept; });
        foreach (string key in new[] { "AutoAfterOcr", "WatchLogs", "WatchNew", "WatchClipboard", "SaveHistory", "ThirdPartyApis", "AutoTogether", "OverlayEnabled", "OverlayGameOnly" })
        {
            var prop = typeof(Settings).GetProperty(key)!;
            bool risk = key != "OverlayGameOnly";
            bool Enabled() => (bool)prop.GetValue(legacy)! == risk;
            prompts = 0;
            accept = false;
            if (Enabled()) throw new InvalidOperationException("Legacy consent " + key);
            prop.SetValue(legacy, risk);
            if (Enabled() || prompts != 1) throw new InvalidOperationException("Decline " + key);
            accept = true;
            prop.SetValue(legacy, risk);
            if (!Enabled() || prompts != 2) throw new InvalidOperationException("Accept " + key);
            var savedConsent = JsonSerializer.Deserialize<Settings>(JsonSerializer.Serialize(legacy, Wire.Options), Wire.Options)!;
            savedConsent.PrepareConsent(_ => throw new InvalidOperationException("Unexpected startup prompt"));
            if ((bool)prop.GetValue(savedConsent)! != risk) throw new InvalidOperationException("Save " + key);
            prop.SetValue(legacy, !risk);
            if (Enabled() || prompts != 2) throw new InvalidOperationException("Disable " + key);
        }
        var offline = new Settings { ThirdPartyApis=true, AutoAfterOcr=true, AutoTogether=true, Offline=true };
        offline.ThirdPartyApis=true;
        offline.Offline=false;
        if (offline.ThirdPartyApis || offline.AutoAfterOcr || offline.AutoTogether)
            throw new InvalidOperationException("Offline permissions restored unexpectedly.");
        var oldPermissions = new Settings { ConsentVersion=1, AutoTogether=true, ThirdPartyApis=true };
        oldPermissions.PrepareConsent(_=>false);
        if (oldPermissions.AutoTogether || !oldPermissions.ThirdPartyApis) throw new InvalidOperationException("Team permission migration failed.");
        report["consent_checked"] = true;
        var promptsByLanguage = new HashSet<string>();
        var ocr = Preferences.OcrLanguage;
        foreach (var (code, caption, label) in new[] { ("zh-Hant", "設定", "目前 Elo"), ("zh-Hans", "设置", "当前 Elo"),
            ("es", "Ajustes", "Elo actual"),
            ("fr", "Options", "Elo actuel"),
            ("de", "Optionen", "Profil-Elo"),
            ("ru", "Настройки", "Тек. Elo"),
            ("ja", "設定", "現在Elo"),
            ("ko", "설정", "현재 Elo"), ("en", "Settings", "Profile Elo") })
        {
            LocalePicker.SelectedValue = code;
            await Dispatcher.InvokeAsync(() => { }, DispatcherPriority.ApplicationIdle);
            if (!promptsByLanguage.Add(Locale.Privacy("Responsibility")) ||
                Permissions.Keys.Any(k => string.IsNullOrEmpty(Locale.Privacy(k)) || string.IsNullOrEmpty(ConsentTitle(k))))
                throw new InvalidOperationException("Missing consent translation: " + code);
            var privacy = BuildPrivacy();
            privacy.Show();
            privacy.UpdateLayout();
            privacy.Close();
            report["privacy_locales"] = promptsByLanguage.Count;
            var row = new Rating { Status = "current_elo", MatchedName = "Settings" };
            var stored = JsonSerializer.Deserialize<Settings>(JsonSerializer.Serialize(Preferences, Wire.Options), Wire.Options);
            if (PlayersTable.Columns[0].Header as string != Locale.T("PLAYER") ||
                PlayersTable.Columns[1].Header as string != Locale.T("WIN RATE") ||
                PlayersTable.Columns[6].Header as string != Locale.T("STATUS") ||
                SettingsCaption.Text != caption || row.StatusLabel != label || row.Player != "Settings" ||
                stored?.UiLanguage != code || Preferences.OcrLanguage != ocr)
                throw new InvalidOperationException($"Locale switch failed for {code}: {SettingsCaption.Text}, {row.StatusLabel}, {stored?.UiLanguage}");
            checkFiveRows();
            if (Locale.Resolve("auto", new(code)) != code || Locale.T("Queue score") == "Queue score" && code != "en")
                throw new InvalidOperationException($"Locale fallback failed for {code}");
            RenderContent(Path.Combine(directory, $"locale-{code}.png"));
        }
        if (Locale.Resolve("auto", new("zh-HK")) != "zh-Hant" || Locale.Resolve("auto", new("zh-CN")) != "zh-Hans"
            || Locale.Resolve("auto", new("fr-CA")) != "fr" || Locale.Resolve("auto", new("sv-SE")) != "en") throw new InvalidOperationException("Windows language fallback failed");
        report["locales_checked"] = Locale.Choices.Length - 1;
        string saved = Preferences.Palette;
        bool savedMatch = Preferences.MatchIcon;
        Preferences.MatchIcon = true;
        var colors = new HashSet<Color>();
        var iconPaths = Directory.CreateDirectory(Path.Combine(directory, "icons"));
        var iconHashes = new HashSet<string>();
        var ratios = new Dictionary<string, double>();
        if (new Settings { Palette = "obsolete" }.Palette != "Cyber" || new Settings { Palette = "ember" }.Palette != "Ember")
            throw new InvalidOperationException("Scheme fallback changed.");
        var rowBefore = SelectedRating;
        AppearanceButton.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        await SettleLayout();
        if (!SchemePopup.IsOpen || QuickPicker.SelectedValue as string != saved)
            throw new InvalidOperationException($"Quick picker open={SchemePopup.IsOpen}, selected={QuickPicker.SelectedValue}, expected={saved}.");
        QuickPicker.SelectedItem = ColorScheme.Resolve(saved == "Harbor" ? "Daylight" : "Harbor");
        await SettleLayout();
        if (!OverviewPage.IsVisible || SelectedRating != rowBefore || saved == Preferences.Palette ||
            SchemePanel.Background != ColorScheme.Resolve(Preferences.Palette)["Panel"])
            throw new InvalidOperationException("Quick picker interrupted the current roster.");
        var buttonCorner = AppearanceButton.PointToScreen(new Point(AppearanceButton.ActualWidth, AppearanceButton.ActualHeight));
        var popupCorner = SchemePanel.PointToScreen(new Point(SchemePanel.ActualWidth, 0));
        var scale = VisualTreeHelper.GetDpi(this);
        double horizontalError = Math.Abs(popupCorner.X - buttonCorner.X) / scale.DpiScaleX;
        double gap = (popupCorner.Y - buttonCorner.Y) / scale.DpiScaleY;
        if (horizontalError > 2 || gap < 0 || gap > 12)
            throw new InvalidOperationException($"Quick picker offset is wrong: {horizontalError:F1} horizontal, {gap:F1} vertical.");
        report["scheme_anchor_checked"] = true;
        RenderVisual(SchemePanel, Path.Combine(directory, "quick-picker.png"));
        var escape = new KeyEventArgs(Keyboard.PrimaryDevice, PresentationSource.FromVisual(SchemePanel), Environment.TickCount, Key.Escape)
        { RoutedEvent = Keyboard.PreviewKeyDownEvent };
        SchemePanel.RaiseEvent(escape);
        await SettleLayout();
        if (!escape.Handled || SchemePopup.IsOpen || SelectedRating != rowBefore)
            throw new InvalidOperationException("The Escape key did not dismiss the quick picker.");
        AppearanceButton.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        await SettleLayout();
        QuickPicker.SelectedItem = ColorScheme.Resolve(saved);
        GalleryLink.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        await SettleLayout();
        report["switch_inside_match_checked"] = true;
        report["scheme_escape_checked"] = true;
        if (!PalettePicker.IsVisible || PalettePicker.Items.Count != ColorScheme.All.Count || Preferences.Palette != saved)
            throw new InvalidOperationException("Color scheme shortcut failed.");

        var previous = (Preferences.OverlayMode, Preferences.OverlayOpacity, Preferences.OverlayWidth, Preferences.OverlayFontScale, Preferences.OverlayScale, Preferences.OverlayLocked);
        var enabled = Preferences.OverlayEnabled;
        OverlaySettingsCard.BringIntoView();
        int reviewed = 0;
        foreach (var palette in ColorScheme.All)
        {
            Preferences.Palette = palette.Name;
            for (int mode=0; mode<4; mode++)
            {
                Preferences.OverlayMode = mode;
                Preferences.OverlayWidth = mode switch { 0=>370, 1=>740, _=>454 };
                Preferences.OverlayOpacity = mode switch { 0=>0, 1=>1, 2=>.45, _=>.8 };
                Preferences.OverlayFontScale = mode switch { 0=>1.45, 1=>.85, _=>1 };
                Preferences.OverlayScale = mode switch { 0=>.9, 1=>1.6, _=>1.1 };
                Preferences.OverlayLocked = mode != 2;
                await SettleLayout();
                if (System.Windows.Documents.TextElement.GetFontSize(Simulation.OwnSummary) != Preferences.OverlayRate || Preferences.OverlayRate >= Preferences.OverlaySmall ||
                    OverlayLayoutPicker.SelectedIndex != mode || string.IsNullOrWhiteSpace(OverlayLayoutPicker.SelectionBoxItem?.ToString()) ||
                    !Simulation.IsVisible || Simulation.Plate.Background != palette["Panel"] ||
                    Simulation.Plate.Opacity != Preferences.OverlayOpacity || Simulation.Roster.IsVisible != (mode>=2) ||
                    Simulation.Tools.IsVisible == Preferences.OverlayLocked || Simulation.OwnRows.Items.Count != 5 ||
                    Simulation.EnemyRows.Items.Count != 5 || Simulation.OwnScore.Text != "2140" ||
                    Math.Abs(SimulatedBounds.ActualWidth-Preferences.OverlayWidth*Preferences.OverlayScale)>2 || Math.Abs(Simulation.ActualWidth-Preferences.OverlayWidth)>1 || Preferences.OverlayEnabled != enabled)
                    throw new InvalidOperationException($"Simulation failed for {palette.Name} layout {mode}");
                if (mode >= 2)
                {
                    foreach (var list in new[] { Simulation.OwnRows, Simulation.EnemyRows })
                    {
                        var positions = list.Items.Cast<Rating>().Select(player =>
                        {
                            var container = (ContentPresenter)list.ItemContainerGenerator.ContainerFromItem(player);
                            var cell = (Viewbox)list.ItemTemplate.FindName("WinCell", container);
                            return cell.TranslatePoint(new Point(), list).X;
                        }).ToArray();
                        if (positions.Max()-positions.Min()>1) throw new InvalidOperationException("WR cells are misaligned.");
                    }
                }
                if (palette.Name is "Cyber" or "Daylight" or "Blackout" or "Ember")
                {
                    SettingsPage.ScrollToVerticalOffset(OverlaySettingsCard.TranslatePoint(new Point(), SettingsPage).Y + SettingsPage.VerticalOffset);
                    await SettleLayout();
                    RenderContent(Path.Combine(directory, $"sim-{palette.Name}-{mode}.png"));
                }
                reviewed++;
            }
        }
        report["simulation_cases"]=reviewed;
        (Preferences.OverlayMode, Preferences.OverlayOpacity, Preferences.OverlayWidth, Preferences.OverlayFontScale, Preferences.OverlayScale, Preferences.OverlayLocked)=previous;
        Preferences.Palette=saved;
        PalettePicker.BringIntoView();
        await SettleLayout();

        // Change the theme with an open crop and tooltip to exercise separate WPF presentation sources.
        var crop = new Int32Rect(100, 50, 1280, 720);
        var previewWindow = new PreviewWindow(this, sample, DateTime.Now, (_, _) =>
            throw new InvalidOperationException("Changing themes approved a screenshot.")) { ShowActivated = false };
        var tip = new ToolTip { PlacementTarget = AppearanceButton, Content = "Change color scheme" };
        try
        {
            previewWindow.Show();
            previewWindow.SetSelection(crop);
            MatchIconToggle.IsChecked = false;
            foreach (var name in new[] { "Paper", "Cyber" })
            {
                Preferences.Palette = name;
                await SettleLayout();
                if (MenuLogo.Source != ColorScheme.Universal.Logo || Icon != ColorScheme.Universal.Icon.WindowIcon || previewWindow.Icon != Icon)
                    throw new InvalidOperationException("Universal icon changed across themes.");
            }
            IconCatalog.CheckFrames(ColorScheme.Universal, ColorScheme.Universal.Icon.WindowIcon.Decoder!.Frames);
            report["universal_icon_checked"] = true;
            MatchIconToggle.IsChecked = true;
            tip.IsOpen = true;
            foreach (var scheme in ColorScheme.All)
            {
                PalettePicker.SelectedItem = scheme;
                await SettleLayout();
                if (PalettePicker.ItemContainerGenerator.ContainerFromItem(scheme) is not ListBoxItem tile ||
                    !tile.IsSelected || tile.ActualWidth < 185 || tile.ActualHeight < 60)
                    throw new InvalidOperationException($"Scheme tile is missing or too small for {scheme.Name}.");
                if (Preferences.Palette != scheme.Name || Background != scheme["Base"] ||
                    JsonSerializer.Deserialize<Settings>(JsonSerializer.Serialize(Preferences, Wire.Options), Wire.Options)?.Palette != scheme.Name)
                    throw new InvalidOperationException($"Palette preference failed for {scheme.Name}.");
                if (previewWindow.Background != scheme["Base"] || previewWindow.Foreground != scheme["Ink"] ||
                    previewWindow.Selection != crop || tip.Foreground != scheme["Ink"] || tip.Background != scheme["Panel"])
                    throw new InvalidOperationException($"Preview or tooltip did not update for {scheme.Name}.");
                if (OpenLobby.Background != scheme["Accent"] || OpenLobby.Foreground != scheme["OnAccent"] ||
                    OcrLanguagePicker.Background != scheme["Field"] || OcrLanguagePicker.Foreground != scheme["Ink"])
                    throw new InvalidOperationException($"Capture button or language picker did not update for {scheme.Name}.");
                if (Icon != scheme.Icon.WindowIcon || MenuLogo.Source != scheme.Logo || previewWindow.Icon != Icon)
                    throw new InvalidOperationException($"A window retained the previous icon in {scheme.Name}.");
                var icons = scheme.Icon.WindowIcon.Decoder!.Frames;
                if (!icons.Select(frame => frame.PixelWidth).Order().SequenceEqual(CompanionIcon.Sizes) ||
                    icons.Any(frame => frame.PixelWidth != frame.PixelHeight))
                    throw new InvalidOperationException($"Windows icon sizes are missing in {scheme.Name}.");
                IconCatalog.CheckFrames(scheme, icons);
                var exported = scheme.Icon.Encode();
                File.WriteAllBytes(Path.Combine(iconPaths.FullName, $"{scheme.Name}.ico"), exported);
                iconHashes.Add(Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(exported)));
                colors.Add(scheme["Base"].Color);
                ratios.Add(scheme.Name, CheckTextContrast(scheme));
                if (scheme.Name is "Daylight" or "Blackout")
                {
                    RenderContent(Path.Combine(directory, $"settings-{scheme.Name}.png"));
                    RenderVisual((FrameworkElement)previewWindow.Content, Path.Combine(directory, $"clipboard-{scheme.Name}.png"));
                    RenderVisual(tip, Path.Combine(directory, $"tip-{scheme.Name}.png"));
                }
            }
        }
        finally { tip.IsOpen = false; previewWindow.Close(); }

        SelectPage(1);
        await SettleLayout();
        for (int i = 0; i < 5; i++)
        {
            if (ReviewRows.ItemContainerGenerator.ContainerFromIndex(i) is not FrameworkElement row ||
                row.TranslatePoint(new Point(0, row.ActualHeight), ReviewRows).Y > ReviewRows.ActualHeight + 1 ||
                row.ActualHeight < 63)
                throw new InvalidOperationException($"Review row {i+1} is clipped.");
        }
        RenderContent(Path.Combine(directory, "review-light.png"));
        SelectPage(0);
        foreach (var scheme in ColorScheme.All)
        {
            Preferences.Palette = scheme.Name;
            await SettleLayout();
            if (PlayersTable.Background != scheme["Panel"] || TeamPanel.Background != scheme["Panel"] ||
                PlayersTable.AlternatingRowBackground != scheme["Stripe"] ||
                (OwnMark == "A" && (EnemyTeamBrush != scheme["Bravo"] || OwnTeamBrush != scheme["Alpha"])))
                throw new InvalidOperationException($"Match colors are stale in {scheme.Name}.");
            checkFiveRows();
            RenderContent(Path.Combine(directory, $"palette-{scheme.Name}.png"));
        }
        ShowDetails = true;
        await SettleLayout();
        if (DetailsCard.Background != ColorScheme.Resolve(Preferences.Palette)["Panel"] || !DetailsCard.IsVisible ||
            string.IsNullOrWhiteSpace(DetailText.Text) || DetailText.Text != SelectedRating?.DetailBody)
            throw new InvalidOperationException("Player details did not match the active scheme.");
        RenderVisual(DetailsCard, Path.Combine(directory, "details-light.png"));
        ShowDetails = false;
        report["details_popup_checked"] = true;
        if (colors.Count != ColorScheme.All.Count) throw new InvalidOperationException("Duplicate backgrounds.");
        Preferences.Palette = saved;
        await SettleLayout();
        var exe = Environment.ProcessPath!;
        if (DesktopIcon.IsManaged(exe, exe + ".other", "", 0) ||
            DesktopIcon.IsManaged(exe, exe, Path.Combine(directory, "custom.ico"), 0) ||
            DesktopIcon.IsManaged(exe, exe, "", 3) ||
            !DesktopIcon.IsManaged(exe, exe, ColorScheme.All[0].Icon.PathOnDisk, 0))
            throw new InvalidOperationException("Icon changes must preserve user-defined shortcuts.");
        report["custom_shortcut_guard"] = true;
        if (iconHashes.Count != ColorScheme.All.Count) throw new InvalidOperationException("Some schemes share the same icon.");
        report["themed_icons"] = iconHashes.Count;
        report["icon_sizes"] = CompanionIcon.Sizes;
        report["icon_frames_checked"] = iconHashes.Count * CompanionIcon.Sizes.Length;
        IconCatalog.Export(iconPaths.FullName);
        Preferences.MatchIcon = savedMatch;
        report["scheme_count"] = colors.Count;
        report["minimum_text_contrast_by_scheme"] = ratios;
        report["open_preview_theme_and_crop_checked"] = true;
        report["five_review_rows_checked"] = true;
        report["palettes_checked"] = true;
        var testFolder = Path.Combine(directory,"custom-editor",Path.GetRandomFileName());
        foreach (var seed in ColorScheme.All.ToArray())
        {
            if (seed.Name is "Cyber" or "Daylight") Preferences.Palette=seed.Name;
            var editor = new ThemeEditor(seed, _=>throw new InvalidOperationException("Unexpected save")) { Owner=this, ShowActivated=false };
            var restored = ParseTheme(editor.Export());
            if (ColorScheme.Seeds.Concat(ColorScheme.Extras).Any(k=>seed.Value(k)!=restored.Value(k)))
                throw new InvalidOperationException("Theme changed after export: "+seed.Name);
            if (seed.Name is "Cyber" or "Daylight")
            {
                editor.Show();
                editor.ThemeName.Text = seed.Name;
                if (editor.Save.IsEnabled) throw new InvalidOperationException("Duplicate accepted");
                editor.ThemeName.Text = "虹 "+seed.Name;
                editor.Hex.Text = "#"+seed.Value("Panel").ToString("X6");
                if (editor.Save.IsEnabled) throw new InvalidOperationException("Unreadable color accepted");
                editor.Hex.Text = seed.Light ? "#004385" : "#54FAD3";
                var roleButton = editor.Roles.Children.OfType<Button>().Single(b=>((TextBlock)((DockPanel)b.Content).Children[1]).Text=="Alpha");
                roleButton.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
                editor.Hex.Text = seed.Light ? "#00428B" : "#A3D8FF";
                await SettleLayout();
                if (!editor.Save.IsEnabled || editor.SamplePanel.Resources["Alpha"] is not SolidColorBrush alpha ||
                    editor.Chip.Background!=alpha || Preferences.Palette!=seed.Name)
                    throw new InvalidOperationException("Theme preview failed: "+editor.Feedback.Text);
                RenderVisual((FrameworkElement)editor.Content,Path.Combine(directory,"editor-"+seed.Name+".png"));
                var custom=WriteTheme(testFolder,editor.Export());
                if (!File.Exists(custom.Icon.CustomPath) || custom["Alpha"].Color!=alpha.Color)
                    throw new InvalidOperationException("Custom theme persistence failed");
                ColorScheme.All.Add(custom);
                Preferences.Palette=custom.Name;
                await SettleLayout();
                if (PalettePicker.SelectedItem!=custom || QuickPicker.SelectedItem!=custom || Background!=custom["Base"])
                    throw new InvalidOperationException("Custom gallery selection failed");
                Preferences.Palette=saved;
                ColorScheme.All.Remove(custom);
            }
            editor.Close();
        }
        report["theme_editor_checked"]=true;
        var wallpaperFile=Path.Combine(directory,"wallpaper-fixture.png");
        File.WriteAllBytes(wallpaperFile,EncodeBitmap(sample));
        Preferences.WallpaperOpacity=.45;
        Preferences.WallpaperPath=wallpaperFile;
        SelectPage(0);
        await SettleLayout();
        if (Wallpaper.Source==null || Wallpaper.Stretch!=Stretch.UniformToFill ||
            Wallpaper.Opacity!=.45 || !OverviewPage.Resources.Contains("Panel"))
            throw new InvalidOperationException("Background fill failed");
        RenderContent(Path.Combine(directory,"wallpaper-dashboard.png"));
        Preferences.WallpaperFit=true;
        SelectPage(2);
        SettingsPage.ScrollToTop();
        await SettleLayout();
        var restoredSettings=JsonSerializer.Deserialize<Settings>(JsonSerializer.Serialize(Preferences,Wire.Options),Wire.Options)!;
        if (Wallpaper.Stretch!=Stretch.Uniform || restoredSettings.WallpaperPath!=wallpaperFile || !restoredSettings.WallpaperFit)
            throw new InvalidOperationException("Background persistence failed");
        RenderContent(Path.Combine(directory,"wallpaper-settings.png"));
        Preferences.WallpaperPath=wallpaperFile+".missing";
        if (!NoWallpaper || OverviewPage.Resources.Contains("Panel")) throw new InvalidOperationException("Missing wallpaper fallback failed");
        RemoveWallpaper(this,new RoutedEventArgs());
        if (HasWallpaper || !File.Exists(wallpaperFile)) throw new InvalidOperationException("Wallpaper removal failed");
        SelectPage(0);
        await SettleLayout();
        report["wallpaper_checked"]=true;
    }
}
