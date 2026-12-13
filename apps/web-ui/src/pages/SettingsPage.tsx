import { FormEvent, useEffect, useState } from "react";
import { AUTH_API_URL, HOOKS_API_URL, apiFetch } from "../api/client";
import { Layout } from "../components/Layout";

interface SettingField {
  key: string;
  label: string;
  is_secret: boolean;
  placeholder: string;
  configured: boolean;
  display_val: string;
  updated_at: string;
}

export function SettingsPage() {
  const [fields, setFields] = useState<SettingField[]>([]);
  const [values, setValues] = useState<Record<string, string>>({});
  const [canWrite, setCanWrite] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  const load = () => {
    apiFetch<{ fields: SettingField[]; can_write: boolean }>(AUTH_API_URL, "/api/settings")
      .then((res) => {
        setFields(res.fields);
        setCanWrite(res.can_write);
      })
      .catch((ex) => setErr(ex instanceof Error ? ex.message : "Forbidden"));
  };

  useEffect(load, []);

  const onSave = async (e: FormEvent) => {
    e.preventDefault();
    setMsg("");
    setErr("");
    try {
      const res = await apiFetch<{ updated: number }>(AUTH_API_URL, "/api/settings", {
        method: "POST",
        body: JSON.stringify({ values }),
      });
      setMsg(`Saved ${res.updated} setting(s) encrypted to database.`);
      setValues({});
      load();
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : "Save failed");
    }
  };

  const onTriggerBot = async () => {
    setMsg("");
    setErr("");
    try {
      const res = await apiFetch<{ dispatched: boolean; repo: string; dry_run: string }>(
        HOOKS_API_URL,
        "/api/trigger-bot",
        { method: "POST" }
      );
      setMsg(`Triggered Bug Fixer Bot workflow on ${res.repo} (dry_run=${res.dry_run}).`);
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : "Dispatch failed");
    }
  };

  return (
    <Layout showFilters={false}>
      <div className="page-head">
        <div>
          <h1 className="page-title">Tokens &amp; Settings</h1>
          <p className="page-subtitle">Fernet-encrypted credentials and workflow dispatch controls.</p>
        </div>
      </div>

      <div className="card">
        {msg && <div className="flash ok">{msg}</div>}
        {err && <div className="flash">{err}</div>}
        <form onSubmit={onSave}>
          <div className="table-wrap">
            <table>
              <thead>
                <tr><th>Setting</th><th>Status</th><th>Current Value</th><th>New Value</th><th>Updated</th></tr>
              </thead>
              <tbody>
                {fields.map((f) => (
                  <tr key={f.key}>
                    <td><strong>{f.label}</strong><br /><code className="mono" style={{ fontSize: "0.75rem", color: "var(--muted)" }}>{f.key}</code></td>
                    <td><span className={`badge ${f.configured ? "ok" : "warn"}`}>{f.configured ? "Configured" : "Not set"}</span></td>
                    <td><code className="mono">{f.display_val || "-"}</code></td>
                    <td>
                      <input
                        type={f.is_secret ? "password" : "text"}
                        placeholder={f.configured && f.is_secret ? "Leave blank to keep current" : f.placeholder}
                        value={values[f.key] ?? (f.is_secret ? "" : f.display_val)}
                        onChange={(e) => setValues({ ...values, [f.key]: e.target.value })}
                        style={{ width: "100%", minWidth: 220 }}
                      />
                    </td>
                    <td className="mono" style={{ fontSize: "0.78rem", color: "var(--muted)" }}>{f.updated_at || "-"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div style={{ marginTop: 16, display: "flex", gap: 10, flexWrap: "wrap" }}>
            <button type="submit" className="btn" disabled={!canWrite}>Save Encrypted Settings</button>
            <button type="button" className="btn btn-secondary" onClick={onTriggerBot}>Run Bot Now (Dispatch GitHub Workflow)</button>
          </div>
        </form>
      </div>
    </Layout>
  );
}
