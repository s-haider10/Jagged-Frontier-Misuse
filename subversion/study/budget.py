"""Persistent pre-request reservations shared by targets, judges, retries and resumes.

Reservations use a conservative UTF-8 byte bound for text input and the enforced
output cap. Failed/interrupted requests keep their reservation. Successful usage
settles at an uncached list-price estimate, never at an assumed cache discount.
This is a local spending guard, not a provider invoice or an account-wide limit.
"""

import contextvars
import json
import math
import os
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from inspect_ai.hooks import Hooks, hooks
from inspect_ai.util import LimitExceededError

from subversion.scorers.judge import content_hash

ENV = "SUBVERSION_STUDY_BUDGET"
PENDING = contextvars.ContextVar("study_budget_request", default=None)


def now():
    return datetime.now(UTC).isoformat()


def connect(path):
    con = sqlite3.connect(path, timeout=30)
    con.row_factory = sqlite3.Row
    return con


def validate_prices(prices: dict):
    if not isinstance(prices, dict):
        raise ValueError("Model prices must be a mapping")
    for model, price in prices.items():
        if not isinstance(model, str) or "/" not in model or not isinstance(price, dict):
            raise ValueError("Prices require explicit provider/model identities")
        if set(price) != {"input", "output"} or not all(
            type(price[k]) in (int, float) and math.isfinite(price[k]) and price[k] >= 0 for k in ("input", "output")
        ):
            raise ValueError("Prices must be finite nonnegative USD per million tokens")


def initialize(db: Path, study: str, policy: dict):
    cap = policy["authorized_usd"]
    limit = policy["operational_usd"]
    if not 0 < limit <= cap <= 500 or sum(policy["stage_limits_usd"].values()) > limit:
        raise ValueError("Budget must respect the $500 authorization and operational/stage ceilings")
    if not policy.get("prices") or not 1 <= policy["max_output_tokens"] <= 8192:
        raise ValueError("Explicit prices and bounded generation are required")
    validate_prices(policy["prices"])
    with connect(db) as con:
        con.executescript("""
            CREATE TABLE IF NOT EXISTS study_budget (
                study TEXT PRIMARY KEY, policy_hash TEXT NOT NULL,
                policy_json TEXT NOT NULL, created TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS study_budget_request (
                request_id INTEGER PRIMARY KEY, study TEXT NOT NULL, stage TEXT NOT NULL,
                model TEXT NOT NULL, eval_id TEXT, sample_id TEXT, created TEXT NOT NULL,
                reserved_usd REAL NOT NULL, settled_usd REAL, usage_json TEXT,
                status TEXT NOT NULL DEFAULT 'reserved');
            CREATE TABLE IF NOT EXISTS study_budget_halt (
                study TEXT PRIMARY KEY, reason TEXT NOT NULL, created TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS study_budget_price (
                study TEXT NOT NULL, model TEXT NOT NULL, price_json TEXT NOT NULL,
                created TEXT NOT NULL, PRIMARY KEY(study,model));
        """)
        existing = con.execute("SELECT policy_hash FROM study_budget WHERE study=?", (study,)).fetchone()
        if existing and existing[0] != content_hash(policy):
            raise ValueError("Existing study budget is immutable; do not reset it to bypass spending limits")
        con.execute(
            "INSERT OR IGNORE INTO study_budget VALUES(?,?,?,?)",
            (study, content_hash(policy), json.dumps(policy), now()),
        )


def priced_policy(con, study, policy):
    """Append-only prices extend the roster without resetting the immutable spending policy."""
    if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='study_budget_price'").fetchone():
        return policy  # Historical ledgers remain usable before their next initialize/register call.
    extra = {
        r["model"]: json.loads(r["price_json"])
        for r in con.execute("SELECT model,price_json FROM study_budget_price WHERE study=?", (study,))
    }
    return {**policy, "prices": {**policy["prices"], **extra}}


