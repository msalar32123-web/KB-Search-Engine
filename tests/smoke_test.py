import os
import tempfile
from pathlib import Path

tmp = tempfile.TemporaryDirectory()
os.environ["KB_DATA_DIR"] = tmp.name
os.environ["KB_ADMIN_TOKEN"] = "test-token"

import app

client = app.app.test_client()

assert client.get("/health").status_code == 200
assert client.get("/api/stats").status_code == 200

r = client.get("/api/search?q=artificial+intelligence")
assert r.status_code == 200
assert r.get_json()["results"]

r = client.post("/api/crawl", json={"seed_url":"http://127.0.0.1","max_pages":1})
assert r.status_code in (401,503)

r = client.post(
    "/api/crawl",
    headers={"X-KB-Admin-Token":"test-token"},
    json={"seed_url":"http://127.0.0.1","max_pages":1}
)
assert r.status_code == 400  # SSRF/private-IP protection

print("KB Search smoke tests passed.")
