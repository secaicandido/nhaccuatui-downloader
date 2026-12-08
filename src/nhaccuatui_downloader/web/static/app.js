"use strict";

const $ = (id) => document.getElementById(id);
const state = { preview: null, activeJobId: null, eventSource: null };

function escapeHtml(text) {
  const div = document.createElement("div");
  div.textContent = text ?? "";
  return div.innerHTML;
}

function fmtDuration(seconds) {
  if (seconds == null) return "--:--";
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}

function fmtBytes(bytes) {
  if (bytes == null) return "--";
  if (bytes < 1024) return `${bytes} B`;
  const units = ["KB", "MB", "GB"];
  let value = bytes / 1024;
  for (const unit of units) {
    if (value < 1024 || unit === "GB") return `${value.toFixed(1)} ${unit}`;
    value /= 1024;
  }
  return `${value.toFixed(1)} GB`;
}

function qualityBadge(quality) {
  if (!quality) return '<span class="badge-q badge-missing">sem link</span>';
  const label = quality.toLowerCase().startsWith("loss") ? "FLAC" : `${quality} kbps`;
  return `<span class="badge-q">${escapeHtml(label)}</span>`;
}

function thumbImg(url, small) {
  const cls = small ? "thumb thumb-sm" : "thumb";
  if (!url) return `<span class="${cls} thumb-placeholder" aria-hidden="true">🎵</span>`;
  return `<img class="${cls}" src="${escapeHtml(url)}" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="this.remove()">`;
}

function showError(message) {
  const box = $("formError");
  box.textContent = message || "";
  box.hidden = !message;
}

async function apiJson(path, options) {
  const response = await fetch(path, options);
  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try {
      const data = await response.json();
      detail = data.detail || detail;
    } catch (_) { /* corpo não-JSON */ }
    throw new Error(detail);
  }
  return response.json();
}

function formValues() {
  return {
    url: $("urlInput").value.trim(),
    quality: $("qualitySelect").value,
    embed_metadata: $("embedCheck").checked,
    enrich: $("enrichCheck").checked,
    lyrics: $("lyricsCheck").checked,
    workers: Math.max(1, parseInt($("workersInput").value || "1", 10)),
    delay_seconds: Math.max(0, parseFloat($("delayInput").value || "0")),
    output_name: $("outputNameInput").value.trim(),
  };
}

async function fetchPreview() {
  const { url, quality } = formValues();
  if (!url) { showError("Cola primeiro a URL do NhacCuaTui."); return; }
  showError("");
  try {
    const data = await apiJson("/api/preview", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url, quality }),
    });
    state.preview = data;
    renderPreview(data);
    $("copyBtn").disabled = false;
    $("txtBtn").disabled = false;
  } catch (err) {
    showError(err.message);
  }
}

function renderPreview(data) {
  $("previewHeading").textContent =
    `${data.title} — ${data.available}/${data.total} com link (${data.quality})`;
  $("previewSection").hidden = false;
  $("previewBody").innerHTML = data.entries.map((e) => `
    <tr>
      <td>${thumbImg(e.image_url, true)}</td>
      <td>${e.index}</td>
      <td>${escapeHtml(e.title)}</td>
      <td>${escapeHtml(e.artist || "--")}</td>
      <td>${fmtDuration(e.duration_seconds)}</td>
      <td>${qualityBadge(e.quality)}</td>
      <td>${fmtBytes(e.file_size)}</td>
    </tr>`).join("");
}

async function exportLinks(format) {
  const { url, quality } = formValues();
  if (!url) { showError("Cola primeiro a URL do NhacCuaTui."); return; }
  try {
    const response = await fetch("/api/export", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url, quality, format }),
    });
    if (!response.ok) throw new Error((await response.json()).detail || `HTTP ${response.status}`);
    const text = await response.text();
    if (format === "copy") {
      try {
        await navigator.clipboard.writeText(text);
        showError("");
        $("copyBtn").textContent = "✓ Links copiados";
        setTimeout(() => { $("copyBtn").textContent = "📋 Copiar links"; }, 2500);
      } catch (_) {
        $("urlInput").value = url;
        window.prompt("Copia os links:", text);
      }
    } else {
      const disposition = response.headers.get("Content-Disposition") || "";
      const match = disposition.match(/filename="([^"]+)"/);
      const blob = new Blob([text], { type: "text/plain;charset=utf-8" });
      const blobUrl = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = blobUrl;
      anchor.download = match ? match[1] : "nct-links.txt";
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(blobUrl);
    }
  } catch (err) {
    showError(err.message);
  }
}

