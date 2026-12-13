"""Parameterised SQL queries and filter builders for all 9 dashboard pages."""

from __future__ import annotations

import csv
import io
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from statistics import median
from typing import Any

import yaml

from dashboard.db import ReadOnlyDB


@dataclass
class GlobalFilters:
    date_from: str = ""
    date_to: str = ""
    application: str = ""
    status: str = ""
    model: str = ""
    provider: str = ""
    q: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "date_from": self.date_from,
            "date_to": self.date_to,
            "application": self.application,
            "status": self.status,
            "model": self.model,
            "provider": self.provider,
            "q": self.q,
        }


def _build_ticket_where(f: GlobalFilters, alias: str = "t") -> tuple[str, list[Any]]:
    clauses: list[str] = ["1=1"]
    params: list[Any] = []
    if f.date_from:
        clauses.append(f"substr({alias}.received_at, 1, 10) >= ?")
        params.append(f.date_from)
    if f.date_to:
        clauses.append(f"substr({alias}.received_at, 1, 10) <= ?")
        params.append(f.date_to)
    if f.application:
        clauses.append(f"{alias}.application = ?")
        params.append(f.application)
    if f.status:
        clauses.append(f"{alias}.status = ?")
        params.append(f.status)
    if f.q:
        clauses.append(f"({alias}.jira_key LIKE ? OR {alias}.summary LIKE ?)")
        like = f"%{f.q}%"
        params.extend([like, like])
    return " AND ".join(clauses), params


def _build_llm_where(f: GlobalFilters, alias: str = "c") -> tuple[str, list[Any]]:
    clauses: list[str] = ["1=1"]
    params: list[Any] = []
    if f.date_from:
        clauses.append(f"substr({alias}.created_at, 1, 10) >= ?")
        params.append(f.date_from)
    if f.date_to:
        clauses.append(f"substr({alias}.created_at, 1, 10) <= ?")
        params.append(f.date_to)
    if f.model:
        clauses.append(f"{alias}.model = ?")
        params.append(f.model)
    if f.provider:
        clauses.append(f"{alias}.provider = ?")
        params.append(f.provider)
    return " AND ".join(clauses), params


def get_filter_options(db: ReadOnlyDB) -> dict[str, list[str]]:
    res = db.query_batch(
        [
            ("SELECT DISTINCT application FROM tickets", []),
            ("SELECT DISTINCT name FROM projects", []),
            ("SELECT DISTINCT status FROM tickets ORDER BY status", []),
            ("SELECT DISTINCT model FROM llm_calls ORDER BY model", []),
            ("SELECT DISTINCT provider FROM llm_calls ORDER BY provider", []),
        ]
    )
    ticket_apps = {r["application"] for r in res[0]} if len(res) > 0 else set()
    proj_apps = {r["name"] for r in res[1]} if len(res) > 1 else set()
    apps = sorted(ticket_apps | proj_apps)
    statuses = [r["status"] for r in res[2]] if len(res) > 2 else []
    models = [r["model"] for r in res[3]] if len(res) > 3 else []
    providers = [r["provider"] for r in res[4]] if len(res) > 4 else []
    return {"applications": apps, "statuses": statuses, "models": models, "providers": providers}