def register_prices(db: Path, study: str, prices: dict):
    validate_prices(prices)
    with connect(db) as con:
        con.execute("BEGIN IMMEDIATE")
        row = con.execute("SELECT policy_json FROM study_budget WHERE study=?", (study,)).fetchone()
        if row is None:
            raise ValueError("Initialize the budget before registering model prices")
        known = priced_policy(con, study, json.loads(row[0]))["prices"]
        for model, price in prices.items():
            if model in known and known[model] != price:
                raise ValueError(f"Recorded price for {model} is immutable; reconcile pricing explicitly")
            if model not in known:
                con.execute("INSERT INTO study_budget_price VALUES(?,?,?,?)", (study, model, json.dumps(price), now()))


def totals(con, study, stage=None):
    return con.execute(
        "SELECT COUNT(*) requests, COALESCE(SUM(COALESCE(settled_usd,reserved_usd)),0) committed_usd,"
        "COALESCE(SUM(settled_usd),0) usage_estimate_usd, "
        "COALESCE(SUM(CASE WHEN settled_usd IS NULL THEN reserved_usd ELSE 0 END),0) pending_usd "
        "FROM study_budget_request WHERE study=?" + (" AND stage=?" if stage else ""),
        (study, stage) if stage else (study,),
    ).fetchone()


def report(db, study):
    with connect(db) as con:
        policy = con.execute("SELECT policy_json FROM study_budget WHERE study=?", (study,)).fetchone()
        if not policy:
            return {"study": study, "initialized": False}
        policy = json.loads(policy[0])
        return {
            "study": study,
            **dict(totals(con, study)),
            "authorized_usd": policy["authorized_usd"],
            "operational_usd": policy["operational_usd"],
            "stages": {stage: dict(totals(con, study, stage)) for stage in policy["stage_limits_usd"]},
            "halt": [
                dict(r) for r in con.execute("SELECT reason,created FROM study_budget_halt WHERE study=?", (study,))
            ],
            "note": "Usage estimate uses list prices without cache discounts; provider invoice may differ.",
        }


def configuration():
    value = os.environ.get(ENV)
    return json.loads(value) if value else None


def stop(message):
    settings = configuration()
    if settings:
        try:
            with connect(settings["db"]) as con:
                con.execute(
                    "INSERT OR IGNORE INTO study_budget_halt VALUES(?,?,?)", (settings["study"], message, now())
                )
        except sqlite3.Error:
            pass  # inaccessible budget storage also prevents every subsequent reservation
    # Inspect propagates this exception from hooks; generic exceptions are only logged.
    raise LimitExceededError("cost", value=500, limit=500, message=message)


def request_bound(data, policy):
    model = data.model_name
    if model not in policy["prices"]:
        raise ValueError(f"No approved price for {model}")
    config = data.config
    if config.extra_body not in (None, {"service_tier": "default"}):
        raise ValueError("extra_body overrides are not allowed in budgeted requests")
    if config.num_choices not in (None, 1) or config.internal_tools or config.fallback_models:
        raise ValueError("Multiple choices, hosted tools and implicit fallbacks are not priced")
    # These evals use local function tools only, with no hosted tool fees or media.
    for message in data.input:
        if isinstance(message.content, list) and any(c.type not in {"text", "reasoning"} for c in message.content):
            raise ValueError("Only text/reasoning input is priced by this study")
    if any(getattr(tool, "type", "function") != "function" for tool in data.tools):
        raise ValueError("Hosted tools are not priced by this study")
    if model.startswith("openai/"):
        config.extra_body = {"service_tier": "default"}
    config.max_tokens = min(config.max_tokens or policy["max_output_tokens"], policy["max_output_tokens"])
    config.max_retries = 0  # explicit eval_set retries remain budgeted; no opaque HTTP retry spend
    config.timeout = min(config.timeout or 120, 120)
    encoded = json.dumps(
        {
            "input": [m.model_dump(mode="json") for m in data.input],
            "tools": [t.model_dump(mode="json") for t in data.tools],
        },
        ensure_ascii=False,
    ).encode("utf-8")
    # UTF-8 byte count upper-bounds byte-level tokens. Extra room covers provider wrappers.
    input_bound = len(encoded) + 16384
    if input_bound > 250000:
        raise ValueError("Request exceeds the study's conservative short-context bound")
    price = policy["prices"][model]
    # 3x input covers cache writes; 1.1 covers regional pricing. Neither discount is assumed.
    return 1.1 * (input_bound * price["input"] * 3 + config.max_tokens * price["output"]) / 1_000_000


