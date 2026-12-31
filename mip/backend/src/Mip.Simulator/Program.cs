using Mip.Devices;
using Mip.Domain;
using Mip.Simulator;

var builder = Host.CreateApplicationBuilder(args);
builder.Services.Configure<AgentOptions>(builder.Configuration.GetSection("Agent"));
builder.Services.AddSingleton(TimeProvider.System);
// Adapters for real protocols (Modbus TCP, OPC UA, ...) are registered here, next to the simulated one.
builder.Services.AddSingleton<IDeviceAdapterFactory>(p => new SimulatedAdapterFactory(p.GetRequiredService<TimeProvider>())
{
    Past = SimulatedPast.Load(Path.Combine(p.GetRequiredService<Microsoft.Extensions.Options.IOptions<AgentOptions>>().Value.DefinitionsPath, "..", "simulated-past.json")),
});
builder.Services.AddSingleton<DeviceAdapterRegistry>();
builder.Services.AddHostedService<AgentHost>();
await builder.Build().RunAsync();

/// <summary>Runs one agent per machine definition that has credentials. In production every machine runs its own.</summary>
internal sealed class AgentHost(Microsoft.Extensions.Options.IOptions<AgentOptions> options, DeviceAdapterRegistry adapters, TimeProvider time, ILoggerFactory loggers) : BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        var logger = loggers.CreateLogger<MachineAgent>();
        var agents = new List<MachineAgent>();
        foreach (var file in Directory.GetFiles(options.Value.DefinitionsPath, "*.json").Order())
        {
            var (definition, issues) = DefinitionValidator.Read(await File.ReadAllTextAsync(file, stoppingToken));
            if (definition is null || issues.Count > 0) { logger.LogError("Ignoring {File}: {Problem}", Path.GetFileName(file), issues[0]); continue; }
            if (!File.Exists(Path.Combine(options.Value.CredentialsPath, definition.Id))) { logger.LogError("There are no MQTT credentials for {MachineId}: run scripts/init.sh again", definition.Id); continue; }
            agents.Add(new MachineAgent(definition, options.Value, adapters, time, logger));
        }
        await Task.WhenAll(agents.Select(a => a.RunAsync(stoppingToken)));
        foreach (var agent in agents) await agent.DisposeAsync();
    }
}
