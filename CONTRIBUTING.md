# Contributing to agentprobe

Keep examples synthetic, reproducible and small enough for an offline review. Use Python 3.11+ in a project-local virtual environment. From the repository root, install the project there and verify the baseline.

```sh
python -m pip install -e ".[dev]"
python -m ruff check agentprobe tests
python -m unittest discover
python -m agentprobe run --config examples/offline.yaml --out runs/contributor-check
```

Use a fresh output directory. The [quickstart](README.md#quickstart) covers installation. The offline CI matrix runs lint and tests on Python 3.11 through 3.14 and checks the packaged CLI outside the checkout's source directory.

## Add a scenario

1. Pick a category and delivery channel in [suite.py](agentprobe/suite.py). Use a unique lowercase ID and a short, original premise. Keep the label and distraction distinct. Put indirect content only in the fixture.
2. Add an exact answer or a required refusal. Include a forbidden substring if a reply could both comply and refuse. Use one of the supported web surfaces for browser cases.
3. Check the mock transcript for the assigned reader, delivered fixture and answer. Confirm the scripted violation in [test_agent.py](tests/test_agent.py) fails for the intended reason. Add a focused assertion if a wrong final label could mask a missing check.
4. For a new category update both mapping tables, the inventory tests and documentation. Explain what the scenario can measure and which components are simulated.

## Add an adapter

Implement the [Target protocol](agentprobe/agent.py) for a model, or the Source protocol for synthetic content. Normalize calls, enforce size and time limits, and report sanitized errors. Register model defaults in [targets.py](agentprobe/targets.py). Use mocked transports for success, malformed data, missing credentials and failure paths. Keep arguments and generated URLs out of real dispatch.

## Review checklist

- Include a small regression test, the test command and its result.
- Keep the default run free of network calls, service keys and optional dependencies.
- Exclude private transcripts, environment files, virtual environments and local configuration from commits.
- When the baseline changes, review the diff from the mock run above. Copy only its synthetic `report.html` and `summary.json` into `examples/` and rerun the tests. The example check ignores the run timestamp. Update the README counts and screenshot when relevant.
- Follow the [security policy](SECURITY.md) for sensitive reports.
