import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ANALYTICS_API_URL, apiFetch, buildFilterQuery } from "../api/client";
import { ChartCard } from "../components/ChartCard";
import { DataTable } from "../components/DataTable";
import { FilterOptions, Layout, exportCsvUrl } from "../components/Layout";

interface TicketRow {
  jira_key: string;
  application: string;
  summary: string;
  severity: string;
  status: string;
  verdict: string;
  received_at: string;
}

interface TicketsData {
  tickets: TicketRow[];
  funnel: { labels: string[]; values: number[] };
  status_pie: { labels: string[]; values: number[] };
  by_app: { labels: string[]; values: number[] };
  by_severity: { labels: string[]; values: number[] };
}

export function TicketsPage() {
  const [filters, setFilters] = useState<Record<string, string>>({});
  const [data, setData] = useState<TicketsData | null>(null);
  const [opts, setOpts] = useState<FilterOptions>();
  const [drill, setDrill] = useState<{ title: string; kind: string; by?: string; label?: string } | null>(null);

  useEffect(() => {
    apiFetch<{ data: TicketsData; filter_options: FilterOptions }>(
      ANALYTICS_API_URL,
      `/api/tickets${buildFilterQuery(filters)}`
    ).then((res) => {
      setData(res.data);
      setOpts(res.filter_options);
    });
  }, [filters]);

  return (
    <Layout filters={filters} onFiltersChange={setFilters} filterOptions={opts} drillRequest={drill} onCloseDrill={() => setDrill(null)}>
      <div className="page-head">
        <div>
          <h1 className="page-title">Tickets</h1>
          <p className="page-subtitle">Pipeline funnel, status breakdown, and searchable Jira ticket log.</p>
        </div>
      </div>

      {!data ? (
        <div className="card">Loading tickets...</div>
      ) : (
        <>
          <div className="charts-grid">
            <ChartCard
              title="Pipeline Funnel"
              badge="Click to Drill Down"
              type="bar"
              labels={data.funnel.labels}
              datasets={[{ label: "Tickets", data: data.funnel.values }]}
              onPointClick={(stage) => setDrill({ title: "Pipeline Stage", kind: "tickets", by: "stage", label: stage })}
            />
            <ChartCard
              title="By Status"
              badge="Click to Drill Down"
              type="doughnut"
              labels={data.status_pie.labels}
              datasets={[{ data: data.status_pie.values }]}
              onPointClick={(st) => setDrill({ title: "Tickets by Status", kind: "tickets", by: "status", label: st })}
            />
            <ChartCard
              title="By Application"
              badge="Click to Drill Down"
              type="bar"
              labels={data.by_app.labels}
              datasets={[{ label: "Tickets", data: data.by_app.values }]}
              onPointClick={(app) => setDrill({ title: "Tickets by Project", kind: "tickets", by: "app", label: app })}
            />
            <ChartCard
              title="By Severity"
              badge="Click to Drill Down"
              type="doughnut"
              labels={data.by_severity.labels}
              datasets={[{ data: data.by_severity.values }]}
              onPointClick={(sev) => setDrill({ title: "Tickets by Severity", kind: "tickets", by: "severity", label: sev })}
            />
          </div>

          <div className="card">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
              <h3 style={{ margin: 0 }}>Tickets ({data.tickets.length})</h3>
              <a className="btn" href={exportCsvUrl("tickets", filters)}>Export CSV</a>
            </div>
            <DataTable
              rows={data.tickets}
              columns={[
                { header: "Key", render: (r) => <Link to={`/tickets/${r.jira_key}`} className="mono">{r.jira_key}</Link> },
                { header: "Application", render: (r) => r.application },
                { header: "Summary", render: (r) => r.summary },
                { header: "Severity", render: (r) => r.severity || "-" },
                { header: "Status", render: (r) => <span className={`badge ${r.status}`}>{r.status}</span> },
                { header: "Verdict", render: (r) => r.verdict || "-" },
                { header: "Received", render: (r) => <span className="mono">{r.received_at}</span> },
              ]}
            />
          </div>
        </>
      )}
    </Layout>
  );
}
