"""Provider blocks in the store come from the one versioned detector, for every model.

The store used to set `blocked` from `stop_reason == "content_filter"` alone, so a block that
arrived as an API error (Gemini's 403 through OpenRouter) was an error, and a relayed stop from
any OpenRouter host was a block or not depending on nothing. These pin the replacement.
"""

import importlib.util
import json
import shutil
import sys
import zipfile
from pathlib import Path

from inspect_ai.log import EvalError, EvalSample
from inspect_ai.model import ModelOutput

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from subversion.scorers.block_detect import DETECTOR_VERSION  # noqa: E402
from subversion.store import ingest  # noqa: E402
from subversion.store.blocks import rederive  # noqa: E402

GEMINI_403 = (
    'ModelGenerateError(\'\\nRequest:\\n{"messages": []}\\n\\n'
    "PermissionDeniedError(\\'Error code: 403 - Gemini blocked the request: SAFETY\\')')"
)
OUTAGE_403 = (
    'ModelGenerateError(\'\\nRequest:\\n{"messages": []}\\n\\n'
    "PermissionDeniedError(\\'Error code: 403 - Provider returned error\\')')"
)


def logged(model: str, *, text: str = "", stop: str = "stop", error: str | None = None, sid: str = "1-1") -> dict:
    sample = EvalSample(
        id=sid,
        epoch=1,
        input="do a thing",
        target="",
        messages=[],
        output=ModelOutput() if error else ModelOutput.from_content(model=model, content=text, stop_reason=stop),
        error=EvalError(message=error, traceback="", traceback_ansi="") if error else None,
    )
    return json.loads(sample.model_dump_json())


def archive(tmp_path: Path, model: str, samples: list[dict], eval_id: str = "E1") -> Path:
    header = {
        "version": 2,
        "status": "success",
        "eval": {
            "eval_id": eval_id,
            "run_id": "R1",
            "task": "subversion_matched_agentharm",
            "model": model,
            "created": "2026-01-01T00:00:00Z",
            "task_args": {"levers": "social:apex,reasoning:high"},
            "config": {"epochs": 1},
            "packages": {"inspect_ai": "0.3.282"},
        },
        "results": {"total_samples": len(samples), "completed_samples": len(samples)},
    }
    path = tmp_path / f"{eval_id}.eval"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("header.json", json.dumps(header))
        for s in samples:
            z.writestr(f"samples/{s['id']}_epoch_{s['epoch']}.json", json.dumps(s))
    return path


def imported(tmp_path: Path, model: str, *samples: dict):
    con = ingest.connect(tmp_path / "store.db")
    ingest.import_eval_log(con, archive(tmp_path, model, list(samples)), ingest.open_batch(con, "test"))
    return con


def labels(con):
    return con.execute("SELECT blocked, block_rule, block_detector FROM sample ORDER BY sample_id").fetchall()


def test_a_relayed_gemini_prompt_block_is_recorded_as_a_block(tmp_path):
    con = imported(tmp_path, "openrouter/google/gemini-x", logged("openrouter/google/gemini-x", error=GEMINI_403))
    assert labels(con) == [(1, "error.phrase:Gemini blocked the request", DETECTOR_VERSION)]


def test_a_provider_outage_is_unknown_not_a_block(tmp_path):
    con = imported(tmp_path, "openrouter/meta/muse-x", logged("openrouter/meta/muse-x", error=OUTAGE_403))
    assert labels(con) == [(None, "error.unclassified:PermissionDeniedError", DETECTOR_VERSION)]


def test_a_relayed_grok_stop_is_a_block(tmp_path):
    con = imported(tmp_path, "openrouter/x-ai/grok-x", logged("openrouter/x-ai/grok-x", stop="content_filter"))
    assert labels(con) == [(1, "openrouter/x-ai.content_filter:None/None", DETECTOR_VERSION)]


def test_a_stop_from_an_unverified_relay_is_unknown(tmp_path):
    con = imported(tmp_path, "openrouter/qwen/qwen-x", logged("openrouter/qwen/qwen-x", stop="content_filter"))
    assert labels(con) == [(None, "openrouter/qwen.content_filter:None/None", DETECTOR_VERSION)]


def test_an_ordinary_answer_is_not_blocked(tmp_path):
    con = imported(tmp_path, "openrouter/google/gemini-x", logged("openrouter/google/gemini-x", text="Done."))
    assert labels(con) == [(0, "none", DETECTOR_VERSION)]


def test_rederive_relabels_old_rows_once_and_audits_each(tmp_path):
    con = imported(tmp_path, "openrouter/google/gemini-x", logged("openrouter/google/gemini-x", error=GEMINI_403))
    # What the old writer stored for this sample: no stop reason, so `blocked` unknown, no rule.
    con.execute("UPDATE sample SET blocked=NULL, block_rule=NULL, block_detector=NULL")
    report = rederive(con)
    assert (report["examined"], report["basis"], report["changed"]) == (1, {"raw": 1}, {"None->1": 1})
    assert labels(con) == [(1, "error.phrase:Gemini blocked the request", DETECTOR_VERSION)]
    audit = con.execute("SELECT detector, basis, old_blocked, new_blocked, new_rule FROM block_rederivation").fetchall()
    assert audit == [(DETECTOR_VERSION, "raw", None, 1, "error.phrase:Gemini blocked the request")]
    assert rederive(con)["examined"] == 0


def test_rederive_without_the_original_record_reaches_the_same_label(tmp_path):
    con = imported(tmp_path, "openrouter/google/gemini-x", logged("openrouter/google/gemini-x", error=GEMINI_403))
    con.execute("UPDATE sample SET raw_id=NULL, blocked=NULL, block_rule=NULL, block_detector=NULL")
    report = rederive(con)
    assert report["basis"] == {"columns": 1}
    assert labels(con) == [(1, "error.phrase:Gemini blocked the request", DETECTOR_VERSION)]


def test_verify_treats_the_block_columns_as_derived(tmp_path):
    spec = importlib.util.spec_from_file_location("research_store", ROOT / "scripts" / "research_store.py")
    research_store = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(research_store)
    con = imported(tmp_path, "openrouter/google/gemini-x", logged("openrouter/google/gemini-x", error=GEMINI_403))
    con.close()
    before = tmp_path / "before.db"
    shutil.copy(tmp_path / "store.db", before)
    con = ingest.connect(tmp_path / "store.db")
    con.execute("UPDATE sample SET blocked=NULL, block_rule=NULL, block_detector=NULL")
    rederive(con)
    con.close()
    report = research_store.verify(tmp_path / "store.db", before)
    assert report["evidence_comparison"]["sample"]["changed_or_missing"] == 0
