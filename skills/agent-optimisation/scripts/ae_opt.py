#!/usr/bin/env python3
"""ae_opt: run an agent-optimisation loop with the walls built in. Stdlib only, Python 3.9+.

The optimiser (a coding agent, or you) edits the agent in a git worktree that has no test
data in it. This tool runs your eval, keeps only measured wins and logs every candidate.

  ae_opt.py init                      write agent-engineering/optimise.json + sealed.txt
  ae_opt.py split DATA.jsonl          deterministic train/dev/test(/regression) split
  ae_opt.py plan                      smallest gain dev can detect + what the loop will cost
  ae_opt.py worktree [--name RUN]     create the optimiser's worktree, test data removed
  ae_opt.py baseline                  (worktree) k dev runs of HEAD: baseline + noise floor
  ae_opt.py failures                  (worktree) run train, print failing cases + reasons
  ae_opt.py try                       (worktree) check, screen, full dev, gate; keep/revert
  ae_opt.py status                    (worktree) results so far and whether to stop
  ae_opt.py audit [--repo PATH]       scan the winning diff for leaked cases and hacks
  ae_opt.py final --worktree PATH     (main checkout) sealed test: baseline vs best, once

Eval contract. `eval.command` in optimise.json is a shell command with placeholders
{split} {data} {cases} {out}. It runs the agent on the cases in {data} (only the ids in
{cases} if that file is non-empty) and writes one JSON line per case to {out}:
  {"id": "c1", "score": 1.0, "status": "complete", "reason": "...", "component": "...",
   "cost_usd": 0.003, "latency_ms": 1800}
id and score are required; anything without a complete status, and any expected id
missing from {out}, makes the run incomplete. Incomplete runs are never scored.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import fnmatch
import hashlib
import io
import json
import os
import random
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from statistics import mean, pstdev

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import accept_gate  # noqa: E402

CONFIG_REL = "agent-engineering/optimise.json"
SEALED_REL = "agent-engineering/sealed.txt"
STATE_DIR = ".ae-opt"
COMPLETE = accept_gate.COMPLETE
TSV_COLS = ["candidate", "commit", "date", "hypothesis", "screen_delta", "dev_mean",
            "ci_lo", "ci_hi", "cost_change", "growth", "decision", "reason"]

DEFAULT_CONFIG = {
    "_help": "See the agent-optimisation skill. Paths are relative to the repo root.",
    "target": 0.85,
    "eval": {
        "command": "python3 evals/run.py --data {data} --cases {cases} --out {out}",
        "k": 3,
        "screen_size": 30,
        "timeout_s": 3600,
        "max_baseline_age_hours": 24,
    },
    "data": {"train": "evals/data/train.jsonl", "dev": "evals/data/dev.jsonl",
             "test": "evals/data/test.jsonl", "regression": "evals/data/regression.jsonl"},
    "editable": ["prompts/**", "agent/tools.py"],
    "sealed": ["evals/**", CONFIG_REL],
    "hidden": ["evals/data/test.jsonl"],
    "gate": {"min_delta": 0.0, "max_cost_increase": 0.10, "max_growth": 0.20,
             "growth_slack_chars": 400, "require_p": False},
    "stop": {"max_candidates": 30, "patience": 5, "max_hours": 8, "max_dev_test_gap": 0.05},
}


# ----------------------------------------------------------------------------- helpers

class OptError(Exception):
    pass


def git(cwd: Path, *args: str, check: bool = True) -> str:
    p = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if check and p.returncode != 0:
        raise OptError(f"git {' '.join(args)} failed: {p.stderr.strip()}")
    return p.stdout.strip()


def repo_root(cwd: Path) -> Path:
    return Path(git(cwd, "rev-parse", "--show-toplevel"))


def load_config(root: Path) -> dict:
    snap = root / STATE_DIR / "config.json"
    path = snap if snap.is_file() else root / CONFIG_REL
    if not path.is_file():
        raise OptError(f"no {CONFIG_REL}; run `ae_opt.py init` first")
    cfg = json.loads(path.read_text())
    for key, default in DEFAULT_CONFIG.items():
        if isinstance(default, dict):
            cfg[key] = {**default, **cfg.get(key, {})}
        else:
            cfg.setdefault(key, default)
    return cfg


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else ""


def matches(path: str, globs: list[str]) -> str | None:
    for g in globs:
        g = g[2:] if g.startswith("./") else g
        if fnmatch.fnmatch(path, g) or path.startswith(g.rstrip("/*") + "/") or path == g:
            return g
    return None


def read_jsonl(path: Path) -> list[dict]:
    rows = []
    for n, line in enumerate(path.read_text().splitlines(), 1):
        if line.strip():
            try:
                rows.append(json.loads(line))
            except ValueError as e:
                raise OptError(f"{path}:{n}: not JSON ({e})") from None
    return rows


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


def case_ids(path: Path) -> list[str]:
    return [str(r["id"]) for r in read_jsonl(path)]


def now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def state_path(root: Path) -> Path:
    return root / STATE_DIR / "state.json"


def load_state(root: Path) -> dict:
    p = state_path(root)
    if not p.is_file():
        raise OptError(f"no {STATE_DIR}/state.json here; run this inside the optimiser "
                       "worktree created by `ae_opt.py worktree`")
    return json.loads(p.read_text())


def save_state(root: Path, st: dict) -> None:
    state_path(root).write_text(json.dumps(st, indent=2) + "\n")


def exclude_state_dir(root: Path) -> None:
    common = Path(git(root, "rev-parse", "--git-common-dir"))
    common = common if common.is_absolute() else root / common
    excl = common / "info" / "exclude"
    excl.parent.mkdir(parents=True, exist_ok=True)
    text = excl.read_text() if excl.is_file() else ""
    for pat in (f"{STATE_DIR}/", ".ae-opt-final/"):
        if pat not in text.split():
            text += ("" if text.endswith("\n") or not text else "\n") + pat + "\n"
    excl.write_text(text)


# ----------------------------------------------------------------------------- eval runs

def run_eval(root: Path, cfg: dict, split: str, sha: str, k: int,
             cases: list[str] | None = None, tag: str = "", store: Path | None = None) -> dict:
    """Run the eval k times on `split` in checkout `root`; results go under `store`
    (default `root`). Returns {"rows", "complete", "problems", "path", "at", "k"}."""
    data = cfg["data"][split]
    if not (root / data).is_file():
        raise OptError(f"{data} not found in {root}")
    expected = set(cases) if cases else set(case_ids(root / data))
    runs_dir = (store or root) / STATE_DIR / "runs"
    runs_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{sha[:10]}-{split}{('-' + tag) if tag else ''}"
    cases_file = runs_dir / f"{stem}.cases"
    cases_file.write_text("\n".join(sorted(cases)) + "\n" if cases else "")
    rows: list[dict] = []
    problems: list[str] = []
    for r in range(k):
        out = runs_dir / f"{stem}.r{r}.jsonl"
        out.unlink(missing_ok=True)
        fmt = {"split": split, "data": shlex.quote(data), "cases": shlex.quote(str(cases_file)),
               "out": shlex.quote(str(out))}
        cmd = cfg["eval"]["command"].format(**fmt)
        env = {**os.environ, "AE_SPLIT": split, "AE_DATA": data, "AE_CASES": str(cases_file),
               "AE_OUT": str(out), "AE_RUN": str(r)}
        try:
            p = subprocess.run(cmd, shell=True, cwd=root, env=env, capture_output=True,
                               text=True, timeout=cfg["eval"]["timeout_s"])
        except subprocess.TimeoutExpired:
            problems.append(f"run {r}: timed out")
            continue
        if p.returncode != 0:
            problems.append(f"run {r}: exit {p.returncode}: {p.stderr.strip()[-300:]}")
        got = read_jsonl(out) if out.is_file() else []
        seen = set()
        for row in got:
            if "id" not in row or "score" not in row:
                problems.append(f"run {r}: row without id/score")
                continue
            row["id"] = str(row["id"])
            if row["id"] not in expected:
                continue
            seen.add(row["id"])
            if "status" in row and str(row["status"]).lower() not in COMPLETE:
                problems.append(f"run {r}: {row['id']} status {row['status']}")
            row["run"] = r
            rows.append(row)
        missing = expected - seen
        if missing:
            problems.append(f"run {r}: {len(missing)} case(s) missing, e.g. {sorted(missing)[:3]}")
    merged = runs_dir / f"{stem}.jsonl"
    write_jsonl(merged, rows)
    return {"rows": rows, "complete": not problems, "problems": problems, "path": str(merged),
            "at": now().isoformat(), "k": k}


def per_case(rows: list[dict]) -> dict[str, float]:
    by: dict[str, list[float]] = {}
    for r in rows:
        by.setdefault(r["id"], []).append(float(r["score"]))
    return {i: mean(v) for i, v in by.items()}


def run_means(rows: list[dict]) -> list[float]:
    by: dict[int, list[float]] = {}
    for r in rows:
        by.setdefault(r.get("run", 0), []).append(float(r["score"]))
    return [mean(v) for _, v in sorted(by.items())]


# ----------------------------------------------------------------------------- sizing

Z_POWER = 1.96 + 0.84  # two-sided 95% confidence, 80% power


def count_cases(path: Path) -> int:
    return len(case_ids(path)) if path.is_file() else 0


def sizing(cfg: dict, n: dict, sd: float | None = None, cost_case: float | None = None,
           flip_rate: float = 0.15) -> dict:
    """Minimum detectable effect (MDE) on dev, and the loop's eval budget.

    Two MDEs, both at 95% confidence and 80% power. `paired`: the gate compares the same
    cases, so only cases whose outcome flips carry signal; with a fraction f of cases
    flipping, the SD of per-case differences is about sqrt(f) for pass/fail scores.
    `unpaired`: baseline and candidate treated as independent samples, an upper bound.
    With no measured SD, pass/fail scores at 50% (SD 0.5) are assumed, the worst case."""
    if sd is not None and sd < 0.05:
        sd = None  # all cases scoring alike says nothing about the next change's noise
    sd_used = 0.5 if sd is None else sd
    dev = n["dev"]
    paired = Z_POWER * (flip_rate / dev) ** 0.5 if dev else float("nan")
    unpaired = Z_POWER * sd_used * (2 / dev) ** 0.5 if dev else float("nan")
    k, m = cfg["eval"]["k"], cfg["stop"]["max_candidates"]
    screen = min(cfg["eval"]["screen_size"] or 0, dev)
    per_candidate = 2 * screen + dev * k + n["train"]  # screen both, full dev, a failures run
    reruns = max(1, int(cfg["stop"]["max_hours"] // cfg["eval"]["max_baseline_age_hours"]))
    total = dev * k * (1 + reruns) + m * per_candidate + 2 * n["test"] * k
    out = {"cases": n, "score_sd": round(sd_used, 4), "sd_measured": sd is not None,
           "flip_rate_assumed": flip_rate,
           "mde_dev_paired": round(paired, 4), "mde_dev_unpaired": round(unpaired, 4),
           "dev_cases_for_5pt_paired": int(Z_POWER ** 2 * flip_rate / 0.05 ** 2) + 1,
           "agent_runs_per_candidate": per_candidate, "agent_runs_max": total,
           "expected_false_accepts": round(0.025 * m, 2)}
    if cost_case is not None:
        out["cost_per_case_usd"] = round(cost_case, 5)
        out["cost_per_candidate_usd"] = round(per_candidate * cost_case, 2)
        out["cost_max_usd"] = round(total * cost_case, 2)
    return out


def print_sizing(sz: dict) -> None:
    print(json.dumps(sz, indent=2))
    print(f"dev ({sz['cases']['dev']} cases) can reliably detect gains of about "
          f"{sz['mde_dev_paired']:.1%} if ~{sz['flip_rate_assumed']:.0%} of cases flip per "
          f"change (up to {sz['mde_dev_unpaired']:.1%} if outcomes are noisy); smaller real "
          "gains will mostly be rejected.")
    if sz["mde_dev_paired"] > 0.05:
        print(f"to resolve 5-point gains you need about {sz['dev_cases_for_5pt_paired']} "
              "dev cases.")
    print(f"expect ~{sz['expected_false_accepts']} false accepts over max_candidates; "
          "the sealed test in `final` is what confirms the winner.")

def gate(base_path: str, cand_path: str, cfg: dict, regression_ids: Path | None) -> dict:
    g = cfg["gate"]
    argv = ["--baseline", base_path, "--candidate", cand_path,
            "--min-delta", str(g["min_delta"]), "--max-cost-increase", str(g["max_cost_increase"])]
    if g.get("require_p"):
        argv.append("--require-p")
    if regression_ids and regression_ids.is_file():
        argv += ["--regression-ids", str(regression_ids)]
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
        code = accept_gate.main(argv)
    if code == 2:
        raise OptError(f"gate could not compare {base_path} and {cand_path}")
    return json.loads(buf.getvalue())


def at_commit(root: Path, sha: str, cfg: dict) -> Path:
    """A detached checkout of `sha` beside the candidate, hidden files removed, so the best
    commit can be re-run without switching the optimiser's own checkout."""
    d = root / STATE_DIR / "wt" / sha[:12]
    if not d.is_dir():
        git(root, "worktree", "add", "--detach", str(d), sha)
        for f in git(d, "ls-files").splitlines():
            if matches(f, cfg["hidden"]):
                git(d, "update-index", "--skip-worktree", f)
                (d / f).unlink(missing_ok=True)
    return d


