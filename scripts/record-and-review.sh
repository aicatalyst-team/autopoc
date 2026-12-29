#!/usr/bin/env bash
# The recorder supplies the draft. Refine it before uploading the selected video.
set -eu
export AUTOPOC_RECORDER_AUTOREVIEW=1
/usr/local/bin/entrypoint.sh "$@"
python3 -m autopoc.recorder_review || echo '{"demo_review":{"status":"incomplete","reason":"Reviewer unavailable"}}'

video="${AUTOPOC_WORK_DIR}/${AUTOPOC_PROJECT_NAME}/demo/demo.webm"
if [[ -f "$video" && -f "${AUTOPOC_SHEET_CREDENTIALS:-}" && -n "${GOOGLE_DOCS_FOLDER_ID:-}" ]]; then
    python3 -m autopoc.cli_tools google-drive-upload "$video" \
        --file-name "[AutoPoC] ${AUTOPOC_PROJECT_NAME} Demo Video" \
        --credentials "$AUTOPOC_SHEET_CREDENTIALS" --folder-id "$GOOGLE_DOCS_FOLDER_ID" \
        || echo "Final video upload unavailable"
fi
