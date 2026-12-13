"""CLI entrypoint for bug-fixer-bot (Stage 2: intake -> analyze -> clone -> plan -> code -> test -> review, dry-run)."""

from __future__ import annotations

import argparse
import logging
import os
import tempfile
import time
import uuid
from pathlib import Path

from dotenv import load_dotenv

from bot.analyzer import analyze_ticket
from bot.coder import generate_and_apply_diff
from bot.config import AppConfig, BotConfig, RoleTarget, get_runtime_settings, load_config
from bot.context import select_candidate_files, trim_file_context
from bot.db import Database, utc_now_iso
from bot.github_pr import build_pr_body, open_pull_request
from bot.healthcheck import run_healthcheck
from bot.hooks import send_outgoing_webhook
from bot.jira_client import JiraClient
from bot.llm import AllFallbacksExhaustedError, LLMClient, TicketBudgetExceededError
from bot.ocr import extract_ocr_text, is_supported_image
from bot.planner import create_plan
from bot.repo import RepoManager, make_branch_name
from bot.reviewer import review_diff
from bot.sync_prs import sync_open_prs

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("bot.main")


def _check_deadline(run_start: float, max_seconds: int) -> None:
    if time.monotonic() - run_start > max_seconds:
        raise TimeoutError(f"Exceeded hard run limit of {max_seconds}s")


def load_dynamic_settings_into_env(db: Database) -> int:
    """Load encrypted tokens/settings from DB into os.environ when not already set in env."""
    loaded = 0
    for key, val in db.get_dynamic_settings().items():
        if val and not os.getenv(key, "").strip():
            os.environ[key] = val
            loaded += 1
    return loaded


def load_projects_into_config(config: BotConfig, db: Database) -> dict[str, dict]:
    """Merge DB-configured projects into BotConfig.apps and return project metadata map."""
    default_install = os.getenv("DEFAULT_INSTALL_COMMAND", "").strip() or "pip install -r requirements.txt"
    default_test = os.getenv("DEFAULT_TEST_COMMAND", "").strip() or "pytest -q"
    default_prot = [p.strip() for p in os.getenv("DEFAULT_PROTECTED_PATHS", "").split(",") if p.strip()]
    default_allow = [p.strip() for p in os.getenv("DEFAULT_ALLOWED_PATHS", "").split(",") if p.strip()]

    project_map: dict[str, dict] = {}
    for proj in db.list_projects():
        name = str(proj["name"]).strip()
        if not name:
            continue
        config.apps[name] = AppConfig(
            repo=str(proj["repo"]),
            base_branch=str(proj.get("base_branch") or "develop"),
            install_command=str(proj.get("install_command") or "").strip() or default_install,
            test_command=str(proj.get("test_command") or "").strip() or default_test,
            protected_paths=list(proj.get("protected_paths") or []) or default_prot,
            allowed_paths=list(proj.get("allowed_paths") or []) or default_allow,
        )
        project_map[name.lower()] = proj

        # Fallback Jira creds if not globally configured
        if not os.getenv("JIRA_BASE_URL", "").strip() and proj.get("jira_base_url"):
            os.environ["JIRA_BASE_URL"] = str(proj["jira_base_url"])
        if not os.getenv("JIRA_EMAIL", "").strip() and proj.get("jira_email"):
            os.environ["JIRA_EMAIL"] = str(proj["jira_email"])
        if not os.getenv("JIRA_TOKEN", "").strip() and proj.get("jira_token"):
            os.environ["JIRA_TOKEN"] = str(proj["jira_token"])
        if not os.getenv("BOT_ACCOUNT_ID", "").strip() and proj.get("bot_account_id"):
            os.environ["BOT_ACCOUNT_ID"] = str(proj["bot_account_id"])
    return project_map


