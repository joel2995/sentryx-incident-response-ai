"""Is the LLM working?  python scripts/check_llm.py

1. Probes every model in the fallback chain (primary, fallbacks, validator) directly with a tiny JSON task.
2. Asks one real incident question through the full pipeline and shows which level answered:
     level 1/2 = an LLM (gateway gpt-4o-mini, then OpenRouter),  level 3 = the ML fallback (no LLM reachable),  0 = cache.
Exit code 0 when at least one chat model answers. The same check is on Admin -> System -> "Test LLM chain".
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings  # noqa: E402
from app.core.logging import setup_logging  # noqa: E402
from app.llm.openrouter_client import OpenRouterClient  # noqa: E402


def main() -> int:
    setup_logging("WARNING")
    s = get_settings()
    print(f"LLM_GATEWAY_API_KEY configured: {s.gateway_configured} ({s.llm_gateway_url}, {s.llm_gateway_model}) - "
          f"OPENROUTER_API_KEY configured: {s.openrouter_configured} - LLM_MODE={s.llm_mode}")
    print(f"Chain: {' -> '.join(s.llm_chain)} -> ML answer selector\n")
    chain = OpenRouterClient(s).check_chain()
    print(f"{'role':<24}{'model':<46}{'result':<8}{'ms':>7}  detail")
    for r in chain["models"]:
        detail = f"answered by {r.get('answered_by')}: {r.get('sample')}" if r["ok"] else r.get("error", "")
        print(f"{r['role']:<24}{r['model']:<46}{'OK' if r['ok'] else 'FAIL':<8}{r.get('latency_ms', ''):>7}  {detail[:90]}")
    print(f"\n{chain['working']}/{chain['chain_length']} chat models answering -> {chain['verdict']}")
    if chain.get("hint"):
        print(f"Hint: {chain['hint']}")
    print()

    from app.engine import Engine
    eng = Engine(s)
    r = eng.resolve("Users report the application freezes when they update records", include_triage=False, log_endpoint=None)
    m = r.llm_meta
    print("End-to-end answer:")
    print(f"  mode={m.mode} model={m.model_used} fallback_level={m.fallback_level} latency={r.latency_ms.get('total')} ms "
          f"grounded={r.validation.grounded if r.validation else None}")
    print(f"  summary: {r.resolution.summary[:200] if r.resolution else ''}")
    for a in m.attempts[:6]:
        print(f"  attempt level {a.get('level')} {a.get('models')}: {'ok' if a.get('ok') else a.get('error', '')[:100]}")
    return 0 if chain["working"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
