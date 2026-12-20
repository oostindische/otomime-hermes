#!/bin/bash
# Creates .venv on the Python inside Hermes Agent.app, installs the test tools, and makes Hermes's own code importable.
set -euo pipefail
cd "$(dirname "$0")/.."
payload="/Applications/Hermes Agent.app/Contents/Resources/agent-payload"
py="$(ls -d "$payload"/tools/python-3.14*/bin/python3 | head -n 1)"
uv="$(ls -d "$payload"/tools/uv-*/uv | head -n 1)"
export UV_CACHE_DIR="$PWD/.cache/uv"
[ -x .venv/bin/python ] || "$uv" venv --python "$py" .venv
"$uv" pip install --python .venv/bin/python -q pytest==9.1.1 pytest-asyncio==1.4.0
site="$(.venv/bin/python -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')"
printf '%s\n%s\n' "$payload/hermes-agent" "$payload/venv/lib/python3.14/site-packages" > "$site/hermes.pth"
echo "dev env ready: $(.venv/bin/python --version)"
