let currentFilter="all";
const $=s=>document.querySelector(s);

function esc(v){
  return String(v??"")
    .replaceAll("&","&amp;")
    .replaceAll("<","&lt;")
    .replaceAll(">","&gt;")
    .replaceAll('"',"&quot;")
    .replaceAll("'","&#039;");
}

function safeUrl(v){
  try{
    const u=new URL(v);
    return (u.protocol==="http:"||u.protocol==="https:") ? u.href : "#";
  }catch(e){ return "#"; }
}

async function getStats(){
  try{
    const r=await fetch("/api/stats");
    const s=await r.json();
    $("#stats").textContent=`${s.pages} indexed pages • ${s.domains} domains • ${s.links} discovered links`;
    $("#livePill").textContent="LIVE";
  }catch(e){
    $("#stats").textContent="Backend is not responding.";
    $("#livePill").textContent="OFFLINE";
  }
}

function render(items,q){
  const box=$("#results");
  $("#meta").textContent=`${items.length} result${items.length===1?"":"s"} for “${q}”`;

  if(!items.length){
    box.innerHTML='<div class="empty">No indexed result matched this query. Add more sites from the Crawler page.</div>';
    return;
  }

  box.innerHTML=items.map((p,i)=>{
    const href=safeUrl(p.url);
    const title=esc(p.title||p.url);
    const domain=esc(p.domain);
    const snippet=esc(p.snippet||"");
    const link = href==="#" ? title : `<a href="${esc(href)}" target="_blank" rel="noopener noreferrer">${title}</a>`;
    return `<article class="result">
      <div class="result-top">
        <div>
          <div class="domain">${domain} • #${i+1}</div>
          <h3>${link}</h3>
        </div>
        <div class="badge">${Number(p.kb_score)||0}<small>KB RANK</small></div>
      </div>
      <p>${snippet}</p>
      <div class="chips">
        <span>Relevance ${Number(p.signals.relevance)||0}</span>
        <span>Authority ${Number(p.signals.authority)||0}</span>
        <span>Quality ${Number(p.signals.quality)||0}</span>
        <span>Freshness ${Number(p.signals.freshness)||0}</span>
        <span>Trust ${Number(p.signals.trust)||0}</span>
      </div>
    </article>`;
  }).join("");
}

async function run(q){
  q=q.trim();
  if(!q)return;

  $("#searchInput").value=q;
  $("#heroQuery").value=q;
  $("#results").innerHTML='<div class="empty">Searching KB index...</div>';

  try{
    const r=await fetch(`/api/search?q=${encodeURIComponent(q)}&category=${encodeURIComponent(currentFilter)}`);
    const data=await r.json();
    if(!r.ok) throw new Error(data.error||"Search failed");
    render(data.results||[],q);
    $("#search").scrollIntoView({behavior:"smooth"});
  }catch(e){
    $("#results").innerHTML=`<div class="empty">${esc(e.message)}</div>`;
  }
}

$("#heroForm").addEventListener("submit",e=>{e.preventDefault();run($("#heroQuery").value)});
$("#searchForm").addEventListener("submit",e=>{e.preventDefault();run($("#searchInput").value)});
document.querySelectorAll("[data-q]").forEach(b=>b.onclick=()=>run(b.dataset.q));

document.querySelectorAll(".filter").forEach(b=>b.onclick=()=>{
  document.querySelectorAll(".filter").forEach(x=>x.classList.remove("active"));
  b.classList.add("active");
  currentFilter=b.dataset.filter;
  if($("#searchInput").value.trim())run($("#searchInput").value);
});

$("#themeBtn").onclick=()=>{
  document.body.classList.toggle("dark");
  localStorage.setItem("kb-theme",document.body.classList.contains("dark")?"dark":"light");
};

if(localStorage.getItem("kb-theme")==="dark")document.body.classList.add("dark");
getStats();