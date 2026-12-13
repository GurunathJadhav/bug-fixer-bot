import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ANALYTICS_API_URL, apiFetch, buildFilterQuery } from "../api/client";
import { ChartCard } from "../components/ChartCard";
import { DataTable } from "../components/DataTable";
import { FilterOptions, Layout, exportCsvUrl } from "../components/Layout";

interface FailuresData {
  failed_runs: { run_id: string; ticket_key: string; outcome: string; step_name: string; error_summary: string; started_at: string }[];
  reasons: { labels: string[]; values: number[] };
  over_time: { labels: string[]; values: number[] };
  llm_errors: { labels: string[]; values: number[] };
}

export function FailuresPage() {
  const [filters, setFilters] = useState<Record<string, string>>({});
  const [data, setData] = useState<FailuresData | null>(null);
  const [opts, setOpts] = useState<FilterOptions>();
  const [drill, setDrill] = useState<{ title: string; kind: string; by?: string; label?: string } | null>(null);

  useEffect(() => {
    apiFetch<{ data: FailuresData; filter_options: FilterOptions }>(
      ANALYTICS_API_URL,
      `/api/failures${buildFilterQuery(filters)}`
    ).then((res) => {
      setData(res.data);
      setOpts(res.filter_options);
    });
  }, [filters]);

  return (
    <Layout filters={filters} onFiltersChange={setFilters} filterOptions={opts} drillRequest={drill} onCloseDrill={() => setDrill(null)}>
      <div className="page-head">
        <div>
          <h1 className="page-title">Failures</h1>
          <p className="page-subtitle">Failure reason breakdown, trend over time, and step-level error diagnostics.</p>
        </div>
      </div>

      {!data ? (
        <div className="card">Loading failures...</div>
      ) : (
        <>
          <div className="charts-grid">
            <ChartCard
              title="Failure Reasons"
              badge="Click to Drill Down"
              type="bar"
              labels={data.reasons.labels}
              datasets={[{ label: "Failures", data: data.reasons.values }]}
              onPointClick={(rs) => setDrill({ title: "Failed Runs by Reason", kind: "failures", by: "reason", label: rs })}
            />
            <ChartCard
              title="Failures Over Time"
              badge="Click to Drill Down"
              type="line"
              labels={data.over_time.labels}
              datasets={[{ label: "Failures", data: data.over_time.values }]}
              onPointClick={(day) => setDrill({ title: "Failures on Day", kind: "failures", by: "day", label: day })}
            />
            <ChartCard
              title="LLM Call Errors by Provider / Model"
              badge="Click to Drill Down"
              type="bar"
              labels={data.llm_errors.labels}
              datasets={[{ label: "Errors", data: data.llm_errors.values, backgroundColor: "#ef4444" }]}
              onPointClick={(pm) => setDrill({ title: "LLM Error Calls", kind: "failures", by: "llm_error", label: pm })}
            />
          </div>

          <div className="card">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
              <h3 style={{ margin: 0 }}>Failed Runs &amp; Step Errors ({data.failed_runs.length})</h3>
              <a className="btn" href={exportCsvUrl("failures", filters)}>Export CSV</a>
            </div>
            <DataTable
              rows={data.failed_runs}
              columns={[
                { header: "Run ID", render: (r) => <span className="mono">{r.run_id}</span> },
                { header: "Ticket", render: (r) => (r.ticket_key ? <Link to={`/tickets/${r.ticket_key}`} className="mono">{r.ticket_key}</Link> : "-") },
                { header: "Outcome", render: (r) => <span className="badge failed">{r.outcome}</span> },
                { header: "Failed Step", render: (r) => r.step_name || "-" },
                { header: "Error Summary", render: (r) => r.error_summary || "-" },
                { header: "Started", render: (r) => <span className="mono">{r.started_at}</span> },
              ]}
            />
          </div>
        </>
      )}
    </Layout>
  );
}
