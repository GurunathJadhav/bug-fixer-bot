import { useEffect, useState } from "react";
import { ANALYTICS_API_URL, apiFetch, buildFilterQuery } from "../api/client";
import { ChartCard } from "../components/ChartCard";
import { DataTable } from "../components/DataTable";
import { FilterOptions, Layout, exportCsvUrl } from "../components/Layout";

interface RunsData {
  steps: { run_id: string; name: string; duration_ms: number; status: string; error_summary: string; started_at: string }[];
  health_events: { details: string }[];
  duration_chart: { labels: string[]; values: number[] };
  step_avg_chart: { labels: string[]; values: number[] };
}

export function RunsPage() {
  const [filters, setFilters] = useState<Record<string, string>>({});
  const [data, setData] = useState<RunsData | null>(null);
  const [opts, setOpts] = useState<FilterOptions>();
  const [drill, setDrill] = useState<{ title: string; kind: string; by?: string; label?: string } | null>(null);

  useEffect(() => {
    apiFetch<{ data: RunsData; filter_options: FilterOptions }>(
      ANALYTICS_API_URL,
      `/api/runs${buildFilterQuery(filters)}`
    ).then((res) => {
      setData(res.data);
      setOpts(res.filter_options);
    });
  }, [filters]);

  return (
    <Layout filters={filters} onFiltersChange={setFilters} filterOptions={opts} drillRequest={drill} onCloseDrill={() => setDrill(null)}>
      <div className="page-head">
        <div>
          <h1 className="page-title">Runs &amp; Health</h1>
          <p className="page-subtitle">Workflow execution durations against the 25-minute cap and healthcheck history.</p>
        </div>
      </div>

      {!data ? (
        <div className="card">Loading runs...</div>
      ) : (
        <>
          <div className="charts-grid">
            <ChartCard
              title="Run Duration (s)"
              badge="Click to Drill Down"
              type="line"
              labels={data.duration_chart.labels}
              datasets={[{ label: "Duration (s)", data: data.duration_chart.values }]}
              onPointClick={(runId) => setDrill({ title: "Run Details", kind: "runs", by: "run", label: runId })}
            />
            <ChartCard
              title="Avg Step Duration (ms)"
              badge="Click to Drill Down"
              type="bar"
              labels={data.step_avg_chart.labels}
              datasets={[{ label: "Avg ms", data: data.step_avg_chart.values }]}
              onPointClick={(st) => setDrill({ title: "Pipeline Step Executions", kind: "runs", by: "step", label: st })}
            />
          </div>

          <div className="card" style={{ marginBottom: 20 }}>
            <h3 className="card-title">Recent Healthcheck Strip</h3>
            <div className="strip">
              {data.health_events.length === 0 ? (
                <span style={{ color: "var(--muted)" }}>No healthcheck events logged yet.</span>
              ) : (
                data.health_events.map((h, i) => (
                  <div key={i} className="strip-item">
                    <span className={`badge ${h.details.includes("=pass") ? "pass" : h.details.includes("=fail") ? "fail" : "warn"}`}>
                      {h.details}
                    </span>
                  </div>
                ))
              )}
            </div>
          </div>

          <div className="card">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
              <h3 style={{ margin: 0 }}>Per-Run Step Log ({data.steps.length})</h3>
              <a className="btn" href={exportCsvUrl("runs", filters)}>Export Runs CSV</a>
            </div>
            <DataTable
              rows={data.steps}
              columns={[
                { header: "Run ID", render: (r) => <span className="mono">{r.run_id}</span> },
                { header: "Step", render: (r) => r.name },
                { header: "Duration (ms)", render: (r) => r.duration_ms },
                { header: "Status", render: (r) => <span className={`badge ${r.status}`}>{r.status}</span> },
                { header: "Error", render: (r) => r.error_summary || "-" },
                { header: "Started", render: (r) => <span className="mono">{r.started_at}</span> },
              ]}
            />
          </div>
        </>
      )}
    </Layout>
  );
}
