# MDR Links — تطبيق أندرويد 1.0.0

مختصر الروابط ورموز QR — **يعمل بالكامل بدون إنترنت**.

## التحميل المباشر

```
https://github.com/qqaaqqaaqqaawwsswwsswwss-hub/mdr-store/releases/download/v1.0.0/MDR-Links-1.0.0--16tum_tA.apk
```

- **الحجم:** 106 KB فقط
- **SHA-256:** `80e4226683f9bc8f01dae93c89e1ffc5c15c3555fe07c922062cca569b2b87ea`
- **متطلبات:** أندرويد 6.0 (API 23) وأحدث
- **التوقيع:** debug (جاهز للتثبيت الفوري)
- **الحزمة:** `com.mdr.links`

### طريقة التثبيت

1. حمّل الملف على هاتفك
2. افتحه من مدير الملفات أو الإشعارات
3. إن ظهر تحذير «التحميل من مصادر غير معروفة»: اذهب إلى **الإعدادات** ← **التطبيقات** ← **خاصة** ← **تثبيت تطبيقات غير معروفة** وأسمح للمتصفح/مدير الملفات
4. اضغط **تثبيت**

> ⚠️ التوقيع من نوع debug — مناسب للتوزيع المباشر والتجربة، لكن للنشر على Google Play تحتاج توقيع release بمفتاحك الخاص.

## المزايا الكاملة

### ✅ اختصار الروابط
- اختصار فوري بضغطة واحدة
- اسم مخصص (`md.rl/mytest` بدل `md.rl/g8tpwoji`)
- عنوان ووسوم لكل رابط
- بحث في روابطك
- حذف آمن بتأكيد

### ✅ استوديو QR
- **أكواد QR حقيقية 100%** (مكتبة qrcode الرسمية) — قابلة للمسح بأي كاميرا
- 6 أنواع محتوى: رابط، نص، بريد، هاتف، واي فاي، بطاقة تواصل
- تخصيص لون الرمز والخلفية
- تحميل SVG عالي الدقة (560px)
- حفظ الرموز في التطبيق

### ✅ التحليلات
- إحصائيات شاملة (روابط، نقرات، زوار، رموز)
- رسم بياني لآخر 7 أيام
- قائمة الأكثر نقراً
- تحديث فوري

### ✅ صفحة شخصية (Bio)
- صفحة واحدة تجمع كل روابطك
- اسم ونبذة قابلان للتعديل
- إضافة وحذف روابط

### ✅ التصميم
- **عربي أولاً (RTL)** مع دعم كامل للاتجاه
- مظهر ليلي ونهاري
- تصميم Google Play-like احترافي
- يحترم النوتش وحواف الشاشة
- انتقالات سلسة

### ✅ العمل بلا إنترنت
كل شيء يعمل محلياً:
- لا يحتاج سيرفراً
- البيانات محفوظة على جهازك عبر `localStorage`
- لا يجمع أي بيانات شخصية
- لا يطلب أي أذونات حساسة (فقط INTERNET للروابط)

## البنية التقنية

```
android-app/
├── AndroidManifest.xml            إعلان التطبيق (package, permissions, activity)
├── java/com/mdr/links/
│   └── MainActivity.java          Activity الرئيسية (WebView + زر رجوع + نوتش)
├── res/
│   ├── values/                    strings, colors, styles
│   └── mipmap-{m,h,x,xx,xxx}dpi/  الأيقونة بـ 5 كثافات (48→192px)
├── assets/
│   ├── index.html                 واجهة التطبيق (RTL كاملة)
│   └── js/
│       ├── local-engine.js        محرك API محلي (50+ نقطة نهاية)
│       └── qrcode.browser.js      مكتبة QR (qrcode@1.5 حزمة متصفح)
└── build/                         مخرجات البناء
```

### المحرك المحلي (`local-engine.js`)

