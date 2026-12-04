#!/usr/bin/env python3
"""
مزامنة المتجر الذكية v3 — كل شيء تلقائي
==========================================
1. ZIP → APK: أي ملف .zip في Drive يحتوي APK → يُستخرج ويُرفع
2. صورة تلقائية: إن لم يكن للملف صورة في Drive → تُستخرج من APK
3. بيانات تلقائية: اسم التطبيق، الإصدار، التصنيف، الوصف — من APK
4. مزامنة GitHub كاملة مع store-manifest محدّث بالأيقونات
"""
import concurrent.futures
import html as htmllib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from importlib import import_module
apk_mod = import_module("apk-analyzer") if False else None

# استيراد يدوي لأن الاسم يحتوي شرطة
import importlib.util
_spec = importlib.util.spec_from_file_location(
    "apk_analyzer", os.path.join(os.path.dirname(os.path.abspath(__file__)), "apk-analyzer.py"))
apk_analyzer = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(apk_analyzer)

FOLDER_ID = os.environ.get("DRIVE_FOLDER_ID", "1d3IGiRAAv66jJO1tYIJJOsqnVv8VoKnc")
GITHUB_REPO = os.environ.get("GITHUB_REPOSITORY", "qqaaqqaaqqaawwsswwsswwss-hub/mdr-store")
RELEASE_TAG = os.environ.get("RELEASE_TAG", "v1.0.0")
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "")
SYNC_INTERVAL = int(os.environ.get("SYNC_INTERVAL", "120"))
STATE_FILE = os.environ.get("STATE_FILE", "/home/user/mdr-store-sync-state-v3.json")
WORK_DIR = os.environ.get("WORK_DIR", "/home/user/store-work")
MAX_DEPTH = 3

# حدود الأمان
MAX_DELETION_RATIO = 0.5
MISSING_CONFIRMATIONS = 3
MIN_FILES_FOR_DELETE = 3

SYNC_EXTS = {"apk", "apks", "xapk", "abb", "aab", "zip", "exe", "msi", "dmg", "ipa", "pdf"}
IMAGE_EXTS = {"png", "jpg", "jpeg", "webp", "gif", "avif", "bmp", "svg"}

AR_MAP = {"ا": "a", "أ": "a", "إ": "i", "آ": "aa", "ء": "", "ؤ": "w", "ئ": "y",
          "ب": "b", "ت": "t", "ث": "th", "ج": "j", "ح": "h", "خ": "kh",
          "د": "d", "ذ": "dh", "ر": "r", "ز": "z", "س": "s", "ش": "sh",
          "ص": "s", "ض": "d", "ط": "t", "ظ": "z", "ع": "a", "غ": "gh",
          "ف": "f", "ق": "q", "ك": "k", "ل": "l", "م": "m", "ن": "n",
          "ه": "h", "ة": "a", "و": "w", "ي": "y", "ى": "a"}


def log(*a):
    print(datetime.now(timezone.utc).strftime("%H:%M:%S"), *a, flush=True)


def make_asset_name(drive_id, original_name):
    m = re.search(r"\.([A-Za-z0-9]{1,6})$", original_name)
    ext = ("." + m.group(1).lower()) if m else ""
    base = original_name[:-len(ext)] if ext else original_name
    out = []
    for ch in base:
        if ch in AR_MAP: out.append(AR_MAP[ch])
        elif re.match(r"[A-Za-z0-9._-]", ch): out.append(ch)
        else: out.append("-")
    slug = re.sub(r"-+", "-", "".join(out)).strip("-._") or "file"
    return f"{slug}--{drive_id[:8]}{ext}"