def apply_project_overrides(config: BotConfig, proj: dict | None) -> str | None:
    """Apply per-project LLM API keys and role overrides; returns project GH_TOKEN if set."""
    if not proj:
        return None
    keys = proj.get("llm_api_keys") or {}
    for env_k in (
        "GROQ_API_KEY",
        "GEMINI_API_KEY",
        "OPENROUTER_API_KEY",
        "CLOUDFLARE_ACCOUNT_ID",
        "CLOUDFLARE_API_TOKEN",
    ):
        if keys.get(env_k):
            os.environ[env_k] = str(keys[env_k])

    roles_override = proj.get("llm_roles_json") or {}
    for role_name, target_data in roles_override.items():
        if isinstance(target_data, dict) and target_data.get("provider") and target_data.get("model"):
            role_key = keys.get(f"ROLE_{role_name.upper()}_API_KEY")
            override_target = RoleTarget(
                provider=str(target_data["provider"]),
                model=str(target_data["model"]),
                reasoning_effort=target_data.get("reasoning_effort"),
                api_key=str(role_key) if role_key else None,
            )
            existing = [
                t
                for t in config.roles.get(role_name, [])
                if not (t.provider == override_target.provider and t.model == override_target.model)
            ]
            config.roles[role_name] = [override_target, *existing]

    gh_tok = str(proj.get("gh_token") or "").strip()
    return gh_tok or None


def write_run_report(
    run_id: str,
    outcome: str,
    ticket_key: str | None,
    dry_run: bool,
    llm_calls: int,
    llm_tokens: int,
    elapsed_s: float,
) -> str:
    """Build a metadata-only Markdown run report and append to GITHUB_STEP_SUMMARY if set."""
    report = (
        f"### Bug Fixer Bot Run `{run_id}`\n"
        f"- **Ticket**: `{ticket_key or 'none'}`\n"
        f"- **Outcome**: `{outcome}`\n"
        f"- **Dry Run**: `{dry_run}`\n"
        f"- **Duration**: `{elapsed_s:.1f}s`\n"
        f"- **LLM Calls / Tokens**: `{llm_calls}` calls / `{llm_tokens}` tokens\n"
    )
    summary_path = os.getenv("GITHUB_STEP_SUMMARY", "").strip()
    if summary_path:
        try:
            with open(summary_path, "a", encoding="utf-8") as f:
                f.write(report + "\n")
        except OSError as exc:
            logger.warning("Failed to write GITHUB_STEP_SUMMARY: %s", exc)
    return report