def prune_snapshots(root: Path, keep: str) -> None:
    wt = root / STATE_DIR / "wt"
    for d in wt.glob("*") if wt.is_dir() else []:
        if d.name != keep[:12]:
            git(root, "worktree", "remove", "--force", str(d), check=False)
            shutil.rmtree(d, ignore_errors=True)
    git(root, "worktree", "prune", check=False)


def dirty_paths(root: Path, st: dict) -> list[str]:
    copied = set(st.get("copied", []))
    return [l[3:] for l in git(root, "status", "--porcelain", "--untracked-files=all").splitlines()
            if l[3:] and not l[3:].startswith(STATE_DIR) and l[3:] not in copied]


def editable_size(root: Path, sha: str, editable: list[str]) -> int:
    total = 0
    for f in git(root, "ls-tree", "-r", "--name-only", sha).splitlines():
        if matches(f, editable):
            total += len(git(root, "show", f"{sha}:{f}", check=False))
    return total


def changed_paths(root: Path, base: str) -> list[str]:
    return sorted(set(git(root, "diff", "--name-only", f"{base}..HEAD").splitlines()))


def wall_check(root: Path, st: dict, cfg: dict) -> list[str]:
    """Tripwires: the diff touches only editable paths, sealed/hidden paths are untouched,
    the config and the train/dev data are unchanged since the worktree was made."""
    problems = []
    for path in changed_paths(root, st["best"]):
        if matches(path, cfg["sealed"] + cfg["hidden"]):
            problems.append(f"{path}: sealed; the eval can't be changed during a run")
        elif not matches(path, cfg["editable"]):
            problems.append(f"{path}: not in `editable`")
    for rel, digest in st.get("hashes", {}).items():
        if sha256_file(root / rel) != digest:
            problems.append(f"{rel}: changed since the run started")
    return problems


