# Releasing meshbook-sdk

PyPI is append-only: a version that is out cannot be replaced, only yanked.
meshbook-cli and meshbook-mcp pin `meshbook-sdk` (`>=0.4.x,<0.5`), so the
order is always **SDK first, then the CLI and the MCP** that raise their
floor to it. Paths below are relative to this repo; `../meshbook` is the
server checkout.

## 1. Before the version bump

1. Know what the server in production runs (the deployed commit of the
   server's `main`). Pin against THAT, not a branch:

       python scripts/refresh_openapi.py --server ../meshbook --rev <deployed commit>
       python scripts/refresh_vocab.py   --server ../meshbook --rev <deployed commit>

   `openapi.source.json` records the source relative to this repo and the
   commit; never an absolute path (the file ships in the sdist).
2. If `vocab.json` changed, update `meshbook/vocab.py` to match (the
   `test_vocab.py` tests say what differs).
3. The three clients share ONE snapshot: after re-pinning here, copy the same
   `openapi.json` + `openapi.source.json` into meshbook-cli and meshbook-mcp
   and check with
   `python scripts/contract_check.py --spec tests/contract/openapi.json --registry meshbook._endpoints --same-as ../meshbook-cli/tests/contract/openapi.json --same-as ../meshbook-mcp/tests/contract/openapi.json`.
4. Run everything the CI runs: `ruff check .`, `mypy`, the contract check,
   `pytest -ra`.

## 2. The release commit

1. `pyproject.toml` `version` is the only place the version is written;
   `meshbook.VERSION` reads it (a checkout's pyproject first, else the
   installed metadata).
2. `CHANGELOG.md`: a dated entry with a **Rollback** line, behaviour changes
   under their own heading, and the contract (snapshot) line.
3. `README.md` "Upgrading" section for the new version.

## 3. CI pins (critique C-30)

The workflow runs with `permissions: contents: read` and builds the
distribution once; the publish job uploads exactly the artefact the smoke
test installed. Actions are pinned by commit SHA, with the release tag in a comment
(since 01/12/2026); Dependabot proposes the updates as pull requests. When
changing a pin by hand, look the SHA up in the action's own repository (the
commit the release tag points to). Never write a SHA that was not looked up.
A major bump of upload-artifact or download-artifact must move both together,
and is only proven by a tag run, because pull-request CI never reaches the
publish job.

## 4. Tag and publish

    git tag v<version> && git push origin v<version>

CI runs the test matrix, the lowest-pin job, the build with the wheel smoke
test (the wheel installed into a clean venv must report the tag's version
from its metadata), refuses a snapshot older than 45 days, then publishes the
tested artefact through PyPI trusted publishing.

## 5. Verify what PyPI serves

In a fresh venv on any machine:

    pip install "meshbook-sdk==<version>"
    python -c "import meshbook; print(meshbook.VERSION, meshbook.VERSION_SOURCE)"

It must print the version and `metadata`. `pip download "meshbook-sdk==<version>"
--no-deps` and compare its sha256 with the CI `dist` artefact.

## 6. Roll out to the benches

Per bench, per config directory:

* pip install: `pip install -U "meshbook-sdk==<version>"`, then the CLI and
  MCP releases that need it.
* editable checkout: `git pull` in the SDK checkout. Since 0.4.4 the running
  version comes from the checkout's own `pyproject.toml`, so the stale
  install-time metadata no longer misreports it.
* uvx (the MCP): `uvx --refresh meshbook-mcp`.

Then check the bench: `mesh doctor` (SDK version, which credential is really
in use, `client.credential_status()`), and one read in each mesh the bench
uses.

## 7. Rollback

* pip: `pip install "meshbook-sdk==<previous>"` (each CHANGELOG entry names
  its own rollback and any local state to clean up).
* uvx: `uvx --from "meshbook-mcp==<previous mcp>" --with "meshbook-sdk==<previous>" meshbook-mcp`.
* A bad release on PyPI is YANKED (`pip` then skips it unless pinned
  exactly), never deleted, and fixed by a new version.
