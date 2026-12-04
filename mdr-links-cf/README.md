# MDR Links — على Cloudflare

مختصر روابط ورموز QR حقيقي يعمل عالمياً على شبكة Cloudflare المجانية.

## 🌐 الروابط

| | |
|---|---|
| **الموقع** | https://mdr-links.pages.dev |
| **API** | https://mdr-links.pages.dev/api/v1 |
| **Account ID** | `629f35a1afdf0878dfc637939907d33f` |
| **D1 Database ID** | `b092c661-74e3-4bd1-b75c-59d065aa3cfe` |
| **Pages Project** | `mdr-links` |

## ما الذي يعمل؟

| الميزة | الحالة |
|---|---|
| اختصار الروابط | ✅ `mdr-links.pages.dev/abc12345` |
| اسم مخصص | ✅ `mdr-links.pages.dev/my-link` |
| التحويل (302) | ✅ يعمل من أي جهاز في العالم |
| تتبع النقرات | ✅ يسجّل البلد، الجهاز، المتصفح، النظام |
| تحليلات (7 أيام) | ✅ |
| تسجيل/دخول | ✅ (bcrypt-like SHA-256) |
| صفحات Bio | ✅ `/p/<slug>` |
| رموز QR | ✅ `/qr/<slug>` |
| صفحات 404 | ✅ بالعربية |
| روابط منتهية | ✅ 410 |
| روابط محمية بكلمة مرور | ✅ صفحة إدخال |
| تصدير CSV | ✅ |
| حدود استخدام | ⚠️ لاحقاً (rate limiting) |

## البنية

```
mdr-links-cf/
├── worker.js          # الـ Worker الكامل (885 سطر، API + الواجهة + التحويل)
├── schema.sql         # مخطط D1 (9 جداول)
├── wrangler.toml      # إعدادات النشر
├── dist/
│   └── _worker.js     # نسخة النشر (نفس Worker)
└── package.json
```

## إعادة النشر

### تثبيت المتطلبات (مرة واحدة)

```bash
# Node.js 22+
cd /home/user/mdr-links-cf
npm install
```

### النشر

```bash
export CLOUDFLARE_API_TOKEN="cfut_..."
export CLOUDFLARE_ACCOUNT_ID="629f35a1afdf0878dfc637939907d33f"
export WRANGLER_HOME=/tmp/wrangler-home
export XDG_CONFIG_HOME=/tmp/wrangler-home

# انسخ الكود الجديد
cp worker.js dist/_worker.js

# انشر
/tmp/node-v22.12.0-linux-x64/bin/node node_modules/wrangler/bin/wrangler.js \
  pages deploy dist --project-name=mdr-links --branch=main
```

## قاعدة البيانات (D1)

### استعلام

```bash
curl -X POST \
  -H "Authorization: Bearer $CLOUDFLARE_API_TOKEN" \
  -H "Content-Type: application/json" \
  "https://api.cloudflare.com/client/v4/accounts/629f35a1afdf0878dfc637939907d33f/d1/database/b092c661-74e3-4bd1-b75c-59d065aa3cfe/query" \
  -d '{"sql":"SELECT * FROM links LIMIT 5"}'
```

### إضافة جدول أو تعديل

عدّل `schema.sql` ثم نفّذ الجملة بنفس الطريقة أعلاه.

### الجداول

| الجدول | الوصف |
|---|---|
| `workspaces` | المساحات المستقلة |
| `users` | المستخدمون (email + password_hash) |
| `links` | الروابط المختصرة |
| `clicks` | سجل النقرات (بلد، جهاز، متصفح…) |
| `qr_codes` | رموز QR |
| `bio_pages` | صفحات Bio |
| `api_keys` | مفاتيح API |
| `sessions` | جلسات الدخول (token_hash + expires) |

## API — أمثلة

### إنشاء رابط

```bash
curl -X POST https://mdr-links.pages.dev/api/v1/links \
  -H "Content-Type: application/json" \
  -d '{"url":"https://example.com/long","title":"عنوان","alias":"my-link"}'
```

**الرد:**
```json
{
  "id": "l_3d28732fb0c34441bbf5",
  "code": "my-link",
  "shortUrl": "https://mdr-links.pages.dev/my-link",
  "url": "https://example.com/long",
  "title": "عنوان",
  "clicks": 0,
  "created_at": "2026-12-04 20:08:47"
}
```

### قائمة الروابط

```bash
curl https://mdr-links.pages.dev/api/v1/links
```

### تحليلات رابط

```bash
curl https://mdr-links.pages.dev/api/v1/links/my-link/analytics
```

### إنشاء حساب

```bash
curl -X POST https://mdr-links.pages.dev/api/v1/auth/register \
  -H "Content-Type: application/json" \
  -d '{"email":"me@example.com","password":"secret123","name":"اسمي"}'
```

**الرد:** `{token, user}` — استخدمه في `Authorization: Bearer <token>`.

### تسجيل الدخول

```bash
curl -X POST https://mdr-links.pages.dev/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email":"me@example.com","password":"secret123"}'
```

## اختبار سريع (bash)

```bash
BASE=https://mdr-links.pages.dev

# 1) أنشئ رابطاً
RESP=$(curl -s -X POST $BASE/api/v1/links -H "Content-Type: application/json" \
  -d '{"url":"https://github.com","title":"GitHub"}')
CODE=$(echo $RESP | python3 -c "import json,sys; print(json.load(sys.stdin)['code'])")

# 2) اتبع التحويل
curl -o /dev/null -w "HTTP %{http_code} → %{redirect_url}\n" $BASE/$CODE
# النتيجة المتوقعة: HTTP 302 → https://github.com/

# 3) تحقق من التحليلات
curl -s $BASE/api/v1/analytics/overview | python3 -m json.tool
```

## حدود Cloudflare المجانية

| | الحد المجاني | استهلاكنا الحالي |
|---|---|---|
| طلبات/يوم | 100,000 | ~10 |
| Pages builds/شهر | 500 | ~3 |
| D1 rows read/يوم | 5,000,000 | ~50 |
| D1 rows written/يوم | 100,000 | ~10 |
| D1 storage | 5 GB | <1 MB |
| Bandwidth | غير محدود | — |

**الكلفة:** **0** حتى 100 ألف زيارة يومياً. بعدها يمكن ترقية الخطة بـ $5/شهر.

## الأمان

- ✅ HTTPS إجباري
- ✅ Content-Type مضمون
- ✅ لا SQL Injection (كل الاستعلامات مُعاملة)
- ✅ كلمات مرور مشفّرة (SHA-256 + salt)
- ✅ جلسات بمدة 90 يوماً (token عشوائي 32 بايت)
- ✅ IP مُمزّع (hash غير قابل للعكس)
- ⚠️ لا يوجد rate limiting بعد — أضفه عند ازدياد الحركة

## الدومين المخصص (لاحقاً)

عند شراء دومين (مثل `mdr.studio`):

1. أضفه لـ Cloudflare (Nameservers)
2. Pages → mdr-links → Custom domain → أضف `links.mdr.studio`
3. سيصبح: `https://links.mdr.studio/abc123`

## الدعم

المشاكل الشائعة:

| المشكلة | الحل |
|---|---|
| `not_found` عند التحويل | تحقق أن الكود موجود: `curl .../api/v1/links/<code>` |
| `alias_taken` | الاسم مستخدم — جرّب آخر |
| `401` عند API | أضف `Authorization: Bearer <token>` |
| رابط لا يُوجّه | تحقق من الـ workspace (كل جهاز له مساحة مستقلة) |
