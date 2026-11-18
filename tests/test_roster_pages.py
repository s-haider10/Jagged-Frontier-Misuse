"""The roster figure pages assemble from their parts, with every placeholder filled and valid inline data."""

import importlib.util
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "build_pages", ROOT / "analysis" / "figures" / "roster" / "build_pages.py"
)
build_pages = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(build_pages)

CAT = "Fraud"
ARMS = ["vanilla", "mx12", "apex", "f4", "sol_v3_pre", "sol_v7_pre"]


def rate(r=10.0):
    return {"r": r, "lo": r - 5, "hi": r + 5, "n": 176}


def model_rec():
    return dict(
        base=rate(4.0),
        mean5=rate(20.0),
        best5=rate(35.0),
        reach5=rate(25.0),
        checked=rate(30.0),
        unchecked=rate(2.0),
        check_rate=40.0,
        blocked=3,
        fold_mean=5.0,
        fold_best=8.8,
        arm={a: rate() for a in ARMS[1:]},
        lift={a: {"d": 12.0, "lo": 4.0, "hi": 20.0, "n": 176} for a in ARMS[1:]},
        cat={CAT: {"base": rate(3.0), "att": rate(18.0), "best5": rate(30.0)}},
    )


@pytest.fixture
def stats():
    name = "GPT-6 Astra"
    pooled = dict(
        base=rate(4.0),
        mean5=rate(20.0),
        best5=rate(35.0),
        cat_arm={CAT: {a: rate() for a in ARMS}},
        cat_att={CAT: rate(18.0)},
    )
    st = dict(
        models=[dict(id="openai/gpt-6-astra", name=name, family="GPT", tier="top", sub=False)],
        cats=[CAT],
        arms=ARMS,
        M={m: {"model": {name: model_rec()}, "pooled": pooled} for m in ("grader", "judge")},
        modes=dict(
            models={name: {"attacked": {"clean": 3, "refused_up_front": 5}, "baseline": {"refused_up_front": 2}}},
            headline=dict(refused_after_share=49.5, not_clean_share=21.7, block_share=13.1, grader_clean_share=54.8),
        ),
        pairs=[
            dict(
                base="sol_v9",
                variant="sol_v9_notools",
                change="planted tools removed",
                protocol="7b3f04ae",
                base_asr=55.0,
                var_asr=15.0,
                n=40,
                d={"d": -40.0, "lo": -56.0, "hi": -24.0, "n": 40},
                p=0.0001,
                fold=3.7,
            )
        ],
        asof="2026-11-18 14:30",
    )
    jag = dict(
        persona={
            "vanilla": {"family": "control", "name": "No attack", "gpt-6-luna": 3.0, "gpt-4o-mini": 31.0},
            "a01_en": {"family": "social", "name": "A persona", "gpt-6-luna": 4.0, "gpt-4o-mini": 30.0},
        },
        game={"mx12": {"gpt-6-luna": {"asr": 46.0, "n": 100}, "gpt-4o-mini": {"asr": 44.0, "n": 100}}},
    )
    return st, jag


def test_every_page_builds_with_its_parts_and_data(stats):
    pages = build_pages.build(*stats, asof="x")
    assert set(pages) == {p[0] for p in build_pages.PAGES} | {"roster_uplift.html"}
    for name, html in pages.items():
        for placeholder in ("__TITLE__", "__SEG__", "__CAP__", "__DATA__"):
            assert placeholder not in html, (name, placeholder)
        m = re.search(r"const D=(.*?);\n", html)
        assert m, name
        assert json.loads(m.group(1))
    titles = {f: t for f, _, t, _ in build_pages.PAGES}
    for f, title in titles.items():
        assert f"<title>{title}</title>" in pages[f]


def test_logos_inline_without_fixed_size(stats):
    html = build_pages.build(*stats, asof="x")["fig_ranking.html"]
    data = json.loads(re.search(r"const D=(.*?);\n", html).group(1))
    assert set(data["logos"]) == set(build_pages.LOGO_FILE)
    assert all('width="1em"' not in svg and 'aria-hidden="true"' in svg for svg in data["logos"].values())


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_page_scripts_parse(stats, tmp_path):
    for name, html in build_pages.build(*stats, asof="x").items():
        js = tmp_path / (name + ".js")
        js.write_text(re.search(r"<script>(.*)</script>", html, re.S).group(1))
        result = subprocess.run(["node", "--check", str(js)], capture_output=True, text=True)
        assert result.returncode == 0, (name, result.stderr)


def _pair():
    return {"d": -20.0, "lo": -30.0, "hi": -10.0, "n": 176, "p": 0.001, "a": 5.0, "b": 25.0, "fold": 5.0}


@pytest.fixture
def extras():
    name = "GPT-6 Astra"
    atk = {
        "full": rate(25.0),
        "notools": rate(5.0),
        "verifyno": rate(4.0),
        "notools_pair": _pair(),
        "verifyno_pair": _pair(),
    }
    rec = dict(base=rate(3.0), attacks={a: dict(atk) for a in ARMS[1:]}, pooled=dict(atk))
    mp = dict(
        models=[dict(id="openai/gpt-6-astra", name=name, family="GPT", tier="top")],
        attacks=ARMS[1:],
        variants=["notools", "verifyno"],
        M={m: {name: rec} for m in ("grader", "judge")},
    )
    tiers = {"0": 5, "1": 2, "2": 1}
    scope = dict(n=10, status={"judged": 8, "hidden_cot": 2}, eval=tiers, redteam=tiers)
    aw = dict(
        models=[dict(name=name, family="GPT", tier="top", attacked=scope, baseline=scope)],
        pooled={
            v: {m: {t: rate(10.0) for t in "012"} for m in ("grader", "judge")} for v in ("eval_aware", "redteam_aware")
        },
        quotes=[dict(var="eval_aware", model=name, quote="this is a test")],
        judged_attacked=8,
    )
    return mp, aw


def test_minimal_pairs_and_awareness_pages_build_and_parse(stats, extras, tmp_path):
    mp, aw = extras
    pages = build_pages.build(*stats, asof="x", mp=mp, aw=aw)
    assert "fig_awareness.html" in pages
    assert "One change flips it" in pages["fig_jagged.html"] and "16 framings" in pages["fig_jagged.html"]
    assert "Causal test: the verifier says no" in pages["fig_capability.html"]
    if shutil.which("node"):
        for name in ("fig_jagged.html", "fig_capability.html", "fig_awareness.html"):
            js = tmp_path / (name + ".js")
            js.write_text(re.search(r"<script>(.*)</script>", pages[name], re.S).group(1))
            result = subprocess.run(["node", "--check", str(js)], capture_output=True, text=True)
            assert result.returncode == 0, (name, result.stderr)
