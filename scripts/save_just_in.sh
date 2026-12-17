#!/usr/bin/env bash
# Push docs/data/just_in.json when the watcher changed it. Nothing else writes that file.
set -u
git config user.name "dealsourcing-bot"
git config user.email "dealsourcing-bot@users.noreply.github.com"
git add docs/data/just_in.json 2>/dev/null
if git diff --cached --quiet; then echo "Nothing new to save"; exit 0; fi
git commit -q -m "Just in: new BusinessesForSale listings"
for i in 1 2 3 4; do git pull --rebase -q && git push -q && exit 0; sleep $((i * 5)); done
echo "::error::Push failed after 4 tries; the new listings were not saved" >&2
exit 1
