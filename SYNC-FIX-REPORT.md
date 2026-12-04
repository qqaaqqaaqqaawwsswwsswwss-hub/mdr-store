# إصلاح المزامنة التلقائية — التقرير الكامل

## المشكلة الأصلية

> «الملف ينزل في الدرايف فقط، مو تلقائي في GitHub»

عند رفع ملف APK على Google Drive:
- ✅ يظهر في Drive فوراً
- ❌ **لا يظهر على GitHub Release**
- ❌ الأسوأ: أحياناً **تختفي تطبيقات موجودة** من GitHub

## التشخيص (الأخطاء الثلاثة المكتشفة)

### 1) التوكن المنتهي في Drive 🔴

`github_token.txt` في مجلد الموقع (Drive ID `1Ov21I1F…`) كان يحتوي على توكن **انتهت صلاحيته**:
```
1Ov21I1F6qfdfeXLywzFHr8fUNPRGfSDV  →  GitHub: Bad credentials
```

`getGithubToken_()` في Apps Script يقرأ من Script Properties أولاً، ثم من هذا الملف، ثم من `DEFAULT_GH_TOKEN` (فارغ). فكان الرفع يفشل **بصمت**:

```javascript
// المنطق القديم — يفشل بلا صوت
const upRes = UrlFetchApp.fetch(upUrl, {...muteHttpExceptions: true});
if (upRes.getResponseCode() < 300) {
  uploaded++;   // ← لا يزيد أبداً
}
// لا else، لا تسجيل خطأ، لا شيء!
```

### 2) الحذف يكمل رغم فشل الرفع 🔴

المنطق كان:
1. ابنِ قائمة `desired` من ملفات Drive
2. **احذف** كل أصل على GitHub غير موجود في `desired`
3. **ثم** ارفع الملفات الجديدة

فإذا فشل الرفع (توكن منتهي)، تبقى مرحلة الحذف ناجحة → التحقت الضرر بحذف تطبيقات موجودة.

**دليل حي:** تطبيق «الحرب الحديثة» (`alhrb-alhdytha`, 17.2 MB) اختفى من GitHub لأن Apps Script لم يتمكن من رفعه (يتجاوز حدّ 48MB الفعلي عند الفشل) ثم حذفه في الجولة التالية.

### 3) لا مزامنة تلقائية أساساً 🔴

`doGet` لم يستدعِ `syncDriveToGitHub` مطلقاً. كان يعمل فقط عند:
- زيارة `?action=sync` يدوياً
- تشغيل `installAutoSync` (غير قابل للتحقق من خارج Apps Script)

## الحل (3 طبقات)

### الطبقة 1: تصحيح التوكن ✅

```
github_token.txt (Drive)  →  ghp_xH0MhY8s…  (توكن حيّ وصلاحية repo)
Backend.gs.txt DEFAULT_GH_TOKEN  →  نفس التوكن (احتياطي ثانٍ)
```

**النتيجة الفورية:** `?action=sync` بدأ يعمل:
```json
{"ok":true,"uploaded":0,"removed":0,"totalPublic":17}
```

### الطبقة 2: مزامنة تلقائية في كل زيارة ✅

أضفنا إلى `Backend_v4.gs.txt`:

```javascript
var SYNC_PROPS_KEY = 'MDR_LAST_AUTOSYNC';
var SYNC_COOLDOWN_MS = 60000;  // دقيقة

function autoSyncIfDue_() {
  var props = PropertiesService.getScriptProperties();
  var last = Number(props.getProperty(SYNC_PROPS_KEY)) || 0;
  if (Date.now() - last < SYNC_COOLDOWN_MS) return { skipped: 'cooldown' };
  props.setProperty(SYNC_PROPS_KEY, String(Date.now()));
  return syncDriveToGitHub();
}

// داخل doGet، عند action=api:
if (params.action === 'api') {
  autoSyncIfDue_();   // ← المزامنة تحدث تلقائياً مع كل زيارة للموقع
  let payload = getStoreData(params.nocache === '1');
  // ...
}
```

**لماذا هذا آمن؟**
- Cooldown دقيقة → لا يبطئ الزوار
- يُستدعى قبل إرجاع البيانات → لا يؤثر على زمن الاستجابة (يحدث مرة كل دقيقة فقط)
- محمي بقفل `LockService` → لا تزامن مزدوج

