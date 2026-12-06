#!/usr/bin/env python3
"""Minimal stdlib-only Google Drive API v3 helper for DevBridge (OAuth Refresh Token)."""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TOKEN_URL = "https://oauth2.googleapis.com/token"
DRIVE_API = "https://www.googleapis.com/drive/v3/files"
DRIVE_UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"
RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})
MAX_RETRIES = 3
RESUMABLE_THRESHOLD = 5 * 1024 * 1024
DRIVE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{10,}$")


def _validate_drive_id(value: str, label: str = "id") -> str:
    if not DRIVE_ID_RE.match(value):
        raise ValueError(f"Invalid Google Drive {label}: {value!r}")
    return value


def _retry_delay(attempt: int, retry_after: str | None = None) -> float:
    if retry_after:
        try:
            return max(0.0, min(float(retry_after), 30.0))
        except ValueError:
            pass
    return float(min(2**attempt, 16))


def _req(url: str, *, method: str = "GET", headers: dict[str, str] | None = None, data: bytes | None = None) -> bytes:
    for attempt in range(MAX_RETRIES + 1):
        req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            code = exc.code
            retry_after = exc.headers.get("Retry-After") if exc.headers else None
            exc.close()
            if code in RETRYABLE_STATUS and attempt < MAX_RETRIES:
                time.sleep(_retry_delay(attempt, retry_after))
                continue
            raise RuntimeError(f"HTTP {code} {method} {url}: {body[:500]}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            if attempt < MAX_RETRIES:
                time.sleep(_retry_delay(attempt))
                continue
            raise RuntimeError(f"Network error {method} {url}: {exc}") from exc
    raise RuntimeError(f"Unreachable retry exhaustion for {method} {url}")


def get_access_token() -> str:
    payload = urllib.parse.urlencode({
        "client_id": os.environ["GDRIVE_CLIENT_ID"],
        "client_secret": os.environ["GDRIVE_CLIENT_SECRET"],
        "refresh_token": os.environ["GDRIVE_REFRESH_TOKEN"],
        "grant_type": "refresh_token",
    }).encode("utf-8")
    raw = _req(TOKEN_URL, method="POST", headers={"Content-Type": "application/x-www-form-urlencoded"}, data=payload)
    return str(json.loads(raw)["access_token"])


def list_files_in_folder(token: str, folder_id: str) -> dict[str, str]:
    _validate_drive_id(folder_id, "folder_id")
    q = f"'{folder_id}' in parents and trashed = false"
    params = urllib.parse.urlencode({"q": q, "fields": "files(id,name)", "pageSize": "100"})
    raw = _req(f"{DRIVE_API}?{params}", headers={"Authorization": f"Bearer {token}"})
    return {f["name"]: f["id"] for f in json.loads(raw).get("files", [])}


def find_file_in_folder(token: str, folder_id: str, name: str) -> str | None:
    _validate_drive_id(folder_id, "folder_id")
    escaped = name.replace("\\", "\\\\").replace("'", "\\'")
    q = f"'{folder_id}' in parents and name = '{escaped}' and trashed = false"
    params = urllib.parse.urlencode({"q": q, "fields": "files(id,name)", "pageSize": "5"})
    raw = _req(f"{DRIVE_API}?{params}", headers={"Authorization": f"Bearer {token}"})
    files = json.loads(raw).get("files", [])
    return files[0]["id"] if files else None


def _resumable_upload(token: str, *, method: str, url: str, meta: bytes | None, content: bytes, mime: str) -> dict:
    init_headers = {
        "Authorization": f"Bearer {token}",
        "X-Upload-Content-Type": mime,
        "X-Upload-Content-Length": str(len(content)),
    }
    if meta is not None:
        init_headers["Content-Type"] = "application/json; charset=UTF-8"
    req = urllib.request.Request(url, data=meta or b"", headers=init_headers, method=method)
    with urllib.request.urlopen(req, timeout=60) as resp:
        upload_url = resp.headers.get("Location")
    if not upload_url:
        raise RuntimeError(f"Missing resumable upload Location header for {url}")
    raw = _req(
        upload_url,
        method="PUT",
        headers={"Content-Type": mime, "Content-Length": str(len(content))},
        data=content,
    )
    return json.loads(raw)


def upsert_file(
    token: str,
    folder_id: str,
    local_path: Path,
    remote_name: str | None = None,
    *,
    existing_map: dict[str, str] | None = None,
) -> str:
    _validate_drive_id(folder_id, "folder_id")
    name = remote_name or local_path.name
    content = local_path.read_bytes()
    mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
    existing_id = existing_map.get(name) if existing_map is not None else find_file_in_folder(token, folder_id, name)

    if existing_id:
        if len(content) > RESUMABLE_THRESHOLD:
            url = f"{DRIVE_UPLOAD}/{existing_id}?uploadType=resumable&fields=id,name"
            file_id = str(_resumable_upload(token, method="PATCH", url=url, meta=None, content=content, mime=mime)["id"])
        else:
            url = f"{DRIVE_UPLOAD}/{existing_id}?uploadType=media&fields=id,name"
            raw = _req(url, method="PATCH", headers={"Authorization": f"Bearer {token}", "Content-Type": mime}, data=content)
            file_id = str(json.loads(raw)["id"])
        print(f"updated {name} (id={file_id}, bytes={len(content)})")
        return file_id

    meta = json.dumps({"name": name, "parents": [folder_id]}).encode("utf-8")
    if len(content) > RESUMABLE_THRESHOLD:
        url = f"{DRIVE_UPLOAD}?uploadType=resumable&fields=id,name"
        file_id = str(_resumable_upload(token, method="POST", url=url, meta=meta, content=content, mime=mime)["id"])
    else:
        boundary = "devbridge_multipart_boundary_7f9a2b"
        body = (
            f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n".encode()
            + meta
            + f"\r\n--{boundary}\r\nContent-Type: {mime}\r\n\r\n".encode()
            + content
            + f"\r\n--{boundary}--\r\n".encode()
        )
        url = f"{DRIVE_UPLOAD}?uploadType=multipart&fields=id,name"
        raw = _req(
            url,
            method="POST",
            headers={"Authorization": f"Bearer {token}", "Content-Type": f"multipart/related; boundary={boundary}"},
            data=body,
        )
        file_id = str(json.loads(raw)["id"])
    print(f"created {name} (id={file_id}, bytes={len(content)})")
    return file_id


def upsert_batch(token: str, folder_id: str, items: list[tuple[Path, str | None]]) -> list[str]:
    existing_map = list_files_in_folder(token, folder_id)
    with ThreadPoolExecutor(max_workers=min(4, max(1, len(items)))) as pool:
        futs = [pool.submit(upsert_file, token, folder_id, p, name, existing_map=existing_map) for p, name in items]
        return [f.result() for f in futs]


def download_file(token: str, file_id: str, output_path: Path, *, expected_parent_id: str | None = None) -> None:
    _validate_drive_id(file_id, "file_id")
    if expected_parent_id:
        _validate_drive_id(expected_parent_id, "expected_parent_id")
        meta_raw = _req(
            f"{DRIVE_API}/{urllib.parse.quote(file_id)}?fields=parents",
            headers={"Authorization": f"Bearer {token}"},
        )
        parents = json.loads(meta_raw).get("parents", [])
        if expected_parent_id not in parents:
            raise RuntimeError(f"File {file_id} is not in expected folder {expected_parent_id}")
    url = f"{DRIVE_API}/{urllib.parse.quote(file_id)}?alt=media"
    data = _req(url, headers={"Authorization": f"Bearer {token}"})
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(data)
    print(f"downloaded {file_id} -> {output_path} ({len(data)} bytes)")


def move_file(token: str, file_id: str, target_folder_id: str) -> None:
    _validate_drive_id(file_id, "file_id")
    _validate_drive_id(target_folder_id, "target_folder_id")
    meta_raw = _req(
        f"{DRIVE_API}/{urllib.parse.quote(file_id)}?fields=parents",
        headers={"Authorization": f"Bearer {token}"},
    )
    prev_parents = ",".join(json.loads(meta_raw).get("parents", []))
    params = {"addParents": target_folder_id, "fields": "id,parents"}
    if prev_parents:
        params["removeParents"] = prev_parents
    url = f"{DRIVE_API}/{urllib.parse.quote(file_id)}?{urllib.parse.urlencode(params)}"
    _req(url, method="PATCH", headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"}, data=b"{}")
    print(f"moved {file_id} -> folder {target_folder_id}")


def main() -> int:
    parser = argparse.ArgumentParser(description="DevBridge Google Drive API helper")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_up = sub.add_parser("upsert", help="Upload or overwrite a file in a Drive folder (preserves file ID)")
    p_up.add_argument("--folder-id", required=True)
    p_up.add_argument("--file", required=True, type=Path)
    p_up.add_argument("--name", default=None)

    p_batch = sub.add_parser("upsert-batch", help="Upload or overwrite multiple files in parallel (single token + list)")
    p_batch.add_argument("--folder-id", required=True)
    p_batch.add_argument("--file", action="append", required=True, help="Local path (or local_path=remote_name)")

    p_dl = sub.add_parser("download", help="Download a file by Drive file ID")
    p_dl.add_argument("--file-id", required=True)
    p_dl.add_argument("--output", required=True, type=Path)
    p_dl.add_argument("--expected-parent-id", default=None)

    p_fail = sub.add_parser("mark-failed", help="Move a patch file to failed/ and upload error log")
    p_fail.add_argument("--file-id", required=True)
    p_fail.add_argument("--failed-folder-id", required=True)
    p_fail.add_argument("--error-log", required=True, type=Path)
    p_fail.add_argument("--error-name", required=True)

    args = parser.parse_args()
    token = get_access_token()

    if args.cmd == "upsert":
        upsert_file(token, args.folder_id, args.file, args.name)
    elif args.cmd == "upsert-batch":
        items = [
            (Path(spec.split("=", 1)[0]), spec.split("=", 1)[1]) if "=" in spec else (Path(spec), None)
            for spec in args.file
        ]
        upsert_batch(token, args.folder_id, items)
    elif args.cmd == "download":
        download_file(token, args.file_id, args.output, expected_parent_id=args.expected_parent_id)
    elif args.cmd == "mark-failed":
        move_file(token, args.file_id, args.failed_folder_id)
        upsert_file(token, args.failed_folder_id, args.error_log, args.error_name)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, KeyError, ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1)
