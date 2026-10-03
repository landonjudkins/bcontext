# Releasing

bcontext reaches PyPI through GitHub Actions with PyPI's trusted publishing: no token is stored
anywhere, and a release can only come from this repository's release workflow.

## Once, before the first release

1. **Make the repository public**, or the links on the PyPI page lead nowhere for anyone else.
2. **On PyPI** (and, for rehearsals, on TestPyPI), under *Your account → Publishing → Add a new
   pending publisher*, register:
   - project name `bcontext`
   - owner `landonjudkins`, repository `bcontext`
   - workflow `release.yml`
   - environment `pypi` (on TestPyPI: `testpypi`)
3. **On GitHub**, under *Settings → Environments*, create the environments `pypi` and `testpypi`.
   Adding yourself as a required reviewer on `pypi` makes every release wait for your approval.

## Each release

1. Set `version` in `pyproject.toml`, move the changelog's *unreleased* heading to that version, and
   commit.
2. Optionally rehearse: run the **release** workflow by hand from the Actions tab. It builds, checks
   and uploads to TestPyPI, and nothing else. Then
   `uv tool install --index-url https://test.pypi.org/simple/ --index-strategy unsafe-best-match bcontext`
   installs what was uploaded.
3. On GitHub, publish a release whose tag is `v` plus the version, such as `v0.1.0`. The workflow
   refuses a tag that does not match `pyproject.toml`, then builds, checks and publishes to PyPI.

A version number can be uploaded to PyPI once, ever: a mistake is fixed by releasing the next one.
