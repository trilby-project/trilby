> **English** | [Español](CONTRIBUTING.es.md)

# Contributing to Trilby

Thank you for your interest in contributing to **Trilby**. To keep the codebase lean, portable, and maintainable across Linux and UNIX-like systems, please read these guidelines before opening a Pull Request.

---

## 1. Workflow (Fork + Pull Request)

1. **Discuss large changes first:** Before implementing a new subcommand, protocol, or major refactor, open a **GitHub Issue** describing the problem and proposed design so we can align before writing code.
2. **Fork & branch:** Fork the repository, create a focused feature branch (e.g. `feat/extract-flac-tags` or `fix/check-vaapi-node`), and keep commits small and descriptive.
3. **Pass CI:** Every Pull Request must pass the automated test suite (`pytest`) and Fedora RPM build check in GitHub Actions.

---

## 2. Non-Negotiable Architecture Rules

### A. Zero External Dependencies in Core Python
- The core CLI (`src/trilby/`) runs strictly on **Python 3.10+ standard library**.
- Do not add third-party Python packages to `[project.dependencies]` in `pyproject.toml`.
- Heavy AI or media runtimes (such as `faster-whisper` or `DeepFilterNet`) must remain optional and isolated under `~/.local/share/trilby/` via `--install-env`.

### B. Permissive Licensing Only (Apache 2.0 / MIT / BSD)
- Trilby is licensed under **Apache License 2.0**.
- All contributions and integrated libraries/binaries must use permissive licenses (**Apache 2.0, MIT, BSD, ISC**). Do not introduce GPL/AGPL copyleft code or dependencies into the core codebase.

### C. OS Abstraction & UNIX-like Portability
- **Separate OS-specific adapters from portable logic:**
  - Linux-only integrations (**PipeWire**, **Podman**, **Cockpit**, **V4L2**, **VA-API**) must stay isolated in their own modules/adapters.
  - Core orchestration in `trilby hub` (MediaMTX HTTP API `:9997`, standalone Web UI `:8765`, relays, camera configs) must remain **100% portable across UNIX-like systems** (no hardcoded `systemd` calls or Linux-only paths inside the portable controller).
- **Clean typed boundaries:** Prefer `dataclasses`, explicit function signatures, and well-defined JSON schemas (`--json` outputs and MCP tool contracts) so modules remain easy to test and port to compiled binaries in the future.

### D. CLI & Documentation Discipline
- All CLI `--help` messages, error messages, and primary documentation (`README.md`, `docs/manual/TRILBY_MANUAL.md`) are maintained in **English** (with Spanish mirrors `.es.md` where applicable).
- **No vaporware:** Never document or advertise features that are not implemented and tested.
- **Keep MCP & docs in sync:** If you add a CLI option or MCP tool, update `tests/` and the corresponding sections in `README.md` / `README.es.md`.

---

## 3. Running Tests Locally

```bash
# Run pytest using uv (zero global installs required)
PYTHONPATH=src uv run --no-project --with pytest pytest -v

# Or with system pytest on Fedora
PYTHONPATH=src pytest -v
```

---

## 4. License Agreement

By submitting a Pull Request, you agree that your contributions will be licensed under the project's **Apache License 2.0** (see [LICENSE](LICENSE)).
