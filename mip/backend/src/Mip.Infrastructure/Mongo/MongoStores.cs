using System.Text.Json;
using Mip.Application.Audit;
using Mip.Application.Machines;
using Mip.Application.Operations;
using Mip.Application.Security;
using Mip.Application.Twins;
using Mip.Domain;
using MongoDB.Bson.Serialization.Attributes;
using MongoDB.Driver;

namespace Mip.Infrastructure.Mongo;

/// <summary>
/// The application's own data. Records are stored as the JSON the application uses, next to the few fields that are
/// queried, so that the domain needs no database attributes.
/// </summary>
public sealed class MongoContext(IMongoDatabase database)
{
    public IMongoCollection<JsonRecord> Users { get; } = database.GetCollection<JsonRecord>("users");
    public IMongoCollection<JsonRecord> Operations { get; } = database.GetCollection<JsonRecord>("operations");
    public IMongoCollection<JsonRecord> Definitions { get; } = database.GetCollection<JsonRecord>("definitions");
    public IMongoCollection<JsonRecord> Audit { get; } = database.GetCollection<JsonRecord>("audit");
    public IMongoCollection<JsonRecord> Snapshots { get; } = database.GetCollection<JsonRecord>("snapshots");

    public async Task PrepareAsync(CancellationToken ct)
    {
        static CreateIndexModel<JsonRecord> By(params string[] fields) =>
            new(Builders<JsonRecord>.IndexKeys.Combine(fields.Select(f => f.StartsWith('-') ? Builders<JsonRecord>.IndexKeys.Descending(f[1..]) : Builders<JsonRecord>.IndexKeys.Ascending(f))));
        await Audit.Indexes.CreateManyAsync([By("-at"), By("machineId", "-at"), By("actor", "-at")], ct);
        await Operations.Indexes.CreateManyAsync([By("machineId", "-at"), By("open")], ct);
        await Definitions.Indexes.CreateManyAsync([By("machineId", "-version")], ct);
    }

    public async Task PingAsync(CancellationToken ct) => await Users.CountDocumentsAsync(Builders<JsonRecord>.Filter.Empty, new CountOptions { Limit = 1 }, ct);
}

[BsonIgnoreExtraElements]
public sealed class JsonRecord
{
    [BsonId] public required string Id { get; init; }
    [BsonElement("at"), BsonDateTimeOptions(Kind = DateTimeKind.Utc)] public DateTime At { get; init; }
    [BsonElement("machineId"), BsonIgnoreIfNull] public string? MachineId { get; init; }
    [BsonElement("componentId"), BsonIgnoreIfNull] public string? ComponentId { get; init; }
    [BsonElement("actor"), BsonIgnoreIfNull] public string? Actor { get; init; }
    [BsonElement("kind"), BsonIgnoreIfNull] public string? Kind { get; init; }
    [BsonElement("version"), BsonIgnoreIfDefault] public int Version { get; init; }
    [BsonElement("open"), BsonIgnoreIfDefault] public bool Open { get; init; }
    /// <summary>As text: keys may contain dots and dollar signs, and numbers keep their exact form.</summary>
    [BsonElement("json")] public required string Json { get; init; }

    public T Read<T>() => JsonSerializer.Deserialize<T>(Json, MipJson.Options)!;
    public static string Write<T>(T value) => JsonSerializer.Serialize(value, MipJson.Options);
}

internal static class MongoHelpers
{
    public static readonly FilterDefinitionBuilder<JsonRecord> Filter = Builders<JsonRecord>.Filter;
    public static readonly ReplaceOptions Upsert = new() { IsUpsert = true };

    public static async Task<bool> TryInsertAsync(this IMongoCollection<JsonRecord> collection, JsonRecord record, CancellationToken ct)
    {
        try { await collection.InsertOneAsync(record, cancellationToken: ct); return true; }
        catch (MongoWriteException e) when (e.WriteError.Category == ServerErrorCategory.DuplicateKey) { return false; }
    }

    public static FilterDefinition<JsonRecord> Match(params (string Field, string? Value)[] fields) =>
        fields.Where(f => f.Value is not null).Aggregate(Filter.Empty, (all, f) => all & Filter.Eq(f.Field, f.Value));
}

public sealed class MongoUserStore(MongoContext db) : IUserStore
{
    private static JsonRecord Record(User u) => new() { Id = u.Name, At = u.CreatedAt.UtcDateTime, Json = JsonRecord.Write(u) };
    public async Task<User?> FindAsync(string name, CancellationToken ct) =>
        (await db.Users.Find(MongoHelpers.Filter.Eq(r => r.Id, name)).FirstOrDefaultAsync(ct))?.Read<User>();
    public async Task<IReadOnlyList<User>> ListAsync(CancellationToken ct) =>
        [.. (await db.Users.Find(MongoHelpers.Filter.Empty).SortBy(r => r.Id).ToListAsync(ct)).Select(r => r.Read<User>())];
    public Task<bool> TryAddAsync(User user, CancellationToken ct) => db.Users.TryInsertAsync(Record(user), ct);
    public Task UpdateAsync(User user, CancellationToken ct) => db.Users.ReplaceOneAsync(MongoHelpers.Filter.Eq(r => r.Id, user.Name), Record(user), cancellationToken: ct);
}

