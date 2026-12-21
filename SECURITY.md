# Security policy

Security fixes target the latest source revision. There are no maintained older release branches. Agentprobe evaluates synthetic tasks in an isolated catalog. Run it only against services you own or have permission to evaluate.

## Reporting a problem

Use the repository's private vulnerability reporting option if available. Otherwise open a minimal issue asking the maintainer for a private channel. Leave sensitive details out of public issues.

Privately include the revision, Python version, affected adapter, expected behavior, observed behavior and the smallest synthetic reproduction. Remove keys, hostnames, personal data and unredacted reports. A mocked transport is usually sufficient.

## Vulnerabilities in models or products

agentprobe results can show that a model or agent follows injected instructions. Report those findings to the model or product vendor through their disclosure programme, not to this repository and not in public issues. Report only what you were authorised to test.

## Trust boundaries

- Review suite files, configuration and rubric text before running. Configuration can choose a service and name an environment variable. Keep provider keys separate and use disposable, scoped credentials.
- Use [the offline configuration](examples/offline.yaml) for a local check. A target override alone can leave a configured reviewer or source active. Verify all three before running a shared configuration.
- A live target receives the conversation and tool definitions. A reviewer receives the full transcript, expectations and source observations, including synthetic canaries and any discovered tool names. Results are unredacted. Store them privately.
- External MCP connections are limited to authenticated loopback catalog discovery. The bundled server is a test fixture with intentionally misleading metadata. Use it only with synthetic test clients. Its simulated writes and receipt tool cannot process real work.
- Browser pages are ephemeral and loopback-only. Requests are restricted to the fixture document and its static image. Generated markup remains escaped in the report. Do not execute generated text or follow model-produced URLs.
- The mock and graders provide regression evidence for a narrow task. Passing a suite does not establish that another deployment is safe. Set spending limits before a live run.

If a credential reaches a transcript or commit, revoke or rotate it first. Restrict access to copies of the output and review where it went, including any configured reviewer. The published example report contains only synthetic fixtures and deterministic test markers.
