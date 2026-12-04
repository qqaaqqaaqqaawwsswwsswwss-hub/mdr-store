#!/usr/bin/env python3
"""
Automatic Google Drive <-> GitHub Release Sync for MDR Store.
- Scans the public Google Drive folder (and up to 3 levels of public subfolders)
  with zero Google credentials (so only truly public, non-trashed files are seen!).
- Uploads any new or updated downloadable files (.apk, .zip, etc.) to GitHub Release `v1.0.0`.
- Immediately deletes any asset from GitHub Release `v1.0.0` whose Drive file was
  deleted, trashed, moved out, or made private!
- Updates `store-manifest.json` on the Release with live metadata & direct download URLs.
"""
import concurrent.futures
import html as htmllib
import json
import os
import re
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

FOLDER_ID = os.environ.get("DRIVE_FOLDER_ID", "1d3IGiRAAv66jJO1tYIJJOsqnVv8VoKnc")
APPS_SCRIPT_API = os.environ.get(
    "APPS_SCRIPT_API",
    "https://script.google.com/macros/s/AKfycbzsksybcdgMH8Fe2gnepvRIyKXKo8wSgOW07JY6UqVZQIRxudqCSUj1jYGeEgA84rQr/exec?action=api",
)
GITHUB_REPO = os.environ.get("GITHUB_REPOSITORY", "qqaaqqaaqqaawwsswwsswwss-hub/mdr-store")
RELEASE_TAG = os.environ.get("RELEASE_TAG", "v1.0.0")
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "")

SYNC_EXTS = {"apk", "apks", "xapk", "abb", "aab", "zip", "exe", "msi", "dmg", "ipa", "pdf"}
IMAGE_EXTS = {"png", "jpg", "jpeg", "webp", "gif", "avif", "bmp", "svg"}
MAX_DEPTH = 3

AR_MAP = {
    "ا": "a", "أ": "a", "إ": "i", "آ": "aa", "ء": "", "ؤ": "w", "ئ": "y",
    "ب": "b", "ت": "t", "ث": "th", "ج": "j", "ح": "h", "خ": "kh",
    "د": "d", "ذ": "dh", "ر": "r", "ز": "z", "س": "s", "ش": "sh",
    "ص": "s", "ض": "d", "ط": "t", "ظ": "z", "ع": "a", "غ": "gh",
    "ف": "f", "ق": "q", "ك": "k", "ل": "l", "م": "m", "ن": "n",
    "ه": "h", "ة": "a", "و": "w", "ي": "y", "ى": "a"
}


def make_asset_name(drive_id: str, original_name: str) -> str:
    m = re.search(r"\.([A-Za-z0-9]{1,6})$", original_name)
    ext = ("." + m.group(1).lower()) if m else ""
    base = original_name[:-len(ext)] if ext else original_name
    out = []
    for ch in base:
        if ch in AR_MAP:
            out.append(AR_MAP[ch])
        elif re.match(r"[A-Za-z0-9._-]", ch):
            out.append(ch)
        else:
            out.append("-")
    slug = re.sub(r"-+", "-", "".join(out)).strip("-._")
    if not slug:
        slug = "file"
    return f"{slug}--{drive_id[:8]}{ext}"


def http_get_text(url: str, timeout: int = 30) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        final_url = resp.geturl()
        if "accounts.google.com" in final_url or "ServiceLogin" in final_url:
            raise PermissionError(f"Redirected to login: {final_url}")
        return resp.read().decode("utf-8", errors="replace")


def is_file_public(file_id: str) -> bool:
    url = f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm=t"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}, method="HEAD")
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            final_url = resp.geturl()
            if "accounts.google.com" in final_url or "ServiceLogin" in final_url:
                return False
            cors = resp.headers.get("Access-Control-Allow-Origin")
            return cors == "*"
    except urllib.error.HTTPError:
        return False
    except Exception:
        return False


def fetch_apps_script_metadata() -> dict:
    """Optional enrichment for exact timestamps/descriptions from Apps Script."""
    if not APPS_SCRIPT_API:
        return {}
    try:
        raw = http_get_text(APPS_SCRIPT_API, timeout=25)
        data = json.loads(raw)
        by_id = {}
        for f in data.get("files", []):
            if f.get("id"):
                by_id[f["id"]] = f
        return by_id
    except Exception as e:
        print(f"[warn] Apps Script metadata fetch skipped: {e}")
        return {}


def scrape_file_details(file_id: str) -> dict:
    """Fallback metadata scraper directly from public Drive view page."""
    url = f"https://drive.google.com/file/d/{file_id}/view"
    try:
        page = http_get_text(url, timeout=20)
        desc_m = re.search(r'<meta property="og:description" content="([^"]*)">', page)
        size_m = re.search(r'\[null,null,"(\d+)"\]', page)
        return {
            "description": htmllib.unescape(desc_m.group(1)).strip() if desc_m else "",
            "size": int(size_m.group(1)) if size_m else 0,
        }
    except Exception:
        return {"description": "", "size": 0}


