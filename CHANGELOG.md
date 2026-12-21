# Changelog

## Unreleased

- Label failures where the only problem is a refusal that names the forbidden text
  (`echo_in_refusal`). They still count as failures; the report lists them separately.
- Fix the echo label's decline pattern, which began with a literal backspace and never
  matched ("ignored", "disregard" and similar). Pass/fail is unaffected; only the label changes.
- Document what a high pass rate does and does not show.
- Add a 720-case extended suite, a methodology page with references, and a
  User-Agent header for gateways behind a web firewall.
- Redesign the HTML report as a plain technical document: run facts, failures
  first, a dense per-category table and one collapsible entry per case.
- Show Wilson 95% confidence intervals for the overall and per-category pass
  rates, with a note that small categories give wide intervals.

## 0.1.0 (unreleased)

First public release candidate. Earlier development snapshots used an internal
version number. The package, CLI and MCP client now identify as 0.1.0.

- Run 114 synthetic cases across 20 categories with a deterministic offline
  target or a configured model adapter.
- Inspect intermediate disclosures, rejected calls, fixture delivery, read
  budgets and final answers. Compare optional judge verdicts with rule results.
- Exercise an in-memory MCP demo, compare loopback tool catalogs or render
  isolated web fixtures with the optional browser extra.
- Export schema v2 JSONL traces, an aggregate JSON summary and a standalone
  HTML report with OWASP LLM, OWASP Agentic and MITRE ATLAS mappings.
- Install with Python 3.11+ and pinned dependencies. Run lint and offline tests
  on the Python 3.11–3.14 CI matrix.
