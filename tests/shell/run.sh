#!/usr/bin/env bash
# Runs every shell test. They use fake tools and never touch the network.
cd "$(dirname "$0")" || exit 1
status=0
for test_file in test_*.sh; do
  bash "$test_file" || status=1
done
exit "$status"
