using System.IO;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.ComTypes;
using System.Text;

namespace BrokenArrowElo;

/// <summary>Keep the existing WPF shortcut in sync. Never create or retarget shortcuts.</summary>
internal static class DesktopIcon
{
    const string Shortcut = "Broken Arrow Elo WPF.lnk";
    const StringComparison SamePath = StringComparison.OrdinalIgnoreCase;

    internal static bool IsManaged(string executable, string target, string icon, int index)
    {
        if (index != 0 || !string.Equals(target, executable, SamePath)) return false;
        if (icon.Length == 0 || string.Equals(icon, target, SamePath)) return true;
        var assets = Path.Combine(Path.GetDirectoryName(executable)!, "assets");
        return string.Equals(icon, Path.Combine(assets, "companion-facet-v2.ico"), SamePath) ||
               string.Equals(icon, Path.Combine(assets, "broken-arrow-elo.ico"), SamePath) ||
               ColorScheme.All.Any(s => string.Equals(icon, Path.Combine(assets, "companion-v3", s.Name + ".ico"), SamePath)) ||
               ColorScheme.IconSchemes.Any(s => string.Equals(icon, s.Icon.PathOnDisk, SamePath));
    }

    public static void Sync(ColorScheme scheme)
    {
        if (Environment.ProcessPath is not string executable) return;
        var desktop = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
        if (desktop.Length == 0) return;
        var path = Path.Combine(desktop, "Broken Arrow Match Intel.lnk");
        if (!File.Exists(path)) path = Path.Combine(desktop, Shortcut);
        var newIcon = scheme.Icon.PathOnDisk;
        if (!File.Exists(path) || !File.Exists(newIcon)) return;
        object? link = null;
        try
        {
            if ((File.GetAttributes(path) & (FileAttributes.ReadOnly | FileAttributes.ReparsePoint)) != 0) return;
            link = new ShellLink();
            var file = (IPersistFile)link;
            var shortcut = (IShellLinkW)link;
            file.Load(path, 0);
            var target = new StringBuilder(32768);
            var oldIcon = new StringBuilder(32768);
            shortcut.GetPath(target, target.Capacity, IntPtr.Zero, 4); // SLGP_RAWPATH, no resolution
            shortcut.GetIconLocation(oldIcon, oldIcon.Capacity, out int index);
            if (string.Equals(oldIcon.ToString(), newIcon, SamePath) ||
                !IsManaged(executable, target.ToString(), oldIcon.ToString(), index)) return;
            shortcut.SetIconLocation(newIcon, 0);
            file.Save(path, true);
            // SHCNE_UPDATEITEM, SHCNF_PATHW | SHCNF_FLUSHNOWAIT. Refresh just this link.
            SHChangeNotify(0x2000, 0x2005, path, IntPtr.Zero);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or COMException)
        {
            // A locked or redirected desktop must not prevent switching themes.
            System.Diagnostics.Trace.WriteLine($"Could not refresh the Elo shortcut: {e.Message}");
        }
        finally { if (link != null) Marshal.ReleaseComObject(link); }
    }

    [DllImport("shell32.dll", CharSet = CharSet.Unicode, ExactSpelling = true)]
    static extern void SHChangeNotify(int evt, uint flags, string path, IntPtr unused);

    [ComImport, Guid("00021401-0000-0000-C000-000000000046")]
    class ShellLink { }

    // IShellLinkW through SetIconLocation, in shell32 vtable order.
    [ComImport, Guid("000214F9-0000-0000-C000-000000000046"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IShellLinkW
    {
        void GetPath([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder value, int capacity, IntPtr data, uint flags);
        void GetIDList(out IntPtr id);
        void SetIDList(IntPtr id);
        void GetDescription([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder value, int capacity);
        void SetDescription([MarshalAs(UnmanagedType.LPWStr)] string value);
        void GetWorkingDirectory([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder value, int capacity);
        void SetWorkingDirectory([MarshalAs(UnmanagedType.LPWStr)] string value);
        void GetArguments([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder value, int capacity);
        void SetArguments([MarshalAs(UnmanagedType.LPWStr)] string value);
        void GetHotkey(out ushort value);
        void SetHotkey(ushort value);
        void GetShowCmd(out int value);
        void SetShowCmd(int value);
        void GetIconLocation([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder value, int capacity, out int index);
        void SetIconLocation([MarshalAs(UnmanagedType.LPWStr)] string value, int index);
    }
}
