(function () {
  const THEME_KEY = "bfb_theme";
  if (localStorage.getItem(THEME_KEY) === "light") {
    document.body.classList.add("light");
  }

  window.toggleTheme = function () {
    document.body.classList.toggle("light");
    localStorage.setItem(THEME_KEY, document.body.classList.contains("light") ? "light" : "dark");
  };

  window.closeDrillModal = function () {
    const modal = document.getElementById("drillModal");
    if (modal) modal.classList.remove("open");
  };

  window.openDrilldownModal = async function (title, kind, by, label, series) {
    const modal = document.getElementById("drillModal");
    const titleEl = document.getElementById("drillTitle");
    const bodyEl = document.getElementById("drillBody");
    const linkEl = document.getElementById("drillFullLink");
    if (!modal || !bodyEl) return;

    titleEl.textContent = title + (label ? ` — ${label}` : "");
    bodyEl.innerHTML = '<p style="color:var(--muted);">Loading records...</p>';
    modal.classList.add("open");

    const params = new URLSearchParams(window.location.search);
    params.set("kind", kind);
    if (by) params.set("by", by);
    if (label) params.set("label", label);
    if (series) params.set("series", series);

    try {
      const resp = await fetch("/api/drilldown?" + params.toString());
      const data = await resp.json();
      if (linkEl && data.page_url) linkEl.href = data.page_url;
      const rows = data.rows || [];
      if (!rows.length) {
        bodyEl.innerHTML = '<p style="color:var(--muted);">No matching records found.</p>';
        return;
      }
      const cols = Object.keys(rows[0]).slice(0, 7);
      let html = '<div class="table-wrap"><table><thead><tr>';
      cols.forEach((c) => { html += `<th>${c}</th>`; });
      html += "</tr></thead><tbody>";
      rows.forEach((r) => {
        html += "<tr>";
        cols.forEach((c) => {
          let val = r[c] === null || r[c] === undefined ? "-" : String(r[c]);
          if (c === "jira_key" || c === "ticket_key") {
            val = `<a href="/tickets/${encodeURIComponent(val)}">${val}</a>`;
          } else if (c === "pr_url" && val.startsWith("http")) {
            val = `<a href="${val}" target="_blank" rel="noopener">View PR</a>`;
          }
          html += `<td>${val}</td>`;
        });
        html += "</tr>";
      });
      html += "</tbody></table></div>";
      bodyEl.innerHTML = html;
    } catch (_err) {
      bodyEl.innerHTML = '<p style="color:var(--err);">Failed to load drill-down data.</p>';
    }
  };

  function renderFallbackBars(canvas, config, palette, onClickLabel) {
    const box = canvas.parentElement;
    canvas.style.display = "none";
    const labels = (config.data && config.data.labels) || [];
    const ds = (config.data && config.data.datasets && config.data.datasets[0]) || { data: [] };
    const values = ds.data || [];
    const maxVal = Math.max(1, ...values);

    const wrap = document.createElement("div");
    wrap.style.cssText = "display:flex;flex-direction:column;gap:10px;height:100%;justify-content:center;overflow-y:auto;padding:6px 2px;";
    labels.forEach((lbl, idx) => {
      const val = Number(values[idx] || 0);
      const pct = Math.round((val / maxVal) * 100);
      const color = palette[idx % palette.length];
      const row = document.createElement("div");
      row.style.cssText = "display:grid;grid-template-columns:130px 1fr 60px;align-items:center;gap:10px;font-size:0.84rem;cursor:" + (onClickLabel ? "pointer" : "default") + ";";
      row.innerHTML =
        `<span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--text);" title="${lbl}">${lbl}</span>` +
        `<div style="background:var(--surface-2);height:18px;border-radius:8px;overflow:hidden;"><div style="width:${pct}%;height:100%;background:${color};border-radius:8px;"></div></div>` +
        `<strong style="text-align:right;color:var(--text);">${val}</strong>`;
      if (onClickLabel) {
        row.addEventListener("click", () => onClickLabel(lbl, ds.label || ""));
      }
      wrap.appendChild(row);
    });
    box.appendChild(wrap);
  }

  window.renderChart = function (canvasId, emptyId, config, onClickLabel) {
    const canvas = document.getElementById(canvasId);
    const emptyEl = document.getElementById(emptyId);
    if (!canvas) return;

    const labels = (config.data && config.data.labels) || [];
    const datasets = (config.data && config.data.datasets) || [];
    const isRadialType = config.type === "pie" || config.type === "doughnut";
    const hasData =
      labels.length > 0 &&
      datasets.some((ds) =>
        isRadialType ? (ds.data || []).some((v) => v > 0) : (ds.data || []).length > 0
      );

    if (!hasData) {
      canvas.style.display = "none";
      if (emptyEl) emptyEl.style.display = "flex";
      return;
    }

    const palette = ["#38bdf8", "#22c55e", "#f59e0b", "#818cf8", "#ef4444", "#ec4899", "#14b8a6"];
    if (typeof Chart === "undefined") {
      renderFallbackBars(canvas, config, palette, onClickLabel);
      return;
    }

    Chart.defaults.font.family = "'Plus Jakarta Sans', Inter, system-ui, sans-serif";
    const isLight = document.body.classList.contains("light");
    const tickColor = isLight ? "#475569" : "#94a3b8";
    const gridColor = isLight ? "rgba(15, 23, 42, 0.07)" : "rgba(148, 163, 184, 0.10)";
    if (onClickLabel) {
      canvas.style.cursor = "pointer";
    }

    const ctx = canvas.getContext("2d");
    datasets.forEach((ds, i) => {
      const baseColor = palette[i % palette.length];
      if (!ds.backgroundColor) {
        if (config.type === "pie" || config.type === "doughnut") {
          ds.backgroundColor = palette;
          ds.borderWidth = 0;
        } else if (config.type === "line") {
          const grad = ctx.createLinearGradient(0, 0, 0, 240);
          grad.addColorStop(0, "rgba(56, 189, 248, 0.35)");
          grad.addColorStop(1, "rgba(56, 189, 248, 0.0)");
          ds.backgroundColor = grad;
          ds.fill = true;
          ds.tension = 0.32;
          ds.pointRadius = 4;
        } else {
          ds.backgroundColor = baseColor;
          ds.borderRadius = 6;
          ds.borderSkipped = false;
        }
      }
      if (!ds.borderColor && config.type === "line") {
        ds.borderColor = baseColor;
      }
    });

    const isRadial = config.type === "pie" || config.type === "doughnut";
    return new Chart(ctx, {
      ...config,
      options: {
        responsive: true,
        maintainAspectRatio: false,
        cutout: config.type === "doughnut" ? "68%" : undefined,
        plugins: {
          legend: { labels: { color: tickColor, boxWidth: 12, padding: 14, font: { weight: "600", size: 12 } } },
          tooltip: {
            backgroundColor: isLight ? "#0f172a" : "#0b1220",
            borderColor: "rgba(148,163,184,0.28)",
            borderWidth: 1,
            padding: 10,
            cornerRadius: 8,
          },
        },
        scales: isRadial ? {} : {
          x: { ticks: { color: tickColor, font: { size: 11 } }, grid: { display: false } },
          y: { ticks: { color: tickColor, font: { size: 11 } }, grid: { color: gridColor }, beginAtZero: true },
        },
        ...(config.options || {}),
        onClick: function (_evt, elements) {
          if (onClickLabel && elements && elements.length > 0) {
            const idx = elements[0].index;
            const dsIdx = elements[0].datasetIndex;
            onClickLabel(labels[idx], datasets[dsIdx] ? datasets[dsIdx].label : "");
          }
        },
      },
    });
  };

  function initTablePagination() {
    document.querySelectorAll(".table-wrap").forEach((wrap) => {
      if (wrap.dataset.paginated || wrap.closest("#drillModal")) return;
      const table = wrap.querySelector("table");
      const tbody = table && table.querySelector("tbody");
      if (!tbody) return;
      const rows = Array.from(tbody.querySelectorAll("tr"));
      if (rows.length === 0 || (rows.length === 1 && rows[0].querySelector("td[colspan]"))) return;

      wrap.dataset.paginated = "1";
      let pageSize = 10;
      let page = 1;

      const bar = document.createElement("div");
      bar.className = "pagination-bar";
      bar.innerHTML =
        '<div class="pg-info"></div>' +
        '<div style="display:flex;align-items:center;gap:8px;">' +
        '<label>Per page: <select class="pg-size"><option value="10" selected>10</option><option value="25">25</option><option value="50">50</option><option value="100">100</option></select></label>' +
        '<button type="button" class="btn btn-secondary pg-prev">Prev</button>' +
        '<span class="pg-num"></span>' +
        '<button type="button" class="btn btn-secondary pg-next">Next</button>' +
        "</div>";
      wrap.after(bar);

      const infoEl = bar.querySelector(".pg-info");
      const numEl = bar.querySelector(".pg-num");
      const prevBtn = bar.querySelector(".pg-prev");
      const nextBtn = bar.querySelector(".pg-next");
      const sel = bar.querySelector(".pg-size");

      function renderPage() {
        const total = rows.length;
        const totalPages = Math.max(1, Math.ceil(total / pageSize));
        if (page > totalPages) page = totalPages;
        const start = (page - 1) * pageSize;
        const end = Math.min(total, start + pageSize);
        rows.forEach((r, idx) => {
          r.style.display = idx >= start && idx < end ? "" : "none";
        });
        infoEl.textContent = `Showing ${start + 1}–${end} of ${total} records`;
        numEl.textContent = `Page ${page} / ${totalPages}`;
        prevBtn.disabled = page <= 1;
        nextBtn.disabled = page >= totalPages;
      }

      sel.addEventListener("change", () => {
        pageSize = parseInt(sel.value, 10) || 10;
        page = 1;
        renderPage();
      });
      prevBtn.addEventListener("click", () => { if (page > 1) { page--; renderPage(); } });
      nextBtn.addEventListener("click", () => { page++; renderPage(); });
      renderPage();
    });
  }

  document.addEventListener("DOMContentLoaded", initTablePagination);
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") window.closeDrillModal(); });
})();
