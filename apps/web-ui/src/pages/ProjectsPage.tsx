import { FormEvent, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { AUTH_API_URL, apiFetch, getSession } from "../api/client";
import { Layout } from "../components/Layout";

interface RoleConfig {
  provider: string;
  model: string;
}

interface ProjectRow {
  name: string;
  repo: string;
  base_branch: string;
  jira_email?: string;
  webhook_url?: string;
  tickets_count: number;
  prs_opened: number;
  prs_merged: number;
  success_rate: number;
  tokens_used: number;
  roles_cfg?: Record<string, RoleConfig>;
}

interface LlmRow {
  role: string;
  provider: string;
  model: string;
  api_key: string;
}

const ROLE_OPTIONS = [
  { value: "analyzer", label: "Analyzer" },
  { value: "planner", label: "Planner" },
  { value: "coder", label: "Developer (Coder)" },
  { value: "reviewer", label: "Reviewer" },
  { value: "helper", label: "Helper" },
];

const PROVIDER_OPTIONS = [
  "groq",
  "gemini",
  "openrouter",
  "cloudflare_workers_ai",
  "local_llama_cpp",
];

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
  const [webhookUrl, setWebhookUrl] = useState("");
  const [webhookSecret, setWebhookSecret] = useState("");
  const [llmRows, setLlmRows] = useState<LlmRow[]>([
    { role: "analyzer", provider: "gemini", model: "gemini-2.5-flash-lite", api_key: "" },
    { role: "planner", provider: "gemini", model: "gemini-2.5-flash", api_key: "" },
    { role: "coder", provider: "gemini", model: "gemini-2.5-flash", api_key: "" },
    { role: "reviewer", provider: "openrouter", model: "google/gemma-4-31b-it:free", api_key: "" },
    { role: "helper", provider: "gemini", model: "gemini-2.5-flash-lite", api_key: "" },
  ]);
  const [providerModels, setProviderModels] = useState<Record<string, string[]>>({});
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  const fetchModelsForProvider = async (provider: string) => {
    if (!provider || providerModels[provider]) return;
    try {
      const res = await apiFetch<{ models: string[] }>(
        AUTH_API_URL,
        `/api/provider-models?provider=${encodeURIComponent(provider)}`
      );
      setProviderModels((prev) => ({ ...prev, [provider]: res.models || [] }));
    } catch {
      // ignore
    }
  };

  const load = () => {
    apiFetch<{ projects: ProjectRow[]; can_write: boolean }>(AUTH_API_URL, "/api/projects")
      .then((res) => {
        setProjects(res.projects);
        setCanWrite(res.can_write);
      })
      .catch((ex) => setErr(ex instanceof Error ? ex.message : "Failed to load projects"));
  };

  useEffect(() => {
    load();
    PROVIDER_OPTIONS.forEach((p) => {
      void fetchModelsForProvider(p);
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const startEdit = (p: ProjectRow) => {
    setMsg("");
    setErr("");
    setName(p.name);
    setRepo(p.repo);
    setBaseBranch(p.base_branch || "develop");
    setJiraEmail(p.jira_email || "");
    setWebhookUrl(p.webhook_url || "");
    setGhToken("");
    setJiraToken("");
    setWebhookSecret("");
    const cfg = p.roles_cfg || {};
    const entries = Object.entries(cfg);
    if (entries.length > 0) {
      setLlmRows(
        entries.map(([role, rc]) => ({
          role,
          provider: rc.provider || "groq",
          model: rc.model || "",
          api_key: "",
        }))
      );
    }
  };

  const onDelete = async (projName: string) => {
    setMsg("");
    setErr("");
    try {
      await apiFetch(AUTH_API_URL, "/api/projects", {
        method: "POST",
        body: JSON.stringify({ action: "delete", name: projName }),
      });
      setMsg(`Deleted project '${projName}'.`);
      load();
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : "Delete failed");
    }
  };

  const updateLlmRow = (idx: number, patch: Partial<LlmRow>) => {
    setLlmRows((prev) =>
      prev.map((row, i) => {
        if (i !== idx) return row;
        const next = { ...row, ...patch };
        if (patch.provider && patch.provider !== row.provider) {
          void fetchModelsForProvider(patch.provider);
          const avail = providerModels[patch.provider] || [];
          next.model = avail[0] || "";
        }
        return next;
      })
    );
  };

  const addLlmRow = () => {
    setLlmRows((prev) => [...prev, { role: "coder", provider: "groq", model: "openai/gpt-oss-120b", api_key: "" }]);
  };

  const removeLlmRow = (idx: number) => {
    setLlmRows((prev) => prev.filter((_, i) => i !== idx));
  };

  const onSave = async (e: FormEvent) => {
    e.preventDefault();
    setMsg("");
    setErr("");
    const rolesCfg: Record<string, RoleConfig> = {};
    const roleApiKeys: Record<string, string> = {};
    llmRows.forEach((r) => {
      if (r.role && r.provider && r.model) {
        rolesCfg[r.role] = { provider: r.provider, model: r.model };
        if (r.api_key.trim()) {
          roleApiKeys[r.role] = r.api_key.trim();
        }
      }
    });
    try {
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
          webhook_url: webhookUrl,
          webhook_secret: webhookSecret,
          roles_cfg: rolesCfg,
          role_api_keys: roleApiKeys,
        }),
      });
      setMsg(`Saved project '${name}' with ${Object.keys(rolesCfg).length} LLM role(s).`);
      setGhToken("");
      setJiraToken("");
      setWebhookSecret("");
      setLlmRows((prev) => prev.map((r) => ({ ...r, api_key: "" })));
      load();
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : "Save failed");
    }
  };

  return (
    <Layout showFilters={false}>
      <div className="page-head">
        <div>
          <h1 className="page-title">Projects</h1>
          <p className="page-subtitle">Per-project repositories, branch targets, Jira/GitHub webhooks, and LLM roles.</p>
        </div>
      </div>

      <div className="card" style={{ marginBottom: 20 }}>
        <h3 className="card-title">Configured Projects ({projects.length})</h3>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Project</th><th>GitHub Repo</th><th>Base Branch</th><th>Jira Hook Path</th>
                <th>Tickets</th><th>PRs Open</th><th>Merged</th><th>Success %</th><th>Tokens</th><th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {projects.map((p) => (
                <tr key={p.name}>
                  <td><strong>{p.name}</strong></td>
                  <td><code className="mono">{p.repo}</code></td>
                  <td>{p.base_branch}</td>
                  <td><code className="mono">/hooks/jira/{p.name}</code></td>
                  <td>{p.tickets_count}</td>
                  <td>{p.prs_opened}</td>
                  <td>{p.prs_merged}</td>
                  <td>{p.success_rate}%</td>
                  <td>{p.tokens_used.toLocaleString()}</td>
                  <td style={{ display: "flex", gap: 6 }}>
                    {!isDemo && (
                      <button type="button" className="btn btn-secondary" onClick={() => startEdit(p)}>Edit</button>
                    )}
                    <Link className="btn btn-secondary" to="/tickets">Tickets</Link>
                    {!isDemo && (
                      <button type="button" className="btn btn-secondary" onClick={() => onDelete(p.name)}>Delete</button>
                    )}
                  </td>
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
            Project creation, editing, LLM API keys, and webhook secrets are disabled in Demo Mode.
          </p>
        </div>
      ) : (
        <div className="card">
          <h3 className="card-title">Create / Update Project</h3>
          {msg && <div className="flash ok">{msg}</div>}
          {err && <div className="flash">{err}</div>}
          <form onSubmit={onSave}>
            <div className="charts-grid">
              <div className="filter-group"><label>Project Name (Jira Component/App)</label><input value={name} onChange={(e) => setName(e.target.value)} placeholder="image-pdf-converter" required /></div>
              <div className="filter-group"><label>GitHub Repo (owner/name)</label><input value={repo} onChange={(e) => setRepo(e.target.value)} placeholder="GurunathJadhav/Image-Pdf-converet" required /></div>
              <div className="filter-group"><label>Base Branch</label><input value={baseBranch} onChange={(e) => setBaseBranch(e.target.value)} /></div>
              <div className="filter-group"><label>Jira Email</label><input value={jiraEmail} onChange={(e) => setJiraEmail(e.target.value)} placeholder="bot@example.com" /></div>
              <div className="filter-group"><label>GitHub Token</label><input type="password" value={ghToken} onChange={(e) => setGhToken(e.target.value)} placeholder="Leave blank to keep existing" /></div>
              <div className="filter-group"><label>Jira Token</label><input type="password" value={jiraToken} onChange={(e) => setJiraToken(e.target.value)} placeholder="Leave blank to keep existing" /></div>
              <div className="filter-group"><label>Outgoing Webhook URL</label><input value={webhookUrl} onChange={(e) => setWebhookUrl(e.target.value)} placeholder="https://..." /></div>
              <div className="filter-group"><label>Jira &amp; GitHub Webhook Secret</label><input type="password" value={webhookSecret} onChange={(e) => setWebhookSecret(e.target.value)} placeholder="Leave blank to keep existing" /></div>
            </div>

            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginTop: 18, marginBottom: 10 }}>
              <h3 style={{ margin: 0 }}>LLM Roles, Models &amp; Per-Role API Keys</h3>
              <button type="button" className="btn btn-secondary" onClick={addLlmRow}>+ Add LLM Role</button>
            </div>
            <div className="table-wrap" style={{ marginBottom: 16 }}>
              <table>
                <thead>
                  <tr><th>Role</th><th>Provider</th><th>Model</th><th>Role API Key (Optional Override)</th><th>Action</th></tr>
                </thead>
                <tbody>
                  {llmRows.map((row, idx) => {
                    const models = providerModels[row.provider] || [];
                    const modelOptions = row.model && !models.includes(row.model) ? [row.model, ...models] : models;
                    return (
                      <tr key={idx}>
                        <td>
                          <select value={row.role} onChange={(e) => updateLlmRow(idx, { role: e.target.value })}>
                            {ROLE_OPTIONS.map((ro) => (
                              <option key={ro.value} value={ro.value}>{ro.label}</option>
                            ))}
                          </select>
                        </td>
                        <td>
                          <select value={row.provider} onChange={(e) => updateLlmRow(idx, { provider: e.target.value })}>
                            {PROVIDER_OPTIONS.map((p) => (
                              <option key={p} value={p}>{p}</option>
                            ))}
                          </select>
                        </td>
                        <td>
                          <select value={row.model} onChange={(e) => updateLlmRow(idx, { model: e.target.value })} style={{ minWidth: 220 }}>
                            {modelOptions.map((m) => (
                              <option key={m} value={m}>{m}</option>
                            ))}
                          </select>
                        </td>
                        <td>
                          <input
                            type="password"
                            value={row.api_key}
                            onChange={(e) => updateLlmRow(idx, { api_key: e.target.value })}
                            placeholder="gsk_... / AIza... / sk-or-..."
                            style={{ minWidth: 190, width: "100%" }}
                          />
                        </td>
                        <td>
                          <button type="button" className="btn btn-secondary" onClick={() => removeLlmRow(idx)}>Remove</button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            <button type="submit" className="btn" disabled={!canWrite}>Save Project</button>
          </form>
        </div>
      )}
    </Layout>
  );
}
