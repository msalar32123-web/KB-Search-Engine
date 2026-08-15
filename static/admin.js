const $ = s => document.querySelector(s);
let pollTimer = null;

function token() {
  return $("#adminToken").value.trim();
}

async function stats() {
  try {
    const r = await fetch("/api/stats");
    const s = await r.json();
    $("#adminStats").innerHTML = `
      <div class="stat"><strong>${s.pages}</strong><span>Indexed pages</span></div>
      <div class="stat"><strong>${s.domains}</strong><span>Domains</span></div>
      <div class="stat"><strong>${s.links}</strong><span>Discovered links</span></div>
      <div class="stat"><strong>${s.crawls}</strong><span>Crawl runs</span></div>`;
    if (!s.crawler_enabled) {
      $("#crawlLog").textContent =
        "Crawler is disabled on the server. Set KB_ADMIN_TOKEN in your hosting environment.";
    }
  } catch (e) {
    $("#adminStats").innerHTML = "<p>Server unavailable.</p>";
  }
}

async function pollJob(jobId) {
  clearTimeout(pollTimer);
  try {
    const r = await fetch(`/api/crawl/${encodeURIComponent(jobId)}`, {
      headers: {"X-KB-Admin-Token": token()}
    });
    const data = await r.json();
    if (!r.ok) throw new Error(data.error || "Unable to read crawl job.");

    $("#crawlLog").textContent = JSON.stringify(data, null, 2);

    if (data.status === "queued" || data.status === "running") {
      pollTimer = setTimeout(() => pollJob(jobId), 1500);
    } else {
      $("#crawlBtn").disabled = false;
      $("#crawlBtn").textContent = "Start Crawl";
      await stats();
    }
  } catch (err) {
    $("#crawlLog").textContent = "ERROR: " + err.message;
    $("#crawlBtn").disabled = false;
    $("#crawlBtn").textContent = "Start Crawl";
  }
}

$("#refreshStats").onclick = stats;

$("#crawlForm").addEventListener("submit", async e => {
  e.preventDefault();
  const btn = $("#crawlBtn");
  const log = $("#crawlLog");

  sessionStorage.setItem("kb_admin_token", token());

  btn.disabled = true;
  btn.textContent = "Starting...";
  log.textContent = "Submitting crawl job...";

  try {
    const r = await fetch("/api/crawl", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-KB-Admin-Token": token()
      },
      body: JSON.stringify({
        seed_url: $("#seedUrl").value.trim(),
        max_pages: Number($("#maxPages").value)
      })
    });

    const data = await r.json();
    if (!r.ok) throw new Error(data.error || "Crawl failed");

    log.textContent = JSON.stringify(data, null, 2);
    pollJob(data.job_id);

  } catch (err) {
    log.textContent = "ERROR: " + err.message;
    btn.disabled = false;
    btn.textContent = "Start Crawl";
  }
});

const savedToken = sessionStorage.getItem("kb_admin_token");
if (savedToken) $("#adminToken").value = savedToken;

stats();