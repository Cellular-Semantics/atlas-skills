#!/usr/bin/env bash
# Set up the packages for local development and run their tests.
#
#   ./dev.sh              offline suites, the release tooling and the pins report
#   ./dev.sh -m live      also read a real remote h5ad
#   ./dev.sh -q -k obs    any other pytest arguments pass straight through
#
# The eval *cases* are not run here -- they drive a real agent and cost money.
# See evals/README.md, the index of every plugin's evals.
set -euo pipefail
cd "$(dirname "$0")"

# Every package needs Python >= 3.11. Left to itself `uv venv` takes whatever
# interpreter it finds first, which can be older, and the install then fails.
# Set UV_PYTHON to test another version, e.g. UV_PYTHON=3.13 ./dev.sh.
PY="${UV_PYTHON:-3.11}"
for pkg in h5ad-obs obs-column-eval paper-access paper-access-eval gene-identity gene-identity-eval cell-positions dataset-retrieval dataset-retrieval-eval; do
  venv="packages/$pkg/.venv"
  # A venv left on an older interpreter is rebuilt rather than reused.
  if [ -x "$venv/bin/python" ] &&
     ! "$venv/bin/python" -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
    rm -rf "$venv"
  fi
  uv venv -q --allow-existing --python "$PY" "$venv"
  # paper-access also installs its [text-access] extra, so the PDF reader is tested.
  extras="test"
  [ "$pkg" = paper-access ] && extras="test,text-access"
  uv pip install -q --python "$venv/bin/python" -e "packages/$pkg[$extras]"
done

packages/h5ad-obs/.venv/bin/python -m pytest packages/h5ad-obs "$@"
# The obs output check: its catch rate against mutated tables and profiles, and
# its hook end to end. Both need h5ad-obs, which only its own venv has.
packages/h5ad-obs/.venv/bin/python -m pytest evals/remote-h5ad-obs tests/test_obs_hooks.py "$@"
packages/paper-access/.venv/bin/python -m pytest packages/paper-access "$@"
packages/obs-column-eval/.venv/bin/python -m pytest packages/obs-column-eval "$@"
packages/gene-identity/.venv/bin/python -m pytest packages/gene-identity "$@"
packages/gene-identity-eval/.venv/bin/python -m pytest packages/gene-identity-eval "$@"
packages/paper-access-eval/.venv/bin/python -m pytest packages/paper-access-eval "$@"
packages/dataset-retrieval/.venv/bin/python -m pytest packages/dataset-retrieval "$@"
packages/dataset-retrieval-eval/.venv/bin/python -m pytest packages/dataset-retrieval-eval "$@"
# The grader unit tests are free and offline: they keep a rejection check from
# quietly failing the answers it is supposed to pass.
packages/obs-column-eval/.venv/bin/python -m pytest evals "$@"
# The plugin hooks, run as the harness runs them. A hook with its exit codes
# backwards either wrecks a session or silently disables itself, and nothing
# else would catch either. Alongside them, the release tooling, against
# throwaway git repos.
# The supplement manifest check and the citation check: their catch rates,
# against mutated manifests and mutated citations.
# The benchmark runner and its metrics read the gold from paper-access-eval.
uv pip install -q --python packages/paper-access/.venv/bin/python -e packages/paper-access-eval
packages/paper-access/.venv/bin/python -m pytest evals/paper-access "$@"
packages/paper-access/.venv/bin/python -m pytest tests "$@"
# The gene records check: its catch rate against mutated records, and its
# hook end to end. Both need gene-identity, which only its own venv has.
packages/gene-identity/.venv/bin/python -m pytest evals/gene-identity tests/test_plugin_hooks.py "$@"
# The retrieval records check: its catch rate against mutated records, and its
# hook end to end. Both need dataset-retrieval, which only its own venv has.
# The benchmark runner and its metrics read the gold from dataset-retrieval-eval.
uv pip install -q --python packages/dataset-retrieval/.venv/bin/python -e packages/dataset-retrieval-eval
packages/dataset-retrieval/.venv/bin/python -m pytest evals/dataset-retrieval tests/test_plugin_hooks.py "$@"
# cell-positions needs pandas 2 (anndata), so it has its own venv; its hooks
# are run again there so the real-CLI test is not skipped. The real-data tests
# and the catch rate need the converted ABC Atlas files: see datasets/README.md.
packages/cell-positions/.venv/bin/python -m pytest packages/cell-positions tests/test_spatial_hooks.py tests/test_datasets.py "$@"
python3 scripts/versions.py report --check docs/pins.md
if command -v claude >/dev/null; then
  claude plugin validate . && for p in plugins/*/; do claude plugin validate "$p"; done
fi
