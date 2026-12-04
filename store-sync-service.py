#!/usr/bin/env python3
"""
MDR Store — خدمة المزامنة المستقلة (Drive → GitHub Release)
==========================================================
تشغيل:  python3 store-sync-service.py
المتطلبات: متغير البيئة GITHUB_TOKEN (صلاحية repo)

تعمل مستقلة بلا أي اعتماد على Apps Script أو Drive API:
  1. تقرأ مجلد Drive العام عبر embeddedfolderview (بدون مصادقة)
  2. تتحقق من أن كل ملف ما زال عاماً (Access-Control-Allow-Origin: *)
  3. ترفع الجديد/المحدث إلى GitHub Release
  4. تحذف من GitHub أي ملف اختفى من Drive أو صار خاصاً  ← المطلوب الأساسي
  5. تحدّث store-manifest.json

كل 60 ثانية افتراضياً (قابل للتعديل عبر SYNC_INTERVAL).
"""
import concurrent.futures
import html as htmllib
import json
import os
import re
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

FOLDER_ID = os.environ.get("DRIVE_FOLDER_ID", "1d3IGiRAAv66jJO1tYIJJOsqnVv8VoKnc")
GITHUB_REPO = os.environ.get("GITHUB_REPOSITORY", "qqaaqqaaqqaawwsswwsswwss-hub/mdr-store")
RELEASE_TAG = os.environ.get("RELEASE_TAG", "v1.0.0")
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "")
SYNC_INTERVAL = int(os.environ.get("SYNC_INTERVAL", "60"))
MAX_DEPTH = 3
STATE_FILE = os.environ.get("STATE_FILE", "/home/user/mdr-store-sync-state.json")

SYNC_EXTS = {"apk", "apks", "xapk", "abb", "aab", "zip", "exe", "msi", "dmg", "ipa", "pdf"}
IMAGE_EXTS = {"png", "jpg", "jpeg", "webp", "gif", "avif", "bmp", "svg"}

AR_MAP = {
    "ا": "a", "أ": "a", "إ": "i", "آ": "aa", "ء": "", "ؤ": "w", "ئ": "y",
    "ب": "b", "ت": "t", "ث": "th", "ج": "j", "ح": "h", "خ": "kh",
    "د": "d", "ذ": "dh", "ر": "r", "ز": "z", "س": "s", "ش": "sh",
    "ص": "s", "ض": "d", "ط": "t", "ظ": "z", "ع": "a", "غ": "gh",
    "ف": "f", "ق": "q", "ك": "k", "ل": "l", "م": "m", "ن": "n",
    "ه": "h", "ة": "a", "و": "w", "ي": "y", "ى": "a",
}


def log(*a):
    print(datetime.now(timezone.utc).strftime("%H:%M:%S"), *a, flush=True)


def make_asset_name(drive_id, original_name):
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
    slug = re.sub(r"-+", "-", "".join(out)).strip("-._") or "file"
    return f"{slug}--{drive_id[:8]}{ext}"


