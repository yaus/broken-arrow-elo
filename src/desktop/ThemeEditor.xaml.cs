using System.Globalization;
using System.IO;
using System.Text.Json;
using System.Text;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;

namespace BrokenArrowElo;

public partial class ThemeEditor : Window
{
    readonly ColorScheme source;
    readonly Dictionary<string,uint> edits;
    readonly Dictionary<string,Border> swatches = new();
    readonly Dictionary<string,Button> buttons = new();
    readonly Slider[] channels = new Slider[3];
    ColorScheme draft;
    string role = "Accent";
    bool updating = true;
    double saturation, value;
    readonly Action<string> save;

    internal ThemeEditor(ColorScheme initial, Action<string> saveTheme)
    {
        source = draft = initial;
        edits = new(initial.Overrides);
        save = saveTheme;
        InitializeComponent();
        Origin.Text = initial.Description;
        var stem = string.Concat(initial.Name.EnumerateRunes().Take(10).Select(r=>r.ToString()));
        int n = 1;
        do { ThemeName.Text = $"{stem} {n++}"; } while (Taken(ThemeName.Text));
        foreach (string key in ColorScheme.Seeds.Concat(ColorScheme.Extras))
        {
            var row = new DockPanel { Width=138 };
            var chip = new Border { Width=19, Height=19, CornerRadius=new(4), Margin=new(0,0,9,0), BorderThickness=new(1) };
            chip.SetResourceReference(BorderBrushProperty,"ControlStroke");
            swatches.Add(key,chip);
            row.Children.Add(chip);
            row.Children.Add(new TextBlock { Text=key, VerticalAlignment=VerticalAlignment.Center });
            var button = new Button { Content=row, Padding=new(6), Margin=new(0,1,0,1), FontSize=13 };
            button.Click += (_,_)=>SelectColor(key);
            buttons.Add(key,button);
            Roles.Children.Add(button);
        }
        for (int i=0; i<3; i++)
        {
            var row = new DockPanel { Margin=new(0,5,0,5) };
            var slider = channels[i] = new Slider { Minimum=0, Maximum=255, TickFrequency=1, IsSnapToTickEnabled=true, IsMoveToPointEnabled=true };
            string key = "RGB"[i].ToString();
            System.Windows.Automation.AutomationProperties.SetName(slider,key);
            var number = new TextBlock { Width=36, TextAlignment=TextAlignment.Right };
            number.SetBinding(TextBlock.TextProperty,new System.Windows.Data.Binding("Value"){Source=slider, StringFormat="0"});
            DockPanel.SetDock(number,Dock.Right);
            row.Children.Add(number);
            row.Children.Add(new TextBlock { Text=key, Width=22 });
            row.Children.Add(slider);
            Channels.Children.Add(row);
            slider.ValueChanged += (_,_)=>{
                if (!updating) Edit((uint)channels[0].Value<<16 | (uint)channels[1].Value<<8 | (uint)channels[2].Value);
            };
        }
        Spectrum.SizeChanged += (_,_)=>MovePointer();
        SelectColor(role);
    }

    static bool Taken(string name) => ColorScheme.IconSchemes.Any(s=>s.Name.Equals(name,StringComparison.OrdinalIgnoreCase));
    void SelectColor(string key)
    {
        buttons[role].SetResourceReference(BackgroundProperty,"Panel");
        role=key;
        buttons[key].SetResourceReference(BackgroundProperty,"SelectedFill");
        RoleLabel.Text=key;
        Sync(false,false);
    }

    void Edit(uint rgb, bool picker=false, bool typing=false)
    {
        edits[role]=rgb;
        Rebuild();
        Sync(picker,typing);
    }

    void Rebuild()
    {
        uint Seed(string key) => edits.GetValueOrDefault(key,source.Value(key));
        var overrides=edits.Where(p=>!ColorScheme.Seeds.Contains(p.Key)).ToDictionary();
        draft=new ColorScheme(source.Name,"Custom",Seed("Base"),Seed("Panel"),Seed("Accent"),Seed("Secondary"),
            source.Light,source.HighContrast,overrides);
    }

    void Sync(bool picker,bool typing)
    {
        updating=true;
        Color color=draft[role].Color;
        if (!typing) Hex.Text=$"#{draft.Value(role):X6}";
        channels[0].Value=color.R;
        channels[1].Value=color.G;
        channels[2].Value=color.B;
        if (!picker)
        {
            double r=color.R, g=color.G, b=color.B;
            double max=Math.Max(r,Math.Max(g,b)), delta=max-Math.Min(r,Math.Min(g,b));
            value=max/255;
            saturation=max==0 ? 0 : delta/max;
            if (delta>0) Hue.Value=(360+60*(max==r ? (g-b)/delta : max==g ? 2+(b-r)/delta : 4+(r-g)/delta))%360;
        }
        Spectrum.Background=new SolidColorBrush(Hsv(Hue.Value,1,1));
        MovePointer();
        Chip.Background=draft[role];
        foreach (var (key,chip) in swatches)
        {
            chip.Background=draft[key];
            SamplePanel.Resources[key]=draft[key];
        }
        SampleLogo.Source=draft.Logo;
        updating=false;
        ValidateDraft();
    }

