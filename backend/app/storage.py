"""
Where encrypted file attachments are kept (step 11). The app encrypts every file before upload,
so whatever is stored here is already ciphertext. The server never has the file key.

Two backends, chosen by FILE_STORAGE in secrets/.env:
- "local" (default): files in backend/data/blobs/ (git-ignored), next to the database.
- "s3": an S3 bucket. For development this is Floci, a local AWS emulator (S3_ENDPOINT_URL=http://localhost:4566);
  later the real AWS free tier by changing only the endpoint and credentials. (Added in step 11.3.)
"""

import os
import re

from .database import DB_PATH

# Next to the database (backend/data/blobs by default; a temp folder when tests set MESSENGER_DB_PATH).
_BLOB_DIR = os.path.join(os.path.dirname(os.path.abspath(DB_PATH)), "blobs")
_SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


class LocalStorage:
    def __init__(self, folder: str = _BLOB_DIR):
        self.folder = folder
        os.makedirs(folder, exist_ok=True)

    def _path(self, file_id: str) -> str:
        if not _SAFE_ID.match(file_id):          # ids are ours, but never let one become "../something"
            raise ValueError("bad file id")
        return os.path.join(self.folder, file_id + ".bin")

    def put(self, file_id: str, data: bytes):
        with open(self._path(file_id), "wb") as f:
            f.write(data)

    def get(self, file_id: str) -> bytes:
        with open(self._path(file_id), "rb") as f:
            return f.read()

    def delete(self, file_id: str):
        try:
            os.remove(self._path(file_id))
        except FileNotFoundError:
            pass


def make_storage():
    kind = os.environ.get("FILE_STORAGE", "local").strip().lower()
    if kind == "local":
        return LocalStorage()
    raise RuntimeError(f"FILE_STORAGE={kind!r} is not supported yet (use 'local')")
