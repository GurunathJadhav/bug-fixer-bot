import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ANALYTICS_API_URL, apiFetch } from "../api/client";
import { Layout } from "../components/Layout";

interface TicketDetail {
  ticket: Record<string, string>;
  fixes: Record<string, string | number>[];
  pipeline_stages: { label: string; status: string; duration_ms: number | null }[];
  steps: { name: string; duration_ms: number; status: string; error_summary: string }[];
  calls: {
    role: string;
    provider: string;
    model: string;
    input_tokens: number;
    output_tokens: number;
    latency_ms: number;
    status: string;
  }[];
}

export function TicketDetailPage() {
  const { jiraKey } = useParams();
  const [detail, setDetail] = useState<TicketDetail | null>(null);
  const [err, setErr] = useState("");

  useEffect(() => {
    if (!jiraKey) return;
    setErr("");
    setDetail(null);
    apiFetch<{ detail: TicketDetail }>(ANALYTICS_API_URL, `/api/tickets/${encodeURIComponent(jiraKey)}`)
      .then((res) => setDetail(res.detail))
      .catch((ex) => setErr(ex instanceof Error ? ex.message : "Ticket not found"));
  }, [jiraKey]);

  const primaryFix = detail?.fixes?.[0] || null;
  const calls = detail?.calls || [];
  const stages = detail?.pipeline_stages || [];
  const steps = detail?.steps || [];

  return (
    <Layout showFilters={false}>
      <div className="page-head">
        <div>
          <h1 className="page-title mono">{jiraKey}</h1>
          <p className="page-subtitle">{detail?.ticket?.summary || "Ticket Pipeline & Telemetry"}</p>
        </div>
        <Link to="/tickets" className="btn btn-secondary">Back to Tickets</Link>
      </div>

      {err ? (
        <div className="card">
          <div className="flash">{err}</div>
          <Link to="/tickets" className="btn btn-secondary">Return to Tickets</Link>
        </div>
      ) : !detail ? (
        <div className="card">Loading ticket pipeline...</div>
      ) : (
        <>
          <div className="card" style={{ marginBottom: 16 }}>
            <h3 className="card-title">Full Ticket Pipeline (Received &rarr; PR Created)</h3>
            <div className="strip">
              {stages.map((st, idx) => (
                <div key={idx} className="strip-item">
                  <span className={`badge ${st.status}`}>{idx + 1}. {st.label}</span>
                  <div style={{ fontSize: "0.75rem", color: "var(--muted)", marginTop: 4 }}>
                    {st.duration_ms !== null && st.duration_ms !== undefined ? `${st.duration_ms}ms` : st.status}
                  </div>
                </div>
              ))}
            </div>
          </div>

          {primaryFix && primaryFix.pr_url && (
            <div className="card" style={{ marginBottom: 16 }}>
              <h3 className="card-title">Pull Request</h3>
              <p style={{ margin: 0 }}>
                Branch: <code className="mono">{String(primaryFix.branch)}</code> · State:{" "}
                <span className={`badge ${String(primaryFix.pr_state)}`}>{String(primaryFix.pr_state)}</span> ·{" "}
                <a href={String(primaryFix.pr_url)} target="_blank" rel="noreferrer">View Pull Request</a>
              </p>
            </div>
          )}

          <div className="card" style={{ marginBottom: 16 }}>
            <h3 className="card-title">LLM Calls ({calls.length})</h3>
            <div className="table-wrap">
              <table>
                <thead><tr><th>Role</th><th>Provider</th><th>Model</th><th>In</th><th>Out</th><th>Latency</th><th>Status</th></tr></thead>
                <tbody>
                  {calls.length === 0 ? (
                    <tr><td colSpan={7} style={{ color: "var(--muted)" }}>No LLM calls recorded.</td></tr>
                  ) : (
                    calls.map((c, i) => (
                      <tr key={i}>
                        <td>{c.role}</td><td>{c.provider}</td><td className="mono">{c.model}</td>
                        <td>{c.input_tokens}</td><td>{c.output_tokens}</td><td>{c.latency_ms}ms</td>
                        <td><span className={`badge ${c.status}`}>{c.status}</span></td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>

          <div className="card">
            <h3 className="card-title">Step Timeline ({steps.length})</h3>
            <div className="table-wrap">
              <table>
                <thead><tr><th>Step</th><th>Duration (ms)</th><th>Status</th><th>Error</th></tr></thead>
                <tbody>
                  {steps.length === 0 ? (
                    <tr><td colSpan={4} style={{ color: "var(--muted)" }}>No steps recorded.</td></tr>
                  ) : (
                    steps.map((s, i) => (
                      <tr key={i}>
                        <td>{s.name}</td><td>{s.duration_ms}</td>
                        <td><span className={`badge ${s.status}`}>{s.status}</span></td>
                        <td>{s.error_summary || "-"}</td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </Layout>
  );
}