async function startDownload(event) {
  event.preventDefault();
  const values = formValues();
  const extras = $("extraUrls").value.split("\n").map((s) => s.trim()).filter(Boolean);
  const urls = [values.url, ...extras].filter(Boolean);
  if (!urls.length) { showError("Cola primeiro a URL do NhacCuaTui."); return; }
  showError("");
  $("downloadBtn").disabled = true;
  try {
    const job = await apiJson("/api/jobs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ urls, ...values, url: undefined }),
    });
    watchJob(job.id);
    refreshJobs();
  } catch (err) {
    showError(err.message);
  } finally {
    $("downloadBtn").disabled = false;
  }
}

function renderJob(job) {
  const container = $("activeJob");
  const percent = job.current && job.current.percent != null ? job.current.percent : null;
  const results = (job.results || []).map((r) => {
    const icon = r.status === "failed" ? "✗" : r.status === "skipped" ? "↷" : "✓";
    const label = r.title || r.path || r.url || "item";
    const detail = r.status === "failed" ? escapeHtml(r.error || "") : fmtBytes(r.size);
    const link = r.path && r.status !== "failed"
      ? ` <a href="/api/files/${encodeURI(r.path)}" download>baixar ficheiro</a>` : "";
    return `<li>${icon} ${escapeHtml(label)} <span class="meta">(${detail})</span>${link}</li>`;
  }).join("");
  container.innerHTML = `
    <p>Job <strong>${escapeHtml(job.id)}</strong> —
      <span class="job-status ${escapeHtml(job.status)}">${escapeHtml(job.status)}</span>
      <span class="meta">(${escapeHtml(job.quality)})</span></p>
    ${job.current && job.current.name ? `<p class="meta">${escapeHtml(job.current.name)} —
      ${fmtBytes(job.current.downloaded)}${job.current.total ? ` / ${fmtBytes(job.current.total)}` : ""}</p>` : ""}
    <div class="progress" role="progressbar" aria-valuemin="0" aria-valuemax="100"
         aria-valuenow="${percent == null ? 0 : percent}">
      <div class="progress-bar" style="width:${percent == null ? 0 : percent}%"></div>
    </div>
    ${job.error ? `<p class="error">${escapeHtml(job.error)}</p>` : ""}
    ${results ? `<ul class="result-files">${results}</ul>` : ""}
    ${job.status === "running" || job.status === "queued"
      ? `<button type="button" class="btn btn-danger" id="cancelBtn">Cancelar</button>` : ""}`;
  const cancel = $("cancelBtn");
  if (cancel) {
    cancel.addEventListener("click", async () => {
      await apiJson(`/api/jobs/${job.id}`, { method: "DELETE" });
    });
  }
}

function watchJob(jobId) {
  state.activeJobId = jobId;
  if (state.eventSource) state.eventSource.close();
  const source = new EventSource(`/api/jobs/${jobId}/events`);
  state.eventSource = source;
  source.addEventListener("update", (event) => renderJob(JSON.parse(event.data)));
  source.addEventListener("done", (event) => {
    renderJob(JSON.parse(event.data));
    source.close();
    refreshJobs();
  });
  source.onerror = () => { refreshJobs(); };
}

async function refreshJobs() {
  try {
    const data = await apiJson("/api/jobs");
    $("jobList").innerHTML = data.jobs.map((job) => `
      <li>
        <button type="button" data-job="${escapeHtml(job.id)}">
          ${escapeHtml(job.id)} · <span class="job-status ${escapeHtml(job.status)}">${escapeHtml(job.status)}</span>
          · ${escapeHtml((job.urls[0] || "").slice(0, 42))}
        </button>
        <span class="meta">${(job.results || []).length} item(ns)</span>
      </li>`).join("");
    document.querySelectorAll("[data-job]").forEach((button) => {
      button.addEventListener("click", () => watchJob(button.dataset.job));
    });
    const active = data.jobs.find(
      (j) => j.id === state.activeJobId && (j.status === "running" || j.status === "queued"));
    if (active) renderJob(active);
  } catch (_) { /* servidor a arrancar/contexto offline */ }
}

function searchSection(title, items, renderItem) {
  if (!items || !items.length) return "";
  return `<li class="search-section">${escapeHtml(title)}</li>` + items.map(renderItem).join("");
}

