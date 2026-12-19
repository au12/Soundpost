#!/bin/sh
# Drops root and runs Soundpost as PUID:PGID (Unraid default 99:100).
# If the container is already started as a non-root user (--user), it just runs.
set -eu

umask "${UMASK:-022}"
DATA="${SOUNDPOST_DATA:-/data}"

if [ "$(id -u)" = "0" ]; then
  PUID="${PUID:-99}"
  PGID="${PGID:-100}"
  case "$PUID$PGID" in
    *[!0-9]*) echo "PUID and PGID must be numbers" >&2; exit 64 ;;
  esac
  if [ "$PUID" = "0" ]; then
    echo "Refusing to run as root. Set PUID to a non-root user (Unraid: 99)." >&2
    exit 64
  fi
  mkdir -p "$DATA"
  # Only fix ownership when it is wrong, so a big data folder doesn't slow every start.
  if [ "$(stat -c %u:%g "$DATA")" != "$PUID:$PGID" ]; then
    chown -R "$PUID:$PGID" "$DATA"
  fi
  exec setpriv --reuid "$PUID" --regid "$PGID" --clear-groups "$@"
fi

exec "$@"
