# Ant-Code Agent Center Runtime

This directory contains the first-party Ant Code Agent Center runtime embedded by TaxaMask for the local agent panel and dashboard workflow.

Ant-Code is part of the TaxaMask source release, not a third-party dependency. The `vendor/ant-code` directory name is retained for runtime layout compatibility and to keep the Node dashboard package isolated from the Python workbench.

## Versioning

This copy selectively incorporates the Ant Code 2.3.0 Dashboard and shared runtime as `2.3.0-taxamask.1`. The 2.3.0 update includes desktop and browser actions, cross-process takeover, ranked literature search, web PDF extraction, passage lookup and session-scoped MCP connections. The Qt header hosts the computer menu, and Ctrl+Shift+F12 requests takeover inside TaxaMask. A native host PID distinguishes this application from other Python windows. The existing project and adapter approvals also apply to browser downloads and saved screenshots. TaxaMask provides workbench image drafts, the chat file list, host theme and source-write guard. Standalone source updating, TUI updates and SuperAgent are outside this synchronization. The embedded version is independent of the TaxaMask application version. Node.js 22.18+ is required. The TaxaMask entry is `src/cli/dashboard-embed.ts`.


Run `npm run test:embedded` for the maintained unit tests and `npm run test:embedded-browser` for the local browser fixtures. Set `ANT_CODE_BROWSER_EXECUTABLE` when the test browser is outside the default path.

## What Is Included

- `src/`: local agent runtime, dashboard server, permission checks, session store, and tool adapters.
- `config/`: reusable configuration templates and generic built-in skills.
- `scripts/`: utility scripts needed for syntax checks, local diagnostics, and optional dashboard asset rebuilds.
- `package.json`, `package-lock.json`, and `npm-shrinkwrap.json`: the locked Node.js dependency graph used by the Agent Center runtime.

Historical planning notes, handoff documents, upstream release evidence, and old test fixtures are intentionally not part of the TaxaMask public source release.

## Configuration

TaxaMask points the embedded runtime to `AntSleap/config/taxamask_ant_code.config.json`.

Model gateway credentials should be supplied through local user configuration or environment variables. Do not commit real API keys or private gateway tokens.

Common environment variables recognized by the runtime include:

- `LAB_AGENT_CONFIG`
- `LAB_MODEL_GATEWAY_PROTOCOL`
- `LAB_MODEL_GATEWAY_URL`
- `LAB_MODEL_GATEWAY_HEALTH_URL`
- `LAB_MODEL_GATEWAY_API_KEY`
- `LAB_AGENT_MODEL`

## Local Checks

From this directory:

```powershell
npm ci
npm run check:syntax
node .\src\cli\index.ts doctor
```

The top-level TaxaMask documentation remains the user-facing installation and workflow reference.
