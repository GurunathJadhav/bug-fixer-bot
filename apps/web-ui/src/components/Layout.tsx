import { ReactNode, useEffect, useState } from "react";
import { Link, NavLink, useNavigate } from "react-router-dom";
import { ANALYTICS_API_URL, apiFetch, buildFilterQuery, getSession, setSession } from "../api/client";

export interface FilterOptions {
  applications: string[];
  statuses: string[];
  models: string[];
  providers: string[];
}

interface LayoutProps {
  children: ReactNode;
  showFilters?: boolean;
  filters?: Record<string, string>;
  onFiltersChange?: (next: Record<string, string>) => void;
  filterOptions?: FilterOptions;
  drillRequest?: { title: string; kind: string; by?: string; label?: string; series?: string } | null;
  onCloseDrill?: () => void;
}

export function Layout({
  children,
  showFilters = true,
  filters = {},
  onFiltersChange,
  filterOptions,
  drillRequest,
  onCloseDrill,
}: LayoutProps) {
  const navigate = useNavigate();
  const sess = getSession();
  const isDemo = sess?.role === "demo";
  const [draft, setDraft] = useState<Record<string, string>>(filters);
  const [drillRows, setDrillRows] = useState<Record<string, unknown>[]>([]);
  const [drillLoading, setDrillLoading] = useState(false);

  useEffect(() => {
    setDraft(filters);
  }, [filters]);

  useEffect(() => {
    if (!drillRequest || !onCloseDrill) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onCloseDrill();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [drillRequest, onCloseDrill]);

  useEffect(() => {
    if (!drillRequest) return;
    setDrillLoading(true);
    const qs = new URLSearchParams(filters);
    qs.set("kind", drillRequest.kind);
    if (drillRequest.by) qs.set("by", drillRequest.by);
    if (drillRequest.label) qs.set("label", drillRequest.label);
    if (drillRequest.series) qs.set("series", drillRequest.series);
    apiFetch<{ rows: Record<string, unknown>[] }>(ANALYTICS_API_URL, `/api/drilldown?${qs.toString()}`)
      .then((res) => setDrillRows(res.rows || []))
      .catch(() => setDrillRows([]))
      .finally(() => setDrillLoading(false));
  }, [drillRequest, filters]);

  const toggleTheme = () => {
    document.body.classList.toggle("light");
    localStorage.setItem("bfb_theme", document.body.classList.contains("light") ? "light" : "dark");
  };

  const handleLogout = () => {
    setSession(null);
    navigate("/login");
  };

  const navItems = [
    { to: "/overview", label: "Overview" },
    { to: "/projects", label: "Projects" },
    { to: "/tickets", label: "Tickets" },
    { to: "/fixes", label: "Fixes & PRs" },
    { to: "/llm", label: "LLM Usage" },
    { to: "/limits", label: "Limits" },
    { to: "/failures", label: "Failures" },
    { to: "/runs", label: "Runs & Health" },
    ...(!isDemo ? [{ to: "/settings", label: "Tokens & Settings" }] : []),
  ];

  return (
    <>
      {sess && (
        <header className="topbar">
          <Link to="/overview" className="brand">
            <span className="brand-icon" aria-hidden="true">
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2">
                <circle cx="12" cy="12" r="4" />
                <path d="M12 2v4M12 18v4M2 12h4M18 12h4" />
              </svg>
            </span>
            <span>Bug Fixer Bot</span>
          </Link>
          <nav className="nav">
            {navItems.map((item) => (
              <NavLink key={item.to} to={item.to} className={({ isActive }) => (isActive ? "active" : "")}>
                {item.label}
              </NavLink>
            ))}
          </nav>
          <div className="topbar-actions">
            {isDemo && <span className="badge warn">DEMO MODE (Read-Only)</span>}
            <button type="button" className="btn btn-secondary" onClick={toggleTheme}>
              Theme
            </button>
            <button type="button" className="btn btn-secondary" onClick={handleLogout}>
              {isDemo ? "Exit Demo" : "Logout"}
            </button>
          </div>
        </header>
      )}

      <main className="container">
        {sess && showFilters && onFiltersChange && (
          <form
            className="filter-bar"
            onSubmit={(e) => {
              e.preventDefault();
              onFiltersChange(draft);
            }}
          >
            <div className="filter-group">
              <label>From</label>
              <input type="date" value={draft.date_from || ""} onChange={(e) => setDraft({ ...draft, date_from: e.target.value })} />
            </div>
            <div className="filter-group">
              <label>To</label>
              <input type="date" value={draft.date_to || ""} onChange={(e) => setDraft({ ...draft, date_to: e.target.value })} />
            </div>
            <div className="filter-group">
              <label>Project</label>
              <select value={draft.application || ""} onChange={(e) => setDraft({ ...draft, application: e.target.value })}>
                <option value="">All</option>
                {(filterOptions?.applications || []).map((a) => (
                  <option key={a} value={a}>{a}</option>
                ))}
              </select>
            </div>
            <div className="filter-group">
              <label>Status</label>
              <select value={draft.status || ""} onChange={(e) => setDraft({ ...draft, status: e.target.value })}>
                <option value="">All</option>
                {(filterOptions?.statuses || []).map((s) => (
                  <option key={s} value={s}>{s}</option>
                ))}
              </select>
            </div>
            <div className="filter-group">
              <label>Provider</label>
              <select value={draft.provider || ""} onChange={(e) => setDraft({ ...draft, provider: e.target.value })}>
                <option value="">All</option>
                {(filterOptions?.providers || []).map((p) => (
                  <option key={p} value={p}>{p}</option>
                ))}
              </select>
            </div>
            <div className="filter-group">
              <label>Model</label>
              <select value={draft.model || ""} onChange={(e) => setDraft({ ...draft, model: e.target.value })}>
                <option value="">All</option>
                {(filterOptions?.models || []).map((m) => (
                  <option key={m} value={m}>{m}</option>
                ))}
              </select>
            </div>
            <button type="submit" className="btn">Apply</button>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => {
                setDraft({});
                onFiltersChange({});
              }}
            >
              Reset
            </button>
          </form>
        )}
        {children}
      </main>

      {drillRequest && (
        <div className="modal-backdrop" onClick={onCloseDrill}>
          <div className="modal-card" onClick={(e) => e.stopPropagation()}>
            <div className="modal-head">
              <h3 style={{ margin: 0 }}>
                {drillRequest.title}
                {drillRequest.label ? ` — ${drillRequest.label}` : ""}
              </h3>
              <button type="button" className="btn btn-secondary" onClick={onCloseDrill}>Close</button>
            </div>
            <div className="modal-body">
              {drillLoading ? (
                <p style={{ color: "var(--muted)" }}>Loading records...</p>
              ) : drillRows.length === 0 ? (
                <p style={{ color: "var(--muted)" }}>No matching records found.</p>
              ) : (
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        {Object.keys(drillRows[0]).slice(0, 7).map((k) => (
                          <th key={k}>{k}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {drillRows.map((r, i) => (
                        <tr key={i}>
                          {Object.keys(drillRows[0]).slice(0, 7).map((k) => {
                            const raw = r[k];
                            const val = raw === null || raw === undefined ? "-" : String(raw);
                            if ((k === "jira_key" || k === "ticket_key") && val !== "-") {
                              return (
                                <td key={k}>
                                  <Link to={`/tickets/${encodeURIComponent(val)}`} className="mono" onClick={onCloseDrill}>
                                    {val}
                                  </Link>
                                </td>
                              );
                            }
                            if (k === "pr_url" && val.startsWith("http")) {
                              return (
                                <td key={k}>
                                  <a href={val} target="_blank" rel="noreferrer">View PR</a>
                                </td>
                              );
                            }
                            return <td key={k}>{val}</td>;
                          })}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
            <div className="modal-foot">
              <button type="button" className="btn btn-secondary" onClick={onCloseDrill}>Close</button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}

export function exportCsvUrl(dataset: string, filters: Record<string, string>): string {
  const s = getSession();
  const q = buildFilterQuery({ ...filters, token: s?.token || "" });
  return `${ANALYTICS_API_URL}/api/export/${dataset}.csv${q}`;
}
