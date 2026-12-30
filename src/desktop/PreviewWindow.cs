using System.Globalization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Shell;

namespace BrokenArrowElo;

public sealed class ImageSelection : FrameworkElement
{
    BitmapSource? image;
    Point? dragStart;
    public BitmapSource? Image { get => image; set { image = value; Reset(); } }
    public Int32Rect? Selection { get; private set; }
    public event Action? SelectionChanged;

    // The drawing surface has no XAML template. Resource changes must repaint it too.
    static DependencyProperty DrawingBrush(string name) =>
        DependencyProperty.Register(name, typeof(Brush), typeof(ImageSelection),
            new FrameworkPropertyMetadata(null, FrameworkPropertyMetadataOptions.AffectsRender));
    static readonly DependencyProperty MatProperty = DrawingBrush("Mat");
    static readonly DependencyProperty OutlineProperty = DrawingBrush("Outline");
    static readonly DependencyProperty TintProperty = DrawingBrush("Tint");
    static readonly DependencyProperty KeylineProperty = DrawingBrush("Keyline");

    public ImageSelection()
    {
        Cursor = Cursors.Cross;
        SetResourceReference(MatProperty, "Panel");
        SetResourceReference(OutlineProperty, "Accent");
        SetResourceReference(TintProperty, "SelectionTint");
        SetResourceReference(KeylineProperty, "OnAccent");
        SizeChanged += (_, _) => InvalidateVisual();
    }

    public static Rect Fit(Size viewport, int width, int height)
    {
        double scale = Math.Min(viewport.Width / width, viewport.Height / height);
        return new((viewport.Width - width * scale) / 2, (viewport.Height - height * scale) / 2, width * scale, height * scale);
    }

    Point PixelPoint(Point point)
    {
        var rect = Fit(RenderSize, image!.PixelWidth, image.PixelHeight);
        return new(Math.Clamp((point.X - rect.X) / rect.Width * image.PixelWidth, 0, image.PixelWidth),
                   Math.Clamp((point.Y - rect.Y) / rect.Height * image.PixelHeight, 0, image.PixelHeight));
    }

    public void Reset() { Selection = null; dragStart = null; InvalidateVisual(); SelectionChanged?.Invoke(); }

    public void SetSelection(Int32Rect rect)
    {
        if (image == null || rect.X < 0 || rect.Y < 0 || rect.Width < 2 || rect.Height < 2 ||
            rect.X + rect.Width > image.PixelWidth || rect.Y + rect.Height > image.PixelHeight)
            throw new ArgumentException("Selection must stay within the original image.");
        Selection = rect; InvalidateVisual(); SelectionChanged?.Invoke();
    }

    public BitmapSource SelectedBitmap()
    {
        if (image == null) throw new InvalidOperationException("No image to process.");
        if (Selection is not Int32Rect rect) return image;
        var cropped = new CroppedBitmap(image, rect);
        cropped.Freeze();
        return cropped;
    }

    protected override void OnRender(DrawingContext dc)
    {
        dc.DrawRectangle((Brush)GetValue(MatProperty), null, new Rect(RenderSize));
        if (image == null || ActualWidth < 1 || ActualHeight < 1) return;
        var rect = Fit(RenderSize, image.PixelWidth, image.PixelHeight);
        dc.DrawImage(image, rect);
        if (Selection is Int32Rect selection)
        {
            var r = new Rect(rect.X + selection.X * rect.Width / image.PixelWidth,
                rect.Y + selection.Y * rect.Height / image.PixelHeight,
                selection.Width * rect.Width / image.PixelWidth, selection.Height * rect.Height / image.PixelHeight);
            // A contrasting keyline keeps the crop visible on either a bright sky or a dark lobby.
            var outline = (Brush)GetValue(OutlineProperty);
            dc.DrawRectangle((Brush)GetValue(TintProperty), new Pen((Brush)GetValue(KeylineProperty), 4), r);
            dc.DrawRectangle(null, new Pen(outline, 2), r);
        }
    }

    protected override void OnMouseLeftButtonDown(MouseButtonEventArgs e)
    {
        if (image == null || !Fit(RenderSize, image.PixelWidth, image.PixelHeight).Contains(e.GetPosition(this))) return;
        Selection = null;
        dragStart = PixelPoint(e.GetPosition(this));
        CaptureMouse();
        InvalidateVisual();
        e.Handled = true;
    }

