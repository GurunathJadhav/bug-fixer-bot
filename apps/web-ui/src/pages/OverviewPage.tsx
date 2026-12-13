import { useEffect, useState } from "react";
import { ANALYTICS_API_URL, apiFetch, buildFilterQuery } from "../api/client";
import { ChartCard } from "../components/ChartCard";
import { FilterOptions, Layout } from "../components/Layout";

interface OverviewData {
  kpis: {
    received: number;
    valid_pct: number;
    prs_opened: number;
    prs_merged: number;
    success_rate: number;
    tokens_today: number;
    median_time_min: number;
    queue_size: number;
  };
  outcomes: { labels: string[]; values: number[] };
  per_day: { labels: string[]; values: number[] };
  severity: { labels: string[]; values: number[] };
  by_provider: { labels: string[]; values: number[] };
}

export function OverviewPage() {
  const [filters, setFilters] = useState<Record<string, string>>({});
  const [data, setData] = useState<OverviewData | null>(null);
  const [opts, setOpts] = useState<FilterOptions>();
  const [drill, setDrill] = useState<{ title: string; kind: string; by?: string; label?: string } | null>(null);

  useEffect(() => {
    apiFetch<{ data: OverviewData; filter_options: FilterOptions }>(
      ANALYTICS_API_URL,
      `/api/overview${buildFilterQuery(filters)}`
    ).then((res) => {
      setData(res.data);
      setOpts(res.filter_options);
    });
  }, [filters]);

  return (
    <Layout filters={filters} onFiltersChange={setFilters} filterOptions={opts} drillRequest={drill} onCloseDrill={() => setDrill(null)}>
      <div className="page-head">
        <div>
          <h1 className="page-title">Overview</h1>
          <p className="page-subtitle">Real-time Jira ticket intake, PR outcomes, and LLM token consumption.</p>
        </div>
      </div>

      {!data ? (
        <div className="card">Loading overview metrics...</div>
      ) : (
        <>
          <div className="kpi-grid">
            <div className="card"><div className="kpi-label">Tickets Received</div><div className="kpi-value">{data.kpis.received}</div></div>
            <div className="card"><div className="kpi-label">Valid %</div><div className="kpi-value">{data.kpis.valid_pct}%</div></div>
            <div className="card"><div className="kpi-label">PRs Open</div><div className="kpi-value">{data.kpis.prs_opened}</div></div>
            <div className="card"><div className="kpi-label">PRs Merged</div><div className="kpi-value">{data.kpis.prs_merged}</div></div>
            <div className="card"><div className="kpi-label">Fix Success Rate</div><div className="kpi-value">{data.kpis.success_rate}%</div></div>
            <div className="card"><div className="kpi-label">Tokens Today</div><div className="kpi-value">{data.kpis.tokens_today.toLocaleString()}</div></div>
            <div className="card"><div className="kpi-label">Median Time to PR</div><div className="kpi-value">{data.kpis.median_time_min}m</div></div>
            <div className="card"><div className="kpi-label">Queue Size</div><div className="kpi-value">{data.kpis.queue_size}</div></div>
          </div>

          <div className="charts-grid">
            <ChartCard
              title="Outcomes"
              badge="Click to Drill Down"
              type="doughnut"
              labels={data.outcomes.labels}
              datasets={[{ data: data.outcomes.values }]}
              onPointClick={(label) => setDrill({ title: "Ticket Outcomes", kind: "tickets", by: "status", label })}
            />
            <ChartCard
              title="Tickets Per Day"
              badge="Click to Drill Down"
              type="bar"
              labels={data.per_day.labels}
              datasets={[{ label: "Tickets", data: data.per_day.values }]}
              onPointClick={(day) => setDrill({ title: "Tickets on Day", kind: "tickets", by: "day", label: day })}
            />
            <ChartCard
              title="Tickets by Severity"
              badge="Click to Drill Down"
              type="doughnut"
              labels={data.severity.labels}
              datasets={[{ data: data.severity.values }]}
              onPointClick={(sev) => setDrill({ title: "Tickets by Severity", kind: "tickets", by: "severity", label: sev })}
            />
            <ChartCard
              title="Tokens by Provider"
              badge="Click to Drill Down"
              type="bar"
              labels={data.by_provider.labels}
              datasets={[{ label: "Tokens", data: data.by_provider.values }]}
              onPointClick={(prov) => setDrill({ title: "LLM Calls by Provider", kind: "llm", by: "provider", label: prov })}
            />
          </div>
        </>
      )}
    </Layout>
  );
}
