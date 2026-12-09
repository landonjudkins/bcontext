# Releasing

bcontext reaches PyPI through GitHub Actions with PyPI's trusted publishing: no token is stored
anywhere, and an upload can only come from this repository's release workflow.

## How it is set up

- **PyPI and TestPyPI** each trust this repository's `release.yml` as a publisher of `bcontext`,
  from the environments `pypi` and `testpypi`.
- **GitHub** has those two environments. `pypi` names the maintainer as a required reviewer, so every
  release waits for an approval before anything is uploaded; `testpypi` does not.

## Each release

1. Set `version` in `pyproject.toml`, move the changelog's *unreleased* heading to that version and
   the day's date, and commit and push.
2. Optionally rehearse: `gh workflow run release.yml`. It builds, checks and uploads to TestPyPI, and
   nothing else. Install what was uploaded without letting TestPyPI supply the dependencies:
   `pip install --no-deps --index-url https://test.pypi.org/simple/ bcontext==VERSION`, then
   `pip install 'mcp>=2.2,<3'`, then run the suite against it.
3. `gh release create vVERSION --target main --title "bcontext VERSION" --notes-file NOTES`, with the
   changelog's section for the version as the notes. The workflow refuses a tag that does not match
   `pyproject.toml`, then builds and checks, then waits.
4. The maintainer approves: on the run's page, **Review deployments**, tick **pypi**, **Approve and
   deploy**. Only then is it uploaded.
5. Install it from PyPI into a clean environment and run the suite against it.

A version number can be uploaded to PyPI once, ever: a mistake is fixed by releasing the next one.
