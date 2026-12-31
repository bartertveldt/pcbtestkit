using System.Text.Json.Nodes;
using Mip.Devices;
using Mip.Domain;

namespace Mip.Tests;

public class SimulatedDeviceTests
{
    private sealed class Reports : IProgress<ExecutionReport>
    {
        public readonly List<ExecutionReport> All = [];
        public void Report(ExecutionReport value) { lock (All) All.Add(value); }
        public ExecutionReport Last { get { lock (All) return All[^1]; } }
    }

    private readonly SimulatedDevice _drive = new(TestData.FillingLine.FindComponent("drive-filler")!, TimeProvider.System, new Random(1), timeScale: 0.002);
    private readonly Reports _reports = new();

    private static DesiredFirmware Release(string version) => new()
    {
        Version = version, OperationId = "op", Sha256 = FirmwareCompatibility.Sha256(FirmwareCompatibility.SimulatedImage("Nordwerk Drives", "ND-400", version)),
    };

    private void Run(int ticks = 50) { for (var i = 0; i < ticks; i++) _drive.Tick(TimeSpan.FromSeconds(1)); }

    [Fact]
    public async Task It_says_that_it_is_simulated() => Assert.True((await _drive.GetDeviceInformationAsync(default)).Simulated);

    [Fact]
    public async Task An_update_goes_through_its_phases()
    {
        await _drive.UpdateFirmwareAsync(Release("2.2.0"), _reports, default);
        Assert.Equal("2.2.0", await _drive.GetFirmwareVersionAsync(default));
        Assert.Equal([ExecutionPhase.Received, ExecutionPhase.Downloading, ExecutionPhase.Verifying, ExecutionPhase.Installing, ExecutionPhase.Restarting, ExecutionPhase.Succeeded],
            _reports.All.Select(r => r.Phase).Distinct());
        Assert.Equal(ChecksumResult.Matched, _reports.Last.Checksum);
    }

    [Fact]
    public async Task A_corrupt_image_is_not_installed()
    {
        _drive.Apply(SimulationScenario.CorruptNextFirmware);
        await _drive.UpdateFirmwareAsync(Release("2.2.0"), _reports, default);
        Assert.Equal((ExecutionPhase.Failed, ChecksumResult.Mismatched), (_reports.Last.Phase, _reports.Last.Checksum));
        Assert.Equal("2.1.0", await _drive.GetFirmwareVersionAsync(default));
    }

    [Fact]
    public async Task The_device_checks_values_itself()
    {
        await _drive.ApplyConfigurationAsync(new Dictionary<string, JsonValue> { ["setpointRpm"] = JsonValue.Create(99999) }, "op", _reports, default);
        Assert.Equal(ExecutionPhase.Failed, _reports.Last.Phase);
        Assert.Equal(1350, ConfigurationValidator.AsNumber((await _drive.GetConfigurationAsync(default)).Values["setpointRpm"]));
    }

    [Fact]
    public async Task A_request_waits_while_the_device_is_away()
    {
        _drive.Apply(SimulationScenario.Disconnect);
        var change = _drive.ApplyConfigurationAsync(new Dictionary<string, JsonValue> { ["setpointRpm"] = JsonValue.Create(1000) }, "op", _reports, default);
        await Task.Delay(50);
        Assert.False(change.IsCompleted);
        Assert.Empty(_reports.All);
        Assert.Equal(Connectivity.Offline, (await _drive.GetOperationalStateAsync(default)).Connectivity);
        _drive.Apply(SimulationScenario.Reconnect);
        await change;
        Assert.Equal(ExecutionPhase.Succeeded, _reports.Last.Phase);
    }

    [Fact]
    public async Task Overheating_warns_and_recovery_clears_it()
    {
        _drive.Apply(SimulationScenario.TemperatureWarning);
        Run();
        var hot = await _drive.GetOperationalStateAsync(default);
        Assert.Equal((HealthState.Warning, "TEMPERATURE_HIGH"), (hot.Health, Assert.Single(hot.Errors).Code));
        _drive.Apply(SimulationScenario.Recover);
        Run();
        Assert.Equal(HealthState.Ok, (await _drive.GetOperationalStateAsync(default)).Health);
    }

    [Fact]
    public async Task A_fault_stops_the_drive()
    {
        _drive.Apply(SimulationScenario.Fault);
        Run();
        Assert.Equal(OperationalState.Fault, (await _drive.GetOperationalStateAsync(default)).Operational);
        Assert.Equal(0, (await _drive.GetTelemetryAsync(default)).Values["rpm"], 0);
    }

    [Fact]
    public async Task Another_unit_has_another_serial_number()
    {
        _drive.Apply(SimulationScenario.ReplaceComponent);
        Assert.NotEqual("ND400-71035", (await _drive.GetDeviceInformationAsync(default)).SerialNumber);
    }

    [Fact]
    public void A_component_without_an_adapter_is_an_error()
    {
        var machine = TestData.FillingLine;
        var physical = machine.Components[0] with { Simulated = false };
        Assert.Throws<NotSupportedException>(() => new DeviceAdapterRegistry([new SimulatedAdapterFactory(TimeProvider.System)]).Create(machine, physical));
    }
}

public sealed class SimulatedWearTests
{
    [Fact]
    public void Wear_goes_on_after_a_restart_until_someone_does_the_work()
    {
        var time = new Microsoft.Extensions.Time.Testing.FakeTimeProvider(DateTimeOffset.Parse("2026-01-01T00:00:00Z"));
        var drive = TestData.FillingLine.FindComponent("drive-filler")!;
        SimulatedDevice Device() => new(drive, time, new Random(1), 0.001, [new Wear("temperature", time.GetUtcNow().AddDays(-10), 1)]);
        double Temperature(SimulatedDevice d) { for (var i = 0; i < 20; i++) d.Tick(TimeSpan.FromSeconds(1)); return d.GetTelemetryAsync(default).Result.Values["temperature"]; }

        var device = Device();
        Assert.InRange(Temperature(device), 56, 60);
        time.Advance(TimeSpan.FromDays(5));
        var restarted = Device();
        restarted.Restore(device.Memory);
        Assert.InRange(Temperature(restarted), 61, 65);
        restarted.Apply(SimulationScenario.Recover);
        Assert.InRange(Temperature(restarted), 61, 65);   // clearing errors cleans no filter
        restarted.Apply(SimulationScenario.Maintain);
        Assert.InRange(Temperature(restarted), 46, 50);
    }
}