يحاكي `/api/v1/*` کاملاً ويخزّن في `localStorage`:

| المجموعة | النقاط |
|---|---|
| المصادقة | register, login, me, logout, prefs |
| الروابط | create, list, check-alias, get, patch, delete, bulk, analytics |
| QR | types, render, verify, create, list, get, delete |
| التحليلات | overview, realtime |
| الصفحات | create, list, public/{slug}, patch, delete |
| النطاقات | list, create, verify |
| المفاتيح | list, create, delete |
| الويب هوك | list, create, delete |
| الإدارة | stats, users, links, reports, audit |
| التصدير | CSV |

**اعتراض fetch:** المحرك يعترض `window.fetch` ويوجّه أي طلب `/api/v1/*` إلى نفسه — فلا تحتاج تعديل أي سطر في واجهتك الأصلية.

## إعادة بناء APK

```bash
export ANDROID_HOME=/home/user/android-sdk
export PATH=$PATH:$ANDROID_HOME/build-tools/34.0.0

cd mdr-links/android-app

# 1) تصريف Java
javac -encoding UTF-8 \
  -classpath "$ANDROID_HOME/platforms/android-34/android.jar" \
  -d build/classes java/com/mdr/links/MainActivity.java

# 2) dex
$ANDROID_HOME/build-tools/34.0.0/d8 --release --min-api 23 \
  --output build/dex $(find build/classes -name "*.class") \
  --lib "$ANDROID_HOME/platforms/android-34/android.jar"

# 3) موارد
$ANDROID_HOME/build-tools/34.0.0/aapt2 compile --dir res -o build/res.zip

# 4) ربط + أصول
$ANDROID_HOME/build-tools/34.0.0/aapt2 link \
  -o build/apk/app.unsigned.apk \
  -I "$ANDROID_HOME/platforms/android-34/android.jar" \
  --manifest AndroidManifest.xml -A assets build/res.zip

# 5) إضافة dex
cd build/apk && cp ../../build/dex/classes.dex . && zip -q app.unsigned.apk classes.dex && cd ../..

# 6) محاذاة
zipalign -f -p 4 build/apk/app.unsigned.apk build/apk/app.aligned.apk

# 7) توقيع
apksigner sign --ks debug.keystore --ks-pass pass:android --key-pass pass:android \
  --ks-key-alias androiddebugkey \
  --out build/apk/MDR-Links-1.0.0.apk build/apk/app.aligned.apk

# 8) تحقق
apksigner verify build/apk/MDR-Links-1.0.0.apk
```

## ما تم اختباره

| الاختبار | النتيجة |
|---|---|
| تصريف Java + dex | ✅ بلا أخطاء |
| aapt2 link + zipalign | ✅ |
| apksigner (v1+v2+v3) | ✅ Verifies |
| `aapt dump badging` | ✅ package صحيح، activity قابلة للتشغيل |
| الواجهة في متصفح 390×844 | ✅ صفر أخطاء JS |
| اختصار رابط | ✅ `md.rl/g8tpwoji` |
| اختصار باسم مخصص | ✅ `md.rl/mytest` |
| رمز QR قابل للمسح | ✅ SVG صحيح |
| تخصيص الألوان | ✅ |
| تحميل SVG | ✅ |
| التحليلات والرسم | ✅ |
| صفحة Bio + حفظ | ✅ |
| المظهر ليلي/نهاري | ✅ |
| استمرارية البيانات بعد إعادة التشغيل | ✅ |
| تحميل APK من GitHub | ✅ SHA-256 مطابق |

## التطوير المستقبلي

- [ ] توقيع release للنشر على Google Play
- [ ] مزامنة سحابية اختيارية مع سيرفر MDR Links
- [ ] تصدير/استيراد نسخة احتياطية (JSON)
- [ ] مسح رموز QR بالكاميرا (jsQR مضمّن)
- [ ] إشعارات محلية لتذكير الروابط القديمة
