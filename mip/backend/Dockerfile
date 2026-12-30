# Build context: the mip folder. Targets: api, simulator.
FROM mcr.microsoft.com/dotnet/sdk:10.0 AS build
WORKDIR /src
COPY backend/global.json backend/Directory.Build.props ./
COPY backend/src/ src/
RUN dotnet publish src/Mip.Api -c Release -o /out/api \
 && dotnet publish src/Mip.Simulator -c Release -o /out/simulator

FROM mcr.microsoft.com/dotnet/aspnet:10.0 AS api
WORKDIR /app
RUN mkdir /keys /files && chown $APP_UID /keys /files
COPY --from=build /out/api .
ENV Mip__FilesPath=/files ASPNETCORE_HTTP_PORTS=8080 Ditto__CaCertificateFile=/run/secrets/mip-ca.crt
USER $APP_UID
EXPOSE 8080
ENTRYPOINT ["dotnet", "Mip.Api.dll"]

FROM mcr.microsoft.com/dotnet/aspnet:10.0 AS simulator
WORKDIR /app
RUN mkdir /data && chown $APP_UID /data
COPY --from=build /out/simulator .
USER $APP_UID
ENTRYPOINT ["dotnet", "Mip.Simulator.dll"]
