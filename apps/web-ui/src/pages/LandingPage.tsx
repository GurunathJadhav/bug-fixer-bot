import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { AUTH_API_URL, apiFetch, getSession, setSession } from "../api/client";

export function LandingPage() {
  const navigate = useNavigate();
  const [loading, setLoading] = useState(false);
  const existingSession = getSession();

  const launchDemo = async () => {
    setLoading(true);
    try {
      const res = await apiFetch<{ token: string; role: "demo"; username: string }>(AUTH_API_URL, "/api/auth/demo", {
        method: "POST",
      });
      setSession(res);
      navigate("/overview");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div style={{ maxWidth: 1120, margin: "24px auto 48px", padding: "0 16px" }}>
      <div className="card" style={{ padding: "36px 32px", marginBottom: 22 }}>
        <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", justifyContent: "space-between", gap: 16, marginBottom: 18 }}>
          <div className="brand" style={{ fontSize: "1.2rem" }}>
            <span className="brand-icon" aria-hidden="true">
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2">
                <circle cx="12" cy="12" r="4" />
                <path d="M12 2v4M12 18v4M2 12h4M18 12h4" />
              </svg>
            </span>
            <span>Bug Fixer Bot</span>
          </div>
          <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
            {existingSession ? (
              <Link to="/overview" className="btn">Go to Dashboard</Link>
            ) : (
              <>
                <Link to="/login" className="btn btn-secondary">Admin Login</Link>
                <button type="button" className="btn" disabled={loading} onClick={launchDemo}>
                  {loading ? "Starting Demo..." : "Try Live Demo"}
                </button>
              </>
            )}
          </div>
        </div>

        <span className="badge ok" style={{ marginBottom: 12 }}>
          4-Microservice Architecture · Zero-Cost Free Tiers · Human-in-the-Loop PRs
        </span>
        <h1 style={{ fontSize: "2.1rem", fontWeight: 800, margin: "10px 0 12px", maxWidth: 780 }}>
          Autonomous Jira-to-PR Bug Fixing with Full LLM Observability
        </h1>
        <p style={{ color: "var(--muted)", fontSize: "1.02rem", maxWidth: 760, margin: "0 0 22px" }}>
          Distributed across 4 independent Vercel &amp; GitHub Actions microservices: React UI, Auth &amp; Config API,
          Analytics API, and Jira WebHook + Autonomous Worker. Extracts screenshots locally via Tesseract OCR,
          plans and patches unified diffs across Groq / Gemini / OpenRouter / local LLMs, and opens human-reviewed PRs.
        </p>

        <div style={{ display: "flex", flexWrap: "wrap", gap: 12, alignItems: "center" }}>
          <button type="button" className="btn" disabled={loading} onClick={launchDemo}>
            Launch Interactive Demo Dashboard
          </button>
          <Link to="/login" className="btn btn-secondary">Sign In with Credentials</Link>
          <span style={{ fontSize: "0.84rem", color: "var(--muted)" }}>
            Demo Login: <code className="mono">demo</code> / <code className="mono">demo</code> (read-only sanitized data)
          </span>
        </div>
      </div>

      <div className="kpi-grid" style={{ marginBottom: 22 }}>
        <div className="card">
          <div className="kpi-label">Service 1 · React UI</div>
          <div style={{ fontWeight: 700, marginTop: 8 }}>apps/web-ui</div>
          <p style={{ color: "var(--muted)", fontSize: "0.85rem", margin: "6px 0 0" }}>
            Vite + TypeScript + Chart.js SPA communicating via CORS &amp; JWT Bearer tokens.
          </p>
        </div>
        <div className="card">
          <div className="kpi-label">Service 2 · Auth &amp; Config</div>
          <div style={{ fontWeight: 700, marginTop: 8 }}>services/auth-config-api</div>
          <p style={{ color: "var(--muted)", fontSize: "0.85rem", margin: "6px 0 0" }}>
            Argon2 + JWT login, Demo Mode isolation, and Fernet-encrypted project/token settings.
          </p>
        </div>
        <div className="card">
          <div className="kpi-label">Service 3 · Analytics</div>
          <div style={{ fontWeight: 700, marginTop: 8 }}>services/analytics-api</div>
          <p style={{ color: "var(--muted)", fontSize: "0.85rem", margin: "6px 0 0" }}>
            Metrics, 11-stage pipeline timelines, rate-limit gauges, drill-downs, and CSV exports.
          </p>
        </div>
        <div className="card">
          <div className="kpi-label">Service 4 · Hooks &amp; Bot</div>
          <div style={{ fontWeight: 700, marginTop: 8 }}>services/hooks-bot-worker</div>
          <p style={{ color: "var(--muted)", fontSize: "0.85rem", margin: "6px 0 0" }}>
            Jira WebHooks + GitHub Actions workflow dispatch &amp; autonomous bug-fixer runner.
          </p>
        </div>
      </div>

      <div className="card">
        <h3 className="card-title">
          <span>11-Stage Autonomous Pipeline</span>
          <span className="badge">Inspectable in Demo Mode</span>
        </h3>
        <div className="strip">
          {[
            "1. Jira Webhook / Poll",
            "2. Local Tesseract OCR",
            "3. Analyzer Validation",
            "4. Repo Clone (develop)",
            "5. Helper File Selection",
            "6. Planner & Path Guard",
            "7. Coder Unified Diff",
            "8. Test Suite Run",
            "9. Independent Reviewer",
            "10. Branch & PR Opened",
            "11. Jira Link-Back & Sync",
          ].map((s) => (
            <span key={s} className="strip-item">{s}</span>
          ))}
        </div>
      </div>
    </div>
  );
}
