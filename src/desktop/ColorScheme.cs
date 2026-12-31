using System.Windows;
using System.Windows.Media;

namespace BrokenArrowElo;

/// <summary>All app windows and the small previews use the same color definitions.</summary>
public sealed class ColorScheme
{
    public static System.Collections.ObjectModel.ObservableCollection<ColorScheme> All { get; } = [
        // Name, gallery caption, base, panel, accent, secondary.
        new("Cyber",    "Electric cyan", 0x080C18, 0x10182B, 0x41F2E0, 0xBAA2FF),
        new("Aurora",   "Northern mint", 0x071714, 0x102B26, 0x83FBC4, 0x87D9FF),
        new("Ember",    "Warm copper",   0x170F17, 0x2B1C2B, 0xFFBB83, 0xEBA2FF),
        new("Graphite", "Linear",        0x101013, 0x1B1B20, 0xB3ABFF, 0xF3B4DF),
        new("Harbor",   "Steam",         0x0F1C2B, 0x1A2B40, 0x70CEFF, 0xC1E67A),
        new("Iris",     "Discord",       0x1E1F24, 0x2A2C33, 0xB0BAFF, 0xFFAADA),
        new("Pulse",    "Spotify",       0x090B0A, 0x191B1A, 0x39E57B, 0x9EDFFF),
        new("Blackout", "High contrast", 0x000000, 0x090909, 0xFFE35A, 0x73E5FF, highContrast: true),
        new("Crimson",  "Ruby and ice",  0x190A10, 0x30141F, 0xFF93A9, 0x8CE8FF),
        new("Canopy",   "Field olive",   0x101508, 0x202918, 0xC9F46A, 0xFFCF8D),
        new("Nebula",   "Ultraviolet",   0x130B25, 0x26183D, 0xD8ACFF, 0x71F4E5),
        new("Alloy",    "Silver steel",  0x11171C, 0x222D35, 0xE1EEF7, 0xFFB76B),
        new("Daylight", "GitHub",        0xF3F6FA, 0xFFFFFF, 0x0755AE, 0x68349D, light: true),
        new("Paper",    "Notion",        0xF5F3EE, 0xFFFEFA, 0x37332E, 0x935223, light: true),
        new("Orchid",   "Slack",         0xF5F0F6, 0xFFFBFF, 0x711C71, 0x006666, light: true),
        new("Tide",     "Sea glass",     0xE9F4F4, 0xFAFFFE, 0x00625E, 0x314899, light: true),
        new("Sakura",   "Cherry bloom",  0xFBEFF2, 0xFFFCFD, 0xA0184A, 0x42489E, light: true),
        new("Dune",     "Desert clay",   0xFAF0DD, 0xFFFCF3, 0x913A0C, 0x13586C, light: true),
        new("Meadow",   "Soft sage",     0xEAF3E6, 0xFCFFF9, 0x236032, 0x734388, light: true),
        new("Glacier",  "Alpine blue",   0xE6F3FC, 0xFBFEFF, 0x005784, 0x903D22, light: true)
    ];

    // The fixed icon is also embedded in the Windows executable.
    internal static ColorScheme Universal { get; } =
        new("Universal", "Light and dark", 0x071A2F, 0x0B1930, 0xFFFFFF, 0x4DE7C8);
    internal static IEnumerable<ColorScheme> IconSchemes => All.Append(Universal);

    public static ColorScheme Resolve(string? name) =>
        All.FirstOrDefault(s => string.Equals(s.Name, name, StringComparison.OrdinalIgnoreCase)) ?? All[0];

    internal CompanionIcon Icon { get; }
    public DrawingImage Logo => Icon.Mark;
    public string Name { get; }
    public string Caption { get; }
    public bool Light { get; }
    internal bool HighContrast { get; }
    internal static readonly string[] Seeds = ["Base", "Panel", "Accent", "Secondary"];
    internal static readonly string[] Extras = [
        "Ink", "Muted", "OnAccent", "Alpha", "Bravo", "Positive", "Danger",
        "Sidebar", "Field", "Header", "Stripe", "SelectedFill", "Hover", "ControlFill",
        "Edge", "ControlStroke", "Track", "IconPlate", "IconRim", "IconWing", "IconBars"
    ];
    internal IReadOnlyDictionary<string,uint> Overrides { get; }
    internal uint Value(string key)
    {
        var c = this[key].Color;
        return (uint)((c.R << 16) | (c.G << 8) | c.B);
    }
    public string Description => $"{Name}  ·  {(Light ? "Light" : "Dark")}  ·  {Caption}";
    public SolidColorBrush this[string key] => (SolidColorBrush)resources[key];
    readonly ResourceDictionary resources = new();
    static ResourceDictionary? applied;

