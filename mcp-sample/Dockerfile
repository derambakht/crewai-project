# Academy finance: one Dockerfile, two images (pick one with --target)
#   docker build --target api -t academy-finance-api .   ->  http://localhost:5100
#   docker build --target mcp -t academy-finance-mcp .   ->  http://localhost:5200/mcp

# ---- build both projects ----
FROM mcr.microsoft.com/dotnet/sdk:10.0 AS build
WORKDIR /src
COPY src/Academy.Finance.Api/Academy.Finance.Api.csproj src/Academy.Finance.Api/
COPY src/Academy.Finance.Mcp/Academy.Finance.Mcp.csproj src/Academy.Finance.Mcp/
RUN dotnet restore src/Academy.Finance.Api/Academy.Finance.Api.csproj \
 && dotnet restore src/Academy.Finance.Mcp/Academy.Finance.Mcp.csproj
COPY src/ src/
RUN dotnet publish src/Academy.Finance.Api/Academy.Finance.Api.csproj -c Release --no-restore -o /out/api \
 && dotnet publish src/Academy.Finance.Mcp/Academy.Finance.Mcp.csproj -c Release --no-restore -o /out/mcp

# ---- finance REST API (EF Core + SQLite in /data) ----
FROM mcr.microsoft.com/dotnet/aspnet:10.0 AS api
WORKDIR /app
COPY --from=build /out/api .
ENV ASPNETCORE_HTTP_PORTS=5100 \
    ConnectionStrings__Finance="Data Source=/data/academy.db"
RUN mkdir -p /data && chown $APP_UID /data
USER $APP_UID
EXPOSE 5100
ENTRYPOINT ["dotnet", "Academy.Finance.Api.dll"]

# ---- MCP server (Streamable HTTP at /mcp, calls the API) ----
FROM mcr.microsoft.com/dotnet/aspnet:10.0 AS mcp
WORKDIR /app
COPY --from=build /out/mcp .
ENV ASPNETCORE_HTTP_PORTS=5200 \
    FinanceApi__BaseUrl=http://finance-api:5100/
USER $APP_UID
EXPOSE 5200
ENTRYPOINT ["dotnet", "Academy.Finance.Mcp.dll"]
