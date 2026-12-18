# Contributing to AnywhereInput

Thanks for helping! This guide covers setup, tests and the quality gates.

## Getting started

1. Fork the repository on GitHub and clone your fork:
   ```bash
   git clone https://github.com/<you>/AnywhereInput.git
   cd AnywhereInput-main
   ```
2. Create a branch: `git checkout -b feature/your-feature-name`

## Development setup

### Windows (PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev,app,audio]"
pre-commit install
```

### Linux / macOS

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev,app,audio]"
pre-commit install
```

Extras: `dev` = test + lint tools, `app` = PyQt6 admin app, `audio` = system-audio
capture. Tests that need a missing extra are skipped automatically (PyQt6 tests
via `importorskip`, audio via the backend guard), so `pip install -e ".[dev]"`
is enough for a basic run.

On headless Linux the GUI tests need Qt's system libraries (`libgl1`,
`libegl1`, `libxkbcommon0`); they run with `QT_QPA_PLATFORM=offscreen`, which
the test file sets itself - no display server required.

## Running the tests

```bash
python -m pytest tests/ -q          # full Python suite (~15 s)
python -m pytest tests/test_auth.py -v   # a single file
node --test tests/js/              # browser-client JS tests (Node 18+)
```

Notes per OS:

- **Windows**: use `python -m pytest` (a bare `pytest` only works if the venv is
  active and on PATH).
- **Linux**: X11/display-dependent tests are skipped when no display exists;
  everything else runs headless.
- **macOS**: the capture backend tests use mocks; no screen-recording
  permission is needed for the suite.

## Quality gates (must pass before a PR)

```bash
black --check src
flake8 src/
mypy src/anywhereinput --ignore-missing-imports
```

CI runs these plus the test matrix (Linux/Windows/macOS, Python 3.10-3.14),
the JS checks and a coverage floor. Run `black src` to auto-format.

## Project layout

```
src/anywhereinput/
  server/       HTTP/WS server, handlers, lifecycle
  screen_capture/   capture backends (base + per-OS hooks)
  static/       browser client (HTML/CSS/ES modules)
  admin/        PyQt6 admin app
tests/          pytest suite
tests/js/       node --test suite for the client JS
docs/           user and developer documentation
```

## Guidelines

- Keep changes focused - one feature/fix per PR.
- Match the surrounding style; add a test for every behavior change.
- Update `CHANGELOG.md` and the relevant docs when behavior changes.
- Never log tokens, tunnel URLs or personal data.
- Test on another OS if you can (Windows and Linux are the primary targets).

## Submitting a PR

Push your branch and open a pull request using the template. Include what
changed, why, and how you tested it (OS, browser, device).

## Areas for contribution

- **Bug fixes** - see open issues
- **Features** - check `docs/PLAN.md` for the roadmap first
- **Documentation** - guides, examples, typo fixes
- **Testing** - real devices, networks and browsers
- **Performance** - capture/streaming optimizations

## Reporting issues

- Bugs and feature requests: GitHub Issues (templates provided)
- Security problems: please use a private
  [security advisory](https://github.com/z-hussein/AnywhereInput/security/advisories/new),
  never a public issue

---

Thank you for making AnywhereInput better!
