from __future__ import annotations

import logging
from pathlib import PurePosixPath

import dropbox
from dropbox.files import FileMetadata, WriteMode

logger = logging.getLogger(__name__)


class DropboxStorage:
    """Minimal Dropbox storage adapter for listing, downloading, and uploading files."""

    def __init__(self, access_token: str) -> None:
        if not access_token:
            raise ValueError("DROPBOX_ACCESS_TOKEN is required when Dropbox mode is enabled")
        self._client = dropbox.Dropbox(access_token)

    def validate_token(self) -> None:
        """Validates that the Dropbox access token is usable."""

        self._client.users_get_current_account()

    def list_product_assets(self, assets_root: str, product_sku: str) -> list[str]:
        """Lists image files under one product folder in Dropbox."""

        product_path = _normalize_path(f"{assets_root}/{product_sku}")
        entries: list[str] = []

        try:
            result = self._client.files_list_folder(product_path)
        except dropbox.exceptions.AuthError as error:
            logger.error("Dropbox auth failed while listing '%s': %s", product_path, error)
            raise
        except dropbox.exceptions.ApiError:
            logger.info("Dropbox product folder missing or inaccessible: %s", product_path)
            return []

        while True:
            for entry in result.entries:
                if isinstance(entry, FileMetadata) and _is_image(entry.name):
                    entries.append(entry.path_display or entry.path_lower or "")
            if not result.has_more:
                break
            result = self._client.files_list_folder_continue(result.cursor)

        return [entry for entry in entries if entry]

    def download_file(self, dbx_path: str) -> bytes:
        """Downloads a Dropbox file and returns its bytes."""

        normalized = _normalize_path(dbx_path)
        logger.info("Downloading Dropbox file: %s", normalized)
        _, response = self._client.files_download(normalized)
        return response.content

    def upload_file(self, dbx_path: str, content: bytes) -> None:
        """Uploads bytes to Dropbox using overwrite mode."""

        path = _normalize_path(dbx_path)
        parent = str(PurePosixPath(path).parent)
        if parent and parent != "/":
            self._ensure_folder(parent)

        logger.info("Uploading Dropbox file: %s", path)
        self._client.files_upload(content, path, mode=WriteMode.overwrite, mute=True)

    def _ensure_folder(self, folder_path: str) -> None:
        """Creates a Dropbox folder path if it does not exist."""

        try:
            self._client.files_get_metadata(folder_path)
        except dropbox.exceptions.ApiError:
            self._client.files_create_folder_v2(folder_path)


def _is_image(file_name: str) -> bool:
    """Checks if file extension corresponds to supported image formats."""

    lower = file_name.lower()
    return lower.endswith((".png", ".jpg", ".jpeg", ".webp"))


def _normalize_path(path_value: str) -> str:
    """Normalizes Dropbox path to absolute POSIX style."""

    normalized = "/" + path_value.strip().lstrip("/")
    return normalized.replace("//", "/")
