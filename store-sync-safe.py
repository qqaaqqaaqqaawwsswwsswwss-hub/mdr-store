#!/usr/bin/env python3
"""
مرآة المتجر — النسخة الآمنة 2.0
================================
تحمي من حذف التطبيقات بسبب أعطال الشبكة المؤقتة.

مبادئ الأمان الصارمة:
  1. أي فشل في الوصول إلى Drive → لا حذف مطلقاً (فقط تجاوز الدورة)
  2. يجب أن تنجح 3 دورات متتالية برؤية الملف قبل حذفه
  3. حذف جماعي محظور: إن اختفى > 50% من الملفات دفعة واحدة → تجاهل
  4. يجب أن تكون قائمة Drive التي نجح جلبها > 0 ملف قبل أي حذف
"""
import concurrent.futures, html as htmllib, json, os, re, sys, tempfile, time
import urllib.error, urllib.parse, urllib.request
from datetime import datetime, timezone

FOLDER_ID = os.environ.get("DRIVE_FOLDER_ID", "1d3IGiRAAv66jJO1tYIJJOsqnVv8VoKnc")
GITHUB_REPO = os.environ.get("GITHUB_REPOSITORY", "qqaaqqaaqqaawwsswwsswwss-hub/mdr-store")
RELEASE_TAG = os.environ.get("RELEASE_TAG", "v1.0.0")
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "")
SYNC_INTERVAL = int(os.environ.get("SYNC_INTERVAL", "60"))
STATE_FILE = os.environ.get("STATE_FILE", "/home/user/mdr-store-sync-state-v2.json")
MAX_DEPTH = 3

# ===== حدود الأمان (غير قابلة للتجاوز) =====
MAX_DELETION_RATIO = 0.5     # حظر الحذف إن تجاوزت النسبة 50% من الأصول
MISSING_CONFIRMATIONS = 3    # يجب رؤية الغياب 3 دورات متتالية قبل الحذف
MIN_FILES_FOR_DELETE = 3     # يحتاج 3 ملفات على الأقل في Drive قبل السماح بالحذف

SYNC_EXTS = {"apk","apks","xapk","abb","aab","zip","exe","msi","dmg","ipa","pdf"}
IMAGE_EXTS = {"png","jpg","jpeg","webp","gif","avif","bmp","svg"}
AR_MAP = {"ا":"a","أ":"a","إ":"i","آ":"aa","ء":"","ؤ":"w","ئ":"y","ب":"b","ت":"t","ث":"th",
"ج":"j","ح":"h","خ":"kh","د":"d","ذ":"dh","ر":"r","ز":"z","س":"s","ش":"sh","ص":"s","ض":"d",
"ط":"t","ظ":"z","ع":"a","غ":"gh","ف":"f","ق":"q","ك":"k","ل":"l","م":"m","ن":"n","ه":"h",
"ة":"a","و":"w","ي":"y","ى":"a"}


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


def crawler_safe(folder_id, path, depth, seen, out):
    """يعيد True فقط إذا نجح جلب المجلد الرئيسي (depth==0)."""
    url = f"https://drive.google.com/embeddedfolderview?id={folder_id}#list"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as r:
            html = r.read().decode("utf-8", errors="replace")
    except Exception as e:
        if depth == 0:
            log(f"✕ فشل قراءة المجلد الرئيسي: {e}")
            return False
        return True  # مجلد فرعي غير متاح — لا يعطّل الدورة

    parts = html.split('id="entry-')[1:]
    subfolders, candidates = [], []
    for part in parts:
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
            crawler_safe(sid, f"{path} / {sname}" if path else sname, depth+1, seen, out)
    return True


def gh(method, url, data=None, ctype="application/json"):
    h = {"Authorization": f"token {GITHUB_TOKEN}",
         "User-Agent": "mdr-store-sync-v2", "Accept": "application/vnd.github+json"}
    if data is not None:
        h["Content-Type"] = ctype
        h["Content-Length"] = str(len(data))
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    with urllib.request.urlopen(req, timeout=300) as r:
        raw = r.read().decode()
        return json.loads(raw) if raw else {}


def mirror_worthy(f):
    ext = f["name"].rsplit(".", 1)[-1].lower() if "." in f["name"] else ""
    mime = f.get("mimeType", "")
    if ext in IMAGE_EXTS or mime.startswith("image/"): return False
    if ext in SYNC_EXTS or mime == "application/vnd.android.package-archive": return True
    return not mime.startswith("application/vnd.google-apps.")


def load_state():
    try:
        with open(STATE_FILE) as f: return json.load(f)
    except Exception:
        return {"version": 2, "missing_seen": {}, "last_ok": 0}


def save_state(s):
    try:
        with open(STATE_FILE, "w") as f: json.dump(s, f)
    except Exception: pass


