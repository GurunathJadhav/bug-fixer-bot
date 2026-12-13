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
            1
            for t in p_tickets
            if t["jira_key"] in fix_by_key
            and fix_by_key[t["jira_key"]].get("pr_url")
            and fix_by_key[t["jira_key"]].get("pr_state") in {"open", "draft"}
        )
        prs_merged = sum(
            1
            for t in p_tickets
            if t["jira_key"] in fix_by_key and fix_by_key[t["jira_key"]].get("pr_state") == "merged"
        )
        ok_cnt = sum(
            1
            for t in p_tickets
            if t["status"] in {"pr_opened", "dry_run_fixed", "merged"}
            or fix_by_key.get(t["jira_key"], {}).get("pr_state") == "merged"
        )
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
    llm_where, llm_params = _build_llm_where(f, "c")
    if f.application:
        tok_sql = (
            f"SELECT COALESCE(SUM(c.input_tokens + c.output_tokens), 0) AS total "
            f"FROM llm_calls c JOIN runs r ON r.run_id = c.run_id "
            f"JOIN tickets t ON t.jira_key = r.ticket_key "
            f"WHERE ({llm_where}) AND substr(c.created_at, 1, 10) = ? AND t.application = ?"
        )
        tok_params = [*llm_params, today_str, f.application]
        prov_sql = (
            f"SELECT c.provider, SUM(c.input_tokens + c.output_tokens) AS total "
            f"FROM llm_calls c JOIN runs r ON r.run_id = c.run_id "
            f"JOIN tickets t ON t.jira_key = r.ticket_key "
            f"WHERE ({llm_where}) AND t.application = ? GROUP BY c.provider ORDER BY total DESC"
        )
        prov_params = [*llm_params, f.application]
    else:
        tok_sql = (
            f"SELECT COALESCE(SUM(c.input_tokens + c.output_tokens), 0) AS total "
            f"FROM llm_calls c WHERE ({llm_where}) AND substr(c.created_at, 1, 10) = ?"
        )
        tok_params = [*llm_params, today_str]
        prov_sql = (
            f"SELECT c.provider, SUM(c.input_tokens + c.output_tokens) AS total "
            f"FROM llm_calls c WHERE ({llm_where}) GROUP BY c.provider ORDER BY total DESC"
        )
        prov_params = list(llm_params)

    res = db.query_batch(
        [
            (f"SELECT * FROM tickets t WHERE {where} ORDER BY t.received_at DESC", params),
            ("SELECT * FROM fixes", []),
            (tok_sql, tok_params),
            (prov_sql, prov_params),
        ]
    )
    tickets, fixes, tok_rows, prov_rows = res[0], res[1], res[2], res[3]
    fix_by_key = {fx["ticket_key"]: fx for fx in fixes}

    received = len(tickets)
    valid_cnt = sum(1 for t in tickets if t.get("verdict") == "valid")
    valid_pct = round((valid_cnt / received) * 100, 1) if received else 0.0
    prs_opened = sum(
        1
        for t in tickets
        if t["jira_key"] in fix_by_key
        and fix_by_key[t["jira_key"]].get("pr_url")
        and fix_by_key[t["jira_key"]].get("pr_state") in {"open", "draft"}
    )
    prs_merged = sum(
        1 for t in tickets if t["jira_key"] in fix_by_key and fix_by_key[t["jira_key"]].get("pr_state") == "merged"
    )
    success_cnt = sum(
        1
        for t in tickets
        if t.get("status") in {"pr_opened", "dry_run_fixed", "merged"}
        or fix_by_key.get(t["jira_key"], {}).get("pr_state") == "merged"
    )
    success_rate = round((success_cnt / received) * 100, 1) if received else 0.0
    queue_size = sum(1 for t in tickets if t.get("status") in {"processing", "queued", "to_do"})
    tokens_today = int(tok_rows[0]["total"]) if tok_rows else 0

    durations_min: list[float] = []
    for t in tickets:
        eff_st = (
            "merged"
            if fix_by_key.get(t["jira_key"], {}).get("pr_state") == "merged"
            else t.get("status")
        )
        if t.get("received_at") and t.get("finished_at") and eff_st in {"pr_opened", "dry_run_fixed", "merged"}:
            try:
                t0 = datetime.fromisoformat(t["received_at"].replace("Z", "+00:00"))
                t1 = datetime.fromisoformat(t["finished_at"].replace("Z", "+00:00"))
                durations_min.append(round((t1 - t0).total_seconds() / 60.0, 1))
            except ValueError:
                pass
    median_time_min = round(median(durations_min), 1) if durations_min else 0.0

    outcomes_map: dict[str, int] = {}
    per_day_map: dict[str, int] = {}
    severity_map: dict[str, int] = {}
    for t in tickets:
        fx_state = fix_by_key.get(t["jira_key"], {}).get("pr_state")
        st = "merged" if fx_state == "merged" else str(t.get("status") or "unknown")
        outcomes_map[st] = outcomes_map.get(st, 0) + 1
        sev = str(t.get("severity") or "unknown")
        severity_map[sev] = severity_map.get(sev, 0) + 1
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
        "severity": {"labels": list(severity_map.keys()), "values": list(severity_map.values())},
        "by_provider": {
            "labels": [str(r["provider"]) for r in prov_rows],
            "values": [int(r["total"] or 0) for r in prov_rows],
        },
    }