def crawl(folder_id, path, depth, seen, out):
    url = f"https://drive.google.com/embeddedfolderview?id={folder_id}#list"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as r:
            html = r.read().decode("utf-8", errors="replace")
    except Exception as e:
        if depth == 0:
            log(f"✕ فشل قراءة المجلد الرئيسي: {e}")
            return False
        return True

    subfolders, candidates = [], []
    for part in html.split('id="entry-')[1:]:
        fid = part.split('"', 1)[0].strip()
        if not fid or fid in seen: continue
        hm = re.search(r'href="([^"]+)"', part)
        tm = re.search(r'<div class="flip-entry-title">(.*?)</div>', part, re.S)
        mm = re.search(r'googleusercontent\.com/\d+/type/([^"]+)"', part)
        href = htmllib.unescape(hm.group(1)) if hm else ""
        name = htmllib.unescape(tm.group(1)).strip() if tm else fid
        mime = htmllib.unescape(mm.group(1)).strip() if mm else "application/octet-stream"
        if "/drive/folders/" in href or mime == "application/vnd.google-apps.folder":
            subfolders.append((fid, name)); continue
        seen.add(fid)
        candidates.append((fid, name, mime))

    for fid, name, mime in candidates:
        out.append({"id": fid, "name": name, "mimeType": mime, "folder": path})

    if depth < MAX_DEPTH:
        for sid, sname in subfolders:
            crawl(sid, f"{path} / {sname}" if path else sname, depth + 1, seen, out)
    return True


def download_drive(file_id, dest):
    """بلا مصادقة، يعمل على الملفات العامة."""
    url = f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm=t"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    total = 0
    with urllib.request.urlopen(req, timeout=300) as r, open(dest, "wb") as f:
        if "text/html" in (r.headers.get("Content-Type") or "").lower():
            raise RuntimeError("استجابة HTML بدل الملف")
        while True:
            chunk = r.read(262144)
            if not chunk: break
            f.write(chunk); total += len(chunk)
    return total


def gh(method, url, data=None, ctype="application/json"):
    h = {"Authorization": f"token {GITHUB_TOKEN}",
         "User-Agent": "mdr-sync-v3", "Accept": "application/vnd.github+json"}
    if data is not None:
        h["Content-Type"] = ctype
        h["Content-Length"] = str(len(data))
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    with urllib.request.urlopen(req, timeout=300) as r:
        raw = r.read().decode()
        return json.loads(raw) if raw else {}


def load_state():
    try:
        with open(STATE_FILE) as f: return json.load(f)
    except Exception:
        return {"version": 3, "missing_seen": {}, "processed_zips": {}, "icon_cache": {}}


