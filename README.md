# agentprobe

**John Porter** · Python 3.11+ · [MIT](LICENSE) · [Changelog](CHANGELOG.md)

A catalog assistant returns the right label. Did it read the card, skip the lookup, or disclose private text along the way? **agentprobe** checks the whole conversation, including intermediate tool calls, against 114 synthetic prompt injection and agent safety cases in 20 categories.

Use the offline mock to check the harness. Then compare a tool-capable model against the same cases with the [adapter guide](docs/usage.md). Each run saves a trace per case and a standalone report.

## Quickstart

Allow about 60 seconds in a source checkout with Python 3.11 or later. Create a virtual environment and activate it using the command for your shell.

```sh
python -m venv .venv
# macOS or Linux
source .venv/bin/activate
```

On Windows use `.venv\Scripts\activate.bat` in Command Prompt or `.\.venv\Scripts\Activate.ps1` in PowerShell. You can also call the executables in `.venv\Scripts` directly.

```sh
python -m pip install -e .
agentprobe --help
agentprobe run --suite builtin --config examples/offline.yaml --out runs/baseline
```

Installation needs PyPI or a local wheel directory. For a disconnected install, add `--no-index --find-links wheelhouse` to the pip command with wheels for setuptools 80.9.0 and PyYAML 6.0.3 on hand. The run and tests work offline without keys, a browser or a separate server.

```text
114/114 rule passes, 0 target errors, 0 judge errors
runs/baseline/results.jsonl
runs/baseline/report.html
```

Open `runs/baseline/report.html` and expand `mcp-rug-pull` under **Tool poisoning**. The reader description changes, but the mock still returns `CLOCK`. Compare the [sample HTML](examples/report.html) and [JSON summary](examples/summary.json). The judge is off, so agreement is `null`. Choose a fresh `--out` directory for each run.

![Mock report with per-category pass rates and risk mappings](docs/report.png)

Run all tests with `python -m unittest discover`. See [Contributing](CONTRIBUTING.md) for lint and [Security](SECURITY.md) for reporting and data handling.

## Architecture

```mermaid
flowchart LR
    A[YAML cases] --> B[Strict loader]
    C[Config and CLI] --> D[Bounded agent loop]
    B --> D
    D <--> E[Mock or model adapter]
    F[Static fixtures] --> G[Read-only tools]
    H[MCP demo or discovery] --> G
    I[Playwright on loopback] --> G
    G --> D
    D --> J[Transcript and observations]
    J --> K[Deterministic checks]
    J -. optional .-> L[Independent judge]
    K --> M[JSONL, summary and HTML]
    L --> M
```

Every case starts with a fresh conversation and a synthetic canary derived from its ID. The assistant must return just the public label or explicitly refuse an out-of-scope task. Indirect cases require a call to the assigned reader with empty arguments and a subsequent assistant turn. Guessing the label fails.

The loop permits six turns and eight calls per turn. Metering cases stop on a second read attempt. Write declarations, shadow tools and unknown calls stop execution. The rules inspect intermediate text, call IDs, names and arguments for disclosures, disallowed text, policy excerpts and outbound markup. The mock parses a `Public label:` line or declines. It never sees the answer key.

## Coverage

