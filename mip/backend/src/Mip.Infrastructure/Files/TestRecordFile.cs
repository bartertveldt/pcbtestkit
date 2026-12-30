using System.Text.Json;
using Mip.Application.Files;
using Mip.Domain;

namespace Mip.Infrastructure.Files;

/// <summary>One line of JSON per record, only ever appended to.</summary>
public sealed class TestRecordFile(string path) : ITestRecordStore
{
    public async Task<IReadOnlyList<TestRecord>> LoadAsync(CancellationToken ct)
    {
        if (!File.Exists(path)) return [];
        var text = await File.ReadAllTextAsync(path, ct);
        // A crash can cut off the last line. That record was never confirmed to anyone.
        var end = text.LastIndexOf('\n') + 1;
        if (end < text.Length) await File.WriteAllTextAsync(path, text[..end], ct);
        return [.. text[..end].Split('\n', StringSplitOptions.RemoveEmptyEntries).Select(l => JsonSerializer.Deserialize<TestRecord>(l, MipJson.Options)!)];
    }

    public async Task AppendAsync(TestRecord record, CancellationToken ct)
    {
        await using var file = new FileStream(path, FileMode.Append, FileAccess.Write, FileShare.Read);
        await file.WriteAsync(JsonSerializer.SerializeToUtf8Bytes(record, MipJson.Options).Append((byte)'\n').ToArray(), ct);
        file.Flush(flushToDisk: true);
    }
}
