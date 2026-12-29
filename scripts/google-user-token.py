# /// script
# requires-python = ">=3.11"
# dependencies = ["google-auth-oauthlib>=1.2", "google-api-python-client>=2.0"]
# ///
"""Create AutoPoC Google credentials for a personal Google account.

Service accounts own no Drive storage, so they cannot upload into a personal
My Drive. This signs you in through a browser with your own OAuth desktop
client and writes an authorized-user token that AUTOPOC_SHEET_CREDENTIALS
accepts. It requests only Docs and app-created Drive files, then creates the
destination folder with the same token so AutoPoC can write to it.

    uv run scripts/google-user-token.py CLIENT_SECRET.json TOKEN.json
"""

import json
import os
import sys

from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

SCOPES = [
    "https://www.googleapis.com/auth/documents",
    "https://www.googleapis.com/auth/drive.file",
]


def main(client_secret: str, token_path: str, folder_name: str = "AutoPoC") -> None:
    credentials = InstalledAppFlow.from_client_secrets_file(client_secret, SCOPES).run_local_server(
        port=0, open_browser=True
    )
    token = {"type": "authorized_user", **json.loads(credentials.to_json())}
    descriptor = os.open(token_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as handle:
        json.dump(token, handle)
    folder = (
        build("drive", "v3", credentials=credentials)
        .files()
        .create(
            body={"name": folder_name, "mimeType": "application/vnd.google-apps.folder"},
            fields="id",
        )
        .execute()
    )
    print(f"Token written to {token_path}")
    print(f"GOOGLE_DOCS_FOLDER_ID={folder['id']}")


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4):
        sys.exit(__doc__)
    main(*sys.argv[1:])