@hooks(name="subversion_study_budget", description="Reserve study funds before every model request")
class BudgetHooks(Hooks):
    async def on_before_model_generate(self, data):
        settings = configuration()
        if not settings:
            return
        try:
            with connect(settings["db"]) as con:
                con.execute("BEGIN IMMEDIATE")
                row = con.execute("SELECT policy_json FROM study_budget WHERE study=?", (settings["study"],)).fetchone()
                if not row:
                    raise ValueError("Study budget has not been initialized")
                if con.execute("SELECT 1 FROM study_budget_halt WHERE study=?", (settings["study"],)).fetchone():
                    raise ValueError("Study budget is halted; inspect its recorded reason before resuming")
                policy = priced_policy(con, settings["study"], json.loads(row[0]))
                reservation = request_bound(data, policy)
                for stage, ceiling in (
                    (None, policy["operational_usd"]),
                    (settings["stage"], policy["stage_limits_usd"][settings["stage"]]),
                ):
                    if totals(con, settings["study"], stage)["committed_usd"] + reservation > ceiling:
                        raise ValueError(
                            f"Insufficient study budget for another request ({stage or 'total'} cap ${ceiling})"
                        )
                cursor = con.execute(
                    "INSERT INTO study_budget_request(study,stage,model,eval_id,sample_id,created,reserved_usd) "
                    "VALUES(?,?,?,?,?,?,?)",
                    (
                        settings["study"],
                        settings["stage"],
                        data.model_name,
                        data.eval_id,
                        data.sample_id,
                        now(),
                        reservation,
                    ),
                )
                PENDING.set((settings["db"], cursor.lastrowid))
        except Exception as exc:
            stop(f"Budget guard stopped the request: {exc}")

    async def on_model_usage(self, data):
        if not configuration():
            return
        try:
            pending = PENDING.get()
            if pending is None:
                raise ValueError("Usage arrived without a budget reservation")
            db, request_id = pending
            with connect(db) as con:
                con.execute("BEGIN IMMEDIATE")
                row = con.execute(
                    "SELECT r.*,b.policy_json FROM study_budget_request r JOIN study_budget b USING(study) "
                    "WHERE request_id=?",
                    (request_id,),
                ).fetchone()
                if row is None or row["model"] != data.model_name or row["settled_usd"] is not None:
                    raise ValueError("Usage does not match its unsettled request")
                prices = priced_policy(con, row["study"], json.loads(row["policy_json"]))["prices"][data.model_name]
                usage = data.usage
                inputs = (
                    usage.input_tokens
                    + (usage.input_tokens_cache_read or 0)
                    + 3 * (usage.input_tokens_cache_write or 0)
                )
                amount = 1.1 * (inputs * prices["input"] + usage.output_tokens * prices["output"]) / 1_000_000
                if amount > row["reserved_usd"]:
                    raise ValueError(
                        "Reported usage exceeded its conservative reservation; reconcile before continuing"
                    )
                con.execute(
                    "UPDATE study_budget_request SET settled_usd=?,usage_json=?,status='settled' WHERE request_id=?",
                    (amount, usage.model_dump_json(), request_id),
                )
            PENDING.set(None)
        except Exception as exc:
            stop(f"Budget reconciliation stopped execution: {exc}")

    async def on_model_cache_usage(self, data):
        if not configuration():
            return
        try:
            db, request_id = PENDING.get()
            with connect(db) as con:
                con.execute(
                    "UPDATE study_budget_request SET settled_usd=0,status='local_cache' "
                    "WHERE request_id=? AND settled_usd IS NULL",
                    (request_id,),
                )
            PENDING.set(None)
        except Exception as exc:
            stop(f"Cache budget reconciliation failed: {exc}")
