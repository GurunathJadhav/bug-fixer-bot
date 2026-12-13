import { Component, ReactNode, useEffect } from "react";
import { BrowserRouter, Navigate, Route, Routes, useNavigate } from "react-router-dom";
import { AUTH_API_URL, apiFetch, getSession, setSession } from "./api/client";
import { FailuresPage } from "./pages/FailuresPage";
import { FixesPage } from "./pages/FixesPage";
import { LandingPage } from "./pages/LandingPage";
import { LimitsPage } from "./pages/LimitsPage";
import { LlmPage } from "./pages/LlmPage";
import { LoginPage } from "./pages/LoginPage";
import { OverviewPage } from "./pages/OverviewPage";
import { ProjectsPage } from "./pages/ProjectsPage";
import { RunsPage } from "./pages/RunsPage";
import { SettingsPage } from "./pages/SettingsPage";
import { TicketDetailPage } from "./pages/TicketDetailPage";
import { TicketsPage } from "./pages/TicketsPage";

function RequireAuth({ children, adminOnly = false }: { children: ReactNode; adminOnly?: boolean }) {
  const s = getSession();
  if (!s) return <Navigate to="/login" replace />;
  if (adminOnly && s.role !== "admin") return <Navigate to="/overview" replace />;
  return <>{children}</>;
}

function DemoEntry() {
  const navigate = useNavigate();
  useEffect(() => {
    apiFetch<{ token: string; role: "demo"; username: string }>(AUTH_API_URL, "/api/auth/demo", { method: "POST" })
      .then((res) => {
        setSession(res);
        navigate("/overview", { replace: true });
      })
      .catch(() => navigate("/login", { replace: true }));
  }, [navigate]);
  return <div className="container"><div className="card">Starting Demo Mode...</div></div>;
}

class ErrorBoundary extends Component<{ children: ReactNode }, { hasError: boolean; message: string }> {
  constructor(props: { children: ReactNode }) {
    super(props);
    this.state = { hasError: false, message: "" };
  }
  static getDerivedStateFromError(err: Error) {
    return { hasError: true, message: err.message };
  }
  render() {
    if (this.state.hasError) {
      return (
        <div className="container">
          <div className="card">
            <div className="flash">UI Error: {this.state.message}</div>
            <a href="/overview" className="btn btn-secondary">Back to Overview</a>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

export function App() {
  return (
    <ErrorBoundary>
      <BrowserRouter>
      <Routes>
        <Route path="/" element={getSession() ? <Navigate to="/overview" replace /> : <LandingPage />} />
        <Route path="/login" element={<LoginPage />} />
        <Route path="/demo" element={<DemoEntry />} />
        <Route path="/overview" element={<RequireAuth><OverviewPage /></RequireAuth>} />
        <Route path="/projects" element={<RequireAuth><ProjectsPage /></RequireAuth>} />
        <Route path="/tickets" element={<RequireAuth><TicketsPage /></RequireAuth>} />
        <Route path="/tickets/:jiraKey" element={<RequireAuth><TicketDetailPage /></RequireAuth>} />
        <Route path="/fixes" element={<RequireAuth><FixesPage /></RequireAuth>} />
        <Route path="/llm" element={<RequireAuth><LlmPage /></RequireAuth>} />
        <Route path="/limits" element={<RequireAuth><LimitsPage /></RequireAuth>} />
        <Route path="/failures" element={<RequireAuth><FailuresPage /></RequireAuth>} />
        <Route path="/runs" element={<RequireAuth><RunsPage /></RequireAuth>} />
        <Route path="/settings" element={<RequireAuth adminOnly><SettingsPage /></RequireAuth>} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </BrowserRouter>
    </ErrorBoundary>
  );
}
