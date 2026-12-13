import { useEffect, useState } from "react";
import { ANALYTICS_API_URL, apiFetch, buildFilterQuery } from "../api/client";
import { ChartCard } from "../components/ChartCard";
import { DataTable } from "../components/DataTable";
import { FilterOptions, Layout, exportCsvUrl } from "../components/Layout";

interface LimitsData {
  gauges: { provider: string; model: string; requests: number; tokens: number; tpd_limit: number; tpd_pct: number; hits: number; errors: number }[];
  rows: { provider: string; model: string; window_start: string; window_type: string; requests: number; tokens: number; hit_limit: number }[];
  heatmap: { labels: string[]; values: number[]; req_values: number[] };
}

export function LimitsPage() {
  const [filters, setFilters] = useState<Record<string, string>>({});
  const [data, setData] = useState<LimitsData | null>(null);
  const [opts, setOpts] = useState<FilterOptions>();
  const [drill, setDrill] = useState<{ title: string; kind: string; by?: string; label?: string } | null>(null);

  useEffect(() => {
    apiFetch<{ data: LimitsData; filter_options: FilterOptions }>(
      ANALYTICS_API_URL,
      `/api/limits${buildFilterQuery(filters)}`
    ).then((res) => {
      setData(res.data);
      setOpts(res.filter_options);
    });
  }, [filters]);

  return (
    <Layout filters={filters} onFiltersChange={setFilters} filterOptions={opts} drillRequest={drill} onCloseDrill={() => setDrill(null)}>
      <div className="page-head">
        <div>
          <h1 className="page-title">Rate Limits</h1>
          <p className="page-subtitle">Free-tier request and token quotas across configured LLM providers and models.</p>
        </div>
      </div>

      {!data ? (
        <div className="card">Loading limits...</div>
      ) : (
        <>
          <div className="kpi-grid">
            {data.gauges.map((g) => (
              <div key={`${g.provider}/${g.model}`} className="card">
                <div className="kpi-label mono">{g.provider} / {g.model}</div>
                <div className="kpi-value" style={{ fontSize: "1.25rem" }}>
                  {g.tokens.toLocaleString()} / {g.tpd_limit.toLocaleString()} tok
                </div>
                <div className="progress-track" style={{ margin: "8px 0" }}>
                  <div className="progress-fill" style={{ width: `${g.tpd_pct}%` }} />
                </div>
                <div style={{ fontSize: "0.8rem", color: "var(--muted)" }}>
                  Requests: {g.requests} | Limit Hits: <strong>{g.hits}</strong>
                  {g.errors > 0 && <> | Errors: <strong style={{ color: "var(--err)" }}>{g.errors}</strong></>}
                </div>
              </div>
            ))}
          </div>

          <div style={{ marginBottom: 20 }}>
            <ChartCard
              title="Hourly Requests & Limit Hits"
              badge="Click to Drill Down"
              type="bar"
              labels={data.heatmap.labels}
              datasets={[
                { label: "Requests", data: data.heatmap.req_values, backgroundColor: "#38bdf8" },
                { label: "Limit Hits", data: data.heatmap.values, backgroundColor: "#ef4444" },
              ]}
              onPointClick={(hr) => setDrill({ title: "Limit Windows in Hour", kind: "limits", by: "hour", label: hr })}
            />
          </div>

          <div className="card">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
              <h3 style={{ margin: 0 }}>Limit Usage Log</h3>
              <a className="btn" href={exportCsvUrl("limits", filters)}>Export CSV</a>
            </div>
            <DataTable
              rows={data.rows}
              columns={[
                { header: "Provider", render: (r) => r.provider },
                { header: "Model", render: (r) => <span className="mono">{r.model}</span> },
                { header: "Window Start", render: (r) => <span className="mono">{r.window_start}</span> },
                { header: "Type", render: (r) => r.window_type },
                { header: "Requests", render: (r) => r.requests },
                { header: "Tokens", render: (r) => r.tokens.toLocaleString() },
                { header: "Hit Limit", render: (r) => <span className={`badge ${r.hit_limit ? "fail" : "ok"}`}>{r.hit_limit ? "YES" : "No"}</span> },
              ]}
            />
          </div>
        </>
      )}
    </Layout>
  );
}
