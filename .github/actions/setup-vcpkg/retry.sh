#!/usr/bin/env bash
# Runs a command until it succeeds, waiting between attempts; exits with the
# last attempt's status. Called by action.yml around vcpkg's bootstrap;
# tests/test_setup_vcpkg_retry.py runs it directly.
#
# The bootstrap downloads the vcpkg tool from a GitHub release. That download
# has failed with HTTP 618 from release-assets.githubusercontent.com, and a
# second try a little later usually succeeds (anolishq/.github#192). Neither
# bootstrap retries it: bootstrap.sh's `curl --retry 3` retries only timeouts
# and HTTP 408, 429 and 5xx, and bootstrap.ps1's download never retries.
#
# Usage: retry.sh <command> [args...]
# Reads: RETRY_DELAYS, the seconds to wait before each retry (default "5 15 45",
#        so four attempts in all).
set -euo pipefail

read -r -a delays <<< "${RETRY_DELAYS:-5 15 45}"
attempts=$(( ${#delays[@]} + 1 ))

for (( attempt = 1; ; attempt++ )); do
  status=0
  "$@" || status=$?
  if (( status == 0 )); then
    exit 0
  fi
  if (( attempt == attempts )); then
    echo "::error::$1 failed on all ${attempts} attempts (last exit status ${status})"
    exit "$status"
  fi
  delay=${delays[attempt - 1]}
  echo "::warning::$1 failed (exit status ${status}), attempt ${attempt} of ${attempts}; retrying in ${delay}s"
  sleep "$delay"
done