    public void Apply(bool matchIcon)
    {
        var icon = matchIcon ? Icon : Universal.Icon;
        if (resources["AppLogo"] != icon.Mark)
            resources["AppLogo"] = icon.Mark;
        if (resources["WindowIcon"] != icon.WindowIcon)
            resources["WindowIcon"] = icon.WindowIcon;
        if (applied == resources) return;
        var dictionaries = Application.Current.Resources.MergedDictionaries;
        if (applied == null) dictionaries.Add(resources);
        else dictionaries[dictionaries.IndexOf(applied)] = resources;
        applied = resources;
    }

    static Color Rgb(uint value) => Color.FromRgb((byte)(value >> 16), (byte)(value >> 8), (byte)value);
    static Color Mix(Color a, Color b, double amount)
    {
        byte Channel(byte x, byte y) => (byte)Math.Round(x + (y - x) * amount);
        return Color.FromRgb(Channel(a.R, b.R), Channel(a.G, b.G), Channel(a.B, b.B));
    }

    void Add(string key, Color color)
    {
        if (Overrides.TryGetValue(key, out var rgb)) color = Rgb(rgb);
        var brush = new SolidColorBrush(color);
        brush.Freeze();
        resources.Add(key, brush);
    }

    internal ColorScheme(string name, string caption, uint background, uint surface, uint primary, uint secondary,
                bool light = false, bool highContrast = false, Dictionary<string,uint>? overrides = null)
    {
        Overrides = overrides == null ? new Dictionary<string,uint>() : new Dictionary<string,uint>(overrides);
        HighContrast = highContrast;
        Name = name;
        Caption = caption;
        Light = light;
        var canvas = Rgb(background);
        var panel = Rgb(surface);
        var accent = Rgb(primary);
        var ink = highContrast ? Colors.White : light ? Mix(accent, Rgb(0x101319), .8) : Mix(panel, Colors.White, .956);
        if (Overrides.TryGetValue("Ink", out var textColor)) ink = Rgb(textColor);
        var muted = Mix(panel, ink, highContrast ? .92 : light ? .72 : .735);
        var positive = Rgb(light ? 0x006540u : 0x70EDB8u);
        var danger = Rgb(light ? 0xAA1837u : 0xFFA6ADu);

        // A tight outline for fine strokes and a wider halo over busy scenery.
        // Only the overlay foreground uses these effects. Keep its plate independent.
        foreach (var (key, radius) in new[] { ("OverlayOutline", 2.0), ("OverlayHalo", 4.0) })
        {
            var effect = new System.Windows.Media.Effects.DropShadowEffect
            {
                Color = light ? Colors.White : Colors.Black,
                ShadowDepth = 0, BlurRadius = radius, Opacity = 1
            };
            effect.Freeze();
            resources.Add(key, effect);
        }
        Add("Base", canvas);
        Add("Sidebar", Mix(canvas, panel, .62));
        Add("Panel", panel);
        Add("Stripe", Mix(panel, ink, .027));
        Add("Header", Mix(panel, ink, .052));
        Add("ControlFill", Mix(panel, ink, .06));
        Add("Field", Mix(canvas, panel, .28));
        Add("Hover", Mix(panel, ink, .09));
        Add("SelectedFill", Mix(panel, accent, light ? .105 : .135));
        Add("Edge", Mix(panel, ink, highContrast ? .53 : .14));
        Add("ControlStroke", Mix(panel, ink, highContrast ? .69 : .29));
        Add("Track", Mix(panel, ink, .53));
        Add("Ink", ink);
        Add("Muted", muted);
        Add("Accent", accent);
        Add("OnAccent", light ? Colors.White : canvas);
        Add("Secondary", Rgb(secondary));
        Add("Positive", positive);
        Add("Danger", danger);
        Add("Alpha", Rgb(light ? 0x0055A0u : 0x81D2FFu));
        Add("Bravo", Rgb(light ? 0x8A4400u : 0xFFCA87u));
        foreach (var role in new[] { "Secondary", "Positive", "Danger", "Alpha", "Bravo" })
            Add(role + "Fill", Mix(panel, this[role].Color, light ? .105 : .12));
        Add("SelectionTint", Color.FromArgb(28, accent.R, accent.G, accent.B));

        Add("IconPlate", highContrast ? canvas : Mix(panel, accent, light ? .04 : .055));
        Add("IconRim", highContrast ? accent : Mix(panel, accent, .48));
        Add("IconWing", accent);
        Add("IconBars", Rgb(secondary));
        Icon = new CompanionIcon(this);
    }
}