    protected override void OnMouseMove(MouseEventArgs e)
    {
        if (dragStart is not Point start || image == null) return;
        var end = PixelPoint(e.GetPosition(this));
        int left = (int)Math.Round(Math.Min(start.X, end.X)), top = (int)Math.Round(Math.Min(start.Y, end.Y));
        int right = (int)Math.Round(Math.Max(start.X, end.X)), bottom = (int)Math.Round(Math.Max(start.Y, end.Y));
        Selection = right - left >= 2 && bottom - top >= 2 ? new Int32Rect(left, top, right - left, bottom - top) : null;
        InvalidateVisual();
        SelectionChanged?.Invoke();
    }

    protected override void OnMouseLeftButtonUp(MouseButtonEventArgs e)
    {
        if (dragStart == null) return;
        OnMouseMove(e);
        dragStart = null;
        ReleaseMouseCapture();
        e.Handled = true;
    }
}

public sealed class PreviewWindow : Window
{
    readonly ImageSelection view = new();
    readonly TextBlock caption = new() { FontSize = 18, FontWeight = FontWeights.SemiBold };
    readonly TextBlock dimensions = new() { Margin = new(0, 5, 0, 0) };
    readonly TextBlock trimStatus = new() { Margin = new(0, 0, 0, 10), TextWrapping = TextWrapping.Wrap };
    readonly Button process = new();
    int imageVersion, selectionRevision;
    BitmapSource? originalImage;
    Int32Rect? automaticArea;
    DateTime capturedAt;
    readonly Action<BitmapSource, DateTime> approved;
    public bool IsLobby { get; private set; }

    public PreviewWindow(Window owner, BitmapSource bitmap, DateTime time, Action<BitmapSource, DateTime> approved, bool lobbyOnly = false)
    {
        this.approved = approved;
        Owner = owner;
        SetResourceReference(IconProperty, "WindowIcon");
        SetResourceReference(BackgroundProperty, "Base");
        SetResourceReference(ForegroundProperty, "Ink");
        dimensions.SetResourceReference(TextBlock.ForegroundProperty, "Muted");
        trimStatus.SetResourceReference(TextBlock.ForegroundProperty, "Accent");
        FontFamily = owner.FontFamily;
        FontSize = 13;
        Title = lobbyOnly ? Locale.T("Lobby screenshot") : Locale.T("Clipboard preview");
        caption.Text = lobbyOnly ? Locale.T("Select lobby names") : Title;
        WindowStartupLocation = WindowStartupLocation.CenterOwner;
        Width = Math.Min(1060, SystemParameters.WorkArea.Width - 70);
        Height = Math.Min(800, SystemParameters.WorkArea.Height - 70);
        MinWidth = 520; MinHeight = 400;
        WindowStyle = WindowStyle.None;
        WindowChrome.SetWindowChrome(this, new WindowChrome { CaptionHeight = 0, ResizeBorderThickness = new(6), GlassFrameThickness = new(0), CornerRadius = new(12) });
        var shell = new Border { CornerRadius = new(12), BorderThickness = new(1), Padding = new(22) };
        shell.SetResourceReference(Border.BackgroundProperty, "Base");
        shell.SetResourceReference(Border.BorderBrushProperty, "Edge");
        Content = shell;
        var grid = new Grid();
        grid.RowDefinitions.Add(new() { Height = GridLength.Auto });
        grid.RowDefinitions.Add(new() { Height = new GridLength(1, GridUnitType.Star) });
        grid.RowDefinitions.Add(new() { Height = GridLength.Auto });
        shell.Child = grid;
        var header = new DockPanel { Margin = new(0, 0, 0, 16) };
        var close = new Button { Content = "\uE8BB", ToolTip = Locale.T("Close"), Tag = "Close", Style = (Style)FindResource("CaptionButton"), VerticalAlignment = VerticalAlignment.Top };
        close.Click += (_, _) => Close();
        DockPanel.SetDock(close, Dock.Right); header.Children.Add(close);
        var mark = new Image { Width = 32, Height = 32, Margin = new(0, 0, 12, 0) };
        mark.SetResourceReference(Image.SourceProperty, "AppLogo");
        DockPanel.SetDock(mark, Dock.Left); header.Children.Add(mark);
        var titles = new StackPanel(); titles.Children.Add(caption); titles.Children.Add(dimensions); header.Children.Add(titles);
        header.MouseLeftButtonDown += (_, e) => { if (e.OriginalSource is not Button && e.LeftButton == MouseButtonState.Pressed) DragMove(); };
        grid.Children.Add(header);
        Grid.SetRow(view, 1); grid.Children.Add(view);
        var footer = new StackPanel { Margin = new(0, 16, 0, 0) };
        footer.Children.Add(trimStatus);
        var hint = new TextBlock
        {
            Text = lobbyOnly
                ? Locale.T("Drag around one column of 1–5 names. Leave levels and icons outside the box.")
                : Locale.T("For a lobby, select one column of 1–5 names without levels or icons. For a match, keep the full player area."),
            TextWrapping = TextWrapping.Wrap, Margin = new(0, 0, 0, 14)
        };
        hint.SetResourceReference(TextBlock.ForegroundProperty, "Muted");
        footer.Children.Add(hint);
        var buttons = new WrapPanel();
        process.Content = Locale.T("Process match image");
        process.Click += (_, _) => Approve();
        var discard = new Button { Content = Locale.T("Discard"), Margin = new(10, 0, 0, 0) };
        discard.Click += (_, _) => Close();
        var reset = new Button { Content = Locale.T("Use whole image"), Margin = new(10, 0, 0, 0), Style = (Style)FindResource("Quiet") };
        reset.Click += (_, _) => RestoreOriginal();
        var lobby = new Button { Content = Locale.T("Scan lobby names"), Style = (Style)FindResource("Primary"), Margin = new(0,0,10,0) };
        lobby.Click += (_, _) => { IsLobby = true; Approve(); };
        if (lobbyOnly) process.Visibility = Visibility.Collapsed;
        buttons.Children.Add(lobby);
        buttons.Children.Add(process); buttons.Children.Add(discard); buttons.Children.Add(reset); footer.Children.Add(buttons);
        Grid.SetRow(footer, 2); grid.Children.Add(footer);
        view.SelectionChanged += () => { selectionRevision++; UpdateCaption(); };
        KeyDown += (_, e) => { if (e.Key == Key.Escape) Close(); };
        SetImage(bitmap, time);
    }

