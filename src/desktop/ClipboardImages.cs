using System.IO;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;

namespace BrokenArrowElo;

public static class ClipboardImages
{
    public static Task<BitmapSource?> ReadAsync()
    {
        var completion = new TaskCompletionSource<BitmapSource?>(TaskCreationOptions.RunContinuationsAsynchronously);
        var thread = new Thread(() =>
        {
            for (int attempt = 0; attempt < 3; attempt++)
            {
                try { completion.TrySetResult(ReadCurrent()); return; }
                catch (COMException) when (attempt < 2) { Thread.Sleep(150); }
                catch (Exception ex) { completion.TrySetException(ex); return; }
            }
        }) { IsBackground = true, Name = "Clipboard image reader" };
        thread.SetApartmentState(ApartmentState.STA);
        thread.Start();
        return completion.Task;
    }

    static BitmapSource? ReadCurrent()
    {
        var data = Clipboard.GetDataObject();
        if (data == null) return null;
        // Snipping Tool and browsers often publish PNG alongside a synthesized
        // bitmap. Decode PNG first to preserve transparency and avoid that path.
        foreach (string format in new[] { "PNG", "image/png" })
        {
            if (!data.GetDataPresent(format, false)) continue;
            var value = data.GetData(format, false);
            Stream? source = value as Stream;
            using var bytes = value is byte[] buffer ? new MemoryStream(buffer) : null;
            source ??= bytes;
            if (source == null) continue;
            try
            {
                if (source.CanSeek) source.Position = 0;
                var image = BitmapFrame.Create(source, BitmapCreateOptions.PreservePixelFormat, BitmapCacheOption.OnLoad);
                return Detach(image);
            }
            catch (Exception ex) when (ex is IOException or NotSupportedException or ArgumentException) { }
        }
        var bitmap = Clipboard.GetImage();
        if (bitmap == null) return null;
        return Detach(bitmap);
    }

    static BitmapSource Detach(BitmapSource image)
    {
        if ((long)image.PixelWidth * image.PixelHeight > 40_000_000)
            throw new InvalidDataException("Clipboard image exceeds the 40-megapixel preview limit.");
        // A frozen decoder frame can still carry dispatcher-owned metadata.
        // Copy pixels so preview and PNG encoding never access its decoder.
        var converted = new FormatConvertedBitmap(image, PixelFormats.Bgra32, null, 0);
        int stride = checked(image.PixelWidth * 4);
        var pixels = new byte[checked(stride * image.PixelHeight)];
        converted.CopyPixels(pixels, stride, 0);
        var detached = BitmapSource.Create(image.PixelWidth, image.PixelHeight, 96, 96,
            PixelFormats.Bgra32, null, pixels, stride);
        detached.Freeze();
        return detached;
    }
}
