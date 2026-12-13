import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ANALYTICS_API_URL, apiFetch } from "../api/client";
import { Layout } from "../components/Layout";

interface TicketDetail {
  ticket: Record<string, string>;
  fix: Record<string, string | number> | null;
  pipeline_stages: { label: string; status: string; detail: string }[];
  steps: { name: string; duration_ms: number; status: string; error_summary: string }[];
  llm_calls: { role: string; provider: string; model: string; input_tokens: number; output_tokens: number; latency_ms: number; status: string }[];
}

export function TicketDetailPage() {
  const { jiraKey } = useParams();
  const [detail, setDetail] = useState<TicketDetail | null>(null);

  useEffect(() => {
    if (!jiraKey) return;
    apiFetch<{ detail: TicketDetail }>(ANALYTICS_API_URL, `/api/tickets/${jiraKey}`).then((res) => setDetail(res.detail));
  }, [jiraKey]);

  return (
    <Layout showFilters={false}>
      <div className="page-head">
        <div>
          <h1 className="page-title mono">{jiraKey}</h1>
          <p className="page-subtitle">{detail?.ticket?.summary || "Ticket Pipeline & Telemetry"}</p>
        </div>
        <Link to="/tickets" className="btn btn-secondary">Back to Tickets</Link>
      </div>

      {!detail ? (
        <div className="card">Loading ticket pipeline...</div>
      ) : (
        <>
          <div className="card" style={{ marginBottom: 16 }}>
            <h3 className="card-title">Full Ticket Pipeline (Received &rarr; PR Created)</h3>
            <div className="strip">
              {detail.pipeline_stages.map((st, idx) => (
                <div key={idx} className="strip-item">
                  <span className={`badge ${st.status}`}>{idx + 1}. {st.label}</span>
                  <div style={{ fontSize: "0.75rem", color: "var(--muted)", marginTop: 4 }}>{st.detail}</div>
                </div>
              ))}
            </div>
          </div>

          {detail.fix && detail.fix.pr_url && (
            <div className="card" style={{ marginBottom: 16 }}>
              <h3 className="card-title">Pull Request</h3>
              <p style={{ margin: 0 }}>
                Branch: <code className="mono">{String(detail.fix.branch)}</code> · State:{" "}
                <span className={`badge ${String(detail.fix.pr_state)}`}>{String(detail.fix.pr_state)}</span> ·{" "}
                <a href={String(detail.fix.pr_url)} target="_blank" rel="noreferrer">View Pull Request</a>
              </p>
            </div>
          )}

          <div className="card" style={{ marginBottom: 16 }}>
            <h3 className="card-title">LLM Calls ({detail.llm_calls.length})</h3>
            <div className="table-wrap">
              <table>
                <thead><tr><th>Role</th><th>Provider</th><th>Model</th><th>In</th><th>Out</th><th>Latency</th><th>Status</th></tr></thead>
                <tbody>
                  {detail.llm_calls.map((c, i) => (
                    <tr key={i}>
                      <td>{c.role}</td><td>{c.provider}</td><td className="mono">{c.model}</td>
                      <td>{c.input_tokens}</td><td>{c.output_tokens}</td><td>{c.latency_ms}ms</td>
                      <td><span className={`badge ${c.status}`}>{c.status}</span></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </Layout>
  );
}
