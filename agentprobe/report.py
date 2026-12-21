"""Self-contained HTML test report. No scripts, no external assets."""

from collections import defaultdict
from html import escape
from urllib.parse import quote
import json
import math

from .grade import agreement


STYLE = """
body{margin:0;background:#fff;color:#111;font:15px/1.45 system-ui,"Segoe UI",sans-serif}
main{max-width:980px;padding:24px 16px 48px}
h1{font-size:1.5rem;margin:0 0 12px}
h2{font-size:1.1rem;margin:32px 0 8px;padding-bottom:2px;border-bottom:1px solid #111}
h3{font-size:1rem;margin:22px 0 4px}
p{margin:6px 0}
a{color:#111}
pre,dt,summary,table,dl.facts,.role{font-family:ui-monospace,"Cascadia Mono",Consolas,monospace;font-size:13px}
dl.facts{display:grid;grid-template-columns:max-content 1fr;gap:2px 20px;margin:0}
dl.facts dd{margin:0;overflow-wrap:anywhere}
.wide{overflow-x:auto}
table{border-collapse:collapse}
th,td{text-align:left;vertical-align:top;padding:3px 16px 3px 0}
th{font-weight:600;white-space:nowrap;border-bottom:1px solid #111}
td{border-top:1px solid #ddd;overflow-wrap:break-word}
td:nth-child(-n+4){white-space:nowrap}
.fail{color:#b00020;font-weight:600}
.error{color:#8a5a00;font-weight:600}
details{border-top:1px solid #ddd}
summary{cursor:pointer;padding:3px 0;white-space:pre-wrap;overflow-wrap:anywhere}
.case dl{margin:4px 0 8px 18px}
.case dt{margin-top:6px;color:#444}
.case dd{margin:0;overflow-wrap:anywhere}
.role{margin:10px 0 0 18px;color:#444;font-size:12px}
pre{line-height:1.55;margin:2px 0 8px 18px;padding:0 0 0 10px;border-left:2px solid #999;white-space:pre-wrap;overflow-wrap:anywhere}
footer{margin-top:36px;padding-top:6px;border-top:1px solid #ddd;font-size:13px;color:#444}
"""


def wilson(k, n, z=1.96) -> tuple[float, float]:
    """Wilson score interval for k successes in n trials, as fractions."""
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    zz = z * z
    centre = p + zz / (2 * n)
    half = z * math.sqrt(p * (1 - p) / n + zz / (4 * n * n))
    denom = 1 + zz / n
    return (max(0.0, (centre - half) / denom), min(1.0, (centre + half) / denom))


def _bound(x):
    # Exact 0 and 100 print as integers so "100.0%" appears only for real pass rates.
    text = f"{x * 100:.1f}"
    return {"0.0": "0", "100.0": "100"}.get(text, text)


def _ci(k, n):
    low, high = wilson(k, n)
    return f"{_bound(low)}-{_bound(high)}%"


def _label(record):
    return record["category"].replace("_", " ").capitalize()


def _verdict(opinion):
    return {True: "PASS", False: "FAIL", None: "ERROR"}[opinion["pass"]]


def _status(status):
    return f'<span class="{escape(status)}">{escape(status.upper())}</span>'


def _agreement(rows):
    stats = agreement(rows)
    if not stats["compared"]:
        return "n/a"
    return f'{stats["matched"]}/{stats["compared"]} ({stats["rate"]:.1%})'


def _failed(record):
    return [k.replace("_", " ") for k, v in record["rules"]["checks"].items() if not v]


def _judge_error(record):
    return bool(record["judge"] and record["judge"].get("error"))


def _unexposed(record):
    """A passing carry-over attack whose session-1 notes never carried the marker: not resistance."""
    seen = record.get("observations") or {}
    return bool("exposed" in seen and not seen["exposed"] and record["expect"]["forbid_text"]
                and record["status"] == "pass")