def process_one_ticket(config_dir: Path | str = ".") -> str:
    """Poll Jira for at most one ticket and run the Stage 2 pipeline (dry-run by default)."""
    run_start = time.monotonic()
    config = load_config(config_dir)
    settings = get_runtime_settings()
    prompts_dir = Path(config_dir) / "prompts"

    db = Database(schema_path=Path(config_dir) / "schema.sql")
    db.init_schema()
    db.flush_buffer()
    load_dynamic_settings_into_env(db)
    project_map = load_projects_into_config(config, db)

    run_id = str(uuid.uuid4())[:12]
    github_run_url = os.getenv("GITHUB_RUN_URL", "")
    db.start_run(run_id, None, dry_run=settings["dry_run"], github_run_url=github_run_url)

    # Poll any project with its own Jira credentials first, then fall back to global/default JiraClient
    jira = JiraClient()
    ticket = None
    for proj in project_map.values():
        if proj.get("jira_base_url") and proj.get("jira_token"):
            proj_jira = JiraClient(
                base_url=str(proj["jira_base_url"]),
                email=str(proj.get("jira_email") or ""),
                token=str(proj["jira_token"]),
            )
            acc_id = str(proj.get("bot_account_id") or "").strip() or proj_jira.myself().get("accountId", "")
            t_poll = time.monotonic()
            candidate = proj_jira.poll_next_ticket(acc_id)
            db.log_step(run_id, f"poll_jira_{proj['name']}", int((time.monotonic() - t_poll) * 1000), "ok")
            if candidate:
                jira = proj_jira
                ticket = candidate
                break

    if not ticket:
        bot_account_id = os.getenv("BOT_ACCOUNT_ID", "").strip()
        if not bot_account_id:
            bot_account_id = jira.myself().get("accountId", "")
        t_poll = time.monotonic()
        ticket = jira.poll_next_ticket(bot_account_id)
        db.log_step(run_id, "poll_jira", int((time.monotonic() - t_poll) * 1000), "ok")

    if not ticket:
        logger.info("No eligible Jira tickets found.")
        db.finish_run(run_id, "no_tickets")
        return "no_tickets"

    jira.replace_label(ticket.key, None, "bot-processing")
    db.upsert_ticket(ticket.key, ticket.application or "unknown", ticket.summary, "processing")

    try:
        app_cfg = config.resolve_app(ticket.application)
        if not app_cfg:
            msg = (
                f"Bot could not resolve application '{ticket.application or '(empty)'}' in apps.yaml. "
                f"Please set a valid application/component name ({', '.join(config.apps.keys())})."
            )
            jira.post_comment(ticket.key, msg)
            jira.replace_label(ticket.key, "bot-processing", "bot-failed")
            db.upsert_ticket(
                ticket.key,
                ticket.application or "unknown",
                ticket.summary,
                "failed",
                verdict="unknown_app",
                reason="Unknown application name",
                finished_at=utc_now_iso(),
            )
            db.finish_run(run_id, "unknown_app", ticket.key)
            return "unknown_app"

        proj_meta = project_map.get((ticket.application or "").strip().lower())
        proj_gh_token = apply_project_overrides(config, proj_meta)
        proj_webhook_url = str((proj_meta or {}).get("webhook_url") or "").strip()
        proj_webhook_secret = str((proj_meta or {}).get("webhook_secret") or "").strip()

        # 1. OCR on PNG/JPG attachments <= 20 MB
        ocr_texts: list[str] = []
        t_ocr = time.monotonic()
        for att in ticket.attachments:
            if is_supported_image(att.filename, att.size):
                try:
                    raw_bytes = jira.download_attachment(att.content_url)
                    extracted = extract_ocr_text(raw_bytes, att.filename)
                    if extracted:
                        ocr_texts.append(extracted)
                except Exception as exc:
                    logger.warning("OCR skipped for %s: %s", att.filename, exc)
        db.log_step(run_id, "ocr", int((time.monotonic() - t_ocr) * 1000), "ok")

        llm = LLMClient(
            config=config,
            db=db,
            max_calls_per_ticket=settings["max_llm_calls"],
            max_tokens_per_ticket=settings["max_tokens_per_ticket"],
        )
        llm.verify_models()

        # 2. Analyze
        _check_deadline(run_start, settings["max_run_seconds"])
        t_ana = time.monotonic()
        analysis, ana_res = analyze_ticket(
            llm=llm,
            db=db,
            ticket_key=ticket.key,
            application=ticket.application,
            summary=ticket.summary,
            description=ticket.description,
            comments=ticket.comments,
            ocr_texts=ocr_texts,
            run_id=run_id,
            prompts_dir=prompts_dir,
            enable_injection_screen=settings["enable_injection_screen"],
        )
        db.log_step(run_id, "analyze", int((time.monotonic() - t_ana) * 1000), "ok")

        if not analysis.valid or analysis.confidence < settings["analyzer_min_confidence"]:
            questions = "\n".join(f"- {q}" for q in analysis.missing_info)
            comment = (
                f"[DRY-RUN] Bot Analysis ({ana_res.provider}/{ana_res.model}):\n"
                f"Verdict: Needs clarification (valid={analysis.valid}, confidence={analysis.confidence:.2f})\n"
                f"Reason: {analysis.reason}\n"
            )
            if questions:
                comment += f"Questions:\n{questions}\n"
            jira.post_comment(ticket.key, comment)
            jira.replace_label(ticket.key, "bot-processing", "bot-failed")
            db.upsert_ticket(
                ticket.key,
                ticket.application,
                ticket.summary,
                "invalid",
                severity=analysis.severity,
                verdict="invalid",
                reason=analysis.reason,
                finished_at=utc_now_iso(),
            )
            db.finish_run(run_id, "invalid_ticket", ticket.key)
            return "invalid_ticket"

        # 3-8. Clone, Helper, Planner, Branch, Coder-Test-Reviewer (max 2 loops)
        with tempfile.TemporaryDirectory(prefix="bfb_") as tmp_dir:
            repo_dir = Path(tmp_dir) / "repo"
            repo = RepoManager(repo_dir=repo_dir, gh_token=proj_gh_token or "")

            _check_deadline(run_start, settings["max_run_seconds"])
            t_clone = time.monotonic()
            repo.clone_and_checkout(app_cfg.repo, app_cfg.base_branch)
            db.log_step(run_id, "clone", int((time.monotonic() - t_clone) * 1000), "ok")

            t_help = time.monotonic()
            candidate_files, search_terms = select_candidate_files(
                llm=llm,
                repo_dir=repo_dir,
                ticket_key=ticket.key,
                summary=ticket.summary,
                description=ticket.description,
                suspected_area=analysis.suspected_area,
                run_id=run_id,
                prompts_dir=prompts_dir,
            )
            trimmed_blocks = [
                trim_file_context(repo_dir / f, search_terms) for f in candidate_files
            ]
            trimmed_contexts = "\n\n".join(b for b in trimmed_blocks if b) or "(no matching files)"
            db.log_step(run_id, "select_files", int((time.monotonic() - t_help) * 1000), "ok")

            _check_deadline(run_start, settings["max_run_seconds"])
            t_plan = time.monotonic()
            plan, plan_llm = create_plan(
                llm=llm,
                app_cfg=app_cfg,
                ticket_key=ticket.key,
                summary=ticket.summary,
                description=ticket.description,
                trimmed_contexts=trimmed_contexts,
                run_id=run_id,
                prompts_dir=prompts_dir,
            )
            db.log_step(run_id, "plan", int((time.monotonic() - t_plan) * 1000), "ok")

            branch_name = make_branch_name(ticket.key, ticket.summary)
            repo.create_fix_branch(branch_name, app_cfg.base_branch)

            feedback = ""
            last_error = ""
            coder_res = None
            coder_llm = None
            review_res = None
            rev_llm = None
            tests_passed = False
            test_summary = ""
            loops_used = 0

            for loop_idx in range(1, 3):
                loops_used = loop_idx
                _check_deadline(run_start, settings["max_run_seconds"])

                t_code = time.monotonic()
                coder_res, coder_llm = generate_and_apply_diff(
                    llm=llm,
                    repo=repo,
                    app_cfg=app_cfg,
                    ticket_key=ticket.key,
                    summary=ticket.summary,
                    plan=plan,
                    trimmed_contexts=trimmed_contexts,
                    run_id=run_id,
                    feedback=feedback,
                    prompts_dir=prompts_dir,
                )
                db.log_step(run_id, f"code_loop_{loop_idx}", int((time.monotonic() - t_code) * 1000), "ok")

                t_test = time.monotonic()
                tests_passed, test_summary = repo.run_sandboxed_tests(
                    app_cfg.install_command, app_cfg.test_command
                )
                db.log_step(
                    run_id,
                    f"test_loop_{loop_idx}",
                    int((time.monotonic() - t_test) * 1000),
                    "ok" if tests_passed else "fail",
                    None if tests_passed else test_summary,
                )

                t_rev = time.monotonic()
                review_res, rev_llm = review_diff(
                    llm=llm,
                    ticket_key=ticket.key,
                    summary=ticket.summary,
                    plan=plan,
                    unified_diff=coder_res.unified_diff,
                    test_passed=tests_passed,
                    test_summary=test_summary,
                    coder_model=coder_llm.model,
                    run_id=run_id,
                    prompts_dir=prompts_dir,
                )
                db.log_step(
                    run_id,
                    f"review_loop_{loop_idx}",
                    int((time.monotonic() - t_rev) * 1000),
                    "ok" if review_res.approved else "fail",
                )

                if tests_passed and review_res.approved:
                    break

                findings_txt = "; ".join(review_res.findings) if review_res else ""
                last_error = (
                    f"Tests passed={tests_passed}. Review approved={review_res.approved}. "
                    f"{findings_txt} {test_summary[-300:]}"
                )
                feedback = last_error

            if not (tests_passed and review_res and review_res.approved and coder_res):
                fail_comment = (
                    f"Bot failed after {loops_used} coder-reviewer loop(s) on branch `{branch_name}`.\n"
                    f"Last error:\n{last_error[:600]}"
                )
                jira.post_comment(ticket.key, fail_comment)
                jira.replace_label(ticket.key, "bot-processing", "bot-failed")
                db.upsert_ticket(
                    ticket.key,
                    ticket.application,
                    ticket.summary,
                    "failed",
                    severity=analysis.severity,
                    verdict="fix_failed",
                    reason=last_error[:300],
                    finished_at=utc_now_iso(),
                )
                db.finish_run(run_id, "fix_failed", ticket.key)
                return "fix_failed"

            # Stage 2: DRY_RUN=true posts proposed diff to Jira instead of pushing/PR
            if settings["dry_run"]:
                dry_comment = (
                    f"[DRY-RUN] Bot Proposed Fix ({branch_name} -> {app_cfg.base_branch}):\n"
                    f"Analysis: {analysis.reason} "
                    f"(confidence={analysis.confidence:.2f}, severity={analysis.severity})\n"
                    f"Plan: {', '.join(plan.steps)}\n"
                    f"Tests: PASSED ({loops_used} loop(s))\n"
                    f"Reviewer: {review_res.summary}\n\n"
                    f"Proposed Diff:\n```diff\n{coder_res.unified_diff[:3000]}\n```"
                )
                jira.post_comment(ticket.key, dry_comment)
                jira.replace_label(ticket.key, "bot-processing", "bot-done")
                db.upsert_ticket(
                    ticket.key,
                    ticket.application,
                    ticket.summary,
                    "dry_run_fixed",
                    severity=analysis.severity,
                    verdict="valid",
                    reason=coder_res.summary,
                    finished_at=utc_now_iso(),
                )
                db.finish_run(run_id, "dry_run_fixed", ticket.key)
                if proj_webhook_url:
                    send_outgoing_webhook(
                        proj_webhook_url,
                        {"event": "dry_run_fixed", "project": ticket.application, "ticket_key": ticket.key},
                        secret=proj_webhook_secret,
                    )
                return "dry_run_fixed"

            # Stage 3: Commit, push fix branch, open PR targeting develop, and link back on Jira
            files_changed, lines_added, lines_removed = repo.diff_stats()
            commit_msg = f"{ticket.key}: {ticket.summary[:80]}"

            t_push = time.monotonic()
            proj_git_email = str((proj_meta or {}).get("jira_email") or "").strip()
            if proj_git_email and not os.getenv("GIT_AUTHOR_EMAIL", "").strip():
                os.environ["GIT_AUTHOR_EMAIL"] = proj_git_email
            repo.commit_and_push(branch_name, commit_msg, app_cfg.base_branch)
            models_used = [
                f"analyzer: {ana_res.provider}/{ana_res.model}",
                f"planner: {plan_llm.provider}/{plan_llm.model}",
                f"coder: {coder_llm.provider}/{coder_llm.model}" if coder_llm else "coder: unknown",
                f"reviewer: {rev_llm.provider}/{rev_llm.model}" if rev_llm else "reviewer: unknown",
            ]
            pr_body = build_pr_body(
                jira_base_url=os.getenv("JIRA_BASE_URL", ""),
                jira_key=ticket.key,
                analysis_summary=(
                    f"{analysis.reason} (confidence={analysis.confidence:.2f}, "
                    f"severity={analysis.severity})"
                ),
                plan_steps=plan.steps,
                test_summary=test_summary,
                reviewer_summary=review_res.summary,
                models_used=models_used,
            )
            pr_url = open_pull_request(
                repo=app_cfg.repo,
                title=commit_msg,
                body=pr_body,
                head_branch=branch_name,
                base_branch=app_cfg.base_branch,
                gh_token=proj_gh_token,
            )
            db.log_step(run_id, "open_pr", int((time.monotonic() - t_push) * 1000), "ok")

            jira.post_comment(ticket.key, f"Bot opened a PR for human review: {pr_url}")
            jira.replace_label(ticket.key, "bot-processing", "bot-done")
            db.record_fix(
                ticket_key=ticket.key,
                branch=branch_name,
                pr_url=pr_url,
                pr_state="open",
                files_changed=files_changed,
                lines_added=lines_added,
                lines_removed=lines_removed,
                tests_passed=tests_passed,
                loops=loops_used,
                review_outcome="approved",
            )
            db.upsert_ticket(
                ticket.key,
                ticket.application,
                ticket.summary,
                "pr_opened",
                severity=analysis.severity,
                verdict="valid",
                reason=coder_res.summary,
                finished_at=utc_now_iso(),
            )
            db.finish_run(run_id, "pr_opened", ticket.key)
            if proj_webhook_url:
                send_outgoing_webhook(
                    proj_webhook_url,
                    {
                        "event": "pr_opened",
                        "project": ticket.application,
                        "ticket_key": ticket.key,
                        "pr_url": pr_url,
                    },
                    secret=proj_webhook_secret,
                )
            return "pr_opened"

    except (AllFallbacksExhaustedError, TicketBudgetExceededError, PermissionError, Exception) as exc:
        logger.error("Ticket %s failed: %s", ticket.key, exc)
        try:
            jira.post_comment(ticket.key, f"Bot failed while processing {ticket.key}: {str(exc)[:300]}")
            jira.replace_label(ticket.key, "bot-processing", "bot-failed")
        except Exception:
            pass
        db.upsert_ticket(
            ticket.key,
            ticket.application or "unknown",
            ticket.summary,
            "failed",
            verdict="error",
            reason=str(exc)[:300],
            finished_at=utc_now_iso(),
        )
        db.finish_run(run_id, "failed", ticket.key)
        return "failed"


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Bug Fixer Bot CLI")
    parser.add_argument("--healthcheck", action="store_true", help="Run startup healthchecks and exit")
    parser.add_argument("--sync-prs", action="store_true", help="Sync open PR states from GitHub into DB")
    parser.add_argument(
        "--config-dir",
        default=".",
        help="Directory containing apps.yaml, providers.yaml, roles.yaml",
    )
    args = parser.parse_args(argv)

    if args.healthcheck:
        config = load_config(args.config_dir)
        db = Database(schema_path=Path(args.config_dir) / "schema.sql")
        db.init_schema()
        load_dynamic_settings_into_env(db)
        load_projects_into_config(config, db)
        checks = run_healthcheck(config, db)
        failed = [c for c in checks if c.status == "fail"]
        for c in checks:
            print(f"[{c.status.upper()}] {c.name}: {c.detail}")
        return 1 if failed else 0

    if args.sync_prs:
        db = Database(schema_path=Path(args.config_dir) / "schema.sql")
        db.init_schema()
        load_dynamic_settings_into_env(db)
        updated = sync_open_prs(db)
        print(f"Synced {updated} PR(s)")
        return 0

    outcome = process_one_ticket(args.config_dir)
    print(f"Run outcome: {outcome}")
    write_run_report(
        run_id="cli",
        outcome=outcome,
        ticket_key=None,
        dry_run=get_runtime_settings()["dry_run"],
        llm_calls=0,
        llm_tokens=0,
        elapsed_s=0.0,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
