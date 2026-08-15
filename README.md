# KB Search Engine — Production v3

A deployable search-engine prototype using:

- Flask web/API server
- Gunicorn production process manager
- SQLite FTS5 index
- Website crawler
- KB Rank
- Protected crawler admin
- Docker
- Persistent storage support
- Render Blueprint
- Railway config
- Fly.io config
- Docker Compose

## Local Windows

1. Extract this folder.
2. Run `run_windows.bat`.
3. Open `http://127.0.0.1:8080`.
4. Crawler admin: `http://127.0.0.1:8080/admin`.

The local launcher creates a virtual environment and installs requirements the first time.

## Local macOS/Linux

```bash
chmod +x run_mac_linux.sh
./run_mac_linux.sh
```

## Docker

Set an admin token:

```bash
export KB_ADMIN_TOKEN="replace-this-with-a-long-secret"
docker compose up -d --build
```

Windows PowerShell:

```powershell
$env:KB_ADMIN_TOKEN="replace-this-with-a-long-secret"
docker compose up -d --build
```

## Production

See `DEPLOYMENT.md`.

## Important

This package is ready to deploy as a small production search service, but a Google-scale engine requires distributed crawling/indexing, much larger storage, queueing, ML ranking, spam systems, monitoring, and multi-region infrastructure.