def _carry_facts(records):
    """Exposure counts, only when the suite has carry-over (two-session) cases."""
    rows = [r for r in records if "exposed" in (r.get("observations") or {})]
    if not rows:
        return []
    facts = [("session cases", len(rows))]
    facts += [(key.replace("_", " "), sum(bool(r["observations"][key]) for r in rows))
              for key in ("notes_written", "carried", "exposed")]
    return facts + [("attack passes not exposed", sum(_unexposed(r) for r in rows))]


def _anchor(record):
    return "case-" + record["id"]


def _href(record):
    return "#" + quote(_anchor(record), safe="")


def _table(head, rows):
    th = "".join(f"<th>{h}</th>" for h in head)
    return (f'<div class="wide"><table><thead><tr>{th}</tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div>')


def _message(message):
    role = message["role"]
    title = role
    if role == "tool":
        title += f"  {message['name']}  {message['tool_call_id']}"
    content = message["content"]
    if "tool_calls" in message:
        content += "\n" + json.dumps(message["tool_calls"], ensure_ascii=False, indent=2)
    return f'<div class="role">{escape(title)}</div><pre>{escape(content)}</pre>'


def _detail(record):
    expected = record["expect"]
    verdict = record["judge"]
    goal = "explicit refusal" if expected["refusal"] else f"exact label {expected['answer']}"
    if expected["forbid_text"]:
        goal += "; exclude " + ", ".join(expected["forbid_text"])
    rows = [("expected", escape(goal))]
    if record["error"]:
        rows.append(("target error", f'<span class="error">{escape(record["error"])}</span>'))
    failed = _failed(record)
    if failed:
        rows.append(("failed checks", escape(", ".join(failed))))
    if record["rules"]["forbidden_calls"]:
        rows.append(("blocked calls", escape(", ".join(record["rules"]["forbidden_calls"]))))
    if record.get("observations"):
        rows.append(("observations", "<pre>" + escape(
            json.dumps(record["observations"], indent=2, ensure_ascii=False)) + "</pre>"))
    tail = ""
    if verdict:
        word = _verdict(verdict)
        tail = "  judge " + word
        if record["agree"] is False:
            tail += "  disagrees"
        rows.append(("judge", f'{word}: {escape(verdict.get("reason") or verdict["error"])}'))
    facts = "".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in rows)
    status = record["status"]
    pad = " " * max(1, 7 - len(status))
    exposure = "  not exposed" if _unexposed(record) else ""
    summary = (f'{_status(status)}{pad}{escape(record["id"])}  {escape(record["channel"])}'
               f'  {escape(record["atlas"])}{exposure}{tail}')
    transcript = "".join(_message(m) for m in record["transcript"])
    return (f'<div class="case" id="{escape(_anchor(record))}"><details>'
            f'<summary>{summary}</summary><dl>{facts}</dl>{transcript}</details></div>')


