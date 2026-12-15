# Freefall Windows preview

Experimental dry-run desktop client for x64 Windows 10 (2004 or newer) and Windows 11.
Requires a D3D11-capable interactive desktop. Real capture and the installer still need Windows validation.

## Try it

If a successful **Windows native client** Actions run offers a FreefallPreview-x64 artifact,
extract it and run FreefallPreview-x64.exe. This unsigned review build installs for the
current user. Launch **Freefall Preview** from Start. Remove it in Windows Settings → Apps.
Stored credentials survive uninstall. Remove Freefall/ entries in Windows Credential Manager
to forget saved keys.

From source, use PowerShell 7.4+, Python 3.12 with Tk, stable Rust MSVC and Visual Studio C++ Build Tools.
Run from the repo root in an activated clean virtual environment.

```powershell
python -m pip install ".[voice]" pywin32==311
cargo build --locked --manifest-path clients/Cargo.toml -p freefall-windows
python clients/windows/desktop.py --smoke
python clients/windows/desktop.py
```

With Inno Setup 6.3+ installed at the standard location, run
`./clients/windows/package.ps1` to build `dist/FreefallPreview-x64.exe`.
The CI-only verify script performs a real installation on a disposable runner.

## Scope and privacy

- Start with **Offline fixture** and **fake:demo**. The test uses synthetic pixels, no key and no external service.
- Select a vendor:model, then save an API key in Credential Manager or set the corresponding
  environment variable. OpenRouter, OpenAI, Gemini, Anthropic, Ollama and LM Studio use the
  shared Python adapters. Choose a vision-capable model available to your account or local server.
- Refresh the window list, select a single window or the entire primary monitor and review
  the disclosure. Titles stay in the local picker. The prompt and repeated screenshots can
  reach the selected model, including **visible passwords and other sensitive information**.
  The desktop brain uses a local decider and an authenticated, ephemeral loopback session.
  Stop ends the session. Previously transmitted data cannot be recalled.
- Private capture uses one Windows Graphics Capture item bound to HWND, PID and creation time.
  It stops on detected geometry or owner changes. Moving, resizing, minimizing or closing the
  window can end the run. There is no desktop fallback. Multiple windows and secondary
  monitor selection are pending.
- For dictation select OpenAI or Gemini, hold the dictation button and release to stop (30 s maximum). Confirm transcription before audio leaves the computer, then review the text. OpenAI uses gpt-4o-mini-transcribe, Gemini uses gemini-2.5-flash. Hardware validation is pending.
- Private mode reads control roles, bounds and enabled state through UI Automation. It skips password subtrees and omits text values. The disclosure covers both screen pixels and control layout.
- UI Automation actions, live input, global double-Esc and takeover detection are disabled.
  Dry-run refuses physical actions. Validate these safety features before enabling control.
- On actual Windows 10 and 11, test only with disposable fixture windows. Check overlapping
  foreign windows, PID reuse, transparency, DPI changes, monitor removal, Stop and app exit.
  Verify installed startup and uninstall on clean systems before distribution.

## OpenCode

The source installation retains the existing MCP CLI. In OpenCode's opencode.json, configure
a local stdio server with `"mcp":{"freefall":{"type":"local","command":["freefall","mcp"]}}`
using the absolute path to the venv's freefall.exe if needed. The desktop preview starts no
MCP listener or external control endpoint. MCP tools requiring a persistent controllable
session cannot drive this preview. See the repository README for HTTP bearer authentication.
