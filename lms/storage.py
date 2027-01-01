import os
from io import BytesIO
from urllib.parse import quote

import requests
from django.core.files.base import ContentFile
from django.core.files.storage import Storage
from django.utils.deconstruct import deconstructible


@deconstructible
class VercelBlobStorage(Storage):
    """Storage Django ringan untuk Vercel Blob (Free Tier) tanpa dependensi berbayar."""

    api_base = "https://blob.vercel-storage.com"

    def __init__(self, token: str | None = None):
        self.token = token or os.getenv("BLOB_READ_WRITE_TOKEN", "").strip()

    def _headers(self, extra: dict | None = None) -> dict:
        h = {"Authorization": f"Bearer {self.token}", "x-api-version": "7"}
        if extra:
            h.update(extra)
        return h

    def _save(self, name, content):
        clean_name = name.lstrip("/").replace("\\", "/")
        data = content.read()
        resp = requests.put(
            f"{self.api_base}/{quote(clean_name, safe='/')}",
            data=data,
            headers=self._headers({"x-add-random-suffix": "1"}),
            timeout=20,
        )
        resp.raise_for_status()
        payload = resp.json()
        return payload.get("url") or clean_name

    def _open(self, name, mode="rb"):
        target_url = self.url(name)
        resp = requests.get(target_url, timeout=20)
        resp.raise_for_status()
        return ContentFile(resp.content, name=name)

    def exists(self, name):
        return False

    def url(self, name):
        if name.startswith("http://") or name.startswith("https://"):
            return name
        return f"{self.api_base}/{quote(name.lstrip('/'), safe='/')}"

    def delete(self, name):
        if not self.token:
            return
        try:
            requests.post(
                f"{self.api_base}/delete",
                json={"urls": [self.url(name)]},
                headers=self._headers({"Content-Type": "application/json"}),
                timeout=10,
            )
        except Exception:
            pass
