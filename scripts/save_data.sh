#!/usr/bin/env bash
# Publish scrape results to the deal screen and push them to GitHub.
#   save_data.sh "<commit message>" [publish.py args...]
# With no publish args it publishes BusinessesForSale (out/bfs_listings.csv -> docs/data/bfs.json).
set -u
msg="${1:-Update listing data}"; shift || true
# A failed publish or push must fail the run, so GitHub emails instead of the screen silently going stale.
# Mid-crawl saves are marked partial, so listings not reached yet are not taken for gone.
case "$msg" in *"in progress"*) set -- "$@" --partial ;; esac
python bfs/publish.py "$@" || { echo "::error::publish.py failed; the deal screen was not updated"; exit 1; }
git config user.name "dealsourcing-bot"
git config user.email "dealsourcing-bot@users.noreply.github.com"
git add docs/data/*.json
[ -d docs/data/text ] && git add docs/data/text
if git diff --cached --quiet; then echo "No data changes"; exit 0; fi
# [skip render]: the page reads its data from GitHub, so Render needn't rebuild (500 free build minutes a month).
git commit -q -m "[skip render] $msg"
for i in 1 2 3 4; do git pull --rebase -q && git push -q && exit 0; sleep $((i * 5)); done
echo "::error::Push failed after 4 tries; the deal screen was not updated" >&2
exit 1
