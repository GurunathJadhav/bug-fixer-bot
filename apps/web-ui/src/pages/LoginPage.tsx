import { FormEvent, useState } from "react";
import { useNavigate } from "react-router-dom";
import { AUTH_API_URL, apiFetch, setSession } from "../api/client";

export function LoginPage() {
  const navigate = useNavigate();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [err, setErr] = useState("");
  const [loading, setLoading] = useState(false);

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setErr("");
    setLoading(true);
    try {
      const res = await apiFetch<{ token: string; role: "admin" | "demo"; username: string }>(
        AUTH_API_URL,
        "/api/auth/login",
        { method: "POST", body: JSON.stringify({ username, password }) }
      );
      setSession(res);
      navigate("/overview");
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : "Login failed");
    } finally {
      setLoading(false);
    }
  };

  const onDemo = async () => {
    setErr("");
    setLoading(true);
    try {
      const res = await apiFetch<{ token: string; role: "demo"; username: string }>(
        AUTH_API_URL,
        "/api/auth/demo",
        { method: "POST" }
      );
      setSession(res);
      navigate("/overview");
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : "Demo login failed");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="card login-wrap">
      <h2 style={{ margin: "0 0 6px" }}>Bug Fixer Bot</h2>
      <div style={{ fontSize: "0.84rem", color: "var(--muted)", marginBottom: 16 }}>
        Admin Observability &amp; Control Panel
      </div>
      {err && <div className="flash">{err}</div>}
      <form onSubmit={onSubmit}>
        <div className="filter-group" style={{ marginBottom: 14 }}>
          <label>Username</label>
          <input type="text" value={username} onChange={(e) => setUsername(e.target.value)} placeholder="Admin or demo" required />
        </div>
        <div className="filter-group" style={{ marginBottom: 18 }}>
          <label>Password</label>
          <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder="Password" required />
        </div>
        <button type="submit" className="btn" style={{ width: "100%" }} disabled={loading}>
          {loading ? "Signing in..." : "Sign In"}
        </button>
      </form>
      <hr style={{ border: "none", borderTop: "1px solid var(--border)", margin: "18px 0" }} />
      <button type="button" className="btn btn-secondary" style={{ width: "100%", marginBottom: 10 }} onClick={onDemo} disabled={loading}>
        Try Live Demo (Read-Only)
      </button>
      <div style={{ fontSize: "0.8rem", color: "var(--muted)", textAlign: "center" }}>
        Demo Credentials — Username: <code className="mono">demo</code> · Password: <code className="mono">demo</code>
      </div>
    </div>
  );
}
