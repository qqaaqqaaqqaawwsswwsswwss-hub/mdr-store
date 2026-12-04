# متجر تطبيقات MDR — موقع التحميل المباشر (مرتبط بـ Google Drive + GitHub Releases)

تم ربط موقع متجر تطبيقات MDR بمستودع GitHub العام:
**https://github.com/qqaaqqaaqqaawwsswwsswwss-hub/mdr-store**
والإصدار الرسمي (Release):
**https://github.com/qqaaqqaaqqaawwsswwsswwss-hub/mdr-store/releases/tag/v1.0.0**

---

## كيف يعمل الترابط التلقائي الآن؟

1. **تحميل مباشر فوري بدون تحذير Google Drive**:
   - جميع ملفات الـ APK السبعة مرفوعة على GitHub Releases بروابط تحميل مباشر تنتهي بـ `.../releases/download/v1.0.0/...apk`.
   - عند ضغط الزائر على **«تحميل مباشر»** في الموقع، يبدأ تنزيل ملف الـ APK فوراً على هاتفه بدون صفحة «تعذّر فحص هذا الملف بحثاً عن فيروسات».

2. **حذف أو تحويل ملف إلى «خاص» = اختفاء فوري من الموقع**:
   - الموقع يتحقق لحظياً وبشكل مباشر من صلاحية المشاركة العامة لكل ملف في Google Drive عند فتح الصفحة وكل 30 ثانية.
   - إذا حذفت أي ملف (أو نقلته لسلة المهملات) أو حوّلت مشاركته من «أي شخص لديه الرابط» إلى **«حصري / خاص» (Restricted)**، يختفي من الموقع **فوراً** دون أي تأخير!

3. **رفع أي ملف جديد على Google Drive = يتحول تلقائياً إلى GitHub ثم إلى الموقع**:
   - أي صورة ترفعها في المجلد العام تظهر تلقائياً في معرض الصور (أو كأيقونة للتطبيق إذا سمّيتها بنفس اسم التطبيق).
   - أي ملف `.apk` (أو ملف قابل للتحميل) ترفعه في المجلد العام يظهر تلقائياً في الموقع، وبمجرد تفعيل المشغّل التلقائي (أدناه) يُسحب تلقائياً إلى GitHub Release ويأخذ رابط تحميل مباشر من GitHub، وإذا حُذف أو صار خاصاً يُحذف من GitHub Release أيضاً!

---

## تفعيل نقل الملفات المستقبلية تلقائياً من Drive إلى GitHub Release (خطوة لمرة واحدة فقط)

بسبب سياسة أمان Google التي تمنع التطبيقات الخارجية من تعديل مشاريع Apps Script مباشرة بدون نسخ يدوي، لتفعيل السحب التلقائي لأي ملف مستقبلي على مدار الساعة:

1. افتح مشروعك في [script.google.com](https://script.google.com).
2. الصق محتوى ملف **`Code.gs.txt`** الموجود في هذا المجلد (أو مستند **«الصق هذا في Code.gs»**) مكان الكود القديم واحفظ (`Ctrl+S`).
3. من القائمة اليسرى في Apps Script اضغط ⚙️ **إعدادات المشروع (Project Settings)** ← انزل إلى **خصائص النص البرمجي (Script Properties)** ← اضغط **إضافة خاصية (Add script property)**:
   - **Property**: `GITHUB_TOKEN`
   - **Value**: ضع رمز GitHub Token الخاص بك ثم اضغط **Save**.
4. ارجع إلى محرر الكود، ومن القائمة العلوية اختر الدالة **`installAutoSync`** واضغط **تشغيل (Run)** ووافق على الصلاحيات.
5. اضغط **Deploy** ← **Manage deployments** ← أيقونة القلم ✏️ ← اختر **New version** ← **Deploy**.

*(ملاحظة: صفحة الموقع `index.html.txt` محدّثة وتعمل الآن بالفعل على موقعك الحالي بدون انتظار هذه الخطوة، وهذه الخطوة فقط لكي يقوم Google برفع ملفات الـ APK المستقبلية تلقائياً إلى GitHub كل دقيقة).*

---

## روابط التحميل المباشر للتطبيقات السبعة على GitHub Releases

1. **دفتر البيت 1.0.0**:
   `https://github.com/qqaaqqaaqqaawwsswwsswwss-hub/mdr-store/releases/download/v1.0.0/dftr-albyt-1.0.0--1jjKp5Ia.apk`
2. **دليل الإسعاف 1.0.0**:
   `https://github.com/qqaaqqaaqqaawwsswwsswwss-hub/mdr-store/releases/download/v1.0.0/dlyl-alisaaf-1.0.0--1qco3dRM.apk`
3. **مفكرة الأدوية 1.0.0**:
   `https://github.com/qqaaqqaaqqaawwsswwsswwss-hub/mdr-store/releases/download/v1.0.0/mfkra-aladwya-1.0.0--1kDNFq6U.apk`
4. **كاشير مطاعم 1.2**:
   `https://github.com/qqaaqqaaqqaawwsswwsswwss-hub/mdr-store/releases/download/v1.0.0/kashyr-mtaam-1.2--1YqVtHnC.apk`
5. **كاشير سوبرماركت 1.2**:
   `https://github.com/qqaaqqaaqqaawwsswwsswwss-hub/mdr-store/releases/download/v1.0.0/kashyr-swbrmarkt-1.2--1h95gSeg.apk`
6. **مطبخي 1.2**:
   `https://github.com/qqaaqqaaqqaawwsswwsswwss-hub/mdr-store/releases/download/v1.0.0/mtbkhy-1.2--1jqUlirK.apk`
7. **إكسل بالعربي 1.2**:
   `https://github.com/qqaaqqaaqqaawwsswwsswwss-hub/mdr-store/releases/download/v1.0.0/iksl-balarby-1.2--1C3EzqXi.apk`