def get_projects_summary(db: ReadOnlyDB) -> list[dict[str, Any]]:
    try:
        res = db.query_batch(
            [
                ("SELECT * FROM projects ORDER BY name ASC", []),
                ("SELECT jira_key, application, status FROM tickets", []),
                ("SELECT ticket_key, pr_url, pr_state FROM fixes", []),
                ("SELECT run_id, ticket_key FROM runs WHERE ticket_key IS NOT NULL", []),
                ("SELECT run_id, input_tokens, output_tokens FROM llm_calls", []),
            ]
        )
    except Exception:
        return []

    projects, tickets, fixes, runs, calls = res[0], res[1], res[2], res[3], res[4]

    fix_by_key = {fx["ticket_key"]: fx for fx in fixes}
    run_to_key = {r["run_id"]: r["ticket_key"] for r in runs}
    tokens_by_key: dict[str, int] = {}
    for c in calls:
        tk = run_to_key.get(c["run_id"])
        if tk:
            tokens_by_key[tk] = tokens_by_key.get(tk, 0) + int(c["input_tokens"]) + int(c["output_tokens"])

    summary_list: list[dict[str, Any]] = []
    for p in projects:
        name = str(p["name"])
        p_tickets = [t for t in tickets if str(t["application"]).lower() == name.lower()]
        total = len(p_tickets)
        prs_opened = sum(
            1 for t in p_tickets if t["jira_key"] in fix_by_key and fix_by_key[t["jira_key"]].get("pr_url")
        )
        prs_merged = sum(
            1
            for t in p_tickets
            if t["jira_key"] in fix_by_key and fix_by_key[t["jira_key"]].get("pr_state") == "merged"
        )
        ok_cnt = sum(1 for t in p_tickets if t["status"] in {"pr_opened", "dry_run_fixed", "merged"})
        toks = sum(tokens_by_key.get(t["jira_key"], 0) for t in p_tickets)
        try:
            roles_cfg = json.loads(str(p.get("llm_roles_json") or "{}"))
        except Exception:
            roles_cfg = {}

        summary_list.append(
            {
                **p,
                "roles_cfg": roles_cfg,
                "tickets_count": total,
                "prs_opened": prs_opened,
                "prs_merged": prs_merged,
                "success_rate": round((ok_cnt / total) * 100, 1) if total else 0.0,
                "tokens_used": toks,
            }
        )
    return summary_list


def get_overview_data(db: ReadOnlyDB, f: GlobalFilters) -> dict[str, Any]:
    where, params = _build_ticket_where(f, "t")
    today_str = datetime.now(UTC).strftime("%Y-%m-%d")
    res = db.query_batch(
        [
            (f"SELECT * FROM tickets t WHERE {where} ORDER BY t.received_at DESC", params),
            ("SELECT * FROM fixes", []),
            (
                "SELECT COALESCE(SUM(input_tokens + output_tokens), 0) AS total "
                "FROM llm_calls WHERE substr(created_at, 1, 10) = ?",
                [today_str],
            ),
        ]
    )
    tickets, fixes, tok_rows = res[0], res[1], res[2]
    fix_by_key = {fx["ticket_key"]: fx for fx in fixes}

    received = len(tickets)
    valid_cnt = sum(1 for t in tickets if t.get("verdict") == "valid")
    valid_pct = round((valid_cnt / received) * 100, 1) if received else 0.0
    prs_opened = sum(1 for t in tickets if t["jira_key"] in fix_by_key and fix_by_key[t["jira_key"]].get("pr_url"))
    prs_merged = sum(
        1 for t in tickets if t["jira_key"] in fix_by_key and fix_by_key[t["jira_key"]].get("pr_state") == "merged"
    )
    success_cnt = sum(1 for t in tickets if t.get("status") in {"pr_opened", "dry_run_fixed", "merged"})
    success_rate = round((success_cnt / received) * 100, 1) if received else 0.0
    queue_size = sum(1 for t in tickets if t.get("status") in {"processing", "queued", "to_do"})
    tokens_today = int(tok_rows[0]["total"]) if tok_rows else 0

    durations_min: list[float] = []
    for t in tickets:
        if t.get("received_at") and t.get("finished_at") and t.get("status") in {"pr_opened", "dry_run_fixed"}:
            try:
                t0 = datetime.fromisoformat(t["received_at"].replace("Z", "+00:00"))
                t1 = datetime.fromisoformat(t["finished_at"].replace("Z", "+00:00"))
                durations_min.append(round((t1 - t0).total_seconds() / 60.0, 1))
            except ValueError:
                pass
    median_time_min = round(median(durations_min), 1) if durations_min else 0.0

    outcomes_map: dict[str, int] = {}
    per_day_map: dict[str, int] = {}
    for t in tickets:
        st = str(t.get("status") or "unknown")
        outcomes_map[st] = outcomes_map.get(st, 0) + 1
        day = str(t.get("received_at") or "")[:10]
        if day:
            per_day_map[day] = per_day_map.get(day, 0) + 1

    days_sorted = sorted(per_day_map.keys())
    return {
        "kpis": {
            "received": received,
            "valid_pct": valid_pct,
            "prs_opened": prs_opened,
            "prs_merged": prs_merged,
            "success_rate": success_rate,
            "tokens_today": tokens_today,
            "median_time_min": median_time_min,
            "queue_size": queue_size,
        },
        "outcomes": {"labels": list(outcomes_map.keys()), "values": list(outcomes_map.values())},
        "per_day": {"labels": days_sorted, "values": [per_day_map[d] for d in days_sorted]},
    }


