#!/usr/bin/env bash
# Check a VPS deployment from the outside: what the internet can and cannot reach.
#
#   deploy/vps/check.sh https://hydra.example.com [https://my-vps.tail1234.ts.net:8443]
#
# Run it from your laptop. The second URL (the admin page on your tailnet) is optional and only
# answers from a device on your tailnet. Exits non-zero if any check failed.
# Extra curl options go in CHECK_CURL_OPTS (e.g. "-k --resolve name:443:1.2.3.4" for a test).
set -uo pipefail
set -f  # CHECK_CURL_OPTS is split on spaces, never globbed (e.g. --noproxy *)

PUBLIC="${1:?usage: $0 https://public-domain [https://admin-url-on-tailnet]}"
PUBLIC="${PUBLIC%/}"
ADMIN="${2:-}"
ADMIN="${ADMIN%/}"
CURL=(curl -sS --max-time 10 ${CHECK_CURL_OPTS:-})
fail=0

status() { local code; code="$("${CURL[@]}" -o /dev/null -w '%{http_code}' "$@" 2>/dev/null)"; echo "${code:-000}"; }

expect() { # expect <code> <label> <curl args...>
  local want="$1" label="$2"; shift 2
  local got; got="$(status "$@")"
  if [[ "$got" == "$want" ]]; then
    printf '  ok    %-52s %s\n' "$label" "$got"
  else
    printf '  FAIL  %-52s got %s, want %s\n' "$label" "$got" "$want"; fail=1
  fi
}

echo "Internet side: $PUBLIC"
expect 200 "health check" "$PUBLIC/healthz"
expect 401 "/mcp without a key asks for login" -X POST -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize"}' "$PUBLIC/mcp"
expect 200 "OAuth metadata for apps" "$PUBLIC/.well-known/oauth-authorization-server"
expect 200 "protected resource metadata" "$PUBLIC/.well-known/oauth-protected-resource/mcp"
expect 404 "admin page is hidden" "$PUBLIC/admin/"
expect 404 "admin API is hidden" "$PUBLIC/admin/api/status"
expect 404 "provider callback is hidden" "$PUBLIC/oauth/callback?code=x&state=y"
expect 404 "router mode is hidden" "$PUBLIC/a/anything/mcp"

issuer="$("${CURL[@]}" "$PUBLIC/.well-known/oauth-authorization-server" 2>/dev/null \
  | python3 -c 'import json,sys; print(json.load(sys.stdin).get("issuer",""))' 2>/dev/null)"
if [[ "${issuer%/}" == "$PUBLIC" ]]; then
  printf '  ok    %-52s %s\n' "issuer is the public URL" "$issuer"
else
  printf '  FAIL  %-52s got "%s"\n' "issuer is the public URL (HYDRA_DOMAIN?)" "$issuer"; fail=1
fi

host="$(python3 -c 'import sys,urllib.parse as u; print(u.urlsplit(sys.argv[1]).hostname)' "$PUBLIC")"
if "${CURL[@]}" --connect-timeout 4 -o /dev/null "http://$host:8765/healthz" 2>/dev/null; then
  printf '  FAIL  %-52s\n' "port 8765 answers on the internet: publish it on 127.0.0.1 only"; fail=1
else
  printf '  ok    %-52s\n' "port 8765 is closed to the internet"
fi

if [[ -n "$ADMIN" ]]; then
  echo "Tailnet side: $ADMIN"
  expect 200 "health check" "$ADMIN/healthz"
  expect 200 "admin page" "$ADMIN/admin/"
  expect 401 "admin API needs the token" "$ADMIN/admin/api/status"
fi

if [[ $fail == 0 ]]; then echo "All checks passed."; else echo "Some checks failed."; fi
exit $fail
