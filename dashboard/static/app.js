(function () {
  const THEME_KEY = "bfb_theme";
  if (localStorage.getItem(THEME_KEY) === "light") {
    document.body.classList.add("light");
  }

  window.toggleTheme = function () {
    document.body.classList.toggle("light");
    localStorage.setItem(THEME_KEY, document.body.classList.contains("light") ? "light" : "dark");
  };

  function renderSvgFallback(canvas, config, palette, onClickLabel) {
    const box = canvas.parentElement;
    canvas.style.display = "none";
    const labels = (config.data && config.data.labels) || [];
    const ds = (config.data && config.data.datasets && config.data.datasets[0]) || { data: [] };
    const values = ds.data || [];
    const maxVal = Math.max(1, ...values);

    const wrap = document.createElement("div");
    wrap.style.cssText = "display:flex;flex-direction:column;gap:8px;height:100%;justify-content:center;overflow-y:auto;padding:4px 0;";
    labels.forEach((lbl, idx) => {
      const val = Number(values[idx] || 0);
      const pct = Math.round((val / maxVal) * 100);
      const color = palette[idx % palette.length];
      const row = document.createElement("div");
      row.style.cssText = "display:grid;grid-template-columns:130px 1fr 60px;align-items:center;gap:8px;font-size:0.82rem;cursor:" + (onClickLabel ? "pointer" : "default") + ";";
      row.innerHTML =
        `<span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--text);" title="${lbl}">${lbl}</span>` +
        `<div style="background:var(--surface-2);height:16px;border-radius:6px;overflow:hidden;"><div style="width:${pct}%;height:100%;background:${color};"></div></div>` +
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
    const hasData = labels.length > 0 && datasets.some((ds) => (ds.data || []).some((v) => v > 0));

    if (!hasData) {
      canvas.style.display = "none";
      if (emptyEl) emptyEl.style.display = "flex";
      return;
    }

    const palette = ["#38bdf8", "#22c55e", "#f59e0b", "#a855f7", "#ef4444", "#ec4899", "#14b8a6"];
    if (typeof Chart === "undefined") {
      renderSvgFallback(canvas, config, palette, onClickLabel);
      return;
    }

    datasets.forEach((ds, i) => {
      if (!ds.backgroundColor) {
        ds.backgroundColor = config.type === "pie" || config.type === "doughnut"
          ? palette
          : palette[i % palette.length];
      }
      if (!ds.borderColor && config.type === "line") {
        ds.borderColor = palette[i % palette.length];
      }
    });

    const chart = new Chart(canvas.getContext("2d"), {
      ...config,
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { labels: { color: "#94a3b8" } },
        },
        scales: config.type === "pie" || config.type === "doughnut" ? {} : {
          x: { ticks: { color: "#94a3b8" }, grid: { color: "rgba(148,163,184,0.12)" } },
          y: { ticks: { color: "#94a3b8" }, grid: { color: "rgba(148,163,184,0.12)" }, beginAtZero: true },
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
    return chart;
  };
})();
