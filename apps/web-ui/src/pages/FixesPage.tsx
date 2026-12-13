import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ANALYTICS_API_URL, apiFetch, buildFilterQuery } from "../api/client";
import { ChartCard } from "../components/ChartCard";
import { DataTable } from "../components/DataTable";
import { FilterOptions, Layout, exportCsvUrl } from "../components/Layout";

interface FixRow {
  id: number;
  ticket_key: string;
  branch: string;
  pr_state: string;
  lines_added: number;
  lines_removed: number;
  loops: number;
  review_outcome: string;
  pr_url: string;
}

interface FixesData {
  fixes: FixRow[];
  status_pie: { labels: string[]; values: number[] };
  merge_trend: { labels: string[]; values: number[] };
  lines_hist: { labels: string[]; values: number[] };
  review_bar: { labels: string[]; values: number[] };
  loops_bar: { labels: string[]; values: number[] };
}

export function FixesPage() {
  const [filters, setFilters] = useState<Record<string, string>>({});
  const [data, setData] = useState<FixesData | null>(null);
  const [opts, setOpts] = useState<FilterOptions>();
  const [drill, setDrill] = useState<{ title: string; kind: string; by?: string; label?: string } | null>(null);

  useEffect(() => {
    apiFetch<{ data: FixesData; filter_options: FilterOptions }>(
      ANALYTICS_API_URL,
      `/api/fixes${buildFilterQuery(filters)}`
    ).then((res) => {
      setData(res.data);
      setOpts(res.filter_options);
    });
  }, [filters]);

  return (
    <Layout filters={filters} onFiltersChange={setFilters} filterOptions={opts} drillRequest={drill} onCloseDrill={() => setDrill(null)}>
      <div className="page-head">
        <div>
          <h1 className="page-title">Fixes &amp; PRs</h1>
          <p className="page-subtitle">Pull request status, merge velocity, diff sizes, and reviewer outcomes.</p>
        </div>
      </div>

      {!data ? (
        <div className="card">Loading fixes...</div>
      ) : (
        <>
          <div className="charts-grid">
            <ChartCard
              title="PR Status"
              badge="Click to Drill Down"
              type="doughnut"
              labels={data.status_pie.labels}
              datasets={[{ data: data.status_pie.values }]}
              onPointClick={(st) => setDrill({ title: "PRs by Status", kind: "fixes", by: "status", label: st })}
            />
            <ChartCard
              title="Merge Rate Trend (%)"
              badge="Click to Drill Down"
              type="line"
              labels={data.merge_trend.labels}
              datasets={[{ label: "Merge %", data: data.merge_trend.values }]}
              onPointClick={(day) => setDrill({ title: "Fixes on Day", kind: "fixes", by: "day", label: day })}
            />
            <ChartCard
              title="Lines Changed Histogram"
              badge="Click to Drill Down"
              type="bar"
              labels={data.lines_hist.labels}
              datasets={[{ label: "Fixes", data: data.lines_hist.values }]}
              onPointClick={(b) => setDrill({ title: "Fixes in Diff Range", kind: "fixes", by: "bucket", label: b })}
            />
            <ChartCard
              title="Review Outcomes"
              badge="Click to Drill Down"
              type="bar"
              labels={data.review_bar.labels}
              datasets={[{ label: "Count", data: data.review_bar.values }]}
              onPointClick={(rv) => setDrill({ title: "Fixes by Review Outcome", kind: "fixes", by: "review", label: rv })}
            />
            <ChartCard
              title="Coder-Reviewer Loops"
              badge="Click to Drill Down"
              type="bar"
              labels={data.loops_bar.labels}
              datasets={[{ label: "Fixes", data: data.loops_bar.values }]}
              onPointClick={(lp) => setDrill({ title: "Fixes by Loops", kind: "fixes", by: "loops", label: lp })}
            />
          </div>

          <div className="card">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
              <h3 style={{ margin: 0 }}>Fixes ({data.fixes.length})</h3>
              <a className="btn" href={exportCsvUrl("fixes", filters)}>Export CSV</a>
            </div>
            <DataTable
              rows={data.fixes}
              columns={[
                { header: "Ticket", render: (r) => <Link to={`/tickets/${r.ticket_key}`} className="mono">{r.ticket_key}</Link> },
                { header: "Branch", render: (r) => <code className="mono">{r.branch}</code> },
                { header: "PR State", render: (r) => <span className={`badge ${r.pr_state}`}>{r.pr_state}</span> },
                { header: "+/-", render: (r) => `+${r.lines_added} / -${r.lines_removed}` },
                { header: "Loops", render: (r) => r.loops },
                { header: "Review", render: (r) => r.review_outcome || "-" },
                { header: "PR", render: (r) => (r.pr_url ? <a href={r.pr_url} target="_blank" rel="noreferrer">View PR</a> : "-") },
              ]}
            />
          </div>
        </>
      )}
    </Layout>
  );
}
