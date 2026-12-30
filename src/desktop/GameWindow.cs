using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Interop;

namespace BrokenArrowElo;

// Use Windows foreground metadata and client coordinates only.
internal static class GameWindow
{
    [StructLayout(LayoutKind.Sequential)]
    struct Rect { public int Left, Top, Right, Bottom; }
    [StructLayout(LayoutKind.Sequential)]
    struct Point { public int X, Y; }

    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr hwnd, out int pid);
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr hwnd);
    [DllImport("user32.dll")] static extern bool GetClientRect(IntPtr hwnd, out Rect rect);
    [DllImport("user32.dll")] static extern bool ClientToScreen(IntPtr hwnd, ref Point point);
    [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr hwnd, out Rect rect);
    [DllImport("user32.dll")] static extern bool SetWindowPos(IntPtr hwnd, IntPtr after, int x, int y, int cx, int cy, uint flags);

    internal static bool IsGame(string name) => name.Equals("BrokenArrow", StringComparison.OrdinalIgnoreCase);

    internal static Int32Rect? Active()
    {
        var hwnd = GetForegroundWindow();
        if (hwnd == IntPtr.Zero || IsIconic(hwnd) || GetWindowThreadProcessId(hwnd, out int pid) == 0) return null;
        try
        {
            using var process = Process.GetProcessById(pid);
            if (!IsGame(process.ProcessName)) return null;
        }
        catch (Exception ex) when (ex is ArgumentException or InvalidOperationException or System.ComponentModel.Win32Exception)
        {
            return null;
        }
        Point origin = default;
        if (!GetClientRect(hwnd, out var rect) || !ClientToScreen(hwnd, ref origin) ||
            rect.Right <= 0 || rect.Bottom <= 0 || hwnd != GetForegroundWindow()) return null;
        return new Int32Rect(origin.X, origin.Y, rect.Right, rect.Bottom);
    }

    internal static Int32Rect? Clamp(Int32Rect game, Int32Rect panel)
    {
        if (panel.Width > game.Width || panel.Height > game.Height) return null;
        return new Int32Rect(Math.Clamp(panel.X, game.X, game.X + game.Width - panel.Width),
            Math.Clamp(panel.Y, game.Y, game.Y + game.Height - panel.Height), panel.Width, panel.Height);
    }

    internal static bool Fit(Window window, Int32Rect game)
    {
        var hwnd = new WindowInteropHelper(window).Handle;
        if (!GetWindowRect(hwnd, out var r)) return false;
        var panel = new Int32Rect(r.Left, r.Top, r.Right - r.Left, r.Bottom - r.Top);
        if (Clamp(game, panel) is not { } target) return false;
        return target == panel || SetWindowPos(hwnd, IntPtr.Zero, target.X, target.Y, 0, 0, 0x0015);
    }
}