def crawl_public_folder(folder_id: str, path: str, depth: int, seen: set, out: list, meta_map: dict):
    url = f"https://drive.google.com/embeddedfolderview?id={folder_id}#list"
    try:
        html = http_get_text(url, timeout=30)
    except Exception as e:
        print(f"[info] Folder {folder_id} is private or unreachable ({e}); skipping.")
        return

    parts = html.split('id="entry-')[1:]
    subfolders = []
    candidates = []

    for part in parts:
        fid = part.split('"', 1)[0].strip()
        if not fid or fid in seen:
            continue
        href_m = re.search(r'href="([^"]+)"', part)
        title_m = re.search(r'<div class="flip-entry-title">(.*?)</div>', part, flags=re.S)
        type_m = re.search(r'googleusercontent\.com/\d+/type/([^"]+)"', part)

        href = htmllib.unescape(href_m.group(1)) if href_m else ""
        name = htmllib.unescape(title_m.group(1)).strip() if title_m else fid
        mime = htmllib.unescape(type_m.group(1)).strip() if type_m else "application/octet-stream"

        if "/drive/folders/" in href or mime == "application/vnd.google-apps.folder":
            subfolders.append((fid, name))
            continue

        seen.add(fid)
        candidates.append((fid, name, mime))

    if candidates:
        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
            pub_flags = list(pool.map(lambda c: is_file_public(c[0]), candidates))

        for (fid, name, mime), is_pub in zip(candidates, pub_flags):
            if not is_pub:
                print(f"[privacy] Skipping restricted/private file: {name} ({fid})")
                continue

            info = meta_map.get(fid)
            if info:
                size = int(info.get("size") or 0)
                desc = str(info.get("description") or "").strip()
                created = info.get("createdTime") or ""
                modified = info.get("modifiedTime") or created
            else:
                scraped = scrape_file_details(fid)
                size = scraped["size"]
                desc = scraped["description"]
                now_iso = datetime.now(timezone.utc).isoformat()
                created = now_iso
                modified = now_iso

            out.append({
                "id": fid,
                "name": name,
                "mimeType": mime,
                "size": size,
                "description": desc,
                "folder": path,
                "createdTime": created,
                "modifiedTime": modified,
            })

    if depth < MAX_DEPTH:
        for sub_id, sub_name in subfolders:
            sub_path = f"{path} / {sub_name}" if path else sub_name
            crawl_public_folder(sub_id, sub_path, depth + 1, seen, out, meta_map)


def gh_api(method: str, url: str, data: bytes = None, content_type: str = "application/json"):
    headers = {
        "Authorization": f"token {GITHUB_TOKEN}",
        "User-Agent": "mdr-drive-github-sync",
        "Accept": "application/vnd.github+json",
    }
    if data is not None:
        headers["Content-Type"] = content_type
        headers["Content-Length"] = str(len(data))
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=300) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else {}


def ensure_release() -> dict:
    try:
        return gh_api("GET", f"https://api.github.com/repos/{GITHUB_REPO}/releases/tags/{RELEASE_TAG}")
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
        return gh_api(
            "POST",
            f"https://api.github.com/repos/{GITHUB_REPO}/releases",
            json.dumps({
                "tag_name": RELEASE_TAG,
                "name": "تطبيقات MDR — الإصدار الرسمي (تزامن مباشر)",
                "body": "ملفات تطبيقات MDR المحدثة تلقائياً من مجلد Google Drive العام.",
                "draft": False,
                "prerelease": False,
            }).encode("utf-8"),
        )


def download_drive_binary(file_id: str, dest_path: str) -> int:
    url = f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm=t"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    total = 0
    with urllib.request.urlopen(req, timeout=300) as resp, open(dest_path, "wb") as out_f:
        final_url = resp.geturl()
        if "accounts.google.com" in final_url or "ServiceLogin" in final_url:
            raise PermissionError("File became private during download")
        ct = (resp.headers.get("Content-Type") or "").lower()
        if "text/html" in ct:
            raise PermissionError(f"Unexpected HTML response instead of binary ({ct})")
        while True:
            chunk = resp.read(1024 * 256)
            if not chunk:
                break
            out_f.write(chunk)
            total += len(chunk)
    return total


def upload_release_asset(release_id: int, asset_name: str, label: str, file_path: str, mime_type: str) -> dict:
    with open(file_path, "rb") as fh:
        body = fh.read()
    q = urllib.parse.urlencode({"name": asset_name, "label": label})
    url = f"https://uploads.github.com/repos/{GITHUB_REPO}/releases/{release_id}/assets?{q}"
    return gh_api("POST", url, data=body, content_type=mime_type or "application/octet-stream")


def delete_release_asset(asset_id: int):
    gh_api("DELETE", f"https://api.github.com/repos/{GITHUB_REPO}/releases/assets/{asset_id}")


