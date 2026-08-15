# Production Deployment

KB Search v3 is container-ready and includes deployment configs for Render, Railway, Fly.io, and any Docker host.

## Security added

- Admin-token-protected crawler
- Best-effort SSRF blocking for private/local/reserved IP targets
- Public HTTP/HTTPS ports only
- `robots.txt` checks
- Search/crawl rate limits
- Background crawl jobs
- Security response headers
- HTML escaping in search results
- Health/readiness endpoints
- Persistent-data directory via `KB_DATA_DIR`

## Important architecture note

The current index uses **SQLite FTS5**. Keep **one application instance** while SQLite is the primary index store. Persistent volumes are local to an instance on the supported hosting setups.

For horizontal scale later, move the document/index layer to PostgreSQL + a dedicated search/vector engine (for example OpenSearch, Elasticsearch, Meilisearch, Typesense, or a vector database).

---

## Option A — Render

The repository includes `render.yaml`.

1. Push this folder to a Git repository.
2. In Render, create a Blueprint from the repository.
3. Render builds the Dockerfile.
4. The Blueprint creates a paid Starter web service plus a 1 GB disk at `/var/data`.
5. `KB_ADMIN_TOKEN` is generated automatically.
6. Health check: `/health`.

The SQLite database and crawler index are stored on the persistent disk.

After deploy, read the generated `KB_ADMIN_TOKEN` in the Render environment settings and use it on `/admin`.

---

## Option B — Railway

The repository includes `railway.toml` and a Dockerfile.

1. Create a Railway project from the repository.
2. Add a persistent Volume to the web service.
3. Mount it at `/data`.
4. Add variables:

```text
KB_DATA_DIR=/data
KB_ADMIN_TOKEN=<long-random-secret>
WEB_CONCURRENCY=1
GUNICORN_THREADS=4
GUNICORN_TIMEOUT=300
```

5. Generate a public domain in Railway.
6. Health endpoint: `/health`.

Railway volumes persist data across deploys and restarts, but the volume must be attached at runtime.

---

## Option C — Fly.io

Before the first deployment:

```bash
fly launch --no-deploy
fly volumes create kb_search_data --size 1
fly secrets set KB_ADMIN_TOKEN="YOUR-LONG-RANDOM-TOKEN"
fly deploy
```

The supplied `fly.toml` mounts the volume at `/data`. Change the `app` name before deploying if you keep the provided TOML file.

---

## Option D — Any VPS / Docker server

Create a `.env` file:

```text
KB_ADMIN_TOKEN=<long-random-secret>
```

Then:

```bash
docker compose up -d --build
```

Open:

```text
http://YOUR_SERVER:8080
```

Use a reverse proxy such as Caddy, Nginx, Traefik, or your cloud load balancer for HTTPS and your custom domain.

---

## Custom domain

Point your DNS to the chosen hosting platform, then add the custom domain in that platform's dashboard. Use HTTPS only.

## Production environment variables

```text
KB_ADMIN_TOKEN        required to enable crawling
KB_DATA_DIR           persistent DB/index path
KB_MAX_CRAWL_PAGES    maximum per crawl request
KB_CRAWL_DELAY        delay between successful page fetches
KB_REQUEST_TIMEOUT    outbound request timeout
KB_MAX_HTML_BYTES     maximum downloaded HTML bytes per page
WEB_CONCURRENCY       keep at 1 with SQLite
GUNICORN_THREADS      recommended 4
GUNICORN_TIMEOUT      recommended 300
```

## Health endpoints

- `/health`
- `/ready`

## Next scale stage

For larger production traffic, split the system into:

```text
Public Search API
      ↓
Ranking Service
      ↓
Distributed Search Index
      ↑
Crawler Queue → Crawler Workers
      ↓
Object Storage / Document Store
```

The included production package is deployable now, but it remains a small-search-engine architecture rather than Google-scale infrastructure.
