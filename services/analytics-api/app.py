"""Independent Flask microservice for all dashboard analytics, drill-downs, and CSV exports."""

from __future__ import annotations

import sys
from pathlib import Path

from flask import Flask, Response, g, jsonify, request

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from dashboard.db import ReadOnlyDB  # noqa: E402
from dashboard.demo_data import get_demo_ro_db  # noqa: E402
from dashboard.queries import (  # noqa: E402
    GlobalFilters,
    get_failures_data,
    get_filter_options,
    get_fix_detail,
    get_fixes_data,
    get_limits_data,
    get_llm_usage_data,
    get_overview_data,
    get_runs_and_health_data,
    get_ticket_detail,
    get_tickets_data,
    rows_to_csv,
)
from packages.shared_core.cors import jwt_required, register_cors  # noqa: E402
from packages.shared_core.jwt_auth import resolve_jwt_secret  # noqa: E402


def _extract_filters() -> GlobalFilters:
    return GlobalFilters(
        date_from=request.args.get("date_from", "").strip(),
        date_to=request.args.get("date_to", "").strip(),
        application=request.args.get("application", "").strip(),
        status=request.args.get("status", "").strip(),
        model=request.args.get("model", "").strip(),
        provider=request.args.get("provider", "").strip(),
        q=request.args.get("q", "").strip(),
    )