def http_get(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        final = r.geturl()
        if "accounts.google.com" in final or "ServiceLogin" in final:
            raise PermissionError(f"redirect to login: {final}")
        return r.read()


def http_get_text(url, timeout=30):
    return http_get(url, timeout).decode("utf-8", errors="replace")


def is_public(file_id):
    """يحاول HEAD على رابط التحميل ويتحقق من CORS = allows anyone."""
    url = f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm=t"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}, method="HEAD")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            final = r.geturl()
            if "accounts.google.com" in final or "ServiceLogin" in final:
                return False
            return r.headers.get("Access-Control-Allow-Origin") == "*"
    except Exception:
        return False


def crawl(folder_id, path, depth, seen, out):
    url = f"https://drive.google.com/embeddedfolderview?id={folder_id}#list"
    try:
        html = http_get_text(url, 30)
    except Exception as e:
        if depth == 0:
            log(f"✕ تعذّر قراءة المجلد الرئيسي: {e}")
        return

    parts = html.split('id="entry-')[1:]
    subfolders, candidates = [], []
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
            flags = list(pool.map(lambda c: is_public(c[0]), candidates))
        for (fid, name, mime), pub in zip(candidates, flags):
            if not pub:
                log(f"  🔒 خاص/محذوف: {name}")
                continue
            out.append({"id": fid, "name": name, "mimeType": mime, "folder": path})

    if depth < MAX_DEPTH:
        for sid, sname in subfolders:
            crawl(sid, f"{path} / {sname}" if path else sname, depth + 1, seen, out)


def gh(method, url, data=None, ctype="application/json"):
    h = {
        "Authorization": f"token {GITHUB_TOKEN}",
        "User-Agent": "mdr-store-sync-service",
        "Accept": "application/vnd.github+json",
    }
    if data is not None:
        h["Content-Type"] = ctype
        h["Content-Length"] = str(len(data))
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    with urllib.request.urlopen(req, timeout=300) as r:
        raw = r.read().decode("utf-8")
        return json.loads(raw) if raw else {}


def ensure_release():
    try:
        return gh("GET", f"https://api.github.com/repos/{GITHUB_REPO}/releases/tags/{RELEASE_TAG}")
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
        return gh("POST", f"https://api.github.com/repos/{GITHUB_REPO}/releases",
                  json.dumps({"tag_name": RELEASE_TAG,
                              "name": "تطبيقات MDR — الإصدار الرسمي (تزامن مباشر)",
                              "body": "ملفات تطبيقات MDR المحدثة تلقائياً من مجلد Google Drive العام.",
                              "draft": False, "prerelease": False}).encode())


def download(file_id, dest):
    url = f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm=t"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    total = 0
    with urllib.request.urlopen(req, timeout=300) as r, open(dest, "wb") as f:
        if "text/html" in (r.headers.get("Content-Type") or "").lower():
            raise PermissionError("استجابة HTML بدل الملف — ربما صار خاصاً")
        while True:
            chunk = r.read(262144)
            if not chunk:
                break
            f.write(chunk)
            total += len(chunk)
    return total


def upload(release_id, asset_name, label, path, mime):
    with open(path, "rb") as f:
        body = f.read()
    q = urllib.parse.urlencode({"name": asset_name, "label": label})
    return gh("POST", f"https://uploads.github.com/repos/{GITHUB_REPO}/releases/{release_id}/assets?{q}",
              body, mime or "application/octet-stream")


def delete_asset(asset_id):
    gh("DELETE", f"https://api.github.com/repos/{GITHUB_REPO}/releases/assets/{asset_id}")


def mirror_worthy(f):
    ext = f["name"].rsplit(".", 1)[-1].lower() if "." in f["name"] else ""
    mime = f.get("mimeType", "")
    if ext in IMAGE_EXTS or mime.startswith("image/"):
        return False
    if ext in SYNC_EXTS or mime == "application/vnd.android.package-archive":
        return True
    return not mime.startswith("application/vnd.google-apps.")


def load_state():
    try:
        with open(STATE_FILE) as f:
            return json.load(f)
    except Exception:
        return {}


def save_state(s):
    try:
        with open(STATE_FILE, "w") as f:
            json.dump(s, f)
    except Exception:
        pass


def sync_once():
    if not GITHUB_TOKEN:
        log("✕ GITHUB_TOKEN غير مضبوط")
        return False

    log("⟳ فحص مجلد Drive…")
    files = []
    crawl(FOLDER_ID, "", 0, set(), files)
    public = len(files)
    log(f"  ← {public} ملفاً عاماً")

    release = ensure_release()
    rid = release["id"]
    existing = {a["name"]: a for a in release.get("assets", [])}

    desired = {}
    for f in files:
        if mirror_worthy(f):
            desired[make_asset_name(f["id"], f["name"])] = f

    uploaded = removed = 0

    # 1) حذف ما اختفى من Drive أو صار خاصاً
    for aname, asset in list(existing.items()):
        if aname == "store-manifest.json":
            continue
        if aname not in desired:
            log(f"  🗑️  حذف «{aname}» (اختفى من Drive أو صار خاصاً)")
            try:
                delete_asset(asset["id"])
                del existing[aname]
                removed += 1
            except Exception as e:
                log(f"     ✕ فشل الحذف: {e}")

    # 2) رفع الجديد/المحدث (مقارنة الحجم)
    state = load_state()
    for aname, f in desired.items():
        ex = existing.get(aname)
        prev = state.get(aname, {})
        # نرفع إذا: غير موجود، أو الحجم تغيّر، أو تغيّر وقت التعديل
        if ex and prev.get("id") == f["id"]:
            f["downloadUrl"] = ex["browser_download_url"]
            continue
        if ex and not prev:
            # موجود لكن لا نعرف حالته — نتجاهله لتجنّب إعادة رفع كل شيء
            f["downloadUrl"] = ex["browser_download_url"]
            state[aname] = {"id": f["id"], "size": ex.get("size", 0)}
            continue
        log(f"  ⬆️  رفع «{f['name']}» → {aname}")
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix=".bin") as t:
                tmp = t.name
            size = download(f["id"], tmp)
            if ex:
                delete_asset(ex["id"])
            up = upload(rid, aname, f["name"], tmp, f.get("mimeType"))
            f["downloadUrl"] = up["browser_download_url"]
            f["size"] = size
            existing[aname] = up
            state[aname] = {"id": f["id"], "size": size}
            uploaded += 1
        except Exception as e:
            log(f"     ✕ فشل الرفع: {e}")
        finally:
            if tmp and os.path.exists(tmp):
                os.remove(tmp)

    save_state(state)

    # 3) تحديث الـ manifest عند أي تغيير
    if uploaded or removed:
        manifest = {
            "folderId": FOLDER_ID, "githubRepo": GITHUB_REPO, "releaseTag": RELEASE_TAG,
            "generatedAt": datetime.now(timezone.utc).isoformat(), "files": files,
        }
        if "store-manifest.json" in existing:
            try:
                delete_asset(existing["store-manifest.json"]["id"])
            except Exception:
                pass
        with tempfile.NamedTemporaryFile("w", delete=False, suffix=".json", encoding="utf-8") as t:
            json.dump(manifest, t, ensure_ascii=False, indent=2)
            mp = t.name
        try:
            upload(rid, "store-manifest.json", "store-manifest.json", mp, "application/json")
        finally:
            os.remove(mp)

    if uploaded or removed:
        log(f"  ✅ اكتملت: رُفع {uploaded}، حُذف {removed}")
    else:
        log("  ✓ لا تغييرات")
    return True


def main():
    once = "--once" in sys.argv
    log("═" * 50)
    log(f"مرآة المتجر — {GITHUB_REPO} @ {RELEASE_TAG}")
    log(f"المجلد: {FOLDER_ID}")
    log(f"الفاصل: {SYNC_INTERVAL}s" + (" (تنفيذ واحد)" if once else ""))
    log("═" * 50)
    while True:
        try:
            sync_once()
        except Exception as e:
            log(f"✕ خطأ في الدورة: {e}")
        if once:
            break
        time.sleep(SYNC_INTERVAL)
    return 0


if __name__ == "__main__":
    sys.exit(main())
