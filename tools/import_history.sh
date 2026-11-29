#!/usr/bin/env bash
# Importa la storia delle librerie elencate in tools/sources.tsv sotto connectors/<fonte>/.
# Clona sempre da GitHub (clone fresco), mai dalla cartella locale. Nessun tag.
set -euo pipefail
root=$(git rev-parse --show-toplevel)
cd "$root"
tail -n +2 tools/sources.tsv | while IFS=$'\t' read -r folder repo sha licence; do
  if [ -e "connectors/$folder" ]; then
    echo "connectors/$folder esiste già: mi fermo" >&2
    exit 1
  fi
  stage=$(mktemp -d)
  git clone --quiet --single-branch --branch main --no-tags \
    "https://github.com/agent-engineering-studio/$repo.git" "$stage/$repo"
  git -C "$stage/$repo" reset --quiet --hard "$sha"
  git -C "$stage/$repo" filter-repo --force --to-subdirectory-filter "connectors/$folder"
  git fetch --quiet --no-tags "$stage/$repo" main
  git merge --quiet --allow-unrelated-histories --no-ff FETCH_HEAD \
    -m "import($folder): storia di agent-engineering-studio/$repo fino a ${sha:0:12}" \
    -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  rm -rf "$stage"
  echo "importato $folder"
done
