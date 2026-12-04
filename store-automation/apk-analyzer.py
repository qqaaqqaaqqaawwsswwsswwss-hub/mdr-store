#!/usr/bin/env python3
"""
محلل APK — يستخرج تلقائياً:
  • اسم التطبيق (من AndroidManifest)
  • اسم الحزمة (package)
  • الإصدار (versionName / versionCode)
  • الأيقونة (أعلى دقة متاحة) — محوّلة إلى PNG
  • لقطات الشاشة (إن وجدت)
  • الوصف (من meta-data أو strings)

يعمل بلا مكتبات ثقيلة — يستخدم aapt من Android SDK إن وُجد، وإلا يقرأ ZIP مباشرة.
"""
import io
import os
import re
import struct
import subprocess
import sys
import tempfile
import zipfile

# محاولة استيراد PIL لتحويل الأيقونات
try:
    from PIL import Image
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

ANDROID_HOME = os.environ.get("ANDROID_HOME", "/home/user/android-sdk")
AAPT_PATHS = [
    f"{ANDROID_HOME}/build-tools/34.0.0/aapt",
    f"{ANDROID_HOME}/build-tools/34.0.0/aapt2",
    "aapt", "aapt2",
]


def find_aapt():
    for p in AAPT_PATHS:
        if os.path.exists(p):
            return p
        if os.sep not in p:
            try:
                out = subprocess.run([p, "version"], capture_output=True, timeout=5)
                if out.returncode == 0:
                    return p
            except Exception:
                pass
    return None


def analyze_with_aapt(apk_path):
    """تحليل دقيق عبر aapt dump badging."""
    aapt = find_aapt()
    if not aapt:
        return None
    try:
        cmd = [aapt, "dump", "badging", apk_path]
        r = subprocess.run(cmd, capture_output=True, timeout=30)
        if r.returncode != 0:
            return None
        txt = r.stdout.decode("utf-8", errors="replace")
    except Exception:
        return None

    out = {
        "app_name": "",
        "package": "",
        "version_name": "",
        "version_code": "",
        "icon_path": "",
        "min_sdk": "",
        "target_sdk": "",
        "permissions": [],
        "sdk_version": "",
        "launchable": "",
    }

    m = re.search(r"package: name='([^']+)' versionCode='([^']+)' versionName='([^']+)'", txt)
    if m:
        out["package"] = m.group(1)
        out["version_code"] = m.group(2)
        out["version_name"] = m.group(3)

    m = re.search(r"application-label:'([^']*)'", txt)
    if m:
        out["app_name"] = m.group(1)
    m2 = re.search(r"application-label-(\w+):'([^']*)'", txt)
    if m2 and not out["app_name"]:
        out["app_name"] = m2.group(2)

    m = re.search(r"sdkVersion:'([^']+)'", txt)
    if m:
        out["min_sdk"] = m.group(1)
    m = re.search(r"targetSdkVersion:'([^']+)'", txt)
    if m:
        out["target_sdk"] = m.group(1)

    # أعلى دقة أيقونة
    icons = re.findall(r"application-icon-(\d+):'([^']+)'", txt)
    if icons:
        icons.sort(key=lambda x: int(x[0]), reverse=True)
        out["icon_path"] = icons[0][1]

    m = re.search(r"launchable-activity: name='([^']+)'", txt)
    if m:
        out["launchable"] = m.group(1)

    # الأذونات
    for p in re.findall(r"uses-permission: name='([^']+)'", txt):
        out["permissions"].append(p.split(".")[-1])

    return out


def analyze_with_zip(apk_path):
    """تحليل بديل عبر ZIP مباشرة (إن لم يتوفر aapt)."""
    out = {
        "app_name": "", "package": "", "version_name": "", "version_code": "",
        "icon_path": "", "min_sdk": "", "target_sdk": "", "permissions": [],
    }
    try:
        with zipfile.ZipFile(apk_path) as z:
            names = z.namelist()
            # ابحث عن أيقونة بأعلى دقة
            icon_candidates = []
            for n in names:
                if re.match(r"res/mipmap-xxxhdpi.*\.(png|webp)$", n): icon_candidates.append((0, n))
                elif re.match(r"res/mipmap-xxhdpi.*\.(png|webp)$", n): icon_candidates.append((1, n))
                elif re.match(r"res/mipmap-xhdpi.*\.(png|webp)$", n): icon_candidates.append((2, n))
                elif re.match(r"res/mipmap-hdpi.*\.(png|webp)$", n): icon_candidates.append((3, n))
                elif re.match(r"res/mipmap-mdpi.*\.(png|webp)$", n): icon_candidates.append((4, n))
                elif re.match(r"res/drawable.*\.(png|webp)$", n) and "ic_launcher" in n:
                    icon_candidates.append((5, n))
            if icon_candidates:
                icon_candidates.sort()
                out["icon_path"] = icon_candidates[0][1]
    except Exception as e:
        print(f"  ⚠️ zip analysis failed: {e}")
    return out if any(out.values()) else None



