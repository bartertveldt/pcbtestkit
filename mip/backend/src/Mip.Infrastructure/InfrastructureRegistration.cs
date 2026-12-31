using System.Net.Http.Headers;
using System.Net.Security;
using System.Security.Cryptography.X509Certificates;
using System.Text;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Options;
using Mip.Application.Audit;
using Mip.Application.Files;
using Mip.Application.Machines;
using Mip.Application.Maintenance;
using Mip.Application.Operations;
using Mip.Application.Security;
using Mip.Application.Twins;
using Mip.Infrastructure.Ditto;
using Mip.Infrastructure.Files;
using Mip.Infrastructure.Mongo;
using MongoDB.Driver;

namespace Mip.Infrastructure;

public static class InfrastructureRegistration
{
    public static IServiceCollection AddMongoStores(this IServiceCollection services, IConfiguration configuration)
    {
        services.AddSingleton(_ =>
        {
            var url = new MongoUrl(configuration["Mongo:ConnectionString"] ?? throw new InvalidOperationException("Mongo:ConnectionString is not configured."));
            var settings = MongoClientSettings.FromUrl(url);
            settings.ServerSelectionTimeout = TimeSpan.FromSeconds(5);
            return new MongoContext(new MongoClient(settings).GetDatabase(url.DatabaseName));
        });
        return services.AddSingleton<IUserStore, MongoUserStore>().AddSingleton<IOperationStore, MongoOperationStore>()
            .AddSingleton<IDefinitionStore, MongoDefinitionStore>().AddSingleton<IAuditStore, MongoAuditStore>().AddSingleton<ISnapshotStore, MongoSnapshotStore>();
    }

    public static IServiceCollection AddEngineeringFiles(this IServiceCollection services, string path, IConfiguration configuration)
    {
        services.AddSingleton<IEngineeringFileStore>(_ => new DiskFileStore(path)).AddSingleton<IConditionStore>(_ => new DiskConditionStore(Path.Combine(path, "condition")));
        var kicad = configuration["Kicad:BaseUrl"];
        services.AddHttpClient(KicadService.Client, client =>
        {
            if (!string.IsNullOrEmpty(kicad)) client.BaseAddress = new Uri(kicad.TrimEnd('/') + "/");
            client.Timeout = TimeSpan.FromMinutes(20);
        }).ConfigurePrimaryHttpMessageHandler(() => new SocketsHttpHandler { UseProxy = false, ConnectTimeout = TimeSpan.FromSeconds(5) });
        return services.AddSingleton<IKicadService, KicadService>();
    }

    public static IServiceCollection AddDittoTwins(this IServiceCollection services, IConfiguration configuration)
    {
        services.AddOptions<DittoOptions>().Bind(configuration.GetSection("Ditto")).ValidateDataAnnotations()
            .Validate(o => new[] { o.Reader, o.Service, o.Provisioner }.All(c => c.Password.Length > 0), "Ditto needs a password for each of Reader, Service and Provisioner.")
            .Validate(o => Uri.TryCreate(o.BaseUrl, UriKind.Absolute, out var u) && (u.Scheme == Uri.UriSchemeHttps || u.IsLoopback), "Ditto:BaseUrl must use https (http is allowed on loopback only).")
            .ValidateOnStart();
        AddClient(DittoService.Reader, o => o.Reader);
        AddClient(DittoService.Service, o => o.Service);
        AddClient(DittoService.Provisioner, o => o.Provisioner);
        services.AddSingleton<DittoService>();
        return services.AddSingleton<ITwinRepository>(p => p.GetRequiredService<DittoService>()).AddSingleton<ITwinEventSource>(p => p.GetRequiredService<DittoService>());

        void AddClient(string name, Func<DittoOptions, DittoCredential> credential) => services.AddHttpClient(name, (provider, client) =>
            {
                var options = provider.GetRequiredService<IOptions<DittoOptions>>().Value;
                var c = credential(options);
                client.BaseAddress = new Uri(options.BaseUrl.TrimEnd('/') + "/");
                client.Timeout = TimeSpan.FromSeconds(30);   // the SSE stream is covered up to its headers only
                client.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Basic", Convert.ToBase64String(Encoding.UTF8.GetBytes($"{c.UserName}:{c.Password}")));
            })
            .ConfigurePrimaryHttpMessageHandler(provider => new SocketsHttpHandler
            {
                UseProxy = false, ConnectTimeout = TimeSpan.FromSeconds(5), PooledConnectionLifetime = TimeSpan.FromMinutes(5),
                SslOptions = TrustOnly(provider.GetRequiredService<IOptions<DittoOptions>>().Value.CaCertificateFile),
            });
    }

    /// <summary>TLS options that trust exactly one private CA. Host name and validity are still checked.</summary>
    public static SslClientAuthenticationOptions TrustOnly(string? caFile)
    {
        var ssl = new SslClientAuthenticationOptions();
        if (string.IsNullOrEmpty(caFile)) return ssl;
        var policy = new X509ChainPolicy { TrustMode = X509ChainTrustMode.CustomRootTrust, RevocationMode = X509RevocationMode.NoCheck };
        policy.CustomTrustStore.ImportFromPemFile(caFile);
        ssl.CertificateChainPolicy = policy;
        return ssl;
    }
}
