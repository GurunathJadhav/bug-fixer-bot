(function () {
  const THEME_KEY = "bfb_theme";
  if (localStorage.getItem(THEME_KEY) === "light") {
    document.body.classList.add("light");
  }

  window.toggleTheme = function () {
    document.body.classList.toggle("light");
    localStorage.setItem(THEME_KEY, document.body.classList.contains("light") ? "light" : "dark");
  };

  window.renderChart = function (canvasId, emptyId, config, onClickLabel) {
    const canvas = document.getElementById(canvasId);
    const emptyEl = document.getElementById(emptyId);
    if (!canvas) return;

    const labels = (config.data && config.data.labels) || [];
    const datasets = (config.data && config.data.datasets) || [];
    const hasData = labels.length > 0 && datasets.some((ds) => (ds.data || []).some((v) => v > 0));

    if (!hasData || typeof Chart === "undefined") {
      canvas.style.display = "none";
      if (emptyEl) emptyEl.style.display = "flex";
      return;
    }

    const palette = ["#38bdf8", "#22c55e", "#f59e0b", "#a855f7", "#ef4444", "#ec4899", "#14b8a6"];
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
