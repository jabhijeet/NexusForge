# Release Process

This document is the authoritative checklist for publishing a new NexusForge release to PyPI.

---

## Prerequisites (one-time setup)

### PyPI Trusted Publisher

1. Create an account at [pypi.org](https://pypi.org).
2. Account Settings → Publishing → **Add a new pending publisher**:

   | Field | Value |
   |---|---|
   | PyPI project name | `nexusforge-ai` |
   | Owner | `<your-github-username-or-org>` |
   | Repository name | `nexusforge` |
   | Workflow filename | `publish.yml` |
   | Environment name | `release` |

3. GitHub repo → Settings → Environments → **New environment** → name it `release`.  
   Optional but recommended: add yourself as a required reviewer so every release requires manual approval.

### TestPyPI (optional but recommended for first release)

Repeat the Trusted Publisher setup above at [test.pypi.org](https://test.pypi.org) for smoke-testing before production.

---

## Release Checklist

Work through every item in order. Do not skip steps.

### 1. Prepare the release branch

```bash
git checkout main
git pull origin main
```

Confirm no uncommitted changes:

```bash
git status
# On branch main, nothing to commit, working tree clean
```

### 2. Bump the version

Edit **both** files — they must match:

```python
# src/nexusforge/__init__.py
__version__ = "X.Y.Z"
```

```toml
# pyproject.toml
version = "X.Y.Z"
```

Version scheme follows [Semantic Versioning](https://semver.org/):

| Change type | Example | When to use |
|---|---|---|
| Patch `X.Y.Z+1` | `0.1.0 → 0.1.1` | Bug fixes, docs, dependency updates |
| Minor `X.Y+1.0` | `0.1.0 → 0.2.0` | New features, backward-compatible |
| Major `X+1.0.0` | `0.1.0 → 1.0.0` | Breaking changes |

### 3. Update CHANGELOG.md

Move items from `[Unreleased]` into a new version section:

```markdown
## [X.Y.Z] — YYYY-MM-DD

### Added
- ...

### Changed
- ...

### Fixed
- ...
```

Update the comparison links at the bottom of `CHANGELOG.md`:

```markdown
[Unreleased]: https://github.com/your-org/nexusforge/compare/vX.Y.Z...HEAD
[X.Y.Z]: https://github.com/your-org/nexusforge/compare/vX.Y.Z-1...vX.Y.Z
```

### 4. Run the full quality gate

All four checks must pass. No exceptions.

```bash
uv run ruff format --check .
uv run ruff check .
uv run mypy src --strict
uv run pytest -q
```

Security checks:

```bash
uv run bandit -r src/ -q
uv run pip-audit
```

### 5. Build the distribution

```bash
python -m build
```

Expected output:

```
Successfully built nexusforge_ai-X.Y.Z.tar.gz and nexusforge_ai-X.Y.Z-py3-none-any.whl
```

Validate the built files:

```bash
twine check dist/nexusforge_ai-X.Y.Z*
# Checking ...: PASSED
# Checking ...: PASSED
```

### 6. Smoke-test on TestPyPI (first release or major version only)

```bash
twine upload --repository testpypi dist/nexusforge_ai-X.Y.Z*

# Install from TestPyPI in a clean virtual environment
python -m venv /tmp/test-env
/tmp/test-env/bin/pip install \
  --index-url https://test.pypi.org/simple/ \
  --extra-index-url https://pypi.org/simple/ \
  "nexusforge-ai[anthropic]"

/tmp/test-env/bin/nexus version
# nexusforge X.Y.Z
```

### 7. Commit the release

```bash
git add src/nexusforge/__init__.py pyproject.toml CHANGELOG.md
git commit -m "chore: release vX.Y.Z"
git push origin main
```

### 8. Tag and push

```bash
git tag vX.Y.Z
git push origin vX.Y.Z
```

This triggers `.github/workflows/publish.yml` automatically:

```
test      → runs full quality gate on ubuntu-latest / Python 3.12
build     → builds wheel + sdist, validates with twine
publish   → uploads to PyPI via OIDC (no stored credentials)
release   → creates GitHub Release with dist files attached
```

Monitor the workflow at:  
`https://github.com/your-org/nexusforge/actions`

### 9. Verify the release

```bash
# Wait ~2 minutes for PyPI index to update
pip install "nexusforge-ai==X.Y.Z"
nexus version
# nexusforge X.Y.Z
```

Check the PyPI project page:  
`https://pypi.org/project/nexusforge-ai/`

### 10. Post-release

Open `CHANGELOG.md` and add a new empty `[Unreleased]` section at the top:

```markdown
## [Unreleased]

---

## [X.Y.Z] — YYYY-MM-DD
...
```

Commit:

```bash
git add CHANGELOG.md
git commit -m "chore: open Unreleased section after vX.Y.Z"
git push origin main
```

---

## Manual publish (without GitHub Actions)

If the workflow is unavailable, publish directly using an API token.

Create a token at: pypi.org → Account Settings → API tokens → **Add API token** (scope: project `nexusforge-ai`).

Store it in `~/.pypirc`:

```ini
[pypi]
  username = __token__
  password = pypi-AgEIcHlwaS5vcmc...
```

Then upload:

```bash
twine upload dist/nexusforge_ai-X.Y.Z*
```

---

## Hotfix process

For urgent bug fixes against an already-released version:

```bash
git checkout -b hotfix/X.Y.Z+1 vX.Y.Z
# make the fix
# bump version to X.Y.Z+1
# run quality gate
git tag vX.Y.Z+1
git push origin vX.Y.Z+1
# merge back to main
git checkout main
git merge hotfix/X.Y.Z+1
git push origin main
```

---

## Yanking a bad release

If a published version has a critical bug, yank it on PyPI (prevents new installs, does not delete):

```bash
pip install twine
twine yank nexusforge-ai --version X.Y.Z --reason "Critical bug: <description>"
```

Users who already installed it are not affected. Immediately publish a patched version following the hotfix process above.

---

## Version history

| Version | Date | Notes |
|---|---|---|
| 0.1.0 | 2026-05-12 | Initial release |
