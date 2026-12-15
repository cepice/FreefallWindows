# FreefallWindows — Codex handoff

## Goal
Develop a usable Freefall desktop app for Windows 10 and 11. Work in the existing `windows-native` branch; do not merge to main or publish releases without review. Keep upstream MIT attribution and preserve macOS/Linux compatibility.

## Starting point
- The shared planner/brain is Python under `src/freefall/`; the Windows client is Rust under `clients/windows/`. Reuse the protocol and common core in `clients/core/`; read `clients/MONOREPO.md`, `protocol/README.md`, `CONTRIBUTING.md` and `SECURITY.md`.
- `clients/windows/src/process.rs` adds Win32 process identity, visible window enumeration and tests; `lib.rs` exposes it on Windows. The real backend is still a stub. This code has not been verified by the previous assistant on a Windows machine.
- `.github/workflows/windows-native.yml` defines Windows build and tests. Inspect actual CI results before claiming success.
- The current shared headless runner denies drive mode and uses a fake target for private mode. Keep the restrictions until safe native binding and an explicit consent/stop flow exist.

## Implementation order
1. Inspect the repository, recent commits and CI. Compile and test the existing code; fix build failures first.
2. Connect native process and window discovery to the client. Implement real full-display capture, then isolated per-window capture for Private mode. Fail closed: never crop another application's pixels into a private frame; validate PID plus process creation time and window identity.
3. Implement scoped Windows UI Automation and background actions. Never read or transmit secure field values or other processes' accessibility data. Revalidate targets before actions.
4. Implement foreground input only after explicit user consent, a reliable emergency stop (double Esc), user takeover detection and key/button release on cancellation. Do not bypass UAC, protected desktops or OS permission boundaries. Retain confirmation gates for destructive actions, sending, payment and credentials. Default to dry-run.
5. Build a Windows graphical interface with visible capture/activity state, model selection, settings, push-to-talk, and local secret storage (Windows Credential Manager or equivalent). Preserve provider support including OpenRouter, OpenAI, Gemini, Anthropic, local models and MCP; document OpenCode integration. Bind services to loopback by default and keep authentication requirements.
6. Build a Windows installer (.exe or MSI) bundling the Python brain, with clean install/uninstall and no embedded API keys. Add repeatable Windows CI builds and tests. Publish artifacts for review, not a production release without approval.

## Verification
- Run `cargo test --locked --manifest-path clients/Cargo.toml -p freefall-windows` and shared core tests, plus applicable Python tests and protocol checks.
- Use offline fakes and a controlled fixture app for tests; do not inject input into unrelated applications or use real personal data.
- Real screen, microphone, multi-monitor/DPI, privacy, emergency stop and interactive UI require testing on an actual Windows desktop. Clearly distinguish compiled, simulated and manually verified features.
- Keep small focused commits, update the README with actual supported functionality and installation steps, and record remaining blockers. Do not claim a working installer until one is built and validated.

Start with step 1 and continue in order as far as the available environment permits. Do not rewrite the whole project unnecessarily.
