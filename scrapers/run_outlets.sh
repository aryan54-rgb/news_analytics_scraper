#!/usr/bin/env bash
# Sequential sweep of the WordPress outlets confirmed by the probe.
#
# Sequential, not parallel: these all write one sqlite file, and being polite to
# one host at a time is what keeps us under the 429 threshold that Deshdoot
# started returning when two clients hit it at once.
#
# Counts in the comments are measured X-WP-Total for ?search=कुंभमेळा, not guesses.
cd "$(dirname "$0")" || exit 1
export PYTHONIOENCODING=utf-8

# Data lives outside the code tree now, so these are ../-relative rather than
# bare filenames -- otherwise the sweep would write its sqlite and CSV into
# scrapers/ beside the source.
ROOT=..
DB=$ROOT/data/state/kumbh_wp.sqlite
OUT=$ROOT/data/raw/kumbh_wp.csv
START=2022-01-01
LOG=$ROOT/logs/run_outlets.log

run () {                       # run <base> <name> [extra flags]
  local base=$1 name=$2; shift 2
  echo ""                                             | tee -a "$LOG"
  echo "=== $name  $(date +%H:%M:%S) ==================" | tee -a "$LOG"
  python wp_deep.py "$base" --name "$name" --db "$DB" --out "$OUT" \
         --start "$START" "$@" 2>&1 | tee -a "$LOG"
}

echo "### sweep started $(date +%F' '%H:%M:%S)" | tee -a "$LOG"

run https://www.loksatta.com    loksatta        # 1386 kumbh posts
run https://www.mymahanagar.com mymahanagar     #  302
run https://www.mahaenews.com   mahaenews       #  124
run https://www.saamana.com     saamana         #   67

# navarashtra: REMOVED. Its WP API ignores every filter, not just ?search= --
# ?tags= and ?categories= are dropped too, so each of the 16 taxonomies returned
# the same unfiltered 560 posts, and taxonomy discovery itself came back with
# "IPL" and "Fifa World Cup 2022" because the taxonomy search is ignored as
# well. Measured cost: ~9,000 fetches, 1 article kept. Do not re-add without a
# different seam (its sitemap is untested).
# run https://www.navarashtra.com navarashtra --skip-search

echo "" | tee -a "$LOG"
echo "### sweep finished $(date +%F' '%H:%M:%S)" | tee -a "$LOG"
