using System.Globalization;
using System.IO;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;

namespace BrokenArrowElo;

/// <summary>Pure export and validation shared by the offline generator and UI checks.</summary>
internal static class IconCatalog
{
    internal static void Export(string directory)
    {
        Directory.CreateDirectory(directory);
        var icons = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var scheme in ColorScheme.IconSchemes)
        {
            if (!icons.Add(scheme.Name) || !scheme.Name.All(char.IsAsciiLetterOrDigit))
                throw new InvalidOperationException($"Invalid or repeated icon name: {scheme.Name}");
            var bytes = scheme.Icon.Encode();
            using var stream = new MemoryStream(bytes, writable: false);
            var decoder = new IconBitmapDecoder(stream, BitmapCreateOptions.PreservePixelFormat, BitmapCacheOption.OnLoad);
            CheckFrames(scheme, decoder.Frames);
            File.WriteAllBytes(Path.Combine(directory, scheme.Name + ".ico"), bytes);
            File.WriteAllBytes(Path.Combine(directory, scheme.Name + ".png"), scheme.Icon.RenderPng(512));
        }
        RenderPreview(Path.Combine(directory, "all-schemes.png"));
    }

    internal static void CheckFrames(ColorScheme scheme, IList<BitmapFrame> frames)
    {
        if (!frames.Select(f => f.PixelWidth).Order().SequenceEqual(CompanionIcon.Sizes) ||
            frames.Any(f => f.PixelWidth != f.PixelHeight))
            throw new InvalidOperationException($"Missing icon resolution in {scheme.Name}.");
        foreach (var frame in frames) CheckIconFrame(scheme, frame);
    }

    static void CheckIconFrame(ColorScheme scheme, BitmapFrame frame)
    {
        int n = frame.PixelWidth;
        var pixels = new byte[n * n * 4];
        new FormatConvertedBitmap(frame, PixelFormats.Bgra32, null, 0).CopyPixels(pixels, n * 4, 0);
        Color Pixel(int x, int y)
        {
            int offset = (y * n + x) * 4;
            return Color.FromArgb(pixels[offset + 3], pixels[offset + 2], pixels[offset + 1], pixels[offset]);
        }
        if (Pixel(0, 0).A > 12 || Pixel(n - 1, n - 1).A > 12)
            throw new InvalidOperationException($"Square corners on {scheme.Name} at {n}px.");
        if (Pixel(n / 2, n / 3) != scheme["IconWing"].Color)
            throw new InvalidOperationException($"Wrong arrow color in {scheme.Name} at {n}px.");
        var bars = scheme["IconBars"].Color;
        var plate = scheme["IconPlate"].Color;
        int bottom = (int)Math.Round(n * .875) - 1;
        int count = 0, lastHeight = 0;
        for (int x = n / 5; x < n * 4 / 5; x++)
        {
            if (Pixel(x, bottom) != bars) continue;
            int y = bottom;
            while (y >= 0 && Pixel(x, y) == bars) y--;
            if (y < 0 || Pixel(x, y) != plate)
                throw new InvalidOperationException($"Arrow touches chart in {scheme.Name} at {n}px.");
            if (Pixel(x - 1, bottom) == bars) continue;
            if (bottom - y <= lastHeight)
                throw new InvalidOperationException($"Chart does not rise in {scheme.Name} at {n}px.");
            lastHeight = bottom - y;
            count++;
        }
        if (count != 3) throw new InvalidOperationException($"Expected three distinct bars in {scheme.Name} at {n}px.");
    }

    static void RenderPreview(string path)
    {
        const int width = 992, columns = 4, cardWidth = 228, cardHeight = 108, gap = 12, margin = 22;
        int rows = (ColorScheme.All.Count + columns - 1) / columns;
        int height = 140 + rows * (cardHeight + gap) + margin - gap;
        var visual = new DrawingVisual();
        using (var dc = visual.RenderOpen())
        {
            var font = new FontFamily("Segoe UI");
            var culture = CultureInfo.InvariantCulture;
            void Label(string text, double x, double y, double size, Brush color, bool bold = false)
            {
                var face = new Typeface(font, FontStyles.Normal, bold ? FontWeights.SemiBold : FontWeights.Normal, FontStretches.Normal);
                dc.DrawText(new FormattedText(text, culture, FlowDirection.LeftToRight, face, size, color, 1), new Point(x,y));
            }
            void Card(ColorScheme palette, ColorScheme mark, string caption, int x, int y, int w)
            {
                dc.DrawRoundedRectangle(palette["Sidebar"], new Pen(palette["Edge"],1), new Rect(x+.5, y+.5, w-1, cardHeight-1), 12, 12);
                dc.DrawImage(mark.Logo, new Rect(x+20, y+22, 64, 64));
                Label(mark.Name, x+100, y+29, 19, palette["Ink"], true);
                Label(caption, x+100, y+57, 14, palette["Muted"]);
            }
            dc.DrawRectangle(ColorScheme.Resolve("Daylight")["Base"], null, new Rect(0,0,width,height));
            int wide = 2 * cardWidth + gap;
            Card(ColorScheme.Resolve("Graphite"), ColorScheme.Universal, "On dark backgrounds", margin, 20, wide);
            Card(ColorScheme.Resolve("Paper"), ColorScheme.Universal, "On light backgrounds", margin+wide+gap, 20, wide);
            for (int i = 0; i < ColorScheme.All.Count; i++)
            {
                var s = ColorScheme.All[i];
                Card(s, s, s.Light ? "Light" : "Dark", margin + i%columns * (cardWidth+gap),
                     140 + i/columns * (cardHeight+gap), cardWidth);
            }
        }
        var bitmap = new RenderTargetBitmap(width, height, 96, 96, PixelFormats.Pbgra32);
        bitmap.Render(visual);
        var encoder = new PngBitmapEncoder();
        encoder.Frames.Add(BitmapFrame.Create(bitmap));
        using var file = File.Create(path);
        encoder.Save(file);
    }
}