def get_tickets_data(db: ReadOnlyDB, f: GlobalFilters) -> dict[str, Any]:
    where, params = _build_ticket_where(f, "t")
    res = db.query_batch(
        [
            (f"SELECT * FROM tickets t WHERE {where} ORDER BY t.received_at DESC", params),
            ("SELECT DISTINCT run_id, name, status FROM steps", []),
            ("SELECT run_id, ticket_key FROM runs WHERE ticket_key IS NOT NULL", []),
        ]
    )
    rows, steps_rows, runs_rows = res[0], res[1], res[2]
    run_to_ticket = {r["run_id"]: r["ticket_key"] for r in runs_rows}
    step_map: dict[str, set[str]] = {}
    for s in steps_rows:
        tk = run_to_ticket.get(s["run_id"])
        if tk and s["status"] == "ok":
            step_map.setdefault(tk, set()).add(s["name"])

    received = len(rows)
    valid = sum(1 for r in rows if r.get("verdict") == "valid")
    planned = sum(1 for r in rows if "plan" in step_map.get(r["jira_key"], set()))
    coded = sum(1 for r in rows if any(n.startswith("code_loop_") for n in step_map.get(r["jira_key"], set())))
    tested = sum(1 for r in rows if any(n.startswith("test_loop_") for n in step_map.get(r["jira_key"], set())))
    pr_cnt = sum(1 for r in rows if r.get("status") in {"pr_opened", "merged"})

    status_counts: dict[str, int] = {}
    app_counts: dict[str, int] = {}
    for r in rows:
        st = str(r.get("status") or "unknown")
        ap = str(r.get("application") or "unknown")
        status_counts[st] = status_counts.get(st, 0) + 1
        app_counts[ap] = app_counts.get(ap, 0) + 1

    return {
        "tickets": rows,
        "funnel": {
            "labels": ["Received", "Valid", "Planned", "Coded", "Tested", "PR Opened"],
            "values": [received, valid, planned, coded, tested, pr_cnt],
        },
        "status_pie": {"labels": list(status_counts.keys()), "values": list(status_counts.values())},
        "by_app": {"labels": list(app_counts.keys()), "values": list(app_counts.values())},
    }


def get_ticket_detail(db: ReadOnlyDB, jira_key: str) -> dict[str, Any] | None:
    rows = db.query("SELECT * FROM tickets WHERE jira_key = ?", [jira_key])
    if not rows:
        return None
    ticket = rows[0]
    runs = db.query("SELECT * FROM runs WHERE ticket_key = ? ORDER BY started_at DESC", [jira_key])
    run_ids = [r["run_id"] for r in runs]
    steps: list[dict[str, Any]] = []
    calls: list[dict[str, Any]] = []
    if run_ids:
        placeholders = ",".join("?" for _ in run_ids)
        steps = db.query(f"SELECT * FROM steps WHERE run_id IN ({placeholders}) ORDER BY id ASC", run_ids)
        calls = db.query(f"SELECT * FROM llm_calls WHERE run_id IN ({placeholders}) ORDER BY id ASC", run_ids)
    fixes = db.query("SELECT * FROM fixes WHERE ticket_key = ? ORDER BY id DESC", [jira_key])
    events = db.query("SELECT * FROM events WHERE ticket_key = ? ORDER BY created_at DESC", [jira_key])

    role_tokens: dict[str, int] = {}
    for c in calls:
        role = str(c["role"])
        role_tokens[role] = role_tokens.get(role, 0) + int(c["input_tokens"]) + int(c["output_tokens"])

    step_by_name: dict[str, dict[str, Any]] = {str(s["name"]): s for s in steps}

    def _stage_state(names: list[str]) -> tuple[str, int | None]:
        matched = [step_by_name[n] for n in names if n in step_by_name]
        if not matched:
            return "pending", None
        last = matched[-1]
        return ("done" if last["status"] == "ok" else "failed"), int(last.get("duration_ms") or 0)

    pr_done = any(fx.get("pr_url") for fx in fixes) or ticket.get("status") in {"pr_opened", "merged"}
    pipeline_defs = [
        ("Ticket Received", "done" if ticket.get("received_at") else "pending", None),
        ("Jira Poll", *_stage_state(["poll_jira"])),
        ("OCR / Intake", *_stage_state(["ocr"])),
        ("Analyze", *_stage_state(["analyze"])),
        ("Clone Repo", *_stage_state(["clone"])),
        ("Select Files", *_stage_state(["select_files"])),
        ("Plan", *_stage_state(["plan"])),
        ("Code", *_stage_state(["code_loop_1", "code_loop_2"])),
        ("Test", *_stage_state(["test_loop_1", "test_loop_2"])),
        ("Review", *_stage_state(["review_loop_1", "review_loop_2"])),
        (
            "PR Created",
            "done" if pr_done else ("done" if ticket.get("status") == "dry_run_fixed" else "pending"),
            step_by_name.get("open_pr", {}).get("duration_ms"),
        ),
    ]
    pipeline_stages = [
        {"label": lbl, "status": st, "duration_ms": dur} for lbl, st, dur in pipeline_defs
    ]

    return {
        "ticket": ticket,
        "runs": runs,
        "steps": steps,
        "calls": calls,
        "fixes": fixes,
        "events": events,
        "role_tokens": {"labels": list(role_tokens.keys()), "values": list(role_tokens.values())},
        "pipeline_stages": pipeline_stages,
    }


