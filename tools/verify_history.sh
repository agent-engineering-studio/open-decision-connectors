#!/usr/bin/env bash
# Verifica che la storia importata corrisponda a quella dei repository d'origine.
set -uo pipefail
root=$(git rev-parse --show-toplevel)
cd "$root"
src=${SOURCES_DIR:-/Users/gzileni/Git}
fail=0
while IFS=$'\t' read -r folder repo sha licence; do
  ko=""
  a=$(git log --follow --format=%s -- "connectors/$folder/README.md" | tail -1)
  b=$(git -C "$src/$repo" log --reverse --format=%s "$sha" -- README.md | head -1)
  { [ -n "$a" ] && [ "$a" = "$b" ]; } || ko="$ko primo commit del README ('$a' != '$b');"
  # Solo la storia importata (il secondo genitore della fusione di import), non i commit successivi.
  m=$(git log --format=%H --grep="^import($folder): " --merges -1)
  c=$(git rev-list --count --no-merges "${m:-HEAD}^2" -- "connectors/$folder")
  d=$(git -C "$src/$repo" rev-list --count --no-merges "$sha")
  [ "$c" = "$d" ] || ko="$ko conteggio commit ($c != $d);"
  e=$(git log --format=%an -1 --follow -- "connectors/$folder/pyproject.toml")
  [ -n "$e" ] || ko="$ko autore di pyproject.toml vuoto;"
  if [ -n "$ko" ]; then echo "KO $folder:$ko"; fail=1; else echo "ok $folder"; fi
done < <(tail -n +2 tools/sources.tsv)
exit $fail