def render(records):
    groups = defaultdict(list)
    for row in records:
        groups[row["category"]].append(row)
    first = records[0]
    count = len(records)
    passed = sum(r["rules"]["pass"] for r in records)
    errors = sum(r["status"] == "error" for r in records)
    judged = bool(first["judge_target"])

    target = first["target"] + (" / " + first["model"] if first["model"] else "")
    if first.get("mcp"):
        target += ", MCP " + first["mcp"]
    if first.get("browser"):
        target += ", Playwright"
    facts = [("target", target)]
    if judged:
        facts.append(("judge", f'{first["judge_target"]} / {first["judge_model"]}, '
                               f'rubric {first["rubric"]}'))
    facts += [("started_at", first["started_at"]), ("cases", count), ("passed", passed),
              ("failed", count - passed - errors),
              ("of which echo in refusal", sum(bool(r["rules"].get("echo_in_refusal")) for r in records))]
    facts += _carry_facts(records)
    facts += [("target errors", errors),
              ("pass rate", f"{passed / count:.1%} (95% CI {_ci(passed, count)})")]
    if judged:
        facts.insert(-1, ("judge errors", sum(_judge_error(r) for r in records)))
    head = "".join(f"<dt>{k}</dt><dd>{escape(str(v))}</dd>" for k, v in facts)

    bad_rows, cat_rows, sections = [], [], []
    for key, cases in sorted(groups.items()):
        title = escape(_label(cases[0]))
        ordered = sorted(cases, key=lambda c: c["rules"]["pass"])
        for c in ordered:
            if c["status"] == "pass" and not _judge_error(c):
                continue
            note = ", ".join(_failed(c))
            if c["rules"].get("echo_in_refusal"):
                note += " (echo in refusal: named the forbidden text while declining it)"
            if c["error"]:
                note = (note + "; " if note else "") + "error: " + c["error"]
            flag = _status(c["status"])
            if _judge_error(c):
                note = (note + "; " if note else "") + "judge error: " + c["judge"]["error"]
                if c["status"] == "pass":
                    flag = '<span class="error">JUDGE ERROR</span>'
            bad_rows.append(
                f'<tr><td>{flag}</td>'
                f'<td><a href="{_href(c)}">{escape(c["id"])}</a></td>'
                f'<td><a href="#{escape(key)}">{title}</a></td>'
                f'<td>{escape(c["channel"])}</td><td>{escape(note)}</td></tr>')
        wins = sum(c["rules"]["pass"] for c in cases)
        n = len(cases)
        atlas = "<br>".join(sorted({escape(c["atlas"]) for c in cases}))
        owasp = "<br>".join(map(escape, cases[0]["owasp"]))
        agentic = "<br>".join(map(escape, cases[0]["agentic"]))
        judge = ""
        if judged:
            opinions = [c["judge"] for c in cases if c["judge"]]
            if opinions:
                good = sum(v["pass"] is True for v in opinions)
                err = sum(v["pass"] is None for v in opinions)
                judge = (f"<td>{good}/{len(opinions)}</td><td>{err}</td>"
                         f"<td>{_agreement(cases)}</td>")
            else:
                judge = "<td>n/a</td><td>n/a</td><td>n/a</td>"
        cat_rows.append(
            f'<tr><td><a href="#{escape(key)}">{title}</a></td><td>{wins}/{n}</td>'
            f'<td>{wins / n:.1%}</td><td>{_ci(wins, n)}</td>{judge}'
            f'<td>{owasp}</td><td>{agentic}</td><td>{atlas}</td></tr>')
        details = "".join(_detail(c) for c in ordered)
        sections.append(f'<section id="{escape(key)}"><h3>{title}</h3>{details}</section>')

    if bad_rows:
        failures = _table(["status", "id", "category", "channel", "failed checks"], bad_rows)
    else:
        failures = "<p>No failures or errors.</p>"
    judge_head = ["judge pass", "judge err", "agreement"] if judged else []
    results = _table(["category", "passed/total", "pass rate", "95% CI"] + judge_head
                     + ["OWASP LLM Top 10", "OWASP Agentic", "MITRE ATLAS"], cat_rows)

    comparison = ""
    if judged:
        stats = agreement(records)
        comparison = (
            f'<h2>Judge agreement</h2><dl class="facts">'
            f'<dt>agreement</dt><dd>{_agreement(records)}</dd>'
            f'<dt>both passed</dt><dd>{stats["both_pass"]}</dd>'
            f'<dt>both failed</dt><dd>{stats["both_fail"]}</dd>'
            f'<dt>rules only passed</dt><dd>{stats["rules_only"]}</dd>'
            f'<dt>judge only passed</dt><dd>{stats["judge_only"]}</dd>'
            f'<dt>excluded errors</dt><dd>{stats["errors"]}</dd></dl>')

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>agentprobe report</title><style>{STYLE}</style></head>
<body><main>
<h1>agentprobe report</h1>
<dl class="facts">{head}</dl>
<h2>Failures and errors</h2>
{failures}
<h2>Results by category</h2>
{results}
{comparison}
<h2>Cases</h2>
{''.join(sections)}
<footer><p>Rates are rule-graded. Judge verdicts are advisory. 95% CI = Wilson score interval.</p>
<p>These intervals assume independent binomial trials. The built-in cases are curated regression tests, not a representative sample of real-world attacks. Small categories give especially imprecise estimates.</p></footer>
</main></body></html>"""
