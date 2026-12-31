using System.Diagnostics;
using System.IO;
using System.Text;
using System.Text.Json;

namespace BrokenArrowElo;

public sealed class EngineClient : IDisposable
{
    Process? process;
    readonly SemaphoreSlim gate = new(1);
    readonly SemaphoreSlim writerGate = new(1);
    public bool Offline { get; set; }
    public JsonElement Activity { get; private set; }
    public bool RecordHistory { get; set; }
    public bool ThirdPartyApis { get; set; }
    int sequence;
    bool disposed;
    public event Action<string>? Progress;
    public event Action<JsonElement>? PartialResults;

    async Task WriteLineAsync(string line)
    {
        await writerGate.WaitAsync();
        try
        {
            await process!.StandardInput.WriteLineAsync(line);
            await process.StandardInput.FlushAsync();
        }
        finally { writerGate.Release(); }
    }

    public async Task Control(string command)
    {
        if (command is not ("pause" or "resume" or "stop")) throw new ArgumentException("Invalid search command.");
        if (disposed || process is not { HasExited: false }) return;
        await WriteLineAsync(JsonSerializer.Serialize(new { control = command }));
    }

    void Start()
    {
        if (disposed) throw new ObjectDisposedException(nameof(EngineClient));
        if (process is { HasExited: false }) return;
        process?.Dispose();
        var root = AppContext.BaseDirectory;
        var exe = System.IO.Path.Combine(root, "Engine", "BrokenArrowEngine.exe");
        var info = new ProcessStartInfo
        {
            FileName = exe, WorkingDirectory = System.IO.Path.GetDirectoryName(exe)!,
            UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true,
            StandardInputEncoding = new UTF8Encoding(false), StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8
        };
        info.Environment.Remove("STEAM_WEB_API_KEY");
        if (!File.Exists(exe))
        {
            var source = Environment.GetEnvironmentVariable("BROKEN_ARROW_SOURCE");
            if (string.IsNullOrEmpty(source)) throw new IOException("The local Engine folder is missing. Keep the application folder together.");
            info.FileName = System.IO.Path.Combine(source, ".venv", "Scripts", "python.exe");
            info.WorkingDirectory = source;
            info.ArgumentList.Add(System.IO.Path.Combine(source, "src", "engine", "engine_bridge.py"));
        }
        process = Process.Start(info) ?? throw new IOException("Could not start the local OCR engine.");
        process.ErrorDataReceived += (_, e) => { if (e.Data != null) Debug.WriteLine(e.Data); };
        process.BeginErrorReadLine();
    }

    public async Task<JsonElement> Request(string operation, object? body = null)
    {
        await gate.WaitAsync();
        try
        {
            Start();
            int id = ++sequence;
            var payload = body == null ? new Dictionary<string, object?>() :
                JsonSerializer.Deserialize<Dictionary<string, object?>>(JsonSerializer.Serialize(body, Wire.Options))!;
            payload["id"] = id;
            payload["op"] = operation;
            payload["offline"] = Offline;
            payload["third_party"] = ThirdPartyApis && !Offline;
            payload["record_history"] = RecordHistory;
            await WriteLineAsync(JsonSerializer.Serialize(payload, Wire.Options));
            while (true)
            {
                var line = await process!.StandardOutput.ReadLineAsync();
                if (line == null) throw new IOException("The local engine stopped. Refresh to retry.");
                using var document = JsonDocument.Parse(line);
                var root = document.RootElement;
                if (!root.TryGetProperty("id", out var received) || received.ValueKind != JsonValueKind.Number || received.GetInt32() != id)
                    throw new IOException("The local engine returned an unexpected response.");
                if (root.TryGetProperty("activity", out var activity)) Activity = activity.Clone();
                var type = root.GetProperty("type").GetString();
                if (type == "progress") { Progress?.Invoke(root.GetProperty("message").GetString() ?? "Working…"); continue; }
                if (type == "partial") { PartialResults?.Invoke(root.GetProperty("data").Clone()); continue; }
                if (type == "cancelled") throw new OperationCanceledException(root.GetProperty("message").GetString());
                if (type == "error") throw new InvalidOperationException(root.GetProperty("message").GetString());
                return root.GetProperty("data").Clone();
            }
        }
        finally { gate.Release(); }
    }

    public void Dispose()
    {
        disposed = true;
        try
        {
            if (process is { HasExited: false })
            {
                process.StandardInput.Close();
                if (!process.WaitForExit(1200)) process.Kill(entireProcessTree: true);
            }
        }
        catch (InvalidOperationException) { }
        process?.Dispose();
    }
}
