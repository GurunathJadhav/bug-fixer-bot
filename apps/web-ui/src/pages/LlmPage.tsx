import { useEffect, useState } from "react";
import { ANALYTICS_API_URL, apiFetch, buildFilterQuery } from "../api/client";
import { ChartCard } from "../components/ChartCard";
import { DataTable } from "../components/DataTable";
import { FilterOptions, Layout, exportCsvUrl } from "../components/Layout";

interface LlmCall {
  run_id: string;
  role: string;
  provider: string;
  model: string;
  input_tokens: number;
  output_tokens: number;
  latency_ms: number;
  status: string;
  was_fallback: number;
}

interface LlmData {
  calls: LlmCall[];
  stacked: { labels: string[]; datasets: { label: string; data: number[] }[] };
  by_role: { labels: string[]; values: number[] };
  latency: { labels: string[]; values: number[] };
  io_by_model: { labels: string[]; input_values: number[]; output_values: number[] };
  calls_by_model: { labels: string[]; ok_values: number[]; error_values: number[] };
  metrics: {
    total_calls: number;
    total_tokens: number;
    error_rate: number;
    fallback_rate: number;
    tokens_per_ticket: number;
    tokens_per_fix: number;
  };
}

export function LlmPage() {
  const [filters, setFilters] = useState<Record<string, string>>({});
  const [data, setData] = useState<LlmData | null>(null);
  const [opts, setOpts] = useState<FilterOptions>();
  const [drill, setDrill] = useState<{ title: string; kind: string; by?: string; label?: string; series?: string } | null>(null);

  useEffect(() => {
    apiFetch<{ data: LlmData; filter_options: FilterOptions }>(
      ANALYTICS_API_URL,
      `/api/llm${buildFilterQuery(filters)}`
    ).then((res) => {
      setData(res.data);
      setOpts(res.filter_options);
    });
  }, [filters]);

  return (
    <Layout filters={filters} onFiltersChange={setFilters} filterOptions={opts} drillRequest={drill} onCloseDrill={() => setDrill(null)}>
      <div className="page-head">
        <div>
          <h1 className="page-title">LLM Usage</h1>
          <p className="page-subtitle">Token spend by model and role, latency trends, error rate, and fallback rate.</p>
        </div>
      </div>

      {!data ? (
        <div className="card">Loading LLM usage...</div>
      ) : (
        <>
          <div className="kpi-grid">
            <div className="card"><div className="kpi-label">Total Calls</div><div className="kpi-value">{data.metrics.total_calls}</div></div>
            <div className="card"><div className="kpi-label">Total Tokens</div><div className="kpi-value">{data.metrics.total_tokens.toLocaleString()}</div></div>
            <div className="card"><div className="kpi-label">Error Rate</div><div className="kpi-value">{data.metrics.error_rate}%</div></div>
            <div className="card"><div className="kpi-label">Fallback Rate</div><div className="kpi-value">{data.metrics.fallback_rate}%</div></div>
            <div className="card"><div className="kpi-label">Tokens / Ticket</div><div className="kpi-value">{data.metrics.tokens_per_ticket.toLocaleString()}</div></div>
            <div className="card"><div className="kpi-label">Tokens / Fix</div><div className="kpi-value">{data.metrics.tokens_per_fix.toLocaleString()}</div></div>
          </div>

          <div className="charts-grid">
            <ChartCard
              title="Tokens / Day by Model"
              badge="Click to Drill Down"
              type="bar"
              labels={data.stacked.labels}
              datasets={data.stacked.datasets}
              onPointClick={(day, modelName) => setDrill({ title: "LLM Calls", kind: "llm", by: "model", label: day, series: modelName })}
            />
            <ChartCard
              title="Tokens by Role"
              badge="Click to Drill Down"
              type="doughnut"
              labels={data.by_role.labels}
              datasets={[{ data: data.by_role.values }]}
              onPointClick={(role) => setDrill({ title: "LLM Calls by Role", kind: "llm", by: "role", label: role })}
            />
            <ChartCard
              title="Avg Latency (ms)"
              badge="Click to Drill Down"
              type="line"
              labels={data.latency.labels}
              datasets={[{ label: "Latency (ms)", data: data.latency.values }]}
              onPointClick={(day) => setDrill({ title: "LLM Calls on Day", kind: "llm", by: "day", label: day })}
            />
            <ChartCard
              title="Input vs Output Tokens by Model"
              badge="Click to Drill Down"
              type="bar"
              labels={data.io_by_model.labels}
              datasets={[
                { label: "Input", data: data.io_by_model.input_values, backgroundColor: "#38bdf8" },
                { label: "Output", data: data.io_by_model.output_values, backgroundColor: "#22c55e" },
              ]}
              onPointClick={(mod) => setDrill({ title: "LLM Calls by Model", kind: "llm", by: "model", label: mod })}
            />
            <ChartCard
              title="Calls & Errors by Provider / Model"
              badge="Click to Drill Down"
              type="bar"
              labels={data.calls_by_model.labels}
              datasets={[
                { label: "OK", data: data.calls_by_model.ok_values, backgroundColor: "#22c55e" },
                { label: "Error", data: data.calls_by_model.error_values, backgroundColor: "#ef4444" },
              ]}
              onPointClick={(pm) => setDrill({ title: "LLM Calls by Provider/Model", kind: "llm", by: "model", label: pm })}
            />
          </div>

          <div className="card">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
              <h3 style={{ margin: 0 }}>Recent LLM Calls ({data.calls.length})</h3>
              <a className="btn" href={exportCsvUrl("llm_calls", filters)}>Export CSV</a>
            </div>
            <DataTable
              rows={data.calls}
              columns={[
                { header: "Run", render: (r) => <span className="mono">{r.run_id}</span> },
                { header: "Role", render: (r) => r.role },
                { header: "Provider", render: (r) => r.provider },
                { header: "Model", render: (r) => <span className="mono">{r.model}</span> },
                { header: "In", render: (r) => r.input_tokens },
                { header: "Out", render: (r) => r.output_tokens },
                { header: "Latency", render: (r) => `${r.latency_ms}ms` },
                { header: "Status", render: (r) => <span className={`badge ${r.status}`}>{r.status}</span> },
                { header: "Fallback", render: (r) => (r.was_fallback ? "Yes" : "No") },
              ]}
            />
          </div>
        </>
      )}
    </Layout>
  );
}
