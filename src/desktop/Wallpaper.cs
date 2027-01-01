using Microsoft.Win32;
using System.IO;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;

namespace BrokenArrowElo;

public partial class MainWindow
{
    public bool HasWallpaper => !string.IsNullOrEmpty(Preferences.WallpaperPath);
    public bool NoWallpaper => Wallpaper.Source == null;

    static BitmapImage ReadWallpaper(string path)
    {
        if (!Path.IsPathFullyQualified(path) || !Path.IsPathRooted(path) ||
            path.Length < 3 || path[1] != ':' || new DriveInfo(path[..3]).DriveType == DriveType.Network)
            throw new IOException("Select an image from a local drive.");
        using var stream = File.OpenRead(path);
        if (stream.Length > 40_000_000) throw new IOException("Maximum file size is 40 MB.");
        var decoder = BitmapDecoder.Create(stream, BitmapCreateOptions.DelayCreation, BitmapCacheOption.None);
        if (decoder is not (PngBitmapDecoder or JpegBitmapDecoder or BmpBitmapDecoder))
            throw new NotSupportedException("PNG, JPEG or BMP");
        var frame = decoder.Frames[0];
        if ((long)frame.PixelWidth*frame.PixelHeight > 40000000)
            throw new IOException("Maximum image size is 40 megapixels.");
        stream.Position=0;
        var image = new BitmapImage();
        image.BeginInit();
        image.CacheOption=BitmapCacheOption.OnLoad;
        image.StreamSource=stream;
        if (frame.PixelWidth >= frame.PixelHeight) image.DecodePixelWidth=Math.Min(frame.PixelWidth,3840);
        else image.DecodePixelHeight=Math.Min(frame.PixelHeight,3840);
        image.EndInit();
        image.Freeze();
        return image;
    }

    static bool WallpaperError(Exception ex) => ex is IOException or UnauthorizedAccessException or
        NotSupportedException or ArgumentException or FormatException or InvalidOperationException or
        System.Runtime.InteropServices.COMException;

    void ChooseWallpaper(object sender,RoutedEventArgs e)
    {
        var dialog=new OpenFileDialog { Title=Locale.Privacy("Wallpaper"), Filter="PNG, JPEG, BMP|*.png;*.jpg;*.jpeg;*.bmp" };
        if (dialog.ShowDialog(this)!=true) return;
        try
        {
            var image=ReadWallpaper(dialog.FileName);
            pendingWallpaper=image;
            if (Preferences.WallpaperPath==dialog.FileName) LoadWallpaper();
            else Preferences.WallpaperPath=dialog.FileName;
        }
        catch (Exception ex) when (WallpaperError(ex))
        {
            MessageBox.Show(this,ex.Message,Locale.Privacy("ImageUnavailable"),MessageBoxButton.OK,MessageBoxImage.Warning);
        }
        finally { pendingWallpaper=null; }
    }

    BitmapImage? pendingWallpaper;
    void RemoveWallpaper(object sender,RoutedEventArgs e) => Preferences.WallpaperPath="";

    void LoadWallpaper()
    {
        try { Wallpaper.Source=HasWallpaper ? pendingWallpaper ?? ReadWallpaper(Preferences.WallpaperPath) : null; }
        catch (Exception ex) when (WallpaperError(ex)) { Wallpaper.Source=null; }
        if (!HasWallpaper || NoWallpaper)
            WallpaperStatus.SetResourceReference(System.Windows.Controls.TextBlock.TextProperty,
                HasWallpaper ? "Privacy.ImageUnavailable" : "Privacy.Empty");
        else WallpaperStatus.Text=Path.GetFileName(Preferences.WallpaperPath);
        Changed(nameof(HasWallpaper));
        Changed(nameof(NoWallpaper));
        UpdateWallpaper();
    }

    void UpdateWallpaper()
    {
        Wallpaper.Stretch=Preferences.WallpaperFit ? Stretch.Uniform : Stretch.UniformToFill;
        // Scope translucent surfaces to the dashboard. Keep text, menus and the overlay opaque.
        bool visible=!NoWallpaper && Preferences.WallpaperOpacity>0;
        if (visible) PlayersTable.Background=Brushes.Transparent;
        else PlayersTable.ClearValue(BackgroundProperty);
        var palette=ColorScheme.Resolve(Preferences.Palette);
        foreach (var key in new[] {"Panel","Stripe"})
        {
            if (!visible)
                OverviewPage.Resources.Remove(key);
            else
            {
                var brush = new SolidColorBrush(palette[key].Color) { Opacity=.76 };
                brush.Freeze();
                OverviewPage.Resources[key]=brush;
            }
        }
    }
}
