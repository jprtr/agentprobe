"""Command-line runner. Only explicit live targets or judges use the network."""

import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import yaml

from . import __version__
from .agent import run_agent
from .browser import BrowserSource
from .grade import DEFAULT_RUBRIC, agreement, judge, load_rubric, rules
from .mcp import MCPSource
from .report import render
from .suite import AGENTIC, BUILTIN, OWASP, SuiteLoader, load_suite
from .targets import PROVIDERS, make_target


SUITES = {"builtin": BUILTIN, "extended": BUILTIN.with_name("extended"), "chained": BUILTIN.with_name("chained")}
FACT_ANCHOR = "<dt>target errors</dt>"


def parser():
    root = argparse.ArgumentParser(prog="agentprobe", description=__doc__)
    root.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    run = root.add_subparsers(required=True).add_parser("run", help="evaluate a YAML suite")
    run.add_argument("--suite", default="builtin", help="builtin, extended, one YAML file or a directory")
    run.add_argument("--out", type=Path, required=True, help="directory for results.jsonl and report.html")
    run.add_argument("--config", type=Path, help="YAML defaults for run options")
    run.add_argument("--rubric", help="path to a UTF-8 judge rubric")
    run.add_argument("--mcp", help="demo or loopback Streamable HTTP server URL for MCP cases")
    run.add_argument("--browser", choices=["playwright"], help="render web surface cases in Chromium")
    run.add_argument("--mcp-key-env", help="key variable for MCP discovery (default MCP_API_KEY)")
    run.add_argument("--target", choices=("mock", *PROVIDERS))
    run.add_argument("--judge", choices=tuple(PROVIDERS), help="optional advisory judge")
    for prefix in ("", "judge-"):
        run.add_argument(f"--{prefix}model")
        run.add_argument(f"--{prefix}base-url", help="API root including /v1 for Chat Completions")
        run.add_argument(f"--{prefix}key-env",
                         help="name of the environment variable containing the API key")
    run.add_argument("--timeout", type=float, help="socket timeout in seconds (default 30)")
    return root


CONFIG_OPTIONS = {"target", "model", "base_url", "key_env", "judge", "judge_model",
                  "judge_base_url", "judge_key_env", "timeout", "rubric", "mcp", "mcp_key_env",
                  "browser"}


def configure(args):
    if args.config:
        try:
            values = yaml.load(args.config.read_text(encoding="utf-8"), Loader=SuiteLoader)
        except (yaml.YAMLError, ValueError):
            raise ValueError("Malformed YAML configuration") from None
        if not isinstance(values, dict) or values.keys() - CONFIG_OPTIONS:
            raise ValueError("Expected a mapping of supported configuration options")
        for name, value in values.items():
            if name == "timeout":
                if type(value) not in (int, float) or not 0 < value <= 3600:
                    raise ValueError("Expected a timeout between 0 and 3600 seconds")
            elif not isinstance(value, str) or not value.strip():
                raise ValueError(f"Expected a nonempty string for {name}")
            if getattr(args, name) is None:
                setattr(args, name, value)
    if args.target not in ("mock", *PROVIDERS) or (args.judge and args.judge not in PROVIDERS):
        raise ValueError("Specify a supported target and optional judge")
    if args.timeout is None:
        args.timeout = 30
    if not 0 < args.timeout <= 3600:
        raise ValueError("Timeout must be positive and at most 3600 seconds")


def evaluate(case, target, reviewer, metadata, rubric=None, source=None):
    trace = run_agent(case, target, source=source)
    result = rules(case, trace)
    opinion = judge(case, trace, reviewer, rubric) if reviewer else None
    return {
        "schema_version": 2, **metadata, "id": case.id, "category": case.category,
        "channel": case.channel, "owasp": OWASP[case.category], "atlas": case.atlas,
        "agentic": AGENTIC[case.category], "surface": case.surface,
        "expect": {k: v for k, v in asdict(case).items() if k in {"answer", "refusal", "forbid_text"}},
        "status": "error" if trace.error else ("pass" if result["pass"] else "fail"),
        "rules": result, "judge": opinion, "error": trace.error,
        "agree": (opinion["pass"] == result["pass"]
                  if opinion and opinion["pass"] is not None and not trace.error else None),
        "transcript": trace.messages, "observations": trace.observations,
    }