async function doSearch(event) {
  event.preventDefault();
  const query = $("searchInput").value.trim();
  if (!query) return;
  const box = $("searchResults");
  box.innerHTML = "";
  const type = $("searchType").value;
  try {
    const data = await apiJson(
      `/api/search?q=${encodeURIComponent(query)}&limit=8&type=${encodeURIComponent(type)}`);
    const songItem = (r) => `
      <li><button type="button" data-url="${escapeHtml(r.url)}">
        ${thumbImg(r.image_url)}
        <span class="text">🎵 ${escapeHtml(r.title)} <span class="meta">${escapeHtml(r.artist || "")} · ${fmtDuration(r.duration_seconds)}</span></span>
      </button></li>`;
    const collectionItem = (icon) => (c) => `
      <li><button type="button" data-url="${escapeHtml(c.url)}">
        ${thumbImg(c.image_url)}
        <span class="text">${icon} ${escapeHtml(c.title)}
        <span class="meta">${escapeHtml(c.artist || "")}${c.total_songs != null ? ` · ${c.total_songs} faixas` : ""}</span></span>
      </button></li>`;
    box.innerHTML =
      searchSection("Faixas", data.songs, songItem) +
      searchSection("Álbuns", data.albums, collectionItem("📀")) +
      searchSection("Playlists", data.playlists, collectionItem("📂")) ||
      '<li class="hint">Sem resultados.</li>';
    box.querySelectorAll("[data-url]").forEach((button) => {
      button.addEventListener("click", () => {
        $("urlInput").value = button.dataset.url;
        fetchPreview();
      });
    });
  } catch (err) {
    showError(err.message);
  }
}

function hideSuggestions() {
  $("suggestionBox").hidden = true;
}

async function loadSuggestions() {
  const query = $("searchInput").value.trim();
  const box = $("suggestionBox");
  try {
    const data = await apiJson(`/api/suggestions?q=${encodeURIComponent(query)}`);
    const terms = data.terms || [];
    const artists = data.artists || [];
    if (!terms.length && !artists.length) { hideSuggestions(); return; }
    box.innerHTML =
      (terms.length
        ? `<div class="sugg-title">${query ? "Sugestões" : "🔥 Em tendência"}</div>
           <div class="sugg-chips">${terms.map((t) =>
             `<button type="button" class="chip" data-term="${escapeHtml(t)}">${escapeHtml(t)}</button>`).join("")}</div>`
        : "") +
      (artists.length
        ? `<div class="sugg-title">Artistas</div>` + artists.map((a) => `
           <button type="button" class="sugg-row" data-term="${escapeHtml(a.name)}">
             ${thumbImg(a.image_url)}
             <span>${escapeHtml(a.name)}<span class="meta">${a.total_songs != null ? ` · ${a.total_songs} faixas` : ""}</span></span>
           </button>`).join("")
        : "");
    box.hidden = false;
    box.querySelectorAll("[data-term]").forEach((button) => {
      button.addEventListener("mousedown", (event) => {
        event.preventDefault();
        $("searchInput").value = button.dataset.term;
        hideSuggestions();
        document.getElementById("searchForm").requestSubmit();
      });
    });
  } catch (_) {
    hideSuggestions();
  }
}

async function loadHealth() {
  try {
    const data = await apiJson("/api/health");
    $("healthBadge").textContent = `online · v${data.version}`;
  } catch (_) {
    $("healthBadge").textContent = "offline";
  }
}

document.addEventListener("DOMContentLoaded", () => {
  $("downloadForm").addEventListener("submit", startDownload);
  $("searchForm").addEventListener("submit", doSearch);
  $("previewBtn").addEventListener("click", fetchPreview);
  $("copyBtn").addEventListener("click", () => exportLinks("copy"));
  $("txtBtn").addEventListener("click", () => exportLinks("txt"));
  $("refreshJobsBtn").addEventListener("click", refreshJobs);
  $("qualitySelect").addEventListener("change", () => {
    if ($("urlInput").value.trim()) fetchPreview();
  });
  $("urlInput").addEventListener("keydown", (event) => {
    if (event.key === "Enter") { event.preventDefault(); fetchPreview(); }
  });
  let suggestTimer = null;
  $("searchInput").addEventListener("focus", loadSuggestions);
  $("searchInput").addEventListener("input", () => {
    clearTimeout(suggestTimer);
    suggestTimer = setTimeout(loadSuggestions, 350);
  });
  $("searchInput").addEventListener("keydown", (event) => {
    if (event.key === "Escape") hideSuggestions();
  });
  $("searchInput").addEventListener("blur", () => setTimeout(hideSuggestions, 180));
  loadHealth();
  refreshJobs();
  setInterval(refreshJobs, 5000);
});
