# 🎨 المزامنة الذكية في الخلفية — كيف تعمل

## النتيجة النهائية
- **يظهر أي ملف ترفعه في Drive في المتجر خلال 60 ثانية تلقائياً** (بدون أي تدخل منك).
- إذا رفعت ملف `.zip` يحتوي على APK → يُستخرج APK تلقائياً ويُنشر.
- إذا لم يكن للملف صورة → تُستخرج أيقونة من APK تلقائياً (من `assets/` أو `res/mipmap`).
- يُستخرج تلقائياً: **اسم التطبيق، الإصدار، الحزمة، التصنيف، الحجم، حد أندرويد الأدنى**.
- يُحدَّث `store-manifest.json` في GitHub Release.
- المتجر على `https://mdr-store.pages.dev` يعرض كل شيء بنفس-الأصل (لا CORS).

## المعمارية

```
   يرفع المستخدم ملف APK/ZIP
             ↓
    ┌──────────────────┐
    │ مجلد Drive العام │
    └────────┬─────────┘
             │ crawler (كل 60 ثانية)
             ↓
    ┌────────────────────────────────┐
    │  sync-smart.py v3 (ك خدمة)    │
    │  • فحص Drive (بدون مصادقة)     │
    │  • استخراج APK من ZIP           │
    │  • تحليل APK (aapt)             │
    │  • استخراج أيقونة (PWA أو mipmap│
    │  • رفع إلى GitHub Release       │
    │  • إعادة بناء store-manifest    │
    └────────┬───────────────────────┘
             ↓
   ┌─────────────────────────┐
   │ GitHub Release v1.0.0   │
   │  - APKs                 │
   │  - icons (*-icon.png)   │
   │  - store-manifest.json  │
   └────────┬────────────────┘
             ↓
   ┌─────────────────────────────────┐
   │ Cloudflare Pages (مدر-store.cf) │
   │  /icon/<name>     → بروكسي      │
   │  /store-manifest.json → حي       │
   │  /  (index.html)                │
   └─────────────────────────────────┘
```

## تشغيل خدمة المزامنة

```bash
cd /home/user/store-automation
GITHUB_TOKEN="ghp_..." \
SYNC_INTERVAL=60 \
nohup python3 sync-smart.py > /tmp/mdr-sync.log 2>&1 &
```

سيقوم بـ:
1. فحص مجلد Drive كل 60 ثانية.
2. رفع **أي APK جديد** إلى GitHub Release.
3. حلّل **كل APK مرة واحدة** واستخراج الأيقونة.
4. أعد بناء `store-manifest.json` عند أي تغيير.

## استخراج الأيقونة — كيف يعمل

| الحالة | الأسلوب | نجاح |
|---|---|---|
| التطبيق PWA/Capacitor | `assets/public/icons/icon-512.png` | 7/8 |
| التطبيقات الأصلية | `aapt dump badging` → `mipmap-xxxhdpi/ic_launcher` | 1/8 |
| Adaptive Icon (XML) | `aapt dump xmltree` → resolve → mipmap | يدعم |

## التصنيف التلقائي

يستنتج التصنيف من الاسم + حزمة APK:

| كلمات مفتاحية | التصنيف |
|---|---|
| war, حرب, game, لعبة | العاب |
| cashier, كاشير, مبيعات, مطعم | أعمال وكاشير |
| med, دواء, صحة, إسعاف | صحة وإسعاف |
| excel, إكسل, تعليم, school | تعليم وإنتاجية |
| note, دفتر, task, مطبخي | منزل ومطبخ |
| links, shortener, qr | تطبيقات وأدوات |

## الملفات

- `apk-analyzer.py` — محلل APK + مستخرج أيقونات
- `sync-smart.py` — المزامنة مع Drive + GitHub
- `apk-analyzer.py` — الملف نفسه
- `test-store-live.py` — اختبار Playwright للمتجر

## حدود الأمان

- ❌ لا يحذف أي ملف عند فشل الاتصال (يرفض المزامنة بدلاً من ذلك).
- ✅ يحتفظ بحالة `apk_info` (تحليل سابق) في `mdr-store-sync-state-v3.json` لتجنب إعادة التحميل.
- ✅ كل ملف APK يُحمَّل مرة واحدة فقط.
- ✅ `--once` للتشغيل الفردي، أو خدمة مستمرة.