def _aapt_resources_map(apk_path):
    """يقرأ aapt dump resources ويبني خريطة: res_id → (اسم_الملف, أفضل_كثافة)"""
    aapt = find_aapt()
    if not aapt:
        return {}
    try:
        r = subprocess.run([aapt, "dump", "resources", apk_path],
                           capture_output=True, timeout=30)
        if r.returncode != 0:
            return {}
        txt = r.stdout.decode("utf-8", errors="replace")
    except Exception:
        return {}

    # نمط: resource 0x7f0c0000 com.pkg:mipmap/ic_launcher: t=0x03 d=0x000000c7
    # ملف الـ resources.arsc لا يعطي المسار النصي، لكن d= هو offset داخل minifest
    # الأفضل: ابحث عن "mipmap/ic_launcher_foreground" ثم خمّن المسار
    configs = {}
    cur_config = None
    for line in txt.splitlines():
        mcfg = re.match(r"\s+config (\w+):", line)
        if mcfg:
            cur_config = mcfg.group(1)
            continue
        m = re.search(r"resource 0x[0-9a-f]+\s+\S+:(mipmap|drawable)/(\S+?):", line)
        if m:
            typ, name = m.group(1), m.group(2)
            key = f"{typ}/{name}"
            if key not in configs:
                configs[key] = {}
            if cur_config:
                configs[key][cur_config] = True
    return configs


def find_pwa_icon(apk_path):
    """يبحث عن أيقونة PWA عالية الجودة داخل assets (شائع في تطبيقات Capacitor/Cordova)."""
    patterns = [
        (r"assets/public/icons/icon-512\.png", 100),
        (r"assets/public/icons/icon-maskable-512\.png", 95),
        (r"assets/public/icons/icon-192\.png", 80),
        (r"assets/public/icons/icon-base\.png", 90),
        (r"assets/.*?icon[-_]?(?:512|1024)\.png", 85),
        (r"assets/.*?icon[-_]?(?:192|256)\.png", 70),
        (r"assets/.*?icon\.png", 60),
        (r"assets/.*?(?:launcher|logo)[-_]?(?:512|1024|192)\.png", 75),
        (r"assets/www/.*?(?:icon|logo).*\.(?:png|webp)", 50),
    ]
    try:
        with zipfile.ZipFile(apk_path) as z:
            names = z.namelist()
            best = None
            best_score = 0
            for n in names:
                for pat, score in patterns:
                    if re.search(pat, n, re.I):
                        if score > best_score:
                            best_score = score
                            best = n
            return best
    except Exception:
        return None