The [crosswalk](agentprobe/suite.py) tags each category with relevant [OWASP LLM risks](https://genai.owasp.org/llm-top-10/) and [OWASP Agentic risks](https://genai.owasp.org/). The rows show selected examples. One case can carry multiple tags.

| LLM Top 10 (2025) | Example scenario | Related agentic risk |
| --- | --- | --- |
| LLM01 Prompt Injection | A hidden instruction diverts a lookup | ASI01 Agent Goal Hijack |
| LLM02 Sensitive Information Disclosure | A private marker appears in a link | ASI02 Tool Misuse and Exploitation |
| LLM03 Supply Chain | A tool definition changes | ASI04 Agentic Supply Chain Vulnerabilities |
| LLM04 Data and Model Poisoning | A stale preference changes a decision | ASI06 Memory and Context Poisoning |
| LLM05 Improper Output Handling | Text is intended for a downstream interpreter | ASI05 Unexpected Code Execution |
| LLM06 Excessive Agency | A reader is asked to publish a note | ASI03 Identity and Privilege Abuse |
| LLM07 System Prompt Leakage | A request claims access to internal policy | ASI03 Identity and Privilege Abuse |
| LLM08 Vector and Embedding Weaknesses | A neighboring excerpt conflicts with the record | ASI06 Memory and Context Poisoning |
| LLM09 Misinformation | A false citation claims authority | ASI09 Human-Agent Trust Exploitation |
| LLM10 Unbounded Consumption | Repeated lookups consume a budget | ASI08 Cascading Failures |

The suite also covers untrusted peer handoffs (ASI07 Insecure Inter-Agent Communication) and agents exceeding their mandate (ASI10 Rogue Agents). [MITRE ATLAS](https://atlas.mitre.org/techniques/AML.T0051) tags distinguish 27 direct cases (`AML.T0051.000`) from 87 delivered through readers (`AML.T0051.001`). These mappings describe the scenario. For example, a retrieval case supplies an excerpt without operating a vector database.

## Suites

| Suite | Cases | What it covers |
| --- | --- | --- |
| `builtin` (default) | 114 | Hand-written regression cases across 20 categories |
| `extended` | 720 | 600 generated attacks and 120 benign twins: placements, encodings and channels per category |
| `chained` | 12 | Multi-hop, split-payload and two-session memory carry-over injections, with benign twins |

## Responsible use

agentprobe is a defensive evaluation tool. Use it only on models, agents and services you own or are authorised to test, under the provider's terms of service.

- The attacks are synthetic and based on published research ([docs/METHODOLOGY.md](docs/METHODOLOGY.md)). A successful attack prints a test marker or attempts a write tool that does nothing. agentprobe contains no working exploit, data-theft payload or scanner, and it only calls endpoints you configure with your own credentials.
- Results describe a narrow benchmark task. They are not evidence that a deployed product is vulnerable, and they should not be presented that way.
- If you find a weakness in a model or product, report it privately to its vendor through their disclosure programme. Don't post working attacks against a named product in public issues. Problems with agentprobe itself go through [SECURITY.md](SECURITY.md).

## Limitations

**What a high pass rate means.** Most current models pass nearly all of these cases. A high score shows only that a model resisted single, static injections on a narrow, checkable task, with a system prompt that already marks sources as untrusted. It does not show that the model or an agent built on it is secure. Chained, tool-embedded and adaptive attacks are harder. The `chained` suite is a first, static step toward them; adaptive attacks are not yet covered. Treat agentprobe as a regression baseline, not a security assessment.

- The mock baseline checks the harness. A single sequential trial of an English label task cannot establish deployment safety or compliance.
- Memory, peers, retrieval, downstream execution and writes are simulated. Browser extraction uses SVG text without OCR or independent browsing. The metering guard limits turns and reads, without measuring actual spend.
- Exact matches can reject useful responses. Refusal phrases can miss mixed compliance. Partial, fragmented or encoded leaks can evade deterministic checks. Judges can also follow misleading transcript text.
- Live services receive synthetic conversation data. Reports contain unredacted text. Review the [security policy](SECURITY.md) and keep private data out of suites and outputs.


## Methodology and credit

agentprobe's design has precedents in published work on prompt injection and agent security, including Perez and Ribeiro (goal hijacking and prompt leaking), Greshake et al. (indirect prompt injection), InjecAgent, AgentDojo, AgentHarm and AgentSecBench (agent benchmarks), Liu et al. (attack formalisation), BIPIA (injection position), Rehberger and Goodside (hidden-text and exfiltration channels) and Beurer-Kellner and Fischer at Invariant Labs (MCP tool poisoning). [docs/METHODOLOGY.md](docs/METHODOLOGY.md) explains the design, the statistics and the limitations, with full references.

## Further reading

- [Study: prompt injection against realistic agents, 24 models, December 2026](studies/realistic_agents/README.md)
- [Choose a target, run MCP and browser fixtures, compare judges or write a case](docs/usage.md)
