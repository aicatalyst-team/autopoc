#!/usr/bin/env bash
set -euo pipefail

: "${GOOGLE_DOCS_FOLDER_ID:?A Shared Drive folder is required for recording jobs}"
test -r "${AUTOPOC_SHEET_CREDENTIALS:?}"
export AUTOPOC_JOB_UPLOAD=1
/usr/local/bin/entrypoint.sh "$@"

video="${AUTOPOC_WORK_DIR}/${AUTOPOC_PROJECT_NAME}/demo/demo.webm"
if ! ffprobe -v error -select_streams v:0 -show_entries stream=codec_name -of csv=p=0 "$video" | grep -q .; then
    echo "Recording job did not produce a readable video at $video" >&2
    exit 1
fi
exec python -m autopoc.cli_tools google-drive-upload "$video" \
    --file-name "[AutoPoC] ${AUTOPOC_PROJECT_NAME} Demo Video" \
    --credentials "$AUTOPOC_SHEET_CREDENTIALS" --folder-id "$GOOGLE_DOCS_FOLDER_ID"
