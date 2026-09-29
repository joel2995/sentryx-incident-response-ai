#!/usr/bin/env bash
# End-to-end smoke test against a running API: health, search, resolve, sign-in, roles, tickets, Rex, MCP.
# Usage: bash scripts/smoke_test.sh [API_URL]      (reads SERVICE_API_KEY and demo passwords from .env if present)
set -uo pipefail
cd "$(dirname "$0")/.."
API=${1:-http://localhost:8000}
env_get() { grep -E "^$1=" .env 2>/dev/null | head -1 | cut -d= -f2-; }
KEY=${SERVICE_API_KEY:-$(env_get SERVICE_API_KEY)}; KEY=${KEY:-dev-key}
ENG_PW=${DEMO_ENGINEER_PASSWORD:-$(env_get DEMO_ENGINEER_PASSWORD)}; ENG_PW=${ENG_PW:-Engineer@2026!}
ADM_PW=${DEMO_ADMIN_PASSWORD:-$(env_get DEMO_ADMIN_PASSWORD)}; ADM_PW=${ADM_PW:-Admin@2026!}
PY=python; [ -x .venv/bin/python ] && PY=.venv/bin/python; [ -x .venv/Scripts/python ] && PY=.venv/Scripts/python
pass=0; fail=0
check() { if [ "$2" = "0" ]; then echo "  PASS  $1"; pass=$((pass+1)); else echo "  FAIL  $1"; fail=$((fail+1)); fi; }
json() { $PY -c "import sys,json; d=json.load(sys.stdin); print($1)"; }

echo "Smoke test against $API"
curl -fs "$API/health" >/dev/null; check "API health" $?
r=$(curl -fs "$API/ready"); echo "$r" | json "d['incidents']" | grep -q '[0-9]'; check "engine ready ($(echo "$r" | json "d['llm']['mode']") LLM mode)" $?

top=$(curl -fs -X POST "$API/api/v1/search" -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -d '{"query":"x509 certificate has expired","top_k":3}' | json "d['results'][0]['title']")
[ "$top" = "Expired SSL/TLS Certificate" ]; check "hybrid search (top: $top)" $?

scope=$(curl -fs -X POST "$API/api/v1/search" -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -d '{"query":"How do I apply for annual leave?"}' | json "d['in_scope']")
[ "$scope" = "False" ]; check "out-of-scope question refused" $?

mode=$(curl -fs -X POST "$API/api/v1/resolve" -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -d '{"query":"Users say the app freezes when updating records and the request does not complete"}' | json "d['llm_meta']['mode'] + ' ' + str(d['validation']['grounded'])")
echo "$mode" | grep -q "True"; check "grounded resolution ($mode)" $?

tok=$(curl -fs -X POST "$API/auth/login" -H "Content-Type: application/json" -d "{\"username\":\"l1.engineer\",\"password\":\"$ENG_PW\"}" | json "d['access_token']")
[ -n "$tok" ]; check "engineer sign-in" $?
code=$(curl -s -o /dev/null -w "%{http_code}" "$API/api/v1/admin/overview" -H "Authorization: Bearer $tok")
[ "$code" = "403" ]; check "engineer blocked from admin API (HTTP $code)" $?
tn=$(curl -fs -X POST "$API/api/v1/tickets" -H "Authorization: Bearer $tok" -H "Content-Type: application/json" \
  -d '{"title":"Smoke test: VPN denied from home","description":"Remote users are denied by the VPN although credentials are correct."}' | json "d['number'] + ' ' + d['support_tier']")
[ -n "$tn" ]; check "ticket created + auto-triaged ($tn)" $?

rex=$(curl -fs -X POST "$API/api/v1/rex/conversations" -H "Authorization: Bearer $tok" -H "Content-Type: application/json"   -d '{"message":"Users say the app freezes when they save records"}' | json "d['status'] + ' ' + d['candidates'][0]['cause'][:40]")
echo "$rex" | grep -Eq "^(diagnosing|guiding) "; check "Rex starts troubleshooting ($rex)" $?

atok=$(curl -fs -X POST "$API/auth/login" -H "Content-Type: application/json" -d "{\"username\":\"admin\",\"password\":\"$ADM_PW\"}" | json "d['access_token']")
curl -fs "$API/api/v1/admin/overview" -H "Authorization: Bearer $atok" >/dev/null; check "admin overview" $?

tools=$(printf '%s\n' '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' | IKB_API_URL="$API" $PY -m mcp_server.server | json "len(d['result']['tools'])")
[ "$tools" -ge 5 ]; check "MCP server exposes $tools tools" $?

echo; echo "$pass passed, $fail failed"
[ "$fail" = "0" ]
