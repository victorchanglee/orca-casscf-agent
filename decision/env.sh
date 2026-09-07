# Source this before running anything in decision/.
#
# BASE_DIR must be set EXPLICITLY: casscf_agent/config.py derives it from
# Path(__file__).resolve(), and .resolve() follows the `code` symlink back to
# the main project -- so the symlink alone is not enough to keep runs here.
export DECISION=/anvil/projects/x-phy250069/Claude/decision
export CASSCF_AGENT_BASE_DIR=$DECISION
export PYTHONPATH=$DECISION/code
# System /usr/bin/python3 is 3.6.8 (no dataclasses); casscf_agent needs 3.7+.
export PY=/apps/spack/anvil/apps/python/3.9.5-gcc-11.2.0-vtey2yv/bin/python3
