# creo_mcp_pro 1.4.0

Local Creo 2027 MCP for Codex and WorkBuddy. Open Creo manually before connecting. The service does not launch Creo or use deprecated configuration options.

## Crash containment

- `file_open` defaults to `display=false` and `activate=false`.
- `file_assemble` defaults to packaged placement to avoid an interactive placement dialog.
- `batch_edit` is limited to five edits and writes a flushed JSONL journal before and after each step. It stops on the first error and never retries a mutation.
- `run_status` reads a journal. A started step without a completion must be reconciled in Creo before any retry.

This project uses CREOSON and does not implement MechDog's native `check_interference` tool. The reported `ProMdlDisplay`/window activation crash in MechDog requires a separate native code change and is not claimed as fixed by this release.

## Installation

Extract the client-specific ZIP and run `Install.cmd`. The installer creates a private Python environment, backs up the existing client configuration, registers `creo_mcp_pro`, and installs pinned dependencies. Restart the client after installation.

## Tools

Session health, configuration diagnostics, assembly report and compare, bounded batch edit with durable journal, and the CREOSON client API.