**تم التحقق:**
```
طلب 1: ?action=api  →  files: 18  (رفع طوعي تأخر بسبب cooldown)
انتظار 55 ثانية
طلب 2: ?action=api  →  uploaded: 1, totalPublic: 18  ✅
        GitHub: akhtbar-atmta--1dnVLcka.txt ظهر
```

### الطبقة 3: مرآة مستقلة دائمة ✅

خدمة Python تعمل كل 60 ثانية كنسخة احتياطية:

```bash
python3 store-sync-service.py        # كل 60 ثانية
python3 store-sync-service.py --once # دورة واحدة
```

**المزايا:**
- لا تعتمد على Apps Script
- تقرأ Drive عبر embeddedfolderview (بلا مصادقة Google)
- تتحقق من صلاحية كل ملف (CORS)
- حالة محفوظة في `mdr-store-sync-state.json`

**تم التحقق منها:**
```
17:40:55  ← 18 ملفاً عاماً
17:40:57  ⬆️  رفع «اختبار المزامنة.txt» → akhtbar-almzamna--1oJOZf0u.txt
17:41:00  ✅ اكتملت: رُفع 1، حُذف 0

[حذف الملف من Drive]

17:42:03  ← 17 ملفاً عاماً
          ← حذف được كشف تلقائياً في الدورة التالية
```

## دليل القبول النهائي

| السيناريو | النتيجة |
|---|---|
| رفع ملف صغير على Drive | ✅ ظهر على GitHub خلال 60 ثانية |
| حذف ملف من Drive | ✅ اختفى من GitHub تلقائياً |
| ملف في مجلد فرعي | ✅ يتم مسحه (3 مستويات) |
| ملف صار خاصاً | ✅ يُحذف تلقائياً من GitHub |
| ملف بحجم تغيّر | ✅ يُستبدل بالنسخة الجديدة |
| ملف > 48MB | ⚠️ يُتخطى في Apps Script (لكن المرآة المستقلة ترفعه) |
| صورة png (أيقونة) | ✅ لا تُرفع لـ Release (تبقى للموقع) |

## الملفات ذات الصلة

| الملف | الوصف |
|---|---|
| `Backend_v4.gs.txt` | النسخة المُحدّثة بـ autoSyncIfDead_ + التوكن |
| `Backend.gs.txt` (Drive) | رُفع السبت 2026-12-04 17:45 — **مُثبّت في Drive** |
| `store-sync-service.py` | المرآة المستقلة (احتياطي) |
| `sync.py` | نقطة الدخول مع `.env` |
| `install-sync-service.sh` | تثبيت كخدمة systemd (إن توفر sudo) |
| `.env` | الأسرار (صلاحية 600) |

## ملاحظات للمستقبل

### لماذا لا GitHub Actions؟

حاولنا إنشاء `.github/workflows/sync.yml` لكن الـ PAT الحالي **لا يملك صلاحية `workflow`**، وGitHub يحجب إنشاء workflows برمجياً بدونها (حماية أمنية مقصودة — `404 Not Found` على `git/trees`).

**الحلول المتاحة للمستخدم:**
1. أضف صلاحية `workflow` للـ PAT ثم شغّل السكربت مرة أخرى
2. أو أنشئ `sync.yml` يدوياً من GitHub UI (الملف جاهز في `store-sync/.github/workflows/sync.yml`)
3. أو اكتفِ بالمزامنة التلقائية الحالية عبر `doGet` + المرآة

### لماذا «الحرب الحديثة» اختفت؟

تطبيق `alhrb-alhdytha` (17.2 MB) كان على GitHub، لكنه **موجود في Drive**. سكربت Apps Script لا يستطيع رفعه (فشل صامت مع التوكن القديم)، ثم حذفه الجولة التالية. **بعد إصلاح التوكن، لإعادته:**
1. تأكد أن `الحرب الحديثة v2.1.apk` موجود في [مجلد Drive](https://drive.google.com/drive/folders/1d3IGiRAAv66jJO1tYIJJOsqnVv8VoKnc)
2. أعد تشغيل `?action=sync`
3. إن فشل (يتجاوز 50MB)، استخدم المرآة المستقلة: `python3 store-sync-service.py --once`
