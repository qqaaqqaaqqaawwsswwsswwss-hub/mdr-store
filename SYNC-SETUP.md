# مزامنة المتجر التلقائية (Drive ↔ GitHub)

هذا المجلد يفعّل المزامنة **الحقيقية** بين Google Drive و GitHub Release — بديلاً عن Apps Script الذي كان يفشل بصمت.

## ما الذي يفعله؟

| الحدث | النتيجة |
|---|---|
| ترفع ملف `.apk` على Drive العام | يظهر على GitHub Release خلال ≤ 15 دقيقة + رابط تحميل مباشر |
| تحذف الملف أو تنقله للمهملات | يختفي من GitHub Release تلقائياً |
| تجعل الملف «خاصاً» (Restricted) | يختفي تلقائياً (السكربت يفحص الصلاحية العامة) |
| تعدّل الملف (يتغير حجمه) | يُستبدل تلقائياً بالنسخة الجديدة |
| ترفع صورة (png/jpg) | تظهر في الموقع مباشرة (لا تُرفع لـ Release) |

## التثبيت (خطوتان فقط)

### 1) أضف السر (Secret) — مرة واحدة

1. افتح: `https://github.com/qqaaqqaaqqaawwsswwsswwss-hub/mdr-store/settings/secrets/actions`
2. اضغط **New repository secret**
3. **Name:** `MDR_GITHUB_TOKEN`
4. **Secret:** الصق التوكن (يبدأ بـ `ghp_`) — يُنشأ من https://github.com/settings/tokens بصلاحية `repo`
5. اضغط **Add secret**

### 2) شغّل أول مرة يدوياً

1. افتح تبويب **Actions** في المستودع
2. اختر «Drive → GitHub Sync» من القائمة الجانبية
3. اضغط **Run workflow** ← **Run workflow**
4. بعد ~دقيقة ستجد كل ملفات APK ظهرت في تبويب Releases

### 3) انتهى

من الآن يعمل كل 15 دقيقة، 24 ساعة، دون أي تدخل.

## لماذا هذا أفضل من Apps Script؟

| | Apps Script (القديم) | GitHub Actions (هذا) |
|---|---|---|
| الموثوقية | ❌ فشل صامت | ✅ سجل كامل لكل خطوة |
| التوكن | مخزّن في Drive (عُرضة للانتهاء) | 🔒 مشفّر في GitHub Secrets |
| حد الملف | ~50 MB | 2 GB |
| متابعة الأخطاء | لا شيء | سجل تفصيلي + تنبيه بريدي |
| التكلفة | حصة يومية محدودة | مجاني (2000 دقيقة/شهر) |

> **لماذا 15 دقيقة وليس فورياً؟** جدولة GitHub Actions لها تأخير طبيعي 5–15 دقيقة. للتحديث الفوري استخدم زر **Run workflow** اليدوي.

## سبب المشكلة القديمة (ونهائياً محلها)

التوكن المخزّن في `github_token.txt` داخل Drive **انتهت صلاحيته**، فكان `syncDriveToGitHub` يفشل في رفع الملفات بصمت — ثم يحذف من GitHub كل أصل لا يجده في Drive، فتختفي التطبيقات من الموقع.

**الحل الجذري:** هذا السكربت لا يقرأ أي توكن من Drive. يستخدم `secrets.MDR_GITHUB_TOKEN` المشفّر في GitHub مباشرة، ويرفض العمل إن لم يجده (`ERROR: GITHUB_TOKEN is required`).

## تحديث التوكن لاحقاً

1. أنشئ توكن جديداً من https://github.com/settings/tokens (صلاحية `repo` فقط)
2. `Settings` ← `Secrets and variables` ← `Actions` ← `MDR_GITHUB_TOKEN` ← **Update**
3. أعد تشغيل الـ workflow يدوياً

## التشغيل المحلي (للاختبار)

```bash
export GITHUB_TOKEN=ghp_...
export DRIVE_FOLDER_ID=1d3IGiRAAv66jJO1tYIJJOsqnVv8VoKnc
python sync_drive_to_github.py
```

## استكشاف الأخطاء

| الرسالة | السبب | الحل |
|---|---|---|
| `ERROR: GITHUB_TOKEN is required` | السر غير مضبوط | أضف `MDR_GITHUB_TOKEN` |
| `Bad credentials (401)` | التوكن منتهٍ | أنشئ توكن جديداً وحدّثه |
| `Folder ... is private or unreachable` | مجلد Drive غير عام | اضبط المشاركة على «أي شخص لديه الرابط» |
| `[privacy] Skipping ...` | ملف غير عام | اضبط مشاركة الملف على «أي شخص» |
| `uploaded=0, removed=N` | لا ملفات مرشحة | تحقق من صلاحية ملفات Drive العامة |
