# CI follow-ups

- `workflows/guard.yml` still references actions by tag (`actions/checkout@v4`,
  `gitleaks/gitleaks-action@v2`). Pin them by commit SHA the same way `python.yml` does.
  Left alone on purpose: that file is the repo guard and was not touched.
- `workflows/python.yml` pins `actions/checkout` v7.0.1 and `astral-sh/setup-uv` v10.4.2 by SHA.
  Both SHAs were checked against the GitHub API on 2026-12-06. Re-check when bumping.
- Not in CI yet: SBOM, image signing, pnpm lockfile (E0.2). There are no images and no web app yet.
- `uv sync --frozen` needs `uv.lock` committed. It is in the working tree and not ignored.