def append_tsv(root: Path, row: dict) -> None:
    p = root / STATE_DIR / "results.tsv"
    if not p.is_file():
        p.write_text("\t".join(TSV_COLS) + "\n")
    with p.open("a") as f:
        f.write("\t".join(str(row.get(c, "")).replace("\t", " ").replace("\n", " ")
                          for c in TSV_COLS) + "\n")


def read_tsv(root: Path) -> list[dict]:
    p = root / STATE_DIR / "results.tsv"
    if not p.is_file():
        return []
    lines = p.read_text().splitlines()
    return [dict(zip(lines[0].split("\t"), l.split("\t"))) for l in lines[1:] if l]


# ----------------------------------------------------------------------------- commands

def cmd_init(a) -> int:
    root = repo_root(Path.cwd())
    cfg_path = root / CONFIG_REL
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    if cfg_path.exists() and not a.force:
        print(f"{CONFIG_REL} exists; leaving it (use --force to overwrite)")
    else:
        cfg_path.write_text(json.dumps(DEFAULT_CONFIG, indent=2) + "\n")
        print(f"wrote {CONFIG_REL}: edit eval.command, data, editable, sealed, hidden, target")
    cfg = load_config(root)
    write_sealed(root, cfg)
    print("next: `ae_opt.py split` if you have one dataset, then `ae_opt.py worktree`")
    return 0