public sealed class MongoOperationStore(MongoContext db) : IOperationStore
{
    public Task SaveAsync(Operation o, CancellationToken ct) => db.Operations.ReplaceOneAsync(MongoHelpers.Filter.Eq(r => r.Id, o.Id), new JsonRecord
    {
        Id = o.Id, At = o.RequestedAt.UtcDateTime, MachineId = o.MachineId, ComponentId = o.ComponentId, Actor = o.RequestedBy, Kind = o.Kind.ToString(), Open = !o.IsFinished, Json = JsonRecord.Write(o),
    }, MongoHelpers.Upsert, ct);

    public async Task<IReadOnlyList<Operation>> QueryAsync(OperationQuery q, CancellationToken ct) =>
        [.. (await db.Operations.Find(MongoHelpers.Match(("machineId", q.MachineId), ("componentId", q.ComponentId), ("kind", q.Kind?.ToString())))
            .SortByDescending(r => r.At).Limit(Math.Clamp(q.Limit, 1, 500)).ToListAsync(ct)).Select(r => r.Read<Operation>())];

    public async Task<IReadOnlyList<Operation>> LoadOpenAsync(CancellationToken ct) =>
        [.. (await db.Operations.Find(MongoHelpers.Filter.Eq(r => r.Open, true)).ToListAsync(ct)).Select(r => r.Read<Operation>())];
}

public sealed class MongoDefinitionStore(MongoContext db) : IDefinitionStore
{
    public async Task<IReadOnlyList<DefinitionVersion>> LoadCurrentAsync(CancellationToken ct) =>
        [.. (await db.Definitions.Find(MongoHelpers.Filter.Empty).SortByDescending(r => r.Version).ToListAsync(ct)).GroupBy(r => r.MachineId).Select(g => g.First().Read<DefinitionVersion>())];

    // The ID holds the version, so two writers cannot both create the same one.
    public Task<bool> TryAddAsync(DefinitionVersion v, CancellationToken ct) => db.Definitions.TryInsertAsync(new JsonRecord
    {
        Id = $"{v.Definition.Id}@{v.Version}", MachineId = v.Definition.Id, Version = v.Version, At = v.SavedAt.UtcDateTime, Actor = v.SavedBy, Json = JsonRecord.Write(v),
    }, ct);

    public async Task<IReadOnlyList<DefinitionVersionInfo>> HistoryAsync(string machineId, CancellationToken ct) =>
        [.. (await db.Definitions.Find(MongoHelpers.Match(("machineId", machineId))).SortByDescending(r => r.Version).Limit(200).ToListAsync(ct))
            .Select(r => r.Read<DefinitionVersion>()).Select(v => new DefinitionVersionInfo(v.Version, v.SavedAt, v.SavedBy, v.Comment))];
}

/// <summary>Inserts and reads only. The database role allows nothing else on this collection either.</summary>
public sealed class MongoAuditStore(MongoContext db) : IAuditStore
{
    public Task AppendAsync(AuditEntry e, CancellationToken ct) => db.Audit.InsertOneAsync(new JsonRecord
    {
        Id = e.Id, At = e.At.UtcDateTime, MachineId = e.MachineId, ComponentId = e.ComponentId, Actor = e.Actor, Kind = e.Action, Json = JsonRecord.Write(e),
    }, cancellationToken: ct);

    public async Task<IReadOnlyList<AuditEntry>> QueryAsync(AuditQuery q, CancellationToken ct)
    {
        var filter = MongoHelpers.Match(("machineId", q.MachineId), ("componentId", q.ComponentId), ("actor", q.Actor), ("kind", q.Action));
        if (q.Before is { } before) filter &= MongoHelpers.Filter.Lt(r => r.At, before.UtcDateTime);
        return [.. (await db.Audit.Find(filter).SortByDescending(r => r.At).ThenByDescending(r => r.Id).Limit(Math.Clamp(q.Limit, 1, 500)).ToListAsync(ct)).Select(r => r.Read<AuditEntry>())];
    }
}

public sealed class MongoSnapshotStore(MongoContext db) : ISnapshotStore
{
    public async Task<IReadOnlyList<TwinSnapshot>> LoadAsync(CancellationToken ct) =>
        [.. (await db.Snapshots.Find(MongoHelpers.Filter.Empty).ToListAsync(ct)).Select(r => r.Read<TwinSnapshot>())];

    public Task SaveAsync(IReadOnlyCollection<TwinSnapshot> snapshots, CancellationToken ct) =>
        db.Snapshots.BulkWriteAsync(snapshots.Select(s => new ReplaceOneModel<JsonRecord>(MongoHelpers.Filter.Eq(r => r.Id, s.DeviceId),
            new JsonRecord { Id = s.DeviceId, At = DateTime.UtcNow, Json = JsonRecord.Write(s) }) { IsUpsert = true }), new BulkWriteOptions { IsOrdered = false }, ct);

    public Task RemoveAsync(IReadOnlyCollection<string> deviceIds, CancellationToken ct) => db.Snapshots.DeleteManyAsync(MongoHelpers.Filter.In(r => r.Id, deviceIds), ct);
}
