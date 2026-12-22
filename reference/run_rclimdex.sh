#!/usr/bin/env bash
# Run RClimDex 2.0 (Environment and Climate Change Canada, LGPL-2.1) in the R reference image,
# to know how its results compare with Climpact's (#381).
#
#   ./reference/run_rclimdex.sh                 every station
#   ./reference/run_rclimdex.sh oxford sydney   only the named runs
#
# Outputs go to reference/rclimdex/output/<run>/, as RClimDex writes them. Build the image
# first with run_r_reference.sh. PLATFORM as there.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
PLATFORM="${PLATFORM:-linux/amd64}"
IMAGE="climpact-r-ref:3.4.3-${PLATFORM#linux/}"
OUT="$HERE/rclimdex/output"
SHA=c1433c319ecbb1993a9d3ec8ec02d69500fdd978

SOURCE="$(mktemp -d)"
trap 'rm -rf "$SOURCE"' EXIT
for f in ecui ecqc rclimdexpatch daysopthreshold rclimdex; do
  curl -fsSL -o "$SOURCE/$f.r" \
    "https://raw.githubusercontent.com/ECCC-CDAS/RClimDex/$SHA/R/$f.r"
done
(cd "$SOURCE" && shasum -a 256 -c - <<'SUMS'
4db536e94da5bc443110a8221f76a771a2401da1f72b86f9a8441466ab78ca9e  ecui.r
421420de828a78cb8b53f97e1b6a12cb5d84104b895f5d08d484097bd5394505  ecqc.r
8b3a1b6cd8206cb57a85c1538c990d9408950abb87b9261278316cedd8854014  rclimdexpatch.r
b944131ad4d3272b97160ebf16d7ffbde2ae6e63e980299bfa605ab4877a40ea  daysopthreshold.r
3b55539a2811c8488933167695c18d2982f4bd7f0e98167697d989f2f2443425  rclimdex.r
SUMS
)

while IFS=, read -r run _ name lat _ start end source; do
  # lat0 is Sydney again, and the synthetic and derived stations test other things.
  [[ "$run" == lat0 || "$source" == synthetic || "$source" == derived ]] && continue
  [[ $# -eq 0 || " $* " == *" $run "* ]] || continue
  echo "=== RClimDex: $run"
  rm -rf "${OUT:?}/$run"
  mkdir -p "$OUT/$run"
  docker run --rm --platform "$PLATFORM" --entrypoint Rscript \
    -v "$HERE/rclimdex/run_rclimdex.R:/run_rclimdex.R:ro" -v "$SOURCE:/rclimdex:ro" \
    -v "$HERE/input:/input:ro" -v "$OUT/$run:/out" \
    "$IMAGE" /run_rclimdex.R "$run" "/input/${name}_${start}-${end}.txt" \
    "$([[ "$lat" == -* ]] && echo S || echo N)" </dev/null
done < <(tail -n +2 "$HERE/stations.csv")
echo "$SHA" > "$OUT/rclimdex-commit.txt"