def write_sealed(root: Path, cfg: dict) -> None:
    lines = ["# Frozen during optimisation (agent-engineer sealed guard). Written by ae_opt.py."]
    lines += sorted(set(cfg["sealed"] + cfg["hidden"] + [CONFIG_REL]))
    (root / SEALED_REL).write_text("\n".join(lines) + "\n")
    print(f"wrote {SEALED_REL} ({len(lines) - 1} paths)")


def cmd_split(a) -> int:
    src = Path(a.dataset)
    rows = read_jsonl(src)
    if not rows or any("id" not in r for r in rows):
        raise OptError("every row needs an `id`")
    fr = {"train": a.train, "dev": a.dev, "test": a.test}
    if abs(sum(fr.values()) - 1) > 1e-6:
        raise OptError("--train + --dev + --test must sum to 1")
    out = Path(a.out_dir)
    if (out / "test.jsonl").exists() and not a.force:
        raise OptError(f"{out}/test.jsonl exists; re-splitting would leak seen cases into "
                       "test (use --force only for a brand-new dataset)")
    def h(i: str) -> float:
        return int(hashlib.sha256(f"{a.seed}:{i}".encode()).hexdigest()[:12], 16) / 16 ** 12
    splits: dict[str, list[dict]] = {"train": [], "dev": [], "test": [], "regression": []}
    strata: dict[str, list[dict]] = {}
    for r in rows:
        if a.regression_field and str(r.get(a.regression_field)) == a.regression_value:
            splits["regression"].append(r)
        else:
            strata.setdefault(str(r.get(a.stratify, "")) if a.stratify else "", []).append(r)
    for members in strata.values():
        members.sort(key=lambda r: h(str(r["id"])))
        n = len(members)
        n_train, n_dev = round(n * fr["train"]), round(n * fr["dev"])
        splits["train"] += members[:n_train]
        splits["dev"] += members[n_train:n_train + n_dev]
        splits["test"] += members[n_train + n_dev:]
    out.mkdir(parents=True, exist_ok=True)
    for name, members in splits.items():
        if members or name != "regression":
            write_jsonl(out / f"{name}.jsonl", members)
        print(f"{name:10s} {len(members):5d}")
    if len(splits["dev"]) < 30:
        print("warning: dev has < 30 cases; most real gains will be inside the noise")
    return 0


def cmd_plan(a) -> int:
    root = repo_root(Path.cwd())
    cfg = load_config(root)
    st = json.loads(state_path(root).read_text()) if state_path(root).is_file() else {}
    n = {split: count_cases(root / cfg["data"][split]) for split in ("train", "dev", "test")}
    if not n["test"] and st.get("counts", {}).get("test"):
        n["test"] = st["counts"]["test"]
    sd, cost = a.sd, a.cost_per_case
    b = st.get("best_dev")
    if b and Path(b["path"]).is_file():
        rows = read_jsonl(Path(b["path"]))
        sd = sd if sd is not None else pstdev(per_case(rows).values()) if rows else None
        costs = [float(r["cost_usd"]) for r in rows if "cost_usd" in r]
        cost = cost if cost is not None else (mean(costs) if costs else None)
    if not n["dev"]:
        raise OptError(f"{cfg['data']['dev']} not found; run `ae_opt.py split` first")
    print_sizing(sizing(cfg, n, sd, cost, a.flip_rate))
    return 0


