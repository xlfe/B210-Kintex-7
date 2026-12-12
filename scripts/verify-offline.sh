#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 1 ]]; then
    printf 'Usage: %s NEW_OUTPUT_DIRECTORY\n' "$0" >&2
    exit 2
fi

repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
mkdir -- "$1"
output=$(cd "$1" && pwd)
cd "$repo"

python3 scripts/offline_measure.py fixture "$output/fixture"
for vivado_release in 2024.1 2026.2; do
    python3 scripts/offline_measure.py analyse \
        "$output/fixture/capture.iq" "$output/fixture/capture.json" \
        "reports/v1.0-vivado-$vivado_release" "$output/vendor-$vivado_release"
done

python3 scripts/cic_quantisation.py "$output/cic-quantisation.csv"
python3 scripts/filter_experiment.py "$output/candidate-filters"
python3 scripts/telemetry_replay.py tests/fixtures/telemetry-events.jsonl \
    tests/fixtures/telemetry-settings.json "$output/telemetry"
python3 -m pytest -q tests --junitxml="$output/pytest.xml" | tee "$output/pytest.txt"
printf 'Offline results: %s\n' "$output"
