#!/bin/sh
set -eu
RULE_FILE="${1:-$(dirname "$0")/solaceo-research.pf}"
[ -f "$RULE_FILE" ] || { echo "FAIL: rule file not found" >&2; exit 2; }
# -n parses without loading. Do not use -f against /etc/pf.conf here.
exec /sbin/pfctl -n -f "$RULE_FILE"