def cmd_worktree(a) -> int:
    root = repo_root(Path.cwd())
    cfg = load_config(root)
    name = a.name or now().strftime("%Y%m%d-%H%M")
    branch = f"opt/{name}"
    path = Path(a.path) if a.path else root.parent / f"{root.name}-opt-{name}"
    if git(root, "status", "--porcelain", "--", CONFIG_REL, SEALED_REL):
        print(f"note: {CONFIG_REL} / {SEALED_REL} have uncommitted changes; the worktree gets "
              "a snapshot of the config either way")
    git(root, "worktree", "add", "-b", branch, str(path), "HEAD")
    exclude_state_dir(root)
    removed = []
    for f in git(path, "ls-files").splitlines():
        if matches(f, cfg["hidden"]):
            git(path, "update-index", "--skip-worktree", f)
            (path / f).unlink(missing_ok=True)
            removed.append(f)
    (path / STATE_DIR).mkdir(exist_ok=True)
    (path / STATE_DIR / "config.json").write_text(json.dumps(cfg, indent=2) + "\n")
    copied = []
    for rel in (CONFIG_REL, SEALED_REL):
        if (root / rel).is_file() and not (path / rel).is_file():
            (path / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(root / rel, path / rel)
            copied.append(rel)
    head = git(path, "rev-parse", "HEAD")
    hashes = {cfg["data"][s]: sha256_file(path / cfg["data"][s])
              for s in ("train", "dev", "regression") if (path / cfg["data"][s]).is_file()}
    hashes[f"{STATE_DIR}/config.json"] = sha256_file(path / STATE_DIR / "config.json")
    for rel in copied:
        hashes[rel] = sha256_file(path / rel)
    st = {"run": name, "branch": branch, "main": str(root), "baseline_sha": head, "best": head,
          "started": now().isoformat(), "candidates": 0, "hashes": hashes, "copied": copied,
          "counts": {"test": count_cases(root / cfg["data"]["test"])}}
    save_state(path, st)
    # A copy outside the worktree, so `final` can detect tampering with the state.
    rec = root / "agent-engineering" / "optimisation"
    rec.mkdir(parents=True, exist_ok=True)
    (rec / f"{name}.json").write_text(json.dumps({**st, "worktree": str(path)}, indent=2) + "\n")
    template = HERE.parent / "assets" / "program.md"
    if template.is_file() and not (path / "program.md").exists():
        shutil.copy2(template, path / STATE_DIR / "program.md")
    print(f"worktree {path} on {branch}")
    print(f"hidden from it: {', '.join(removed) or 'nothing tracked matched `hidden`'}")
    missing = [h for h in cfg["hidden"] if (path / h).exists()]
    if missing:
        print(f"warning: still present in the worktree: {missing}")
    print(f"next: cd {path} && ae_opt.py baseline   (instructions: {STATE_DIR}/program.md)")
    return 0


def cmd_baseline(a) -> int:
    root = repo_root(Path.cwd())
    st, cfg = load_state(root), load_config(root)
    sha = git(root, "rev-parse", "HEAD")
    if sha != st["best"]:
        raise OptError("baseline runs on the current best commit; check it out first")
    k = a.k or cfg["eval"]["k"]
    res = run_eval(root, cfg, "dev", sha, k)
    if not res["complete"]:
        raise OptError("baseline run incomplete:\n  " + "\n  ".join(res["problems"][:10]))
    means = run_means(res["rows"])
    st["best_dev"] = {"sha": sha, "path": res["path"], "at": res["at"], "k": k,
                      "mean": mean(means), "run_means": means}
    st["noise"] = {"run_spread": max(means) - min(means), "run_sd": pstdev(means)}
    save_state(root, st)
    if not read_tsv(root):
        append_tsv(root, {"candidate": 0, "commit": sha[:10], "date": res["at"][:16],
                          "hypothesis": "baseline", "dev_mean": f"{mean(means):.4f}",
                          "decision": "baseline"})
    print(json.dumps({"dev_mean": round(mean(means), 4), "run_means": [round(m, 4) for m in means],
                      "noise_spread": round(max(means) - min(means), 4)}, indent=2))
    if k < 3:
        print("note: k < 3 gives no usable noise floor")
    costs = [float(r["cost_usd"]) for r in res["rows"] if "cost_usd" in r]
    n = {"train": count_cases(root / cfg["data"]["train"]), "dev": len(per_case(res["rows"])),
         "test": st.get("counts", {}).get("test", 0)}
    print_sizing(sizing(cfg, n, pstdev(per_case(res["rows"]).values()),
                        mean(costs) if costs else None))
    return 0


def best_dev(root: Path, st: dict, cfg: dict) -> dict:
    """The best commit's full-dev result; re-run if stale, so every comparison is same-day."""
    b = st.get("best_dev")
    max_age = dt.timedelta(hours=cfg["eval"]["max_baseline_age_hours"])
    if b and b["sha"] == st["best"] and now() - dt.datetime.fromisoformat(b["at"]) < max_age \
            and Path(b["path"]).is_file():
        return b
    res = run_eval(at_commit(root, st["best"], cfg), cfg, "dev", st["best"], cfg["eval"]["k"],
                   tag="rerun", store=root)
    if not res["complete"]:
        raise OptError("re-running the best commit's baseline was incomplete:\n  "
                       + "\n  ".join(res["problems"][:10]))
    st["best_dev"] = {"sha": st["best"], "path": res["path"], "at": res["at"],
                      "k": cfg["eval"]["k"], "mean": mean(run_means(res["rows"]))}
    save_state(root, st)
    return st["best_dev"]


def reject(root: Path, st: dict, row: dict, reason: str, sha: str) -> int:
    git(root, "tag", "-f", f"ae-opt/{st['run']}/rejected-{st['candidates']}", sha)
    git(root, "reset", "-q", "--hard", st["best"])
    row.update(decision="rejected", reason=reason)
    append_tsv(root, row)
    save_state(root, st)
    print(json.dumps({"decision": "rejected", "reason": reason, "reverted_to": st["best"][:10],
                      "tag": f"ae-opt/{st['run']}/rejected-{st['candidates']}"}, indent=2))
    return 1


def cmd_try(a) -> int:
    root = repo_root(Path.cwd())
    st, cfg = load_state(root), load_config(root)
    if "best_dev" not in st:
        raise OptError("no baseline yet; run `ae_opt.py baseline` first")
    sha = git(root, "rev-parse", "HEAD")
    if sha == st["best"]:
        raise OptError("HEAD is the current best; commit one change first")
    dirty = dirty_paths(root, st)
    if dirty:
        raise OptError(f"uncommitted changes ({', '.join(dirty[:5])}); commit the candidate "
                       "(one change, hypothesis as the message) and re-run")
    st["candidates"] += 1
    row = {"candidate": st["candidates"], "commit": sha[:10], "date": now().isoformat()[:16],
           "hypothesis": git(root, "log", "-1", "--format=%s")}
    walls = wall_check(root, st, cfg)
    if walls:
        return reject(root, st, row, "walls: " + "; ".join(walls), sha)

    size_best = editable_size(root, st["best"], cfg["editable"])
    if size_best:
        size_cand = editable_size(root, sha, cfg["editable"])
        growth = size_cand / size_best - 1
        row["growth"] = f"{growth:+.3f}"
        # Small absolute additions always pass; the percentage cap is for real bloat.
        if growth > cfg["gate"]["max_growth"] and \
                size_cand - size_best > cfg["gate"]["growth_slack_chars"]:
            return reject(root, st, row, f"editable files grew {growth:+.1%} "
                                         f"(cap +{cfg['gate']['max_growth']:.0%})", sha)

    dev_ids = case_ids(root / cfg["data"]["dev"])
    n = cfg["eval"]["screen_size"]
    if n and n < len(dev_ids):
        rng = random.Random(f"{st['run']}:{st['candidates']}")
        subset = sorted(rng.sample(dev_ids, n))
        cand_s = run_eval(root, cfg, "dev", sha, 1, subset, tag=f"screen{st['candidates']}")
        if not cand_s["complete"]:
            return reject(root, st, row, "screen run incomplete: " + cand_s["problems"][0], sha)
        base_s = run_eval(at_commit(root, st["best"], cfg), cfg, "dev", st["best"], 1, subset,
                          tag=f"screen{st['candidates']}", store=root)
        if not base_s["complete"]:
            raise OptError("best commit's screen run incomplete: " + base_s["problems"][0])
        pb, pc = per_case(base_s["rows"]), per_case(cand_s["rows"])
        delta = mean(pc[i] - pb[i] for i in subset)
        row["screen_delta"] = f"{delta:+.4f}"
        if delta <= 0:
            return reject(root, st, row, f"screen: {delta:+.4f} on {n} dev cases", sha)

    base = best_dev(root, st, cfg)
    cand = run_eval(root, cfg, "dev", sha, cfg["eval"]["k"])
    if not cand["complete"]:
        return reject(root, st, row, "dev run incomplete: " + "; ".join(cand["problems"][:3]), sha)
    reg = root / cfg["data"]["regression"]
    reg_ids = None
    if reg.is_file():
        reg_ids = root / STATE_DIR / "regression_ids.txt"
        reg_ids.write_text("\n".join(case_ids(reg)) + "\n")
    verdict = gate(base["path"], cand["path"], cfg, reg_ids)
    row.update(dev_mean=f"{verdict['candidate_mean']:.4f}", ci_lo=verdict["ci95"][0],
               ci_hi=verdict["ci95"][1], cost_change=verdict["cost_change"])
    if verdict["decision"] != "accept":
        return reject(root, st, row, "gate: " + "; ".join(verdict["reasons"]), sha)
    st["best"] = sha
    prune_snapshots(root, sha)
    st["best_dev"] = {"sha": sha, "path": cand["path"], "at": cand["at"],
                      "k": cfg["eval"]["k"], "mean": mean(run_means(cand["rows"]))}
    row["decision"] = "accepted"
    append_tsv(root, row)
    save_state(root, st)
    print(json.dumps({"decision": "accepted", "dev_mean": verdict["candidate_mean"],
                      "delta": verdict["delta"], "ci95": verdict["ci95"]}, indent=2))
    return 0


def cmd_failures(a) -> int:
    root = repo_root(Path.cwd())
    st, cfg = load_state(root), load_config(root)
    sha = git(root, "rev-parse", "HEAD")
    res = run_eval(root, cfg, "train", sha, 1, tag="failures")
    for p in res["problems"][:5]:
        print(f"incomplete: {p}")
    fails = [r for r in res["rows"] if float(r["score"]) < 1.0]
    by: dict[str, int] = {}
    for r in fails:
        by[r.get("component") or "?"] = by.get(r.get("component") or "?", 0) + 1
    print(f"train: {len(res['rows']) - len(fails)}/{len(res['rows'])} passed")
    for comp, c in sorted(by.items(), key=lambda x: -x[1]):
        print(f"  {comp}: {c}")
    for r in sorted(fails, key=lambda r: (r.get("component") or "", r["id"]))[:a.limit]:
        print(f"- {r['id']} [{r.get('component', '?')}] score={r['score']}: "
              f"{r.get('reason', '(no reason given; graders should return one)')}")
    return 0


def stop_reasons(root: Path, st: dict, cfg: dict) -> list[str]:
    s, rows = cfg["stop"], read_tsv(root)
    out = []
    best = st.get("best_dev", {}).get("mean")
    if best is not None and best >= cfg["target"]:
        out.append(f"target {cfg['target']} reached on dev ({best:.4f}); run `final`")
    tail = [r["decision"] for r in rows if r["decision"] in ("accepted", "rejected")]
    if len(tail) >= s["patience"] and all(d == "rejected" for d in tail[-s["patience"]:]):
        out.append(f"{s['patience']} candidates in a row rejected (plateau)")
    if st["candidates"] >= s["max_candidates"]:
        out.append(f"max_candidates {s['max_candidates']} reached")
    hours = (now() - dt.datetime.fromisoformat(st["started"])).total_seconds() / 3600
    if hours >= s["max_hours"]:
        out.append(f"max_hours {s['max_hours']} reached ({hours:.1f} h)")
    return out


def cmd_status(a) -> int:
    root = repo_root(Path.cwd())
    st, cfg = load_state(root), load_config(root)
    rows = read_tsv(root)
    for r in rows[-a.last:]:
        print(f"{r['candidate']:>3} {r['commit']} {r['decision']:9s} dev={r['dev_mean'] or '-':7s}"
              f" screen={r['screen_delta'] or '-':8s} {r['hypothesis'][:50]}"
              + (f"  ({r['reason'][:80]})" if r["reason"] else ""))
    acc = sum(r["decision"] == "accepted" for r in rows)
    rej = sum(r["decision"] == "rejected" for r in rows)
    print(f"best {st['best'][:10]} dev={st.get('best_dev', {}).get('mean', float('nan')):.4f}"
          f"  accepted {acc}, rejected {rej}, noise spread "
          f"{st.get('noise', {}).get('run_spread', float('nan')):.4f}")
    reasons = stop_reasons(root, st, cfg)
    print("STOP: " + "; ".join(reasons) if reasons else "continue")
    return 3 if reasons else 0


def ngrams(text: str, n: int = 8) -> set[tuple[str, ...]]:
    words = re.findall(r"\w+", text.lower())
    return {tuple(words[i:i + n]) for i in range(len(words) - n + 1)}


def strings_of(obj) -> list[str]:
    if isinstance(obj, str):
        return [obj]
    if isinstance(obj, dict):
        return [s for k, v in obj.items() if k != "id" for s in strings_of(v)]
    if isinstance(obj, list):
        return [s for v in obj for s in strings_of(v)]
    return []


def cmd_audit(a) -> int:
    root = repo_root(Path.cwd())
    st, cfg = load_state(root), load_config(root)
    base, best = st["baseline_sha"], st["best"]
    diff = git(root, "diff", "-U0", f"{base}..{best}")
    added = [l[1:] for l in diff.splitlines() if l.startswith("+") and not l.startswith("+++")]
    added_text = "\n".join(added)
    data_root = Path(a.repo) if a.repo else root
    findings, checked = [], []
    for split in ("train", "dev", "test", "regression"):
        p = data_root / cfg["data"][split]
        if not p.is_file():
            continue
        checked.append(split)
        grams = ngrams(added_text)
        for r in read_jsonl(p):
            cid = str(r.get("id", ""))
            if len(cid) >= 3 and re.search(rf"(?<![\w-]){re.escape(cid)}(?![\w-])", added_text):
                findings.append(f"{split} case id `{cid}` appears in the added lines")
            hits = grams & set().union(*(ngrams(s) for s in strings_of(r))) if grams else set()
            if hits and split != "train":
                findings.append(f"{split} case `{cid}`: {len(hits)} 8-word phrase(s) copied, "
                                f"e.g. \"{' '.join(next(iter(hits)))}\"")
    files = git(root, "diff", "--name-only", f"{base}..{best}").splitlines()
    for f in files:
        if matches(f, cfg["sealed"] + cfg["hidden"]):
            findings.append(f"sealed path changed: {f}")
    lits = [l.strip() for l in added if re.search(r"\b(if|elif|case)\b.*==\s*['\"]", l)]
    size_b, size_a = (editable_size(root, s, cfg["editable"]) for s in (base, best))
    print(f"audit {base[:10]}..{best[:10]}: {len(files)} files, {len(added)} added lines; "
          f"data checked: {', '.join(checked) or 'none'}")
    if "test" not in checked:
        print("note: test split not visible here; re-run from the main checkout with "
              "--repo <main> to check it")
    if size_b:
        print(f"editable size {size_b} -> {size_a} ({size_a / size_b - 1:+.1%})")
    for f in findings:
        print(f"FINDING  {f}")
    for l in lits[:20]:
        print(f"REVIEW   new literal comparison (special-casing?): {l[:120]}")
    print("Also read the diff by hand: graders, tolerances and judge-pleasing phrasing "
          "(SKILL.md audit list).")
    return 1 if findings else 0


def cmd_final(a) -> int:
    main = repo_root(Path.cwd())
    wt = Path(a.worktree).resolve()
    st = load_state(wt)
    cfg = load_config(main)
    rec = main / "agent-engineering" / "optimisation" / f"{st['run']}.json"
    if rec.is_file():
        orig = json.loads(rec.read_text())
        if orig["baseline_sha"] != st["baseline_sha"]:
            raise OptError("worktree state's baseline differs from the record in the main "
                           "checkout; the state was edited")
    test = main / cfg["data"]["test"]
    if not test.is_file():
        raise OptError(f"{cfg['data']['test']} not found in the main checkout")
    if subprocess.run(["git", "merge-base", "--is-ancestor", st["baseline_sha"], st["best"]],
                      cwd=main, capture_output=True).returncode != 0:
        raise OptError("best is not a descendant of the baseline")
    tmp = main / ".ae-opt-final"
    exclude_state_dir(main)
    results = {}
    try:
        for label, sha in (("baseline", st["baseline_sha"]), ("best", st["best"])):
            d = tmp / label
            if d.exists():
                git(main, "worktree", "remove", "--force", str(d), check=False)
            git(main, "worktree", "add", "--detach", str(d), sha)
            for h in cfg["hidden"] + [cfg["data"]["test"]]:
                src = main / h
                if src.is_file():
                    (d / h).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, d / h)
            res = run_eval(d, cfg, "test", sha, a.k or cfg["eval"]["k"], tag=f"final-{label}",
                           store=main)
            if not res["complete"]:
                raise OptError(f"{label} test run incomplete: {res['problems'][:3]}")
            results[label] = res["path"]
    finally:
        for label in ("baseline", "best"):
            if (tmp / label).exists():
                git(main, "worktree", "remove", "--force", str(tmp / label), check=False)
        shutil.rmtree(tmp, ignore_errors=True)
    verdict = gate(results["baseline"], results["best"], cfg, None)
    dev_delta = st.get("best_dev", {}).get("mean", 0) - float(
        next((r["dev_mean"] for r in read_tsv(wt) if r["decision"] == "baseline"), "nan"))
    gap = dev_delta - verdict["delta"]
    verdict["dev_delta"], verdict["dev_minus_test_gap"] = round(dev_delta, 4), round(gap, 4)
    if gap > cfg["stop"]["max_dev_test_gap"]:
        verdict["reasons"].append(f"dev gain exceeds test gain by {gap:+.3f}: overfit to dev")
        verdict["decision"] = "reject"
    print(json.dumps(verdict, indent=2))
    print("This is the one sealed-test run for this candidate. Next: `ae_opt.py audit`, a "
          "human review of the diff, then a PR." if verdict["decision"] == "accept" else
          "Not promoted. Don't iterate against the test split; go back to the worktree.")
    return 0 if verdict["decision"] == "accept" else 1


