#!/usr/bin/env bash
# Push a watcher's small file when it changed. Nothing else writes these files.
#   save_just_in.sh                  docs/data/just_in.json (BusinessesForSale)
#   save_just_in.sh fcbb FCBB        docs/data/just_in_fcbb.json
set -u
file="docs/data/just_in${1:+_$1}.json"
git config user.name "dealsourcing-bot"
git config user.email "dealsourcing-bot@users.noreply.github.com"
git add "$file" 2>/dev/null
if git diff --cached --quiet; then echo "Nothing new to save"; exit 0; fi
# [skip render]: see save_data.sh
git commit -q -m "[skip render] Just in: new ${2:-BusinessesForSale} listings"
for i in 1 2 3 4; do git pull --rebase -q && git push -q && exit 0; sleep $((i * 5)); done
echo "::error::Push failed after 4 tries; the new listings were not saved" >&2
exit 1