def get_tickets_data(db: ReadOnlyDB, f: GlobalFilters) -> dict[str, Any]:
    # Filter effective status (including fixes.pr_state == 'merged') in Python for pr_opened/merged
    eff_filter_status = f.status if f.status in {"merged", "pr_opened"} else ""
    sql_filters = GlobalFilters(
        date_from=f.date_from,
        date_to=f.date_to,
        application=f.application,
        status="" if eff_filter_status else f.status,
        model=f.model,
        provider=f.provider,
        q=f.q,
    )
    where, params = _build_ticket_where(sql_filters, "t")
    res = db.query_batch(
        [
            (f"SELECT * FROM tickets t WHERE {where} ORDER BY t.received_at DESC", params),
            ("SELECT DISTINCT run_id, name, status FROM steps", []),
            ("SELECT run_id, ticket_key FROM runs WHERE ticket_key IS NOT NULL", []),
            ("SELECT ticket_key, pr_state FROM fixes", []),
        ]
    )
    rows, steps_rows, runs_rows, fix_rows = res[0], res[1], res[2], res[3]
    fix_state_map = {fx["ticket_key"]: fx.get("pr_state") for fx in fix_rows}
    for r in rows:
        if fix_state_map.get(r["jira_key"]) == "merged":
            r["status"] = "merged"
    if eff_filter_status:
        rows = [r for r in rows if str(r.get("status") or "") == eff_filter_status]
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
    pr_cnt = sum(
        1
        for r in rows
        if r.get("status") in {"pr_opened", "merged"} or fix_state_map.get(r["jira_key"]) == "merged"
    )

    status_counts: dict[str, int] = {}
    app_counts: dict[str, int] = {}
    sev_counts: dict[str, int] = {}
    for r in rows:
        fx_st = fix_state_map.get(r["jira_key"])
        if fx_st == "merged":
            r["status"] = "merged"
        st = str(r.get("status") or "unknown")
        ap = str(r.get("application") or "unknown")
        sv = str(r.get("severity") or "unknown")
        status_counts[st] = status_counts.get(st, 0) + 1
        app_counts[ap] = app_counts.get(ap, 0) + 1
        sev_counts[sv] = sev_counts.get(sv, 0) + 1

    return {
        "tickets": rows,
        "funnel": {
            "labels": ["Received", "Valid", "Planned", "Coded", "Tested", "PR Opened"],
            "values": [received, valid, planned, coded, tested, pr_cnt],
        },
        "status_pie": {"labels": list(status_counts.keys()), "values": list(status_counts.values())},
        "by_app": {"labels": list(app_counts.keys()), "values": list(app_counts.values())},
        "by_severity": {"labels": list(sev_counts.keys()), "values": list(sev_counts.values())},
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
    loops_counts: dict[str, int] = {}
    merge_by_day: dict[str, list[int]] = {}
    hist_buckets = {"1-10": 0, "11-50": 0, "51-150": 0, "150+": 0}

    for fx in fixes:
        st = str(fx.get("pr_state") or "unknown")
        rv = str(fx.get("review_outcome") or "pending")
        lp = f"{int(fx.get('loops') or 1)} loop(s)"
        state_counts[st] = state_counts.get(st, 0) + 1
        review_counts[rv] = review_counts.get(rv, 0) + 1
        loops_counts[lp] = loops_counts.get(lp, 0) + 1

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
        "loops_bar": {
            "labels": sorted(loops_counts.keys()),
            "values": [loops_counts[k] for k in sorted(loops_counts.keys())],
        },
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
    io_by_model: dict[str, dict[str, int]] = {}
    status_by_model: dict[str, dict[str, int]] = {}
    all_models: set[str] = set()
    err_cnt = 0
    fb_cnt = 0
    total_tokens = 0

    for c in calls:
        day = str(c["created_at"])[:10]
        prov = str(c["provider"])
        model = str(c["model"])
        role = str(c["role"])
        in_tok = int(c["input_tokens"])
        out_tok = int(c["output_tokens"])
        toks = in_tok + out_tok
        total_tokens += toks
        all_models.add(model)
        by_day_model.setdefault(day, {})
        by_day_model[day][model] = by_day_model[day].get(model, 0) + toks
        by_role[role] = by_role.get(role, 0) + toks
        latency_by_day.setdefault(day, []).append(int(c["latency_ms"]))
        io_entry = io_by_model.setdefault(model, {"in": 0, "out": 0})
        io_entry["in"] += in_tok
        io_entry["out"] += out_tok
        pm_key = f"{prov}/{model}"
        st_entry = status_by_model.setdefault(pm_key, {"ok": 0, "error": 0})
        if c["status"] == "ok":
            st_entry["ok"] += 1
        else:
            st_entry["error"] += 1
            err_cnt += 1
        if c["was_fallback"]:
            fb_cnt += 1

    days_sorted = sorted(by_day_model.keys())
    models_sorted = sorted(all_models)
    pm_sorted = sorted(status_by_model.keys())
    stacked_datasets = [
        {"label": m, "data": [by_day_model[d].get(m, 0) for d in days_sorted]} for m in models_sorted
    ]
    avg_lat = [
        round(sum(latency_by_day[d]) / len(latency_by_day[d]), 1) for d in days_sorted
    ]

    total_calls = len(calls)
    t_where, t_params = _build_ticket_where(f, "t")
    ticket_cnt_rows = db.query(f"SELECT COUNT(*) AS cnt FROM tickets t WHERE {t_where}", t_params)
    fix_cnt_rows = db.query(
        f"SELECT COUNT(*) AS cnt FROM tickets t "
        f"WHERE ({t_where}) AND t.status IN ('pr_opened', 'dry_run_fixed', 'merged')",
        t_params,
    )
    ticket_cnt = int(ticket_cnt_rows[0]["cnt"]) if ticket_cnt_rows else 0
    fix_cnt = int(fix_cnt_rows[0]["cnt"]) if fix_cnt_rows else 0

    return {
        "calls": calls[:200],
        "stacked": {"labels": days_sorted, "datasets": stacked_datasets},
        "by_role": {"labels": list(by_role.keys()), "values": list(by_role.values())},
        "latency": {"labels": days_sorted, "values": avg_lat},
        "io_by_model": {
            "labels": models_sorted,
            "input_values": [io_by_model[m]["in"] for m in models_sorted],
            "output_values": [io_by_model[m]["out"] for m in models_sorted],
        },
        "calls_by_model": {
            "labels": pm_sorted,
            "ok_values": [status_by_model[pm]["ok"] for pm in pm_sorted],
            "error_values": [status_by_model[pm]["error"] for pm in pm_sorted],
        },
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
    if f.date_from:
        clauses.append("substr(window_start, 1, 10) >= ?")
        params.append(f.date_from)
    if f.date_to:
        clauses.append("substr(window_start, 1, 10) <= ?")
        params.append(f.date_to)
    where = " AND ".join(clauses)

    llm_where, llm_params = _build_llm_where(f, "c")
    res = db.query_batch(
        [
            (f"SELECT * FROM limit_usage WHERE {where} ORDER BY window_start DESC LIMIT 500", params),
            (
                f"SELECT provider, model, COUNT(*) AS err_cnt FROM llm_calls c "
                f"WHERE ({llm_where}) AND c.status != 'ok' GROUP BY provider, model",
                llm_params,
            ),
        ]
    )
    rows, err_rows = res[0], res[1]
    err_map = {(str(r["provider"]), str(r["model"])): int(r["err_cnt"]) for r in err_rows}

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

    # For TPD %, measure today (UTC) unless user explicitly filtered a date range
    today_str = datetime.now(UTC).strftime("%Y-%m-%d")
    use_day_filter = not (f.date_from or f.date_to)

    usage_agg: dict[tuple[str, str], dict[str, int]] = {}
    for (pname, mname) in specs:
        if f.provider and pname != f.provider:
            continue
        if f.model and mname != f.model:
            continue
        usage_agg[(pname, mname)] = {"requests": 0, "tokens": 0, "daily_tokens": 0, "hits": 0}

    hit_heatmap: dict[str, int] = {}
    req_heatmap: dict[str, int] = {}
    for r in rows:
        key = (str(r["provider"]), str(r["model"]))
        agg = usage_agg.setdefault(key, {"requests": 0, "tokens": 0, "daily_tokens": 0, "hits": 0})
        agg["requests"] += int(r["requests"])
        agg["tokens"] += int(r["tokens"])
        if not use_day_filter or str(r["window_start"])[:10] == today_str:
            agg["daily_tokens"] += int(r["tokens"])
        agg["hits"] += int(r["hit_limit"])
        hour_bucket = str(r["window_start"])[:13]
        if hour_bucket:
            req_heatmap[hour_bucket] = req_heatmap.get(hour_bucket, 0) + int(r["requests"])
            if r["hit_limit"]:
                hit_heatmap[hour_bucket] = hit_heatmap.get(hour_bucket, 0) + 1

    gauges: list[dict[str, Any]] = []
    for (prov, mod), agg in sorted(usage_agg.items()):
        spec = specs.get((prov, mod), {"rpm": 30, "tpm": 8000, "tpd": 200000})
        tpd_tokens = agg["daily_tokens"] if use_day_filter else agg["tokens"]
        tpd_pct = min(100.0, round((tpd_tokens / max(1, spec["tpd"])) * 100, 1))
        gauges.append(
            {
                "provider": prov,
                "model": mod,
                "requests": agg["requests"],
                "tokens": tpd_tokens,
                "total_tokens": agg["tokens"],
                "tpd_limit": spec["tpd"],
                "tpd_pct": tpd_pct,
                "hits": agg["hits"],
                "errors": err_map.get((prov, mod), 0),
            }
        )

    hours_sorted = sorted(set(req_heatmap.keys()) | set(hit_heatmap.keys()))
    return {
        "gauges": gauges,
        "rows": rows[:100],
        "heatmap": {
            "labels": hours_sorted,
            "values": [hit_heatmap.get(h, 0) for h in hours_sorted],
            "req_values": [req_heatmap.get(h, 0) for h in hours_sorted],
        },
    }


def get_failures_data(db: ReadOnlyDB, f: GlobalFilters) -> dict[str, Any]:
    where, params = _build_ticket_where(f, "t")
    run_clauses = ["r.outcome IN ('failed', 'fix_failed', 'invalid_ticket', 'unknown_app')"]
    run_params: list[Any] = []
    if f.application:
        run_clauses.append("t.application = ?")
        run_params.append(f.application)
    if f.date_from:
        run_clauses.append("substr(r.started_at, 1, 10) >= ?")
        run_params.append(f.date_from)
    if f.date_to:
        run_clauses.append("substr(r.started_at, 1, 10) <= ?")
        run_params.append(f.date_to)
    run_where = " AND ".join(run_clauses)

    llm_where, llm_params = _build_llm_where(f, "c")

    res = db.query_batch(
        [
            (
                f"SELECT * FROM tickets t WHERE ({where}) "
                "AND t.status IN ('failed', 'invalid', 'fix_failed') ORDER BY t.received_at DESC",
                params,
            ),
            (
                f"SELECT r.*, t.application, s.name AS step_name, s.error_summary FROM runs r "
                f"LEFT JOIN tickets t ON t.jira_key = r.ticket_key "
                f"LEFT JOIN steps s ON s.run_id = r.run_id AND s.status = 'fail' "
                f"WHERE {run_where} ORDER BY r.started_at DESC LIMIT 100",
                run_params,
            ),
            (
                f"SELECT c.provider, c.model, COUNT(*) AS cnt FROM llm_calls c "
                f"WHERE ({llm_where}) AND c.status != 'ok' GROUP BY c.provider, c.model ORDER BY cnt DESC",
                llm_params,
            ),
        ]
    )
    failed_tickets, failed_runs, llm_err_rows = res[0], res[1], res[2]

    reason_counts: dict[str, int] = {}
    over_time: dict[str, int] = {}
    if failed_runs:
        for r in failed_runs:
            step = str(r.get("step_name") or "").strip()
            lbl = f"{r.get('outcome') or 'failed'}" + (f" ({step})" if step else "")
            reason_counts[lbl] = reason_counts.get(lbl, 0) + 1
            day = str(r.get("started_at") or "")[:10]
            if day:
                over_time[day] = over_time.get(day, 0) + 1
    else:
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
        "llm_errors": {
            "labels": [f"{r['provider']}/{r['model']}" for r in llm_err_rows],
            "values": [int(r["cnt"]) for r in llm_err_rows],
        },
    }


def get_runs_and_health_data(db: ReadOnlyDB, f: GlobalFilters | None = None) -> dict[str, Any]:
    f = f or GlobalFilters()
    run_clauses = ["1=1"]
    run_params: list[Any] = []
    if f.application:
        run_clauses.append("t.application = ?")
        run_params.append(f.application)
    if f.date_from:
        run_clauses.append("substr(r.started_at, 1, 10) >= ?")
        run_params.append(f.date_from)
    if f.date_to:
        run_clauses.append("substr(r.started_at, 1, 10) <= ?")
        run_params.append(f.date_to)
    run_where = " AND ".join(run_clauses)

    res = db.query_batch(
        [
            (
                f"SELECT r.*, t.application FROM runs r "
                f"LEFT JOIN tickets t ON t.jira_key = r.ticket_key "
                f"WHERE {run_where} ORDER BY r.started_at DESC LIMIT 100",
                run_params,
            ),
            (
                f"SELECT s.* FROM steps s "
                f"JOIN runs r ON r.run_id = s.run_id "
                f"LEFT JOIN tickets t ON t.jira_key = r.ticket_key "
                f"WHERE {run_where} ORDER BY s.id DESC LIMIT 200",
                run_params,
            ),
            ("SELECT * FROM events WHERE type = 'healthcheck' ORDER BY created_at DESC LIMIT 40", []),
        ]
    )
    runs, steps, health_events = res[0], res[1], res[2]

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

    step_durs: dict[str, list[int]] = {}
    for s in steps:
        name = str(s.get("name") or "")
        if name:
            step_durs.setdefault(name, []).append(int(s.get("duration_ms") or 0))
    step_names = list(step_durs.keys())
    step_avgs = [round(sum(step_durs[n]) / len(step_durs[n]), 1) for n in step_names]

    return {
        "runs": runs,
        "steps": steps,
        "health_events": health_events,
        "duration_chart": {"labels": labels, "values": durations, "cap_seconds": 1500},
        "step_avg_chart": {"labels": step_names, "values": step_avgs},
    }


def rows_to_csv(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return ""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()