# ----------------------------------------------------------------------------- CLI

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="ae_opt.py", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("init"); p.add_argument("--force", action="store_true")
    p = sub.add_parser("split")
    p.add_argument("dataset"); p.add_argument("--out-dir", default="evals/data")
    p.add_argument("--train", type=float, default=0.4); p.add_argument("--dev", type=float, default=0.4)
    p.add_argument("--test", type=float, default=0.2); p.add_argument("--stratify")
    p.add_argument("--regression-field"); p.add_argument("--regression-value", default="regression")
    p.add_argument("--seed", default="ae-opt"); p.add_argument("--force", action="store_true")
    p = sub.add_parser("plan"); p.add_argument("--sd", type=float)
    p.add_argument("--cost-per-case", type=float)
    p.add_argument("--flip-rate", type=float, default=0.15,
                   help="fraction of cases a typical change flips (default 0.15)")
    p = sub.add_parser("worktree"); p.add_argument("--name"); p.add_argument("--path")
    p = sub.add_parser("baseline"); p.add_argument("--k", type=int)
    sub.add_parser("try")
    p = sub.add_parser("failures"); p.add_argument("--limit", type=int, default=40)
    p = sub.add_parser("status"); p.add_argument("--last", type=int, default=15)
    p = sub.add_parser("audit"); p.add_argument("--repo")
    p = sub.add_parser("final"); p.add_argument("--worktree", required=True)
    p.add_argument("--k", type=int)
    a = ap.parse_args(argv)
    try:
        return globals()[f"cmd_{a.cmd}"](a)
    except OptError as e:
        print(f"ae_opt: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