    public void SetImage(BitmapSource bitmap, DateTime time)
    {
        capturedAt = time;
        imageVersion++;
        originalImage = bitmap;
        automaticArea = null;
        view.Image = bitmap;
        trimStatus.Text = "";
        UpdateCaption();
    }


    public void SetSelection(Int32Rect rect) => view.SetSelection(rect);
    public Int32Rect? Selection => view.Selection ?? automaticArea;
    public Size PreviewPixelSize => view.Image == null ? default : new Size(view.Image.PixelWidth, view.Image.PixelHeight);
    public void RestoreOriginal()
    {
        automaticArea = null;
        view.Image = originalImage;
        trimStatus.Text = Locale.T("Original image restored. Drag to select a different area if needed.");
    }
    public string TrimStatus => trimStatus.Text;
    public async Task AutoTrimAsync(Func<Task<Int32Rect?>> detect)
    {
        int version = imageVersion, revision = selectionRevision;
        process.IsEnabled = false;
        trimStatus.Text = Locale.T("Finding player areas…");
        try
        {
            var selection = await detect();
            if (!IsLoaded || version != imageVersion) return;
            if (revision != selectionRevision)
            { trimStatus.Text = Locale.T("Your manual selection has been kept."); return; }
            if (selection is Int32Rect area)
            {
                var cropped = new CroppedBitmap(originalImage!, area);
                cropped.Freeze();
                automaticArea = area;
                view.Image = cropped;
                trimStatus.Text = Locale.T("Cropped to the player area. Choose Use whole image to restore the original.");
            }
            else trimStatus.Text = Locale.T("Player area could not be detected. Drag to select it manually.");
        }
        catch (Exception ex)
        { if (IsLoaded && version == imageVersion) trimStatus.Text = "Automatic trim unavailable: " + ex.Message + " Drag to select manually."; }
        finally { if (version == imageVersion) process.IsEnabled = true; }
    }
    public void Approve() { var selected = view.SelectedBitmap(); Close(); approved(selected, capturedAt); }

    void UpdateCaption()
    {
        if (view.Image is not BitmapSource image) return;
        dimensions.Text = $"{image.PixelWidth:N0} × {image.PixelHeight:N0} pixels" +
            (view.Selection is Int32Rect rect ? $"   •   Selected: {rect.Width:N0} × {rect.Height:N0}" : automaticArea != null ? "   •   Automatically cropped" : "   •   Whole image");
    }
}
