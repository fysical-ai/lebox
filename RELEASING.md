# Releasing

`lebox` and `lerobot_strategy_lebox` are released together, with the same version, from a tag on `main`. Pushing the tag does the rest (`.github/workflows/release.yml`): it builds both packages, publishes them to PyPI and makes a GitHub release with the changelog section as its notes.

## Each release

1. On a branch, set the new version in:
   - `pyproject.toml`
   - `lerobot_strategy_lebox/pyproject.toml` (both `version` and, for a new minor version, the `lebox` dependency range)
   - `CITATION.cff` (`version` and `date-released`)
2. In `CHANGELOG.md`, rename "Unreleased" to the version and date, add a new empty "Unreleased", and update the links at the bottom.
3. Merge the pull request once CI is green.
4. Tag and push:

   ```bash
   git checkout main && git pull
   git tag -a v0.2.0 -m "LeBox 0.2.0"
   git push origin v0.2.0
   ```

The workflow refuses a tag that does not match both package versions.

## One-time setup (before the first release)

PyPI publishing uses trusted publishing, so no token is stored in the repository.

1. On PyPI, under *Your account → Publishing*, add a pending trusted publisher for **each** project name, `lebox` and `lerobot_strategy_lebox`:
   - owner `fysical-ai`, repository `lebox`, workflow `release.yml`, environment `pypi`.
2. On GitHub, *Settings → Environments*, create an environment named `pypi`. Adding yourself as a required reviewer makes every release wait for a click.
3. Recommended: *Settings → Branches*, protect `main` and require the CI checks to pass.