def create_analytics_app(
    db: ReadOnlyDB | None = None,
    jwt_secret: str | None = None,
) -> Flask:
    app = Flask(__name__)
    register_cors(app)

    ro_db = db or ReadOnlyDB()
    resolved_jwt_secret = resolve_jwt_secret(jwt_secret)
    schema_file = ROOT_DIR / "schema.sql"
    providers_yaml = ROOT_DIR / "providers.yaml"

    def active_db() -> ReadOnlyDB:
        return get_demo_ro_db(schema_file) if getattr(g, "is_demo", False) else ro_db

    @app.get("/health")
    def health():
        return jsonify({"status": "ok", "service": "analytics-api"})

    @app.get("/api/overview")
    @jwt_required(jwt_secret=resolved_jwt_secret)
    def overview():
        f = _extract_filters()
        cur = active_db()
        return jsonify({"data": get_overview_data(cur, f), "filter_options": get_filter_options(cur)})

    @app.get("/api/tickets")
    @jwt_required(jwt_secret=resolved_jwt_secret)
    def tickets():
        f = _extract_filters()
        cur = active_db()
        return jsonify({"data": get_tickets_data(cur, f), "filter_options": get_filter_options(cur)})

    @app.get("/api/tickets/<jira_key>")
    @jwt_required(jwt_secret=resolved_jwt_secret)
    def ticket_detail(jira_key: str):
        cur = active_db()
        detail = get_ticket_detail(cur, jira_key)
        if not detail:
            return jsonify({"error": "Ticket not found"}), 404
        return jsonify({"detail": detail})

    @app.get("/api/fixes")
    @jwt_required(jwt_secret=resolved_jwt_secret)
    def fixes():
        f = _extract_filters()
        cur = active_db()
        return jsonify({"data": get_fixes_data(cur, f), "filter_options": get_filter_options(cur)})

    @app.get("/api/fixes/<int:fix_id>")
    @jwt_required(jwt_secret=resolved_jwt_secret)
    def fix_detail(fix_id: int):
        cur = active_db()
        detail = get_fix_detail(cur, fix_id)
        if not detail:
            return jsonify({"error": "Fix not found"}), 404
        return jsonify({"detail": detail})

    @app.get("/api/llm")
    @jwt_required(jwt_secret=resolved_jwt_secret)
    def llm_usage():
        f = _extract_filters()
        cur = active_db()
        return jsonify({"data": get_llm_usage_data(cur, f), "filter_options": get_filter_options(cur)})

    @app.get("/api/limits")
    @jwt_required(jwt_secret=resolved_jwt_secret)
    def limits():
        f = _extract_filters()
        cur = active_db()
        return jsonify({"data": get_limits_data(cur, f, providers_yaml), "filter_options": get_filter_options(cur)})

    @app.get("/api/failures")
    @jwt_required(jwt_secret=resolved_jwt_secret)
    def failures():
        f = _extract_filters()
        cur = active_db()
        return jsonify({"data": get_failures_data(cur, f), "filter_options": get_filter_options(cur)})

    @app.get("/api/runs")
    @jwt_required(jwt_secret=resolved_jwt_secret)
    def runs():
        f = _extract_filters()
        cur = active_db()
        return jsonify({"data": get_runs_and_health_data(cur, f), "filter_options": get_filter_options(cur)})

    @app.get("/api/drilldown")
    @jwt_required(jwt_secret=resolved_jwt_secret)
    def drilldown():
        kind = request.args.get("kind", "tickets")
        by = request.args.get("by", "").strip()
        label = request.args.get("label", "").strip()
        series = request.args.get("series", "").strip()
        f = _extract_filters()
        cur = active_db()

        if kind == "tickets":
            if label and not f.status and by == "status":
                f.status = label
            elif label and not f.application and by == "app":
                f.application = label
            elif label and by == "day":
                f.date_from = label
                f.date_to = label
            rows = get_tickets_data(cur, f)["tickets"]
            if label and by == "severity":
                rows = [r for r in rows if str(r.get("severity") or "unknown") == label]
            return jsonify({"rows": rows[:25], "page_path": "/tickets"})
        if kind == "fixes":
            if label and not f.status and by == "status":
                f.status = label
            elif label and by == "day":
                f.date_from = label
                f.date_to = label
            rows = get_fixes_data(cur, f)["fixes"]
            if label and by == "review":
                rows = [r for r in rows if str(r.get("review_outcome") or "pending") == label]
            elif label and by == "loops":
                rows = [r for r in rows if f"{int(r.get('loops') or 1)} loop(s)" == label]
            return jsonify({"rows": rows[:25], "page_path": "/fixes"})
        if kind == "llm":
            if by == "model":
                if series and "/" in series:
                    prov, mod = series.split("/", 1)
                    f.provider = prov
                    f.model = mod
                elif label and "/" in label:
                    prov, mod = label.split("/", 1)
                    f.provider = prov
                    f.model = mod
                elif series or label:
                    f.model = series or label
            elif label and by == "provider":
                f.provider = label
            elif label and by == "day":
                f.date_from = label
                f.date_to = label
            rows = get_llm_usage_data(cur, f)["calls"]
            if label and by == "role":
                rows = [r for r in rows if str(r.get("role") or "") == label]
            return jsonify({"rows": rows[:25], "page_path": "/llm"})
        if kind == "limits":
            rows = get_limits_data(cur, f, providers_yaml)["rows"]
            if label and by == "hour":
                rows = [r for r in rows if str(r.get("window_start") or "").startswith(label)]
            return jsonify({"rows": rows[:25], "page_path": "/limits"})
        if kind == "failures":
            if label and by == "day":
                f.date_from = label
                f.date_to = label
            fdata = get_failures_data(cur, f)
            if by == "llm_error" and label and "/" in label:
                prov, mod = label.split("/", 1)
                calls = get_llm_usage_data(cur, f)["calls"]
                rows = [
                    c
                    for c in calls
                    if c.get("status") != "ok" and c.get("provider") == prov and c.get("model") == mod
                ]
                return jsonify({"rows": rows[:25], "page_path": "/failures"})
            rows = fdata["failed_runs"]
            if label and by == "reason":
                rows = [
                    r
                    for r in rows
                    if label.startswith(str(r.get("outcome") or "failed"))
                ]
            return jsonify({"rows": rows[:25], "page_path": "/failures"})
        if kind == "runs":
            rdata = get_runs_and_health_data(cur, f)
            if by == "step" and label:
                rows = [s for s in rdata["steps"] if str(s.get("name") or "") == label]
                return jsonify({"rows": rows[:25], "page_path": "/runs"})
            rows = rdata["runs"]
            if label and by == "run":
                rows = [r for r in rows if str(r.get("run_id") or "").startswith(label)]
            return jsonify({"rows": rows[:25], "page_path": "/runs"})
        return jsonify({"rows": [], "page_path": "/"})

    @app.get("/api/export/<dataset>.csv")
    @jwt_required(jwt_secret=resolved_jwt_secret)
    def export_csv(dataset: str):
        f = _extract_filters()
        cur = active_db()
        if dataset == "tickets":
            rows = get_tickets_data(cur, f)["tickets"]
        elif dataset == "fixes":
            rows = get_fixes_data(cur, f)["fixes"]
        elif dataset == "llm_calls":
            rows = get_llm_usage_data(cur, f)["calls"]
        elif dataset == "limits":
            rows = get_limits_data(cur, f, providers_yaml)["rows"]
        elif dataset == "failures":
            rows = get_failures_data(cur, f)["failed_tickets"]
        elif dataset == "runs":
            rows = get_runs_and_health_data(cur, f)["runs"]
        else:
            return jsonify({"error": "Unknown dataset"}), 404
        return Response(
            rows_to_csv(rows),
            mimetype="text/csv",
            headers={"Content-Disposition": f"attachment; filename={dataset}.csv"},
        )

    return app


app = create_analytics_app()
