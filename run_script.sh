#!/bin/bash
# run_script.sh — wrapper used by Claude agents to run a Layeready script
# Usage: bash run_script.sh <script_name.py> [args...]
# Captures output, prints summary + JSON block for the agent.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPT="$1"
shift

if [ -z "$SCRIPT" ]; then
    echo "ERROR: No script specified."
    echo "Usage: bash run_script.sh <script_name.py> [args...]"
    exit 1
fi

FULL_PATH="$SCRIPT_DIR/$SCRIPT"
if [ ! -f "$FULL_PATH" ]; then
    echo "ERROR: Script not found: $FULL_PATH"
    exit 1
fi

echo "=== Layeready Script Runner ==="
echo "Script: $SCRIPT"
echo "Started: $(date)"
echo "==============================="
echo ""

# Run the script, capture exit code
python3 -I "$FULL_PATH" "$@"
EXIT_CODE=$?

echo ""
echo "==============================="
echo "Finished: $(date)"
echo "Exit code: $EXIT_CODE"

if [ $EXIT_CODE -ne 0 ]; then
    echo "STATUS: SCRIPT FAILED — send full output to Ken"
fi

exit $EXIT_CODE
