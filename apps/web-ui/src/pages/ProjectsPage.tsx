import { FormEvent, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { AUTH_API_URL, apiFetch, getSession } from "../api/client";
import { Layout } from "../components/Layout";

interface ProjectRow {
  name: string;
  repo: string;
  base_branch: string;
  tickets_count: number;
  prs_opened: number;
  prs_merged: number;
  success_rate: number;
  tokens_used: number;
}

export function ProjectsPage() {
  const isDemo = getSession()?.role === "demo";
  const [projects, setProjects] = useState<ProjectRow[]>([]);
  const [canWrite, setCanWrite] = useState(false);
  const [name, setName] = useState("");
  const [repo, setRepo] = useState("");
  const [baseBranch, setBaseBranch] = useState("develop");
  const [jiraEmail, setJiraEmail] = useState("");
  const [ghToken, setGhToken] = useState("");
  const [jiraToken, setJiraToken] = useState("");
  const [webhookSecret, setWebhookSecret] = useState("");
  const [msg, setMsg] = useState("");

  const load = () => {
    apiFetch<{ projects: ProjectRow[]; can_write: boolean }>(AUTH_API_URL, "/api/projects").then((res) => {
      setProjects(res.projects);
      setCanWrite(res.can_write);
    });
  };

  useEffect(load, []);

  const onSave = async (e: FormEvent) => {
    e.preventDefault();
    setMsg("");
    await apiFetch(AUTH_API_URL, "/api/projects", {
      method: "POST",
      body: JSON.stringify({
        action: "save",
        name,
        repo,
        base_branch: baseBranch,
        jira_email: jiraEmail,
        gh_token: ghToken,
        jira_token: jiraToken,
        webhook_secret: webhookSecret,
      }),
    });
    setMsg(`Saved project '${name}'.`);
    setName("");
    setRepo("");
    setGhToken("");
    setJiraToken("");
    setWebhookSecret("");
    load();
  };

  return (
    <Layout showFilters={false}>
      <div className="page-head">
        <div>
          <h1 className="page-title">Projects</h1>
          <p className="page-subtitle">Per-project repositories, branch targets, and delivery metrics.</p>
        </div>
      </div>

      <div className="card" style={{ marginBottom: 20 }}>
        <h3 className="card-title">Configured Projects ({projects.length})</h3>
        <div className="table-wrap">
          <table>
            <thead>
              <tr><th>Project</th><th>GitHub Repo</th><th>Base Branch</th><th>Tickets</th><th>PRs Open</th><th>Merged</th><th>Success %</th><th>Tokens</th><th>Actions</th></tr>
            </thead>
            <tbody>
              {projects.map((p) => (
                <tr key={p.name}>
                  <td><strong>{p.name}</strong></td>
                  <td><code className="mono">{p.repo}</code></td>
                  <td>{p.base_branch}</td>
                  <td>{p.tickets_count}</td>
                  <td>{p.prs_opened}</td>
                  <td>{p.prs_merged}</td>
                  <td>{p.success_rate}%</td>
                  <td>{p.tokens_used.toLocaleString()}</td>
                  <td><Link className="btn btn-secondary" to="/tickets">Tickets</Link></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {isDemo ? (
        <div className="card">
          <h3 className="card-title"><span>Read-Only Demo Mode</span><span className="badge warn">Credentials Hidden</span></h3>
          <p style={{ color: "var(--muted)", margin: 0 }}>
            Project creation, editing, API keys, and webhook secrets are disabled in Demo Mode.
          </p>
        </div>
      ) : (
        <div className="card">
          <h3 className="card-title">Create / Update Project</h3>
          {msg && <div className="flash ok">{msg}</div>}
          <form onSubmit={onSave}>
            <div className="charts-grid">
              <div className="filter-group"><label>Project Name</label><input value={name} onChange={(e) => setName(e.target.value)} required /></div>
              <div className="filter-group"><label>GitHub Repo (owner/name)</label><input value={repo} onChange={(e) => setRepo(e.target.value)} required /></div>
              <div className="filter-group"><label>Base Branch</label><input value={baseBranch} onChange={(e) => setBaseBranch(e.target.value)} /></div>
              <div className="filter-group"><label>Jira Email</label><input value={jiraEmail} onChange={(e) => setJiraEmail(e.target.value)} /></div>
              <div className="filter-group"><label>GitHub Token</label><input type="password" value={ghToken} onChange={(e) => setGhToken(e.target.value)} /></div>
              <div className="filter-group"><label>Jira Token</label><input type="password" value={jiraToken} onChange={(e) => setJiraToken(e.target.value)} /></div>
              <div className="filter-group"><label>Webhook Secret</label><input type="password" value={webhookSecret} onChange={(e) => setWebhookSecret(e.target.value)} /></div>
            </div>
            <button type="submit" className="btn" disabled={!canWrite}>Save Project</button>
          </form>
        </div>
      )}
    </Layout>
  );
}