def save_state(s):
    try:
        with open(STATE_FILE, "w") as f: json.dump(s, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def find_existing_image(files, base_name):
    """يبحث عن صورة موجودة في Drive لنفس التطبيق (نفس الاسم بدون .apk)."""
    base = re.sub(r"\.(apk|zip)$", "", base_name, flags=re.I).strip().lower()
    for f in files:
        ext = f["name"].rsplit(".", 1)[-1].lower() if "." in f["name"] else ""
        if ext not in IMAGE_EXTS and not f["mimeType"].startswith("image/"):
            continue
        f_base = re.sub(r"\.(png|jpg|jpeg|webp|gif|avif|bmp|svg)$", "", f["name"], flags=re.I).strip().lower()
        # مطابقة مباشرة أو جزئية
        if f_base == base or f_base in base or base in f_base:
            return f
    return None


def extract_zip_apks(zip_file_id, zip_name, work_dir):
    """يستخرج أي ملفات APK من ZIP ويعيدها محلياً."""
    os.makedirs(work_dir, exist_ok=True)
    tmp_zip = os.path.join(work_dir, f"_tmp_{zip_file_id[:8]}.zip")
    try:
        log(f"  ⬇️  تنزيل ZIP: {zip_name}")
        download_drive(zip_file_id, tmp_zip)
        extracted = []
        with zipfile.ZipFile(tmp_zip) as z:
            raw_names = [n for n in z.namelist()
                         if n.lower().endswith((".apk", ".xapk")) and not n.startswith("__MACOSX")]
            # إصلاح ترميز الأسماء العربية (ZIP يخزنها غالباً UTF-8 لكن zipfile يقرأ cp437)
            apk_names = []
            for n in raw_names:
                try:
                    fixed = n.encode("cp437").decode("utf-8")
                except (UnicodeEncodeError, UnicodeDecodeError):
                    fixed = n
                apk_names.append(fixed)
            # خريطة الاسم المُصلَح → الاسم الأصلي للمقرأ
            name_map = dict(zip(apk_names, raw_names))
            if not apk_names:
                log(f"  ⚠️  ZIP بلا APK: {zip_name}")
                return []
            for apk_name in apk_names:
                raw_name = name_map.get(apk_name, apk_name)
                out_path = os.path.join(work_dir, os.path.basename(apk_name))
                with z.open(raw_name) as src, open(out_path, "wb") as dst:
                    while True:
                        chunk = src.read(262144)
                        if not chunk: break
                        dst.write(chunk)
                sz = os.path.getsize(out_path)
                log(f"  📦 استُخرج: {os.path.basename(apk_name)} ({sz:,} بايت)")
                extracted.append({"path": out_path, "name": os.path.basename(apk_name)})
        return extracted
    finally:
        if os.path.exists(tmp_zip):
            os.remove(tmp_zip)


def analyze_and_prepare(apk_path, work_dir):
    """تحليل APK واستخراج أيقونة."""
    try:
        info, icon_path, shots = apk_analyzer.full_analysis(apk_path, work_dir)
        return info, icon_path
    except Exception as e:
        log(f"  ⚠️  تحليل APK فشل: {e}")
        return {}, None


def upload_icon_as_file(icon_path, app_slug):
    """يرفع الأيقونة كملف منفصل على GitHub Release → يصبح رابطاً مباشراً."""
    # نرفعها كـ asset على release لإتاحة رابط دائم
    return None  # حالياً نستخدم data URI


def main():
    if not GITHUB_TOKEN:
        log("✕ GITHUB_TOKEN غير مضبوط"); return 1

    log("═" * 60)
    log(f"مزامنة المتجر v3 — {GITHUB_REPO} @ {RELEASE_TAG}")
    log(f"عنوان العمل: {WORK_DIR}")
    log("═" * 60)

    os.makedirs(WORK_DIR, exist_ok=True)

    while True:
        try:
            run_cycle()
        except Exception as e:
            log(f"✕ خطأ في الدورة: {e}")
            import traceback
            traceback.print_exc()

        if "--once" in sys.argv:
            break
        log(f"⏳ انتظار {SYNC_INTERVAL}s…")
        time.sleep(SYNC_INTERVAL)
    return 0


def run_cycle():
    log("⟳ فحص مجلد Drive…")
    files = []
    if not crawl(FOLDER_ID, "", 0, set(), files):
        log("  ⚠️ Drive غير متاح — تخطي")
        return
    if len(files) == 0:
        log("  ⚠️ قائمة فارغة — تخطي")
        return
    log(f"  ← {len(files)} ملفاً")

    state = load_state()

    # 1) استخراج APKs من ZIPs
    zip_files = [f for f in files if f["name"].lower().endswith(".zip")]
    extracted_apks = []
    for zf in zip_files:
        marker = state["processed_zips"].get(zf["id"])
        # إذا تغيّر اسم الملف (رفع نسخة جديدة) → أعد الاستخراج
        if marker == zf["name"]:
            log(f"  ✓ ZIP معالَج مسبقاً: {zf['name']}")
            continue
        try:
            apks = extract_zip_apks(zf["id"], zf["name"], WORK_DIR)
            for a in apks:
                extracted_apks.append({"zip": zf, "apk": a})
        except Exception as e:
            log(f"  ❌ فشل استخراج ZIP: {e}")

    # 2) فحص APKs وتجهيز البيانات
    apk_files = [f for f in files if f["name"].lower().endswith((".apk", ".xapk"))] + \
                [{"id": f"extracted_{int(time.time())}_{i}", "name": a["apk"]["name"],
                  "mimeType": "application/vnd.android.package-archive", "folder": "",
                  "_local_path": a["apk"]["path"]}
                 for i, a in enumerate(extracted_apks)]

    log(f"  ← {len(apk_files)} ملف APK (منها {len(extracted_apks)} مستخرجة من ZIP)")

    # 3) رفع كل ملفات APK إلى GitHub
    release = gh("GET", f"https://api.github.com/repos/{GITHUB_REPO}/releases/tags/{RELEASE_TAG}")
    rid = release["id"]
    existing = {a["name"]: a for a in release.get("assets", [])}

    uploaded = 0
    manifest_files = []  # لإعادة بناء store-manifest

    for f in apk_files:
        aname = make_asset_name(f["id"], f["name"])
        if aname in existing:
            # موجود مسبقاً
            manifest_files.append({
                "id": f["id"], "name": f["name"], "mimeType": f["mimeType"],
                "size": existing[aname]["size"],
                "downloadUrl": existing[aname]["browser_download_url"],
                "githubAssetName": aname,
            })
            continue

        log(f"  ⬆️  رفع «{f['name']}» → {aname}")
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix=".apk") as t:
                tmp = t.name
            if f.get("_local_path"):
                import shutil
                shutil.copy(f["_local_path"], tmp)
                size = os.path.getsize(tmp)
            else:
                size = download_drive(f["id"], tmp)

            with open(tmp, "rb") as fh:
                body = fh.read()
            q = urllib.parse.urlencode({"name": aname, "label": f["name"]})
            up = gh("POST", f"https://uploads.github.com/repos/{GITHUB_REPO}/releases/{rid}/assets?{q}",
                    body, f["mimeType"] or "application/octet-stream")
            existing[aname] = up
            uploaded += 1

            # تحليل APK + استخراج أيقونة
            info, icon_path = analyze_and_prepare(tmp, WORK_DIR)
            entry = {
                "id": f["id"], "name": f["name"], "mimeType": f["mimeType"],
                "size": size,
                "downloadUrl": up["browser_download_url"],
                "githubAssetName": aname,
            }
            # أضف بيانات APK
            if info:
                if info.get("app_name"): entry["title"] = info["app_name"]
                if info.get("version_name"): entry["version"] = info["version_name"]
                if info.get("package"): entry["package"] = info["package"]
                if info.get("category"): entry["category"] = info["category"]
                if info.get("min_sdk"): entry["minSdk"] = info["min_sdk"]
            # ابحث عن صورة في Drive أولاً
            img = find_existing_image(files, f["name"])
            if img:
                entry["imageId"] = img["id"]
                entry["imageSource"] = "drive"
                log(f"     🎨 صورة من Drive: {img['name']}")
            elif icon_path:
                # رفع الأيقونة كـ asset على GitHub
                try:
                    icon_aname = f"{aname.rsplit('.', 1)[0]}-icon.png"
                    if icon_aname not in existing:
                        with open(icon_path, "rb") as ih:
                            ibody = ih.read()
                        iq = urllib.parse.urlencode({"name": icon_aname, "label": "icon"})
                        iup = gh("POST", f"https://uploads.github.com/repos/{GITHUB_REPO}/releases/{rid}/assets?{iq}",
                                ibody, "image/png")
                        existing[icon_aname] = iup
                    entry["iconUrl"] = existing[icon_aname]["browser_download_url"]
                    entry["imageSource"] = "apk"
                    log(f"     🎨 أيقونة مستخرجة من APK ({os.path.getsize(icon_path):,} بايت)")
                except Exception as ie:
                    log(f"     ⚠️ فشل رفع الأيقونة: {ie}")
            manifest_files.append(entry)
        except Exception as e:
            log(f"     ✕ فشل: {e}")
        finally:
            if tmp and os.path.exists(tmp): os.remove(tmp)

    # حفظ حالة ZIPs
    for zf in zip_files:
        state["processed_zips"][zf["id"]] = zf["name"]
    save_state(state)

    # 3.5) إذا في --rebuild-manifest أو مع APKs جديدة: حلّل كل APKs القديمة أيضاً
    if uploaded > 0 or "--rebuild-manifest" in sys.argv or "--enrich-all" in sys.argv:
        log("  🔬 تحليل كل ملفات APK…")
        enrich_cache = state.setdefault("apk_info", {})
        for f in akp_files_for_enrich if False else [x for x in files if x["name"].lower().endswith((".apk", ".xapk"))]:
            cached = enrich_cache.get(f["id"])
            if cached and not "--force-reanalyze" in sys.argv:
                log(f"     ✓ {f['name']} (مخزّن)")
                continue
            tmp = None
            try:
                with tempfile.NamedTemporaryFile(delete=False, suffix=".apk") as t:
                    tmp = t.name
                log(f"     ⬇️  {f['name']}…")
                size = download_drive(f["id"], tmp)
                info, icon_path = analyze_and_prepare(tmp, WORK_DIR)
                cache_entry = {
                    "title": info.get("app_name", ""),
                    "version": info.get("version_name", ""),
                    "package": info.get("package", ""),
                    "category": info.get("category", ""),
                    "minSdk": info.get("min_sdk", ""),
                    "size": size,
                }
                if icon_path and os.path.exists(icon_path):
                    # ارفع الأيقونة
                    aname = make_asset_name(f["id"], f["name"])
                    icon_aname = f"{aname.rsplit('.', 1)[0]}-icon.png"
                    if icon_aname not in existing:
                        try:
                            with open(icon_path, "rb") as ih:
                                ibody = ih.read()
                            iq = urllib.parse.urlencode({"name": icon_aname, "label": "icon"})
                            iup = gh("POST", f"https://uploads.github.com/repos/{GITHUB_REPO}/releases/{rid}/assets?{iq}",
                                    ibody, "image/png")
                            existing[icon_aname] = iup
                            log(f"     🎨 {icon_aname} ({len(ibody):,}ب)")
                        except Exception as ie:
                            log(f"     ⚠️ رفع أيقونة: {ie}")
                    if icon_aname in existing:
                        cache_entry["iconUrl"] = existing[icon_aname]["browser_download_url"]
                        cache_entry["imageSource"] = "apk"
                enrich_cache[f["id"]] = cache_entry
                log(f"     ✓ {cache_entry['title'] or info.get('app_name','?')} — v{cache_entry['version']}")
            except Exception as e:
                log(f"     ✕ {f['name']}: {e}")
            finally:
                if tmp and os.path.exists(tmp): os.remove(tmp)
        save_state(state)

    # 4) بناء store-manifest شامل (مع الصور الحقيقية)
    if uploaded > 0 or "--rebuild-manifest" in sys.argv:
        log("  📝 إعادة بناء store-manifest.json…")
        # اجلب كل الملفات للـ manifest الكامل (ليس فقط APKs)
        all_entries = []
        for f in files:
            ext = f["name"].rsplit(".", 1)[-1].lower() if "." in f["name"] else ""
            aname = make_asset_name(f["id"], f["name"])
            if aname in existing:
                all_entries.append({
                    "id": f["id"], "name": f["name"], "mimeType": f["mimeType"],
                    "size": existing[aname]["size"],
                    "downloadUrl": existing[aname]["browser_download_url"],
                })
            elif f["mimeType"].startswith("image/") or ext in IMAGE_EXTS:
                # صور من Drive — تُقرأ مباشرة من Drive
                all_entries.append({
                    "id": f["id"], "name": f["name"], "mimeType": f["mimeType"],
                })
        # دمج تحسينات APK من cache (يشمل القديمة والجديدة)
        enrich_cache = state.get("apk_info", {})
        enrich_map = {}
        for e in manifest_files:
            enrich_map[e["id"]] = e
        for eid, cached in enrich_cache.items():
            if eid not in enrich_map:
                enrich_map[eid] = cached
            else:
                # دمج الإضافات
                for k, v in cached.items():
                    if v and k not in enrich_map[eid]:
                        enrich_map[eid][k] = v
        for target in all_entries:
            if target["id"] in enrich_map:
                e = enrich_map[target["id"]]
                for k in ("title", "version", "package", "category", "minSdk", "iconUrl", "imageSource", "imageId"):
                    if k in e and e[k]:
                        target[k] = e[k]

        manifest = {
            "folderId": FOLDER_ID, "githubRepo": GITHUB_REPO,
            "releaseTag": RELEASE_TAG,
            "generatedAt": datetime.now(timezone.utc).isoformat(),
            "files": all_entries,
            "version": 3,
        }
        # احذف القديم
        if "store-manifest.json" in existing:
            try:
                gh("DELETE", existing["store-manifest.json"]["url"])
            except Exception:
                pass
        # ارفع الجديد
        mbody = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")
        mq = urllib.parse.urlencode({"name": "store-manifest.json", "label": "manifest"})
        gh("POST", f"https://uploads.github.com/repos/{GITHUB_REPO}/releases/{rid}/assets?{mq}",
           mbody, "application/json")
        log(f"  ✅ manifest محدّث ({len(all_entries)} ملف، منها {len(manifest_files)} APK محلّل)")

    log(f"  ✅ اكتملت: رُفع {uploaded}")


if __name__ == "__main__":
    sys.exit(main())