def should_mirror_to_github(file_obj: dict) -> bool:
    name = file_obj["name"]
    ext = (name.rsplit(".", 1)[-1].lower()) if "." in name else ""
    mime = file_obj.get("mimeType", "")
    if ext in IMAGE_EXTS or mime.startswith("image/"):
        return False
    if ext in SYNC_EXTS or mime == "application/vnd.android.package-archive":
        return True
    # Mirror any non-image binary uploaded to the public store folder!
    return not mime.startswith("application/vnd.google-apps.")


def main():
    if not GITHUB_TOKEN:
        print("ERROR: GITHUB_TOKEN is required", file=sys.stderr)
        return 1

    print(f"[sync] Scanning public Drive folder {FOLDER_ID}...")
    meta_map = fetch_apps_script_metadata()
    public_files = []
    crawl_public_folder(FOLDER_ID, "", 0, set(), public_files, meta_map)
    print(f"[sync] Found {len(public_files)} public active files in Drive.")

    release = ensure_release()
    release_id = release["id"]
    existing_assets = {a["name"]: a for a in release.get("assets", [])}

    desired_assets = {}
    for f in public_files:
        if should_mirror_to_github(f):
            aname = make_asset_name(f["id"], f["name"])
            desired_assets[aname] = f

    # 1. Remove any GitHub Release asset whose Drive file was deleted, trashed, or made private!
    removed_count = 0
    for aname, asset in list(existing_assets.items()):
        if aname == "store-manifest.json":
            continue
        if aname not in desired_assets:
            print(f"[cleanup] Removing asset '{aname}' (deleted or made private on Drive)...")
            delete_release_asset(asset["id"])
            del existing_assets[aname]
            removed_count += 1

    # 2. Upload any new or updated file from Drive to GitHub Release
    uploaded_count = 0
    for aname, f in desired_assets.items():
        existing = existing_assets.get(aname)
        expected_size = int(f.get("size") or 0)
        if existing and (expected_size <= 0 or existing.get("size") == expected_size):
            f["downloadUrl"] = existing["browser_download_url"]
            f["githubAssetName"] = aname
            continue

        print(f"[upload] Syncing '{f['name']}' -> GitHub Release as '{aname}'...")
        with tempfile.NamedTemporaryFile(delete=False) as tmp:
            tmp_path = tmp.name
        try:
            actual_size = download_drive_binary(f["id"], tmp_path)
            if existing:
                delete_release_asset(existing["id"])
            uploaded = upload_release_asset(
                release_id=release_id,
                asset_name=aname,
                label=f["name"],
                file_path=tmp_path,
                mime_type=f.get("mimeType") or "application/octet-stream",
            )
            f["size"] = actual_size
            f["downloadUrl"] = uploaded["browser_download_url"]
            f["githubAssetName"] = uploaded["name"]
            existing_assets[aname] = uploaded
            uploaded_count += 1
            print(f"[upload] Done: {f['downloadUrl']}")
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)

    # 3. Publish fresh store-manifest.json on the Release (only if something changed or manifest missing)
    manifest = {
        "folderId": FOLDER_ID,
        "githubRepo": GITHUB_REPO,
        "releaseTag": RELEASE_TAG,
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "files": public_files,
    }
    manifest_bytes = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")

    need_manifest_update = (uploaded_count > 0) or (removed_count > 0) or ("store-manifest.json" not in existing_assets)
    if not need_manifest_update:
        # Compare file list signature with existing manifest
        try:
            old_raw = http_get_text(existing_assets["store-manifest.json"]["browser_download_url"], timeout=15)
            old_manifest = json.loads(old_raw)
            old_sig = [(x.get("id"), x.get("name"), x.get("size"), x.get("description"), x.get("downloadUrl")) for x in old_manifest.get("files", [])]
            new_sig = [(x.get("id"), x.get("name"), x.get("size"), x.get("description"), x.get("downloadUrl")) for x in public_files]
            if old_sig != new_sig:
                need_manifest_update = True
        except Exception:
            need_manifest_update = True

    if need_manifest_update:
        if "store-manifest.json" in existing_assets:
            delete_release_asset(existing_assets["store-manifest.json"]["id"])
        with tempfile.NamedTemporaryFile(delete=False, suffix=".json") as tmp_m:
            tmp_m.write(manifest_bytes)
            tmp_m_path = tmp_m.name
        try:
            up_m = upload_release_asset(
                release_id=release_id,
                asset_name="store-manifest.json",
                label="store-manifest.json",
                file_path=tmp_m_path,
                mime_type="application/json",
            )
            print(f"[manifest] Updated store-manifest.json -> {up_m['browser_download_url']}")
        finally:
            if os.path.exists(tmp_m_path):
                os.remove(tmp_m_path)
    else:
        print("[manifest] No changes detected; store-manifest.json is up to date.")

    print(f"[sync] Completed! uploaded={uploaded_count}, removed={removed_count}, total_public={len(public_files)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