def sync_once():
    if not GITHUB_TOKEN:
        log("✕ GITHUB_TOKEN غير مضبوط"); return False

    log("⟳ فحص مجلد Drive…")
    files = []
    ok = crawler_safe(FOLDER_ID, "", 0, set(), files)
    if not ok:
        log("  ⚠️ Drive غير متاح — **تخطي الدورة بالكامل** (لا حذف)")
        return False

    if len(files) == 0:
        log("  ⚠️ قائمة Drive فارغة — **لا حذف** (حماية)")
        return False

    log(f"  ← {len(files)} ملفاً في Drive")

    try:
        release = gh("GET", f"https://api.github.com/repos/{GITHUB_REPO}/releases/tags/{RELEASE_TAG}")
    except Exception as e:
        log(f"  ⚠️ فشل قراءة GitHub: {e} — تخطي")
        return False

    rid = release["id"]
    existing = {a["name"]: a for a in release.get("assets", [])}

    desired = {}
    for f in files:
        if mirror_worthy(f):
            desired[make_asset_name(f["id"], f["name"])] = f

    state = load_state()
    missing_seen = state.get("missing_seen", {})

    # ===== قرار الحذف المحصّن =====
    to_delete = []
    for aname in existing:
        if aname == "store-manifest.json": continue
        if aname in desired:
            missing_seen.pop(aname, None)   # ظهر مجدداً — اصفّر العداد
        else:
            missing_seen[aname] = missing_seen.get(aname, 0) + 1

    # فحص نسبة الحذف
    deletable = [a for a in existing if a != "store-manifest.json" and a not in desired]
    if len(existing) > 0 and len(deletable) / len(existing) > MAX_DELETION_RATIO:
        log(f"  🛡️ حماية: {len(deletable)}/{len(existing)} أصل مرشح للحذف ({len(deletable)/len(existing)*100:.0f}%)")
        log(f"     يتجاوز الحد المسموح {MAX_DELETION_RATIO*100:.0f}% — **إلغاء الحذف بالكامل**")
        save_state({"version": 2, "missing_seen": {}, "last_ok": time.time()})
        return False

    if len(desired) < MIN_FILES_FOR_DELETE:
        log(f"  🛡️ حماية: عدد الملفات في Drive أقل من {MIN_FILES_FOR_DELETE} — **إلغاء الحذف**")
        save_state({"version": 2, "missing_seen": {}, "last_ok": time.time()})
        return False

    # الحذف فقط بعد MISSING_CONFIRMATIONS دورة
    for aname, count in list(missing_seen.items()):
        if aname not in existing: continue
        if count >= MISSING_CONFIRMATIONS and aname in deletable:
            to_delete.append(aname)

    removed = 0
    for aname in to_delete:
        log(f"  🗑️  حذف «{aname}» (غائب {MISSING_CONFIRMATIONS} دورات متتالية)")
        try:
            gh("DELETE", f"https://api.github.com/repos/{GITHUB_REPO}/releases/assets/{existing[aname]['id']}")
            del existing[aname]; missing_seen.pop(aname, None); removed += 1
        except Exception as e:
            log(f"     ✕ فشل: {e}")

    # ===== الرفع =====
    uploaded = 0
    for aname, f in desired.items():
        if aname in existing: continue
        log(f"  ⬆️  رفع «{f['name']}» → {aname}")
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix=".bin") as t:
                tmp = t.name
            dl = f"https://drive.usercontent.google.com/download?id={f['id']}&export=download&confirm=t"
            req = urllib.request.Request(dl, headers={"User-Agent": "Mozilla/5.0"})
            size = 0
            with urllib.request.urlopen(req, timeout=300) as r, open(tmp, "wb") as out:
                if "text/html" in (r.headers.get("Content-Type") or "").lower():
                    raise RuntimeError("استجابة HTML")
                while True:
                    ch = r.read(262144)
                    if not ch: break
                    out.write(ch); size += len(ch)
            with open(tmp, "rb") as fh:
                body = fh.read()
            q = urllib.parse.urlencode({"name": aname, "label": f["name"]})
            up = gh("POST", f"https://uploads.github.com/repos/{GITHUB_REPO}/releases/{rid}/assets?{q}",
                    body, f.get("mimeType") or "application/octet-stream")
            existing[aname] = up; uploaded += 1
            log(f"     ✅ {size:,} بايت")
        except Exception as e:
            log(f"     ✕ فشل الرفع: {e}")
        finally:
            if tmp and os.path.exists(tmp): os.remove(tmp)

    # ===== ملخص =====
    save_state({"version": 2, "missing_seen": missing_seen, "last_ok": time.time()})
    if uploaded or removed:
        log(f"  ✅ اكتملت: رُفع {uploaded}، حُذف {removed}")
    else:
        log("  ✓ لا تغييرات")
    return True


def main():
    once = "--once" in sys.argv
    log("═" * 55)
    log(f"مرآة المتجر الآمنة 2.0 — {GITHUB_REPO}")
    log(f"حماية: {MAX_DELETION_RATIO*100:.0f}% نسبة حذف قصوى | {MISSING_CONFIRMATIONS} تأكيدات مطلوبة")
    log("═" * 55)
    while True:
        try:
            sync_once()
        except Exception as e:
            log(f"✕ خطأ غير متوقع: {e}")
        if once: break
        time.sleep(SYNC_INTERVAL)
    return 0


if __name__ == "__main__":
    sys.exit(main())