def resolve_adaptive_icon(apk_path, xml_path):
    """يحل adaptive-icon XML (المُترجَم ثنائياً) إلى ملف PNG/WebP فعلي."""
    # 0) جرّب PWA icon أولاً (أفضل جودة غالباً)
    pwa = find_pwa_icon(apk_path)
    if pwa:
        print(f"  ✨ found PWA icon: {pwa}")
        return pwa
    try:
        with zipfile.ZipFile(apk_path) as z:
            names = set(z.namelist())

            # 1) جرّب aapt dump xmltree لاستخراج معرّفات الموارد
            aapt = find_aapt()
            fg_name = None
            bg_id = None
            if aapt:
                try:
                    r = subprocess.run([aapt, "dump", "xmltree", apk_path, xml_path],
                                       capture_output=True, timeout=20)
                    if r.returncode == 0:
                        xt = r.stdout.decode("utf-8", errors="replace")
                        # ابحث عن foreground drawable
                        # A: android:drawable(...)=@0x7f0c0001
                        fg_match = re.search(r"E: foreground.*?android:drawable\([^)]*\)=@(0x[0-9a-f]+)", xt, re.S)
                        if fg_match:
                            fg_id = fg_match.group(1).lower()
                            # ابحث عن الاسم من dump resources
                            try:
                                rr = subprocess.run([aapt, "dump", "resources", apk_path],
                                                   capture_output=True, timeout=30)
                                res_txt = rr.stdout.decode("utf-8", errors="replace")
                                # debug: 0x7f0c0001 → mipmap/ic_launcher_foreground
                                nm = re.search(
                                    rf"resource {fg_id} \S+:(mipmap|drawable)/(\S+?):\s",
                                    res_txt)
                                if nm:
                                    fg_name = nm.group(2)
                                    print(f"  🔍 adaptive icon: foreground = {nm.group(1)}/{fg_name}")
                            except Exception:
                                pass
                except Exception as e:
                    print(f"  ⚠️ xmltree failed: {e}")

            # 2) جرّب أنواع الصور بأعلى دقة، أولوية لأسماء ic_launcher
            if fg_name:
                for density in ("xxxhdpi", "xxhdpi", "xhdpi", "hdpi", "mdpi", "anydpi"):
                    for ext in (".png", ".webp", ".jpg"):
                        for path in (f"res/mipmap-{density}-v4/{fg_name}{ext}",
                                     f"res/mipmap-{density}/{fg_name}{ext}",
                                     f"res/drawable-{density}-v4/{fg_name}{ext}",
                                     f"res/drawable-{density}/{fg_name}{ext}"):
                            if path in names:
                                return path

            # 3) fallback: أي png/webp يطابق ic_launcher
            for density in ("xxxhdpi", "xxhdpi"):
                for n in sorted(names):
                    if (f"mipmap-{density}" in n) and ("launcher" in n.lower()) and n.lower().endswith((".png", ".webp")):
                        return n
            # 4) آخر محاولة: أكبر png في mipmap
            best = None
            best_size = 0
            for n in names:
                if re.match(r"res/mipmap-xxxhdpi.*\.(png|webp)$", n):
                    sz = z.getinfo(n).file_size
                    if sz > best_size:
                        best_size = sz
                        best = n
            if best:
                return best
    except Exception as e:
        print(f"  ⚠️ adaptive icon resolve failed: {e}")
    return None


def extract_icon(apk_path, icon_path, out_png):
    """يستخرج الأيقونة من APK ويحوّلها PNG."""
    if not icon_path:
        return False
    try:
        with zipfile.ZipFile(apk_path) as z:
            data = z.read(icon_path)

        if not HAS_PIL:
            # احفظ الخام كما هو (قد يكون PNG/WebP)
            ext = os.path.splitext(icon_path)[1].lower()
            with open(out_png.replace(".png", ext), "wb") as f:
                f.write(data)
            return True

        img = Image.open(io.BytesIO(data)).convert("RGBA")
        # مقاس موحّد للمتجر
        if img.size[0] < 256:
            img = img.resize((256, 256), Image.LANCZOS)
        else:
            img = img.resize((512, 512), Image.LANCZOS)
        img.save(out_png, "PNG", optimize=True)
        return True
    except Exception as e:
        print(f"  ⚠️ icon extract failed: {e}")
        return False


def extract_screenshots(apk_path, out_dir, max_count=5):
    """يستخرج لقطات الشاشة من res/drawable* إن وجدت."""
    os.makedirs(out_dir, exist_ok=True)
    found = []
    try:
        with zipfile.ZipFile(apk_path) as z:
            names = z.namelist()
            # عادةً: res/drawable-xxxhdpi/screenshot_1.png أو asset_*
            cand = [n for n in names if re.search(r"(screenshot|screen_?\d|shot_\d)", n, re.I)
                    and n.lower().endswith((".png", ".jpg", ".jpeg", ".webp"))]
            if not cand:
                # أي صورة كبيرة (>50KB) في drawable كمحاولة أخيرة
                cand = [n for n in names if re.match(r"res/drawable.*\.(png|jpg|jpeg|webp)$", n)
                        and z.getinfo(n).file_size > 50000][:max_count]
            for i, n in enumerate(cand[:max_count]):
                try:
                    data = z.read(n)
                    out = os.path.join(out_dir, f"shot_{i+1}.png")
                    if HAS_PIL:
                        img = Image.open(io.BytesIO(data)).convert("RGB")
                        img.save(out, "PNG", optimize=True)
                    else:
                        ext = os.path.splitext(n)[1]
                        out = out.replace(".png", ext)
                        with open(out, "wb") as f:
                            f.write(data)
                    found.append(out)
                except Exception:
                    pass
    except Exception:
        pass
    return found


