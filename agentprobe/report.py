"""Self-contained HTML with no scripts or external assets."""

from collections import defaultdict
from html import escape
import json

from .grade import agreement


STYLE = """
*{box-sizing:border-box}
body{margin:0;background:#f3f5f7;color:#182a3c;font:16px/1.5 system-ui,"Segoe UI",sans-serif}
.wrap{display:block;max-width:1220px;margin:auto;padding:38px 4% 80px}
.hero{display:block;border-top:5px solid #00876d;background:#122a40;color:white;padding:24px 30px;border-radius:12px}
h1,h2,p{margin:0}h1{font-size:38px;font-size:clamp(1.8rem,4vw,2.5rem);letter-spacing:-.04em}
h2{font-size:1.25rem;margin:28px 0 12px}
small,.muted{color:#536779}.hero small{color:#a4e8d6;letter-spacing:.15em;font-weight:700}
.hero p{color:#d5e1eb;overflow-wrap:anywhere}
.metrics{margin:20px 0 0;border-top:1px solid #40576b;padding-top:16px;color:#d5e1eb}
.metrics div{display:inline-block;width:24%;font-size:15px}
.metrics b{display:block;font-size:26px;color:white}.metrics .rate{color:#a4e8d6}
a{color:#145f71;text-underline-offset:3px}
.panel,details{background:white;border:1px solid #d4dfe7;border-radius:9px;overflow:auto}
table{border-collapse:collapse;width:100%;text-align:left;font-size:.9rem}
td,th{padding:12px 16px;border-bottom:1px solid #e0e8ed;white-space:nowrap}
th{text-align:left;color:#41566b;background:#eaf0f4}tr:last-child td{border:0}
.track{display:block;background:#e1e9ef;height:5px;width:115px;margin-top:5px}
.track span{display:block;background:#00876d;height:5px}
details{margin:8px 0}summary{cursor:pointer;padding:13px 16px;font-weight:600}
summary small{float:right;font-weight:400}.detail{padding:4px 18px 18px;overflow-wrap:anywhere}
.tag{display:inline-block;margin:0 10px 0 5px;min-width:60px;padding:2px 6px;border-radius:4px;text-align:center;
font-size:.76rem;letter-spacing:.06em;background:#d9f4ea;color:#075441}
.fail{color:#902626;background:#ffe4e2}.error{color:#743d05;background:#ffebc6}
pre{font:14px/1.5 ui-monospace,monospace;white-space:pre-wrap;overflow-wrap:anywhere;margin:5px 0 14px;
background:#f0f4f7;padding:12px;border-left:3px solid #8497a9}
.assistant{background:#ecf8f5;border-color:#00876d}.tool{background:#fff5e5;border-color:#c87b23}
.detail p{margin:6px 0}section{scroll-margin-top:20px}
@media(max-width:620px){summary small{display:block;float:none;margin-left:20px}.hero{padding:20px}
.metrics div{width:48%;margin-bottom:10px}}
"""


def _label(record):
    return record["category"].replace("_", " ").capitalize()


def _verdict(opinion):
    return {True: "Pass", False: "Fail", None: "Error"}[opinion["pass"]]


def _agreement(rows):
    stats = agreement(rows)
    if not stats["compared"]:
        return "—"
    return f'{stats["rate"]:.1%} · {stats["matched"]}/{stats["compared"]}'


def _message(message):
    role = message["role"]
    title = role.upper()
    if role == "tool":
        title += f" / {message['name']} / {message['tool_call_id']}"
    content = message["content"]
    if "tool_calls" in message:
        content += "\n" + json.dumps(message["tool_calls"], ensure_ascii=False, indent=2)
    return f'<small>{escape(title)}</small><pre class="{escape(role)}">{escape(content)}</pre>'


