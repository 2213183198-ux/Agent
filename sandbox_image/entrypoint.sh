#!/bin/bash
set -euo pipefail

tmpfile=$(mktemp /tmp/code_XXXXXX.py)
cat > "$tmpfile"
export SANDBOX_CODE_FILE="$tmpfile"

python3 - <<'PYEOF'
import contextlib
import io
import json
import os
import traceback

stdout_buf = io.StringIO()
code_file = os.environ["SANDBOX_CODE_FILE"]

with open(code_file, encoding="utf-8") as fh:
    code = fh.read()

try:
    exec_globals = {
        "__builtins__": __builtins__,
    }
    with contextlib.redirect_stdout(stdout_buf):
        exec(compile(code, "<sandbox>", "exec"), exec_globals)

    result_json = None
    chart_json = None

    if "_df" in exec_globals and exec_globals["_df"] is not None:
        df = exec_globals["_df"]
        result_json = json.loads(df.to_json(orient="records", date_format="iso"))

    if "_fig" in exec_globals and exec_globals["_fig"] is not None:
        import plotly.io as pio

        chart_json = json.loads(pio.to_json(exec_globals["_fig"]))

    payload = {
        "status": "ok",
        "stdout": stdout_buf.getvalue(),
        "result_json": result_json,
        "chart_json": chart_json,
    }
except Exception:
    payload = {
        "status": "error",
        "error": traceback.format_exc(),
        "stdout": stdout_buf.getvalue(),
    }

print(json.dumps(payload, ensure_ascii=False))
PYEOF
