# Spikes

Throwaway proof-of-concept code (roadmap Phase 28). Never packaged. The findings are in
`docs/developer/v2/poc/`.

Rules:

- One folder per proof, named like its report page (`spikes/<slug>/`).
- A spike with dependencies is a standalone uv project (`[tool.uv] package = false`) with its own
  `uv.lock`. Run it with `uv run --project spikes/<slug> python spikes/<slug>/<script>.py`.
- Never add spike dependencies to the root `pyproject.toml` or `uv.lock`.
- Scratch files go in `spikes/<slug>/.cache/` (ignored by git).
- No file named `test_*.py` or `*_test.py`: the main test suite must never collect spike code.
- No writes to the real user folders. Use a temporary `TCT_HOME`.
