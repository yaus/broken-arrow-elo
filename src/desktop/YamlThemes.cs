using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Security.Cryptography;
using System.Windows;
using YamlDotNet.Core;
using YamlDotNet.Core.Events;

namespace BrokenArrowElo;

public partial class MainWindow
{
    const string Sample = """
        # Copy this file, change the name and colors, then restart Match Intel.
        # Use dark or light. Quote hex values so YAML treats them as colors.
        name: Moonrise
        caption: Midnight gold
        mode: dark
        base: "#101225"
        panel: "#1C2138"
        accent: "#FFDA87"
        secondary: "#92DAFF"
        """;

    string ThemesFolder => Path.Combine(dataDir, "Themes");

    void OpenYamlFolder(object sender, RoutedEventArgs e)
    {
        try
        {
            Directory.CreateDirectory(ThemesFolder);
            Process.Start(new ProcessStartInfo(ThemesFolder) { UseShellExecute = true });
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or System.ComponentModel.Win32Exception)
        {
            YamlStatus.Text = ex.Message;
        }
    }

    // Consume a flat mapping without constructing objects from YAML tags or expanding aliases.
    static ColorScheme ParseTheme(string text)
    {
        var parser = new Parser(new StringReader(text));
        parser.Consume<StreamStart>();
        parser.Consume<DocumentStart>();
        parser.Consume<MappingStart>();
        var fields = new Dictionary<string,string>(StringComparer.OrdinalIgnoreCase);
        while (!parser.TryConsume<MappingEnd>(out _))
        {
            var key = parser.Consume<Scalar>().Value;
            var value = parser.Consume<Scalar>().Value.Trim();
            if (!fields.TryAdd(key, value)) throw new FormatException($"Duplicate field {key}.");
        }
        parser.Consume<DocumentEnd>();
        parser.Consume<StreamEnd>();
        string Read(string key, int max)
        {
            if (!fields.Remove(key, out var value) || value.Length == 0 || value.Length > max || value.Any(char.IsControl))
                throw new FormatException($"Expected {key} (1–{max} characters).");
            return value;
        }
        uint ColorValue(string key)
        {
            var value = Read(key, 7);
            if (value.Length != 7 || value[0] != '#' || !uint.TryParse(value.AsSpan(1),
                NumberStyles.AllowHexSpecifier, CultureInfo.InvariantCulture, out var rgb))
                throw new FormatException($"Use a quoted hex color for {key}, e.g. \"#112233\".");
            return rgb;
        }
        var name = Read("name", 24);
        var caption = fields.ContainsKey("caption") ? Read("caption", 36) : "Custom";
        var light = Read("mode", 5).ToLowerInvariant() switch {
            "light" => true, "dark" => false, _ => throw new FormatException("Mode must be light or dark.")
        };
        var overrides = new Dictionary<string,uint>();
        foreach (string role in ColorScheme.Extras)
            if (fields.ContainsKey(role)) overrides[role] = ColorValue(role);
        bool strong = fields.ContainsKey("highContrast") && bool.Parse(Read("highContrast", 5));
        var theme = new ColorScheme(name, caption, ColorValue("base"), ColorValue("panel"),
                                    ColorValue("accent"), ColorValue("secondary"), light, strong, overrides);
        if (fields.Count > 0) throw new FormatException($"Unknown field {fields.Keys.First()}.");
        CheckTextContrast(theme);
        return theme;
    }

    static void CacheIcon(ColorScheme theme, string folder)
    {
        var bytes = theme.Icon.Encode();
        var cache = Directory.CreateDirectory(Path.Combine(folder, "icons"));
        var icon = Path.Combine(cache.FullName, Convert.ToHexString(SHA256.HashData(bytes)) + ".ico");
        if (!File.Exists(icon)) File.WriteAllBytes(icon, bytes);
        theme.Icon.CustomPath = icon;
    }

    string LoadYamlThemes(string? report)
    {
        var themes = ColorScheme.All.ToList();
        var count = themes.Count;
        var errors = new List<string>();
        var folder = report == null ? ThemesFolder : Path.Combine(Path.GetDirectoryName(Path.GetFullPath(report))!, "theme-tests", Path.GetRandomFileName());
        try
        {
            bool first = !Directory.Exists(folder);
            Directory.CreateDirectory(folder);
            if (first) File.WriteAllText(Path.Combine(folder, "Moonrise.yaml"), Sample);
            if (report != null)
            {
                File.WriteAllText(Path.Combine(folder, "duplicate.yml"), Sample.Replace("Moonrise", "cyber"));
                File.WriteAllText(Path.Combine(folder, "invalid.yaml"), "name: [");
                File.WriteAllText(Path.Combine(folder, "contrast.yml"), Sample.Replace("#FFDA87", "#101225"));
            }
            var files = Directory.EnumerateFiles(folder).Where(f =>
                Path.GetExtension(f).ToLowerInvariant() is ".yaml" or ".yml").Order(StringComparer.OrdinalIgnoreCase);
            foreach (var file in files)
            {
                try
                {
                    if (new FileInfo(file).Length > 16384) throw new FormatException("Maximum size is 16 KiB.");
                    var theme = ParseTheme(File.ReadAllText(file));
                    if (ColorScheme.Universal.Name.Equals(theme.Name, StringComparison.OrdinalIgnoreCase) ||
                        themes.Any(t => t.Name.Equals(theme.Name, StringComparison.OrdinalIgnoreCase)))
                        throw new FormatException("Choose a unique name.");
                    CacheIcon(theme, folder);
                    themes.Add(theme);
                }
                catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or FormatException
                                          or InvalidOperationException or YamlException or ArgumentException)
                {
                    errors.Add($"{Path.GetFileName(file)} — {ex.Message}");
                }
            }
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            errors.Add(ex.Message);
        }
        if (report != null && (themes.Count != count + 1 || themes.Last().Name != "Moonrise" || errors.Count != 3))
            throw new InvalidOperationException("YAML theme validation failed. " + string.Join(" ", errors));
        foreach (var theme in themes.Skip(count)) ColorScheme.All.Add(theme);
        return $"Custom themes loaded: {themes.Count-count}. Restart after editing .yaml or .yml files." +
            (errors.Count == 0 ? "" : "\n" + string.Join("\n", errors));
    }
}
