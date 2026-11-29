#!/usr/bin/env bash
# Verifica che la storia importata corrisponda a quella dei repository d'origine.
# Per ognuna delle 19 librerie controlla: primo commit del README, numero di commit e, soprattutto, che
# l'ALBERO di connectors/<cartella> alla fusione di import (secondo genitore) sia identico all'albero del
# repository d'origine allo SHA fissato in tools/sources.tsv.
# Gli alberi d'origine si ottengono clonando da GitHub (agent-engineering-studio/<repo>, ramo main, nessun tag):
# funziona quindi su un clone fresco di questo repository. Per lavorare senza rete si può puntare
# SOURCES_DIR a una cartella che contiene i cloni locali (<SOURCES_DIR>/<repo>).
# (Con SOURCES_DIR il controllo dei riferimenti è saltato: vale solo la modalità GitHub.)
# Prima di cancellare i repository d'origine: per ognuno `git ls-remote` deve mostrare main allo SHA fissato e nessun
# altro ramo o tag (nulla che andrebbe perso), e sources.tsv deve avere esattamente 19 righe.
# Richiede il clone completo di questo repository (la storia importata), non superficiale.
set -uo pipefail
root=$(git rev-parse --show-toplevel)
cd "$root"
if [ "$(git rev-parse --is-shallow-repository)" = true ]; then
  echo "il repository è un clone superficiale: serve la storia completa (git fetch --unshallow)" >&2
  exit 2
fi
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
fail=0
rows=$(tail -n +2 tools/sources.tsv | grep -c .)
if [ "$rows" != 19 ]; then echo "KO tools/sources.tsv: $rows righe invece di 19"; fail=1; fi
while IFS=$'\t' read -r folder repo sha licence; do
  ko=""
  if [ -n "${SOURCES_DIR:-}" ]; then
    srcrepo="$SOURCES_DIR/$repo"
  else
    srcrepo="$work/$repo"
    git clone --quiet --single-branch --branch main --no-tags \
      "https://github.com/agent-engineering-studio/$repo.git" "$srcrepo" 2>/dev/null \
      || ko="$ko clone di $repo da GitHub non riuscito;"
  fi
  # Nulla va perso con la cancellazione: main allo SHA fissato, nessun altro ramo o tag (rete necessaria).
  if [ -z "${SOURCES_DIR:-}" ]; then
    refs=$(git ls-remote "https://github.com/agent-engineering-studio/$repo.git" 2>/dev/null) \
      || ko="$ko git ls-remote di $repo non riuscito;"
  fi
  if [ -z "$ko" ] && [ -z "${SOURCES_DIR:-}" ]; then
    main_sha=$(printf '%s\n' "$refs" | awk '$2 == "refs/heads/main" {print $1}')
    [ "$main_sha" = "$sha" ] || ko="$ko main non è allo SHA fissato (${main_sha:-assente});"
    others=$(printf '%s\n' "$refs" | awk 'NF && $2 != "HEAD" && $2 != "refs/heads/main" {print $2}' | tr '\n' ' ')
    [ -z "$others" ] || ko="$ko ci sono altri riferimenti: $others;"
  fi
  if [ -z "$ko" ]; then
    a=$(git log --follow --format=%s -- "connectors/$folder/README.md" | tail -1)
    b=$(git -C "$srcrepo" log --reverse --format=%s "$sha" -- README.md | head -1)
    { [ -n "$a" ] && [ "$a" = "$b" ]; } || ko="$ko primo commit del README ('$a' != '$b');"
    # Solo la storia importata (il secondo genitore della fusione di import), non i commit successivi.
    m=$(git log --format=%H --grep="^import($folder): " --merges -1)
    if [ -z "$m" ]; then
      ko="$ko fusione di import non trovata;"
    else
      c=$(git rev-list --count --no-merges "$m^2" -- "connectors/$folder")
      d=$(git -C "$srcrepo" rev-list --count --no-merges "$sha")
      [ "$c" = "$d" ] || ko="$ko conteggio commit ($c != $d);"
      # Stesse identità, non solo lo stesso numero: autore, data e titolo di ogni commit importato.
      f='%an%x09%ae%x09%at%x09%s'
      l1=$(git log --no-merges --format="$f" "$m^2" -- "connectors/$folder" | sort | cksum)
      l2=$(git -C "$srcrepo" log --no-merges --format="$f" "$sha" | sort | cksum)
      [ "$l1" = "$l2" ] || ko="$ko elenco dei commit diverso;"
      # Albero importato (cartella alla fusione, secondo genitore) contro albero d'origine allo SHA fissato.
      t1=$(git rev-parse "$m^2:connectors/$folder" 2>/dev/null)
      t2=$(git -C "$srcrepo" rev-parse "$sha^{tree}" 2>/dev/null)
      { [ -n "$t1" ] && [ "$t1" = "$t2" ]; } || ko="$ko albero diverso (${t1:-?} != ${t2:-?});"
    fi
    e=$(git log --format=%an -1 --follow -- "connectors/$folder/pyproject.toml")
    [ -n "$e" ] || ko="$ko autore di pyproject.toml vuoto;"
  fi
  [ -z "${SOURCES_DIR:-}" ] && rm -rf "$srcrepo"
  if [ -n "$ko" ]; then echo "KO $folder:$ko"; fail=1; else echo "ok $folder"; fi
done < <(tail -n +2 tools/sources.tsv)
exit $fail
