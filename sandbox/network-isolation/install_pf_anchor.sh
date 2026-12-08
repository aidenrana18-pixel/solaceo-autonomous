#!/bin/bash
# Run locally from Aiden's administrator Terminal: sudo ./install_pf_anchor.sh
# Installs only the Solaceo filter anchor. Does not enable PF or flush global rules/states.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
RULES="$ROOT/solaceo-research.pf"
PFCONF="/etc/pf.conf"
ANCHOR_DIR="/etc/pf.anchors"
ANCHOR_FILE="$ANCHOR_DIR/solaceo.research-egress"
HOOK='anchor "solaceo/*"'
BACKUP="/etc/pf.conf.solaceo-backup.$(date +%Y%m%d%H%M%S)"

fail() { echo "ERROR: $*" >&2; exit 1; }
[ "$(/usr/bin/id -u)" -eq 0 ] || fail "Run with sudo from Aiden's administrator account."
[ -f "$RULES" ] || fail "Missing rule file: $RULES"
[ -f "$PFCONF" ] || fail "Missing $PFCONF"
[ -d "$ANCHOR_DIR" ] || fail "Missing $ANCHOR_DIR"

# Do not make changes if PF is disabled or its status cannot be read.
INFO="$(/sbin/pfctl -s info 2>&1)" || fail "Cannot read PF status: $INFO"
printf '%s\n' "$INFO" | /usr/bin/grep -q 'Status: Enabled' || fail "PF is not enabled. This installer deliberately does not enable the global firewall."

# Require known Apple baseline and reject duplicate/partial prior installs.
/usr/bin/grep -q 'anchor "com.apple/\*"' "$PFCONF" || fail "Expected Apple anchor hook not found; refusing unknown ruleset."
if /usr/bin/grep -Fq "$HOOK" "$PFCONF"; then
  /usr/bin/grep -Fq 'load anchor "solaceo/research-egress" from "/etc/pf.anchors/solaceo.research-egress"' "$PFCONF" || fail "Solaceo hook exists but load directive differs; manual review required."
else
  /usr/bin/grep -Fq 'solaceo' "$PFCONF" && fail "Partial Solaceo configuration detected; manual review required."
fi

# Validate candidate rule syntax before touching system files.
/sbin/pfctl -n -f "$RULES" >/dev/null || fail "PF parser rejected the Solaceo rule."

# Back up and prepare anchor payload with root ownership and restrictive mode.
/bin/cp -p "$PFCONF" "$BACKUP"
TMP="$ANCHOR_FILE.tmp.$$"
trap '/bin/rm -f "$TMP"' EXIT
/bin/cp "$RULES" "$TMP"
/usr/sbin/chown root:wheel "$TMP"
/bin/chmod 0644 "$TMP"
/bin/mv "$TMP" "$ANCHOR_FILE"

# Insert filter anchor and its load directive immediately before Apple filter anchor.
if ! /usr/bin/grep -Fq "$HOOK" "$PFCONF"; then
  /usr/bin/awk '
    /anchor "com.apple\/\*"/ && !done {
      print "anchor \"solaceo/*\""
      print "load anchor \"solaceo/research-egress\" from \"/etc/pf.anchors/solaceo.research-egress\""
      done=1
    }
    { print }
    END { if (!done) exit 42 }
  ' "$PFCONF" > "$PFCONF.tmp.$$" || { /bin/rm -f "$PFCONF.tmp.$$"; /bin/cp "$BACKUP" "$PFCONF"; /bin/rm -f "$ANCHOR_FILE"; fail "Could not place anchor hook; restored backup."; }
  /usr/sbin/chown root:wheel "$PFCONF.tmp.$$"
  /bin/chmod 0644 "$PFCONF.tmp.$$"
  /bin/mv "$PFCONF.tmp.$$" "$PFCONF"
fi

# Syntax-check full config before loading anything. Restore files on parse failure.
if ! /sbin/pfctl -n -f "$PFCONF"; then
  /bin/cp "$BACKUP" "$PFCONF"
  /bin/rm -f "$ANCHOR_FILE"
  fail "Full PF config validation failed; restored previous config and removed anchor payload."
fi

# Load only the dedicated child anchor. No global ruleset reload or state flush.
if ! /sbin/pfctl -a solaceo/research-egress -f "$ANCHOR_FILE"; then
  /bin/cp "$BACKUP" "$PFCONF"
  /bin/rm -f "$ANCHOR_FILE"
  /sbin/pfctl -a solaceo/research-egress -F rules >/dev/null 2>&1 || true
  fail "Anchor load failed; restored config and removed anchor rules."
fi

echo "INSTALLED: Solaceo UID 502 TCP/UDP egress anchor."
echo "Backup: $BACKUP"
echo "Anchor rules:"
/sbin/pfctl -a solaceo/research-egress -sr
printf '%s\n' 'IMPORTANT: Verify fresh UID 502 IPv4/IPv6 TCP and UDP attempts, PF counters, and UID 501/503 connectivity before considering isolation passed.'
printf '%s\n' 'Rollback: sudo /bin/cp '"$BACKUP"' /etc/pf.conf && sudo /sbin/pfctl -a solaceo/research-egress -F rules && sudo /bin/rm -f /etc/pf.anchors/solaceo.research-egress'
