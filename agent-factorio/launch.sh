#!/bin/zsh
set -eu

ROOT_DIR=${0:A:h:h}

"$ROOT_DIR/.venv/bin/python" "$ROOT_DIR/agent-factorio/llm_config.py" --validate

export PYTHONPATH="$ROOT_DIR/agent-factorio${PYTHONPATH:+:$PYTHONPATH}"
exec "$ROOT_DIR/.venv/bin/python" "$ROOT_DIR/agent-factorio/assistant_cli.py" "$@"