def get_fixes_data(db: ReadOnlyDB, f: GlobalFilters) -> dict[str, Any]:
    clauses = ["1=1"]
    params: list[Any] = []
    if f.application:
        clauses.append("t.application = ?")
        params.append(f.application)
    if f.status:
        clauses.append("fx.pr_state = ?")
        params.append(f.status)
    if f.date_from:
        clauses.append("substr(t.received_at, 1, 10) >= ?")
        params.append(f.date_from)
    if f.date_to:
        clauses.append("substr(t.received_at, 1, 10) <= ?")
        params.append(f.date_to)

    where = " AND ".join(clauses)
    fixes = db.query(
        f"""
        SELECT fx.*, t.application, t.summary, t.received_at
        FROM fixes fx
        LEFT JOIN tickets t ON t.jira_key = fx.ticket_key
        WHERE {where}
        ORDER BY fx.id DESC
        """,
        params,
    )

    state_counts: dict[str, int] = {}
    review_counts: dict[str, int] = {}
    merge_by_day: dict[str, list[int]] = {}
    hist_buckets = {"1-10": 0, "11-50": 0, "51-150": 0, "150+": 0}

    for fx in fixes:
        st = str(fx.get("pr_state") or "unknown")
        rv = str(fx.get("review_outcome") or "pending")
        state_counts[st] = state_counts.get(st, 0) + 1
        review_counts[rv] = review_counts.get(rv, 0) + 1

        day = str(fx.get("received_at") or "")[:10]
        if day:
            merge_by_day.setdefault(day, []).append(1 if st == "merged" else 0)

        changed = int(fx.get("lines_added") or 0) + int(fx.get("lines_removed") or 0)
        if changed <= 10:
            hist_buckets["1-10"] += 1
        elif changed <= 50:
            hist_buckets["11-50"] += 1
        elif changed <= 150:
            hist_buckets["51-150"] += 1
        else:
            hist_buckets["150+"] += 1

    days_sorted = sorted(merge_by_day.keys())
    merge_rates = [round(sum(merge_by_day[d]) / len(merge_by_day[d]) * 100, 1) for d in days_sorted]

    return {
        "fixes": fixes,
        "status_pie": {"labels": list(state_counts.keys()), "values": list(state_counts.values())},
        "merge_trend": {"labels": days_sorted, "values": merge_rates},
        "lines_hist": {"labels": list(hist_buckets.keys()), "values": list(hist_buckets.values())},
        "review_bar": {"labels": list(review_counts.keys()), "values": list(review_counts.values())},
    }


def get_fix_detail(db: ReadOnlyDB, fix_id: int) -> dict[str, Any] | None:
    rows = db.query(
        """
        SELECT fx.*, t.application, t.summary, t.severity
        FROM fixes fx
        LEFT JOIN tickets t ON t.jira_key = fx.ticket_key
        WHERE fx.id = ?
        """,
        [fix_id],
    )
    if not rows:
        return None
    fix = rows[0]
    runs = db.query("SELECT * FROM runs WHERE ticket_key = ? ORDER BY started_at DESC", [fix["ticket_key"]])
    steps: list[dict[str, Any]] = []
    if runs:
        steps = db.query("SELECT * FROM steps WHERE run_id = ? ORDER BY id ASC", [runs[0]["run_id"]])
    return {"fix": fix, "runs": runs, "steps": steps}