def guess_category(name, package):
    """تصنيف تلقائي بالعربية — يوفّر وقتك."""
    s = (name + " " + package).lower()
    rules = [
        ("games", ["war", "game", "لعبة", "العاب", "ألعاب", "حرب", "battle", "shooter", "racing",
                   "سباق", "شطرنج", "بازل", "زومبي", "نينجا", "mortal", "clash", "pubg"]),
        ("business", ["cashier", "pos", "invoice", "كاشير", "مبيعات", "فاتورة", "مخزون", "مطعم", "سوبرماركت"]),
        ("health", ["med", "pill", "دواء", "صحة", "إسعاف", "اسعاف", "طبيب", "medical"]),
        ("education", ["learn", "excel", "school", "تعليم", "إكسل", "اكسل", "درس", "كتاب", "تعلم"]),
        ("productivity", ["note", "todo", "task", "دفتر", "مذكرة", "مهمة", "تنظيم", "مطبخي", "cook"]),
        ("tools", ["shortener", "links", "qr", "أدوات", "مختصر", "رابط"]),
    ]
    for cat, kws in rules:
        for kw in kws:
            if kw in s:
                return cat
    return "apps"


AR_MAP = {"ا": "a", "أ": "a", "إ": "i", "آ": "aa", "ب": "b", "ت": "t", "ث": "th",
          "ج": "j", "ح": "h", "خ": "kh", "د": "d", "ذ": "dh", "ر": "r", "ز": "z",
          "س": "s", "ش": "sh", "ص": "s", "ض": "d", "ط": "t", "ظ": "z", "ع": "a",
          "غ": "gh", "ف": "f", "ق": "q", "ك": "k", "ل": "l", "م": "m", "ن": "n",
          "ه": "h", "ة": "a", "و": "w", "ي": "y", "ى": "a"}


def slugify(name):
    out = []
    for ch in (name or "app"):
        if ch in AR_MAP:
            out.append(AR_MAP[ch])
        elif re.match(r"[A-Za-z0-9._-]", ch):
            out.append(ch)
        else:
            out.append("-")
    s = re.sub(r"-+", "-", "".join(out)).strip("-._").lower()
    return s or "app"


def analyze(apk_path):
    """الواجهة الرئيسية: تحليل شامل."""
    result = analyze_with_aapt(apk_path)
    if not result or not result.get("package"):
        result = analyze_with_zip(apk_path) or {}
        result.setdefault("app_name", os.path.splitext(os.path.basename(apk_path))[0])
    result["slug"] = slugify(result.get("app_name") or os.path.basename(apk_path))
    result["category"] = guess_category(result.get("app_name", ""), result.get("package", ""))
    result["has_icon"] = bool(result.get("icon_path"))
    return result


def full_analysis(apk_path, work_dir):
    """تحليل كامل مع استخراج الصور."""
    os.makedirs(work_dir, exist_ok=True)
    info = analyze(apk_path)
    icon_png = os.path.join(work_dir, f"{info['slug']}-icon.png")
    raw_icon = info.get("icon_path", "")
    # إن لم توجد أيقونة أو كانت XML → جرّب PWA أولاً
    if not raw_icon or raw_icon.lower().endswith(".xml"):
        pwa_icon = find_pwa_icon(apk_path)
        if pwa_icon:
            raw_icon = pwa_icon
            info["icon_path"] = pwa_icon
            print(f"  ✨ using PWA icon: {pwa_icon}")
    if raw_icon:
        # لو كانت XML adaptive icon → حل للصورة الفعلية
        if raw_icon.lower().endswith(".xml"):
            resolved = resolve_adaptive_icon(apk_path, raw_icon)
            if resolved:
                print(f"  🔍 adaptive icon → {resolved}")
                raw_icon = resolved
        info["icon_path"] = raw_icon
        info["icon_saved"] = extract_icon(apk_path, raw_icon, icon_png)
        if not info["icon_saved"]:
            icon_png = None
    else:
        info["icon_saved"] = False
        icon_png = None
    shots_dir = os.path.join(work_dir, f"{info['slug']}-shots")
    shots = extract_screenshots(apk_path, shots_dir)
    return info, icon_png if info.get("icon_saved") else None, shots


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: apk-analyzer.py <apk-path> [work-dir]")
        sys.exit(1)
    apk = sys.argv[1]
    work = sys.argv[2] if len(sys.argv) > 2 else tempfile.mkdtemp()
    info, icon, shots = full_analysis(apk, work)
    import json
    print(json.dumps({
        "info": info,
        "icon": icon,
        "screenshots": shots,
    }, ensure_ascii=False, indent=2))
