# Releasing

A release is made by pushing a tag. `.github/workflows/release.yml` then checks
the version, builds the wheel and the source archive, runs the built wheel once
and creates the GitHub release with the notes from `CHANGELOG.md`. Releases are
immutable, so a mistake needs a new version.

## Steps

1. Set the same version in `pyproject.toml` and
   `backend/agentgymnasium/__init__.py`, and run `uv lock`.
2. Give the changelog section the heading `## <version>`.
3. Merge to `main`.
4. Tag that commit and push the tag:

   ```bash
   git tag v<version>
   git push origin v<version>
   ```

## PyPI

The workflow publishes to PyPI only when the repository variable
`PUBLISH_TO_PYPI` is `true`. Before the first publication, add a pending
publisher on PyPI with these values:

| Field | Value |
|---|---|
| PyPI project name | `agentgymnasium` |
| Owner | `oney-erge` |
| Repository | `AgentGymnasium` |
| Workflow | `release.yml` |
| Environment | `pypi` |

## Earlier Windows Previews

The [Windows preview](https://github.com/oney-erge/AgentGymnasium/releases/tag/preview-windows-2026-10-30)
includes its source commit, wheel, checksums and `refresh_archive.py`. The script
replaces the application inside an earlier Windows runtime archive. It does not
build that runtime from scratch and it does not check that the application
starts. These archives are unsigned and have not been run on clean machines.