    static Color Hsv(double hue,double s,double v)
    {
        byte Channel(double offset)
        {
            double k=(offset+hue/60)%6;
            return (byte)Math.Round(255*v*(1-s*Math.Clamp(Math.Min(k,4-k),0,1)));
        }
        return Color.FromRgb(Channel(5),Channel(3),Channel(1));
    }

    void MovePointer()
    {
        Canvas.SetLeft(Pointer,saturation*Spectrum.ActualWidth-7);
        Canvas.SetTop(Pointer,(1-value)*Spectrum.ActualHeight-7);
    }
    void HueChanged(object sender,RoutedPropertyChangedEventArgs<double> e)
    {
        if (updating) return;
        ApplyPicker();
    }
    void ApplyPicker()
    {
        Color c=Hsv(Hue.Value,saturation,value);
        Edit((uint)((c.R<<16)|(c.G<<8)|c.B),true);
    }
    void PickStart(object sender,MouseButtonEventArgs e) { Spectrum.CaptureMouse(); PickMove(sender,e); }
    void PickEnd(object sender,MouseButtonEventArgs e) => Spectrum.ReleaseMouseCapture();
    void PickMove(object sender,MouseEventArgs e)
    {
        if (!Spectrum.IsMouseCaptured) return;
        Point p=e.GetPosition(Spectrum);
        saturation=Math.Clamp(p.X/Spectrum.ActualWidth,0,1);
        value=1-Math.Clamp(p.Y/Spectrum.ActualHeight,0,1);
        ApplyPicker();
    }
    bool ReadHex(out uint rgb)
    {
        rgb=0;
        string text=Hex.Text;
        if (text.StartsWith('#')) text=text[1..];
        return text.Length==6 && uint.TryParse(text,NumberStyles.AllowHexSpecifier,CultureInfo.InvariantCulture,out rgb);
    }
    void HexChanged(object sender,TextChangedEventArgs e)
    {
        if (updating) return;
        if (ReadHex(out uint rgb)) Edit(rgb,typing:true);
        else ValidateDraft();
    }
    void NameChanged(object sender,TextChangedEventArgs e) { if (!updating) ValidateDraft(); }
    void ResetColor(object sender,RoutedEventArgs e)
    {
        if (source.Overrides.TryGetValue(role,out var original)) edits[role]=original;
        else edits.Remove(role);
        Rebuild();
        Sync(false,false);
    }
    void ValidateDraft()
    {
        Save.IsEnabled=false;
        Feedback.SetResourceReference(ForegroundProperty,"Danger");
        if (!ReadHex(out _)) { Feedback.Text="#RRGGBB"; return; }
        if (string.IsNullOrWhiteSpace(ThemeName.Text) || Taken(ThemeName.Text.Trim()))
        { Feedback.Text=Locale.Privacy("Unique"); return; }
        try
        {
            double contrast=MainWindow.CheckTextContrast(draft);
            Feedback.Text=$"{Locale.Privacy("Contrast")}   {contrast:F2} / 4.50";
            Feedback.SetResourceReference(ForegroundProperty,"Positive");
            Save.IsEnabled=true;
        }
        catch (InvalidOperationException ex) { Feedback.Text=ex.Message+"   ≥ 4.50"; }
    }
    internal string Export()
    {
        var lines=new List<string> { "name: "+JsonSerializer.Serialize(ThemeName.Text.Trim()), "mode: "+(draft.Light?"light":"dark") };
        if (draft.HighContrast) lines.Add("highContrast: true");
        foreach (var key in ColorScheme.Seeds.Concat(draft.Overrides.Keys))
            lines.Add($"{key}: \"#{draft.Value(key):X6}\"");
        return string.Join(Environment.NewLine,lines)+Environment.NewLine;
    }
    void SaveTheme(object sender,RoutedEventArgs e)
    {
        ValidateDraft();
        if (!Save.IsEnabled) return;
        try { save(Export()); DialogResult=true; }
        catch (Exception ex) { Feedback.Text=ex.Message; Feedback.SetResourceReference(ForegroundProperty,"Danger"); }
    }
}

public partial class MainWindow
{
    void CustomizeTheme(object sender,RoutedEventArgs e)
    {
        var editor=new ThemeEditor(ColorScheme.Resolve(Preferences.Palette),yaml=>{
            var scheme=WriteTheme(ThemesFolder,yaml);
            ColorScheme.All.Add(scheme);
            Preferences.Palette=scheme.Name;
            YamlStatus.Text=scheme.Name+"   ·   YAML";
        }) { Owner=this };
        if (editor.ShowDialog()==true) FocusSelectedScheme(PalettePicker);
    }

    static ColorScheme WriteTheme(string folder,string yaml)
    {
        var scheme=ParseTheme(yaml);
        if (ColorScheme.IconSchemes.Any(s=>s.Name.Equals(scheme.Name,StringComparison.OrdinalIgnoreCase)))
            throw new FormatException(Locale.Privacy("Unique"));
        Directory.CreateDirectory(folder);
        CacheIcon(scheme,folder);
        var file=Path.Combine(folder,$"custom-{Guid.NewGuid():N}.yaml");
        using var writer=new StreamWriter(new FileStream(file,FileMode.CreateNew,FileAccess.Write));
        writer.Write(yaml);
        return scheme;
    }
}