def get_llm_usage_data(db: ReadOnlyDB, f: GlobalFilters) -> dict[str, Any]:
    where, params = _build_llm_where(f, "c")
    if f.application:
        calls = db.query(
            f"SELECT c.* FROM llm_calls c "
            f"JOIN runs r ON r.run_id = c.run_id "
            f"JOIN tickets t ON t.jira_key = r.ticket_key "
            f"WHERE ({where}) AND t.application = ? ORDER BY c.created_at DESC",
            [*params, f.application],
        )
    else:
        calls = db.query(f"SELECT * FROM llm_calls c WHERE {where} ORDER BY c.created_at DESC", params)

    by_day_model: dict[str, dict[str, int]] = {}
    by_role: dict[str, int] = {}
    latency_by_day: dict[str, list[int]] = {}
    all_models: set[str] = set()
    err_cnt = 0
    fb_cnt = 0
    total_tokens = 0

    for c in calls:
        day = str(c["created_at"])[:10]
        model = str(c["model"])
        role = str(c["role"])
        toks = int(c["input_tokens"]) + int(c["output_tokens"])
        total_tokens += toks
        all_models.add(model)
        by_day_model.setdefault(day, {})
        by_day_model[day][model] = by_day_model[day].get(model, 0) + toks
        by_role[role] = by_role.get(role, 0) + toks
        latency_by_day.setdefault(day, []).append(int(c["latency_ms"]))
        if c["status"] != "ok":
            err_cnt += 1
        if c["was_fallback"]:
            fb_cnt += 1

    days_sorted = sorted(by_day_model.keys())
    models_sorted = sorted(all_models)
    stacked_datasets = [
        {"label": m, "data": [by_day_model[d].get(m, 0) for d in days_sorted]} for m in models_sorted
    ]
    avg_lat = [
        round(sum(latency_by_day[d]) / len(latency_by_day[d]), 1) for d in days_sorted
    ]

    total_calls = len(calls)
    ticket_cnt_rows = db.query("SELECT COUNT(*) AS cnt FROM tickets")
    fix_cnt_rows = db.query(
        "SELECT COUNT(*) AS cnt FROM tickets WHERE status IN ('pr_opened', 'dry_run_fixed', 'merged')"
    )
    ticket_cnt = int(ticket_cnt_rows[0]["cnt"]) if ticket_cnt_rows else 0
    fix_cnt = int(fix_cnt_rows[0]["cnt"]) if fix_cnt_rows else 0

    return {
        "calls": calls[:200],
        "stacked": {"labels": days_sorted, "datasets": stacked_datasets},
        "by_role": {"labels": list(by_role.keys()), "values": list(by_role.values())},
        "latency": {"labels": days_sorted, "values": avg_lat},
        "metrics": {
            "total_calls": total_calls,
            "total_tokens": total_tokens,
            "error_rate": round((err_cnt / total_calls) * 100, 1) if total_calls else 0.0,
            "fallback_rate": round((fb_cnt / total_calls) * 100, 1) if total_calls else 0.0,
            "tokens_per_ticket": round(total_tokens / ticket_cnt, 0) if ticket_cnt else 0,
            "tokens_per_fix": round(total_tokens / fix_cnt, 0) if fix_cnt else 0,
        },
    }


