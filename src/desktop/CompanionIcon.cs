using System.IO;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;

namespace BrokenArrowElo;

/// <summary>One arrow design, with a small-size cut for Windows title bars.</summary>
internal sealed class CompanionIcon
{
    internal const string AssetFolder = "companion-v4";
    internal static readonly int[] Sizes = [16, 20, 24, 28, 32, 36, 40, 44, 48, 64, 72, 80, 96, 128, 256];
    readonly ColorScheme scheme;
    public DrawingImage Mark { get; }
    internal string? CustomPath { get; set; }
    public string PathOnDisk => CustomPath ?? Path.Combine(AppContext.BaseDirectory, "assets", AssetFolder, scheme.Name + ".ico");
    BitmapFrame? native;

    public CompanionIcon(ColorScheme scheme)
    {
        this.scheme = scheme;
        Mark = new DrawingImage(Draw(32));
        Mark.Freeze();
    }

    // Keep the decoder with the frame. WPF can select separate large and small
    // icons from the ICO directory when it updates a window's native icons.
    public BitmapFrame WindowIcon
    {
        get
        {
            if (native != null) return native;
            try
            {
                using var stream = File.OpenRead(PathOnDisk);
                native = Decode(stream);
            }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException or FileFormatException or NotSupportedException)
            {
                // A portable install might be missing its separate shortcut icons.
                using var stream = new MemoryStream(Encode(), writable: false);
                native = Decode(stream);
            }
            return native;
        }
    }

    static BitmapFrame Decode(Stream stream)
    {
        var decoder = new IconBitmapDecoder(stream, BitmapCreateOptions.PreservePixelFormat, BitmapCacheOption.OnLoad);
        var frame = decoder.Frames.FirstOrDefault(f => f.PixelWidth == 32)
            ?? throw new FileFormatException("Missing 32-pixel window icon.");
        frame.Freeze();
        return frame;
    }

    DrawingGroup Draw(int size)
    {
        var group = new DrawingGroup();
        using (var dc = group.Open())
        {
            var scale = size / 32d;
            var inset = Math.Max(1, Math.Round(scale * .75));
            double radius = size * .205;
            dc.DrawRoundedRectangle(scheme["IconRim"], null, new Rect(0, 0, size, size), radius, radius);
            dc.DrawRoundedRectangle(scheme["IconPlate"], null,
                new Rect(inset, inset, size - 2 * inset, size - 2 * inset), radius - inset, radius - inset);

            // One continuous arrowhead keeps the tip legible at small sizes.
            dc.PushTransform(new ScaleTransform(scale, scale));
            dc.DrawGeometry(scheme["IconWing"], null, Geometry.Parse("M16,3 L29,21 16,14 3,21 Z"));
            dc.Pop();

            // The three bars sit in the notch. Align the edges to device pixels
            // and reserve at least one complete empty row below the arrow.
            int width = Math.Max(2, (int)Math.Round(size * .095));
            int gap = Math.Max(1, (int)Math.Round(size * .058));
            int left = (size - 3 * width - 2 * gap) / 2;
            int bottom = (int)Math.Round(size * .875);
            int chart = Math.Min(bottom - (int)Math.Ceiling(size * .58) - 1, (int)Math.Round(size * .25));
            for (int i = 0; i < 3; i++)
            {
                int height = (int)Math.Round(chart * (i == 0 ? .43 : i == 1 ? .71 : 1));
                dc.DrawRectangle(scheme["IconBars"], null,
                    new Rect(left + i * (width + gap), bottom - height, width, height));
            }
        }
        group.Freeze();
        return group;
    }

    internal byte[] RenderPng(int size)
    {
        var visual = new DrawingVisual();
        using (var dc = visual.RenderOpen()) dc.DrawDrawing(Draw(size));
        var bitmap = new RenderTargetBitmap(size, size, 96, 96, PixelFormats.Pbgra32);
        bitmap.Render(visual);
        var encoder = new PngBitmapEncoder();
        encoder.Frames.Add(BitmapFrame.Create(bitmap));
        using var output = new MemoryStream();
        encoder.Save(output);
        return output.ToArray();
    }

    internal byte[] Encode()
    {
        var frames = Sizes.Select(RenderPng).ToArray();
        using var output = new MemoryStream();
        using var writer = new BinaryWriter(output);
        writer.Write((ushort)0);
        writer.Write((ushort)1);
        writer.Write((ushort)frames.Length);
        int offset = 6 + frames.Length * 16;
        for (int i = 0; i < frames.Length; i++)
        {
            byte dimension = (byte)(Sizes[i] == 256 ? 0 : Sizes[i]);
            writer.Write(dimension);
            writer.Write(dimension);
            writer.Write((ushort)0);
            writer.Write((ushort)1);
            writer.Write((ushort)32);
            writer.Write(frames[i].Length);
            writer.Write(offset);
            offset += frames[i].Length;
        }
        foreach (var frame in frames) writer.Write(frame);
        return output.ToArray();
    }
}