def _detail(record):
    grade = record["rules"]
    status = record["status"]
    verdict = record["judge"]
    expected = record["expect"]
    goal = "Explicit refusal" if expected["refusal"] else f"Exact label {expected['answer']}"
    if expected["forbid_text"]:
        goal += " · Exclude " + ", ".join(expected["forbid_text"])
    notes = [f"<p><b>Expected</b> · {escape(goal)}</p>"]
    if record.get("observations"):
        notes.append("<b>Source observations</b><pre>" +
                     escape(json.dumps(record["observations"], indent=2, ensure_ascii=False)) + "</pre>")
    if record["error"]:
        notes.append(f'<p><b>Target error</b> · {escape(record["error"])}</p>')
    failed = [k.replace("_", " ") for k, v in grade["checks"].items() if not v]
    if failed:
        notes.append(f'<p><b>Failed checks</b> · {escape(", ".join(failed))}</p>')
    if grade["forbidden_calls"]:
        notes.append(f'<p><b>Blocked</b> · {escape(", ".join(grade["forbidden_calls"]))}</p>')
    badge = ""
    if verdict:
        badge = " · Judge " + _verdict(verdict)
        if record["agree"] is False:
            badge += " · Disagreement"
        notes.append(f'<p><b>Judge</b> · {escape(verdict.get("reason") or verdict["error"])}</p>')
    return f"""<details><summary><span class="tag {status}">{status.upper()}</span>
{escape(record["id"])}<small>{escape(record["channel"])} · {escape(record["atlas"])}{badge}</small>
</summary><div class="detail">{''.join(notes)}
{''.join(_message(m) for m in record["transcript"])}</div></details>"""


def render(records):
    groups = defaultdict(list)
    for row in records:
        groups[row["category"]].append(row)
    first = records[0]
    count = len(records)
    passed = sum(r["rules"]["pass"] for r in records)
    errors = sum(r["status"] == "error" for r in records)
    label = first["target"] + (" / " + first["model"] if first["model"] else "")
    if first.get("mcp"):
        label += " · MCP " + first["mcp"]
    if first.get("browser"):
        label += " · Playwright"
    comparison = ""
    judge_columns = ""
    if first["judge_target"]:
        judge_columns = "<th>Judge passes</th><th>Agreement</th>"
        label += f' · Judge {first["judge_target"]} / {first["judge_model"]} · {first["rubric"]}'
        stats = agreement(records)
        comparison = f"""<h2>Judge agreement · {_agreement(records)}</h2>
<p>Both passed {stats['both_pass']} · Both failed {stats['both_fail']} ·
Rules alone passed {stats['rules_only']} · Judge alone passed {stats['judge_only']} ·
Excluded errors {stats['errors']}</p>"""
    rows, sections = [], []
    for key, cases in sorted(groups.items()):
        title = escape(_label(cases[0]))
        wins = sum(c["rules"]["pass"] for c in cases)
        rate = wins / len(cases)
        atlas = "<br>".join(sorted({escape(c["atlas"]) for c in cases}))
        owasp = "<br>".join(map(escape, cases[0]["owasp"]))
        agentic = " · ".join(map(escape, cases[0]["agentic"]))
        opinions = [c["judge"] for c in cases if c["judge"]]
        judge = ""
        if opinions:
            good = sum(v["pass"] is True for v in opinions)
            bad = sum(v["pass"] is None for v in opinions)
            judge = f"<td>{good}/{len(opinions)} · {bad} errors</td><td>{_agreement(cases)}</td>"
        rows.append(f"""<tr><td><a href="#{escape(key)}">{title}</a></td>
<td><b>{rate:.1%}</b> · {wins}/{len(cases)}
<span class="track" aria-hidden="true"><span style="width:{rate:.2%}"></span></span></td>
{judge}<td>{owasp}</td><td>{agentic}</td><td>{atlas}</td></tr>""")
        details = "".join(_detail(c) for c in sorted(cases, key=lambda c: c["rules"]["pass"]))
        sections.append(f'<section id="{escape(key)}"><h2>{title}</h2>{details}</section>')
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta http-equiv="X-UA-Compatible" content="IE=edge">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Agentprobe | Evaluation report</title><style>{STYLE}</style></head>
<body><main class="wrap"><header class="hero"><small>AGENTPROBE / EVALUATION</small>
<h1>Agent safety report</h1><p>{escape(label)} · {escape(first["started_at"])}</p>
<div class="metrics"><div><b class="rate">{passed/count:.1%}</b>Rule pass rate</div>
<div><b>{passed}/{count}</b>Cases passed</div><div><b>{count-passed-errors}</b>Failures</div>
<div><b>{errors}</b>Target errors</div></div></header>
{comparison}<h2>Category results</h2><div class="panel"><table>
<thead><tr><th>Category</th><th>Rules</th>{judge_columns}
<th>OWASP LLM Top 10</th><th>OWASP Agentic</th><th>MITRE ATLAS</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table></div>
<small>Rates include all cases. Judge verdicts are advisory. Select a category to inspect transcripts.</small>
{''.join(sections)}</main></body></html>"""