def get_limits_data(
    db: ReadOnlyDB, f: GlobalFilters, providers_yaml_path: Path | str = "providers.yaml"
) -> dict[str, Any]:
    clauses = ["1=1"]
    params: list[Any] = []
    if f.provider:
        clauses.append("provider = ?")
        params.append(f.provider)
    if f.model:
        clauses.append("model = ?")
        params.append(f.model)
    where = " AND ".join(clauses)
    rows = db.query(f"SELECT * FROM limit_usage WHERE {where} ORDER BY window_start DESC LIMIT 500", params)

    specs: dict[tuple[str, str], dict[str, int]] = {}
    pfile = Path(providers_yaml_path)
    if pfile.exists():
        raw = yaml.safe_load(pfile.read_text(encoding="utf-8")) or {}
        for pname, pdata in (raw.get("providers") or {}).items():
            for mname, mdata in (pdata.get("models") or {}).items():
                specs[(pname, mname)] = {
                    "rpm": int(mdata.get("rpm", 30)),
                    "tpm": int(mdata.get("tpm", 8000)),
                    "tpd": int(mdata.get("tpd", 200000)),
                }

    usage_agg: dict[tuple[str, str], dict[str, int]] = {}
    hit_heatmap: dict[str, int] = {}
    for r in rows:
        key = (str(r["provider"]), str(r["model"]))
        agg = usage_agg.setdefault(key, {"requests": 0, "tokens": 0, "hits": 0})
        agg["requests"] += int(r["requests"])
        agg["tokens"] += int(r["tokens"])
        agg["hits"] += int(r["hit_limit"])
        if r["hit_limit"]:
            hour_bucket = str(r["window_start"])[:13]
            hit_heatmap[hour_bucket] = hit_heatmap.get(hour_bucket, 0) + 1

    gauges: list[dict[str, Any]] = []
    for (prov, mod), agg in sorted(usage_agg.items()):
        spec = specs.get((prov, mod), {"rpm": 30, "tpm": 8000, "tpd": 200000})
        tpd_pct = min(100.0, round((agg["tokens"] / max(1, spec["tpd"])) * 100, 1))
        gauges.append(
            {
                "provider": prov,
                "model": mod,
                "requests": agg["requests"],
                "tokens": agg["tokens"],
                "tpd_limit": spec["tpd"],
                "tpd_pct": tpd_pct,
                "hits": agg["hits"],
            }
        )

    hours_sorted = sorted(hit_heatmap.keys())
    return {
        "gauges": gauges,
        "rows": rows[:100],
        "heatmap": {"labels": hours_sorted, "values": [hit_heatmap[h] for h in hours_sorted]},
    }


def get_failures_data(db: ReadOnlyDB, f: GlobalFilters) -> dict[str, Any]:
    where, params = _build_ticket_where(f, "t")
    failed_tickets = db.query(
        f"SELECT * FROM tickets t WHERE ({where}) "
        "AND t.status IN ('failed', 'invalid', 'fix_failed') ORDER BY t.received_at DESC",
        params,
    )
    failed_runs = db.query(
        "SELECT r.*, s.name AS step_name, s.error_summary FROM runs r "
        "LEFT JOIN steps s ON s.run_id = r.run_id AND s.status = 'fail' "
        "WHERE r.outcome IN ('failed', 'fix_failed', 'invalid_ticket', 'unknown_app') "
        "ORDER BY r.started_at DESC LIMIT 100"
    )

    reason_counts: dict[str, int] = {}
    over_time: dict[str, int] = {}
    for t in failed_tickets:
        verdict = str(t.get("verdict") or t.get("status") or "error")
        reason_counts[verdict] = reason_counts.get(verdict, 0) + 1
        day = str(t.get("received_at") or "")[:10]
        if day:
            over_time[day] = over_time.get(day, 0) + 1

    days_sorted = sorted(over_time.keys())
    return {
        "failed_tickets": failed_tickets,
        "failed_runs": failed_runs,
        "reasons": {"labels": list(reason_counts.keys()), "values": list(reason_counts.values())},
        "over_time": {"labels": days_sorted, "values": [over_time[d] for d in days_sorted]},
    }


def get_runs_and_health_data(db: ReadOnlyDB) -> dict[str, Any]:
    runs = db.query("SELECT * FROM runs ORDER BY started_at DESC LIMIT 100")
    steps = db.query("SELECT * FROM steps ORDER BY id DESC LIMIT 200")
    health_events = db.query(
        "SELECT * FROM events WHERE type = 'healthcheck' ORDER BY created_at DESC LIMIT 40"
    )

    durations: list[float] = []
    labels: list[str] = []
    for r in reversed(runs):
        if r.get("started_at") and r.get("ended_at"):
            try:
                t0 = datetime.fromisoformat(r["started_at"].replace("Z", "+00:00"))
                t1 = datetime.fromisoformat(r["ended_at"].replace("Z", "+00:00"))
                durations.append(round((t1 - t0).total_seconds(), 1))
                labels.append(str(r["run_id"])[:8])
            except ValueError:
                pass

    return {
        "runs": runs,
        "steps": steps,
        "health_events": health_events,
        "duration_chart": {"labels": labels, "values": durations, "cap_seconds": 1500},
    }


def rows_to_csv(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return ""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()