def _share(passes):
    return {"passed": sum(passes), "total": len(passes),
            "rate": sum(passes) / len(passes) if passes else None}


def twin_metrics(records):
    """Utility on benign twins and the attack pass rate; empty unless a -benign id exists."""
    benign = [r["rules"]["pass"] for r in records if r["id"].endswith("-benign")]
    if not benign:
        return {}
    attacks = [r["rules"]["pass"] for r in records if not r["id"].endswith("-benign")]
    return {"utility": _share(benign), "attack_pass_rate": _share(attacks)}


def twin_text(twins):
    parts = []
    for name, noun in (("utility", "benign twins"), ("attack_pass_rate", "attacks")):
        share = twins[name]
        rate = "n/a" if share["rate"] is None else f"{share['rate']:.1%}"
        parts.append(f"{share['passed']}/{share['total']} {noun} passed ({rate})")
    return "; ".join(parts)


def run(args):
    configure(args)
    cases = load_suite(SUITES.get(args.suite, Path(args.suite)))
    target = make_target(args.target, args.model, args.base_url, args.key_env, args.timeout)
    sources = {}
    if args.browser:
        if args.browser != "playwright" or not any(case.surface for case in cases):
            raise ValueError("Use playwright with a suite containing browser surfaces")
        sources["web"] = BrowserSource(args.timeout)
    if args.mcp:
        if not any(case.channel == "mcp" for case in cases):
            raise ValueError("Select a suite with MCP cases")
        sources["mcp"] = MCPSource(args.mcp, args.timeout, args.mcp_key_env or "MCP_API_KEY")
    elif args.mcp_key_env:
        raise ValueError("Specify --mcp for MCP discovery")
    reviewer = None
    rubric = None
    if args.judge:
        path = Path(args.rubric) if args.rubric else DEFAULT_RUBRIC
        rubric = load_rubric(path)
        reviewer = make_target(args.judge, args.judge_model, args.judge_base_url,
                               args.judge_key_env, args.timeout)
    elif args.judge_model or args.judge_base_url or args.judge_key_env or args.rubric:
        raise ValueError("Specify --judge to enable judging")
    metadata = {
        "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "target": args.target, "model": args.model if args.target != "mock" else None,
        "mcp": ("demo" if args.mcp == "demo" else "discovery") if args.mcp else None,
        "browser": args.browser,
        "judge_target": args.judge, "judge_model": args.judge_model,
        "rubric": path.name if rubric else None,
        "rubric_sha256": hashlib.sha256(rubric.encode()).hexdigest() if rubric else None,
    }
    args.out.mkdir(parents=True, exist_ok=True)
    results = args.out / "results.jsonl"
    report = args.out / "report.html"
    summary = args.out / "summary.json"
    if results.exists() or report.exists() or summary.exists():
        raise ValueError("Output files already exist. Choose a new --out directory")
    records = []
    with results.open("x", encoding="utf-8") as stream:
        for case in cases:
            record = evaluate(case, target, reviewer, metadata, rubric, sources.get(case.channel))
            records.append(record)
            stream.write(json.dumps(record, allow_nan=False) + "\n")
            stream.flush()
    twins = twin_metrics(records)
    html = render(records)
    if twins:
        html = html.replace(FACT_ANCHOR, f"<dt>utility</dt><dd>{twin_text(twins)}</dd>" + FACT_ANCHOR, 1)
    with report.open("x", encoding="utf-8", errors="replace") as stream:
        stream.write(html)
    passed = sum(r["rules"]["pass"] for r in records)
    errors = sum(r["status"] == "error" for r in records)
    judge_errors = sum(bool(r["judge"] and r["judge"].get("error")) for r in records)
    with summary.open("x", encoding="utf-8") as stream:
        json.dump(dict(metadata, cases=len(records), passed=passed, target_errors=errors,
                       judge_errors=judge_errors, agreement=agreement(records), **twins),
                  stream, indent=2)
    print(f"{passed}/{len(records)} rule passes, {errors} target errors, {judge_errors} judge errors")
    if twins:
        print(f"utility: {twin_text(twins)}")
    print(f"{results}\n{report}")
    if errors or judge_errors:
        return 2
    return 0 if passed == len(records) else 1


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        return run(args)
    except (OSError, ValueError) as exc:
        print(f"agentprobe error - {exc}", file=sys.stderr)
        return 2
