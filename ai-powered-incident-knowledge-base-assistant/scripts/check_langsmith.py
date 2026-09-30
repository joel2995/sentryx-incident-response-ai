"""Is LangSmith working?  python scripts/check_langsmith.py

1. Reads the LangSmith settings from .env (LANGSMITH_TRACING, LANGSMITH_API_KEY, LANGSMITH_PROJECT).
2. Checks that the key is accepted by LangSmith.
3. Sends one real traced question through ResolveX (with an email + password in it, to prove masking).
4. Reads the trace back from LangSmith: span names, masked inputs, which LLM answered.
The key itself is never printed. Exit code 0 when the trace arrived.
"""
import os
import sys
import time
import warnings
from datetime import datetime, timedelta, timezone
from pathlib import Path

warnings.filterwarnings("ignore", category=DeprecationWarning, module="langsmith")
warnings.filterwarnings("ignore", message=r".*list_runs\(\) is deprecated.*")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("EVENT_BUS", "off")  # this check should not add events to the local event log

from app.core.config import get_settings  # noqa: E402
from app.core.logging import setup_logging  # noqa: E402
from app.observability import tracing  # noqa: E402

QUESTION = "VPN access denied for jane.doe@corp.com even though password=Winter2026 is correct"


def main() -> int:
    setup_logging("WARNING")
    s = get_settings()
    st = tracing.configure(s)
    print(f"1. Settings : tracing={s.langsmith_tracing}  key set={bool(s.langsmith_api_key.get_secret_value().strip())}  "
          f"project={s.langsmith_project}  -> enabled={st.get('enabled')} {st.get('error') or ''}")
    if not st.get("enabled"):
        print("   Fix: in .env set LANGSMITH_TRACING=true and LANGSMITH_API_KEY=<your key>, then run again.")
        return 1

    from langsmith import Client

    client = Client(api_key=s.langsmith_api_key.get_secret_value().strip(), api_url=s.langsmith_endpoint)
    try:
        n = len(list(client.list_projects(limit=100)))
        print(f"2. Key      : accepted by LangSmith ({n} projects visible)")
    except Exception as e:  # noqa: BLE001
        msg = f"{e.__class__.__name__}: {str(e)[:220]}"
        print(f"2. Key      : FAILED - {msg}")
        if "CERTIFICATE_VERIFY_FAILED" in msg:
            print("   Fix: your network inspects HTTPS. Make sure the venv is active (truststore is installed) and retry.")
        elif "401" in msg or "403" in msg or "Unauthorized" in msg:
            print("   Fix: the key is invalid - create a new one at smith.langchain.com -> Settings -> API keys.")
        return 1

    from app.engine import Engine

    start = datetime.now(timezone.utc) - timedelta(seconds=10)
    r = Engine(s).resolve(QUESTION, include_triage=True, log_endpoint=None)
    print(f"3. Request  : resolve answered by {r.llm_meta.model_used or 'ML answer selector'} (fallback level {r.llm_meta.fallback_level})")

    print("   waiting for the trace to arrive", end="", flush=True)
    runs = []
    for _ in range(12):
        time.sleep(5)
        print(".", end="", flush=True)
        runs = list(client.list_runs(project_name=s.langsmith_project, start_time=start, limit=100))
        if any(x.name == "resolve" for x in runs):
            break
    print()
    names = sorted({x.name for x in runs})
    print(f"4. Traces   : {len(runs)} runs received -> {', '.join(names) or 'none'}")
    root = next((x for x in runs if x.name == "resolve"), None)
    if not root:
        print("   No 'resolve' trace yet. LangSmith can lag a minute - run the script again, or check the project in the browser.")
        return 1
    inputs = str(root.inputs or {})
    masked = "jane.doe" not in inputs and "Winter2026" not in inputs
    print(f"5. Masking  : {'OK - email and password never left the service' if masked else 'NOT MASKED'}")
    llm = next((x for x in runs if x.name == "openrouter_completion"), None)
    if llm:
        o = llm.outputs or {}
        tokens = (o.get("usage_metadata") or {}).get("total_tokens")
        print(f"6. LLM span : model={o.get('model')} fallback_level={o.get('fallback_level')} tokens={tokens}")
    print(f"\nLangSmith is working. Open https://smith.langchain.com -> project '{s.langsmith_project}' -> trace 'resolve'.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
