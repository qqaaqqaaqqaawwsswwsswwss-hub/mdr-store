import { onRequest } from './_sync-core.js';

/**
 * Worker موحّد للمتجر — يدعم:
 *  /icon/<name>          → proxy لأيقونات GitHub (CORS-free)
 *  /store-manifest.json  → manifest حي
 *  /api/sync             → تشغيل مزامنة كاملة الآن
 *  /api/sync-status      → فحص
 */
export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);

    if (url.pathname.startsWith('/api/sync')) {
      return onRequest({ request, env, next: () => env.ASSETS.fetch(request) });
    }

    if (url.pathname.startsWith('/icon/')) {
      let assetName = url.pathname.slice(6);
      // 1) ابحث في الأصول المحلية أولاً (موثوقة 100% — لا تعتمد على GitHub CDN)
      // مفتاح: /icon/mdr-links.png → icons/mdr-links.png
      // دعم الصيغة القديمة: /icon/MDR-Links-1.1.0--1VC5rPn7-icon.png → icons/mdr-links.png
      let slug = assetName.replace(/-icon\.(png|webp)$/i, '').replace(/\.(png|webp)$/i, '');
      // حوّل الاسم القديم (prefix--id) إلى slug مبسّط
      const legacyMatch = slug.match(/^([A-Za-z0-9\u0600-\u06FF-]+?)(?:-\d+\.\d+.*)?--[A-Za-z0-9]{6,}$/);
      if (legacyMatch) slug = legacyMatch[1].toLowerCase();
      // جرّب المحلي
      for (const candidate of [`icons/${slug}.png`, `icons/${slug}.webp`]) {
        try {
          const local = await env.ASSETS.fetch(new Request(new URL('/' + candidate, url), request));
          if (local.ok) {
            const h = new Headers(local.headers);
            h.set('Cache-Control', 'public, max-age=604800, immutable');
            h.set('Access-Control-Allow-Origin', '*');
            if (!/^image\//i.test(h.get('Content-Type') || '')) h.set('Content-Type', 'image/png');
            return new Response(local.body, { status: 200, headers: h });
          }
        } catch (_) {}
      }
      // 2) fallback: جلب مباشر من Git repo raw (دائم، لا يُحذف)
      const raw = `https://raw.githubusercontent.com/qqaaqqaaqqaawwsswwsswwss-hub/mdr-store/main/icons/${slug}.png`;
      try {
        const r = await fetch(raw, { cf: { cacheTtlByStatus: { '200-299': 604800, '404-599': 0 } } });
        if (r.ok) {
          return new Response(r.body, {
            status: 200,
            headers: { 'Content-Type': 'image/png', 'Cache-Control': 'public, max-age=604800, immutable', 'Access-Control-Allow-Origin': '*' },
          });
        }
      } catch (_) {}
      // 3) fallback: Release asset
      const gh = `https://github.com/qqaaqqaaqqaawwsswwsswwss-hub/mdr-store/releases/download/v1.0.0/${assetName}`;
      const r3 = await fetch(gh, { redirect: 'follow', cf: { cacheTtlByStatus: { '200-299': 604800, '404-599': 0 } } });
      if (!r3.ok) return new Response('Icon not found', { status: 404, headers: { 'Cache-Control': 'no-store' } });
      return new Response(r3.body, {
        status: 200,
        headers: { 'Content-Type': 'image/png', 'Cache-Control': 'public, max-age=604800, immutable', 'Access-Control-Allow-Origin': '*' },
      });
    }

    if (url.pathname === '/store-manifest.json' || url.pathname === '/api/manifest') {
      try {
        // بلا أي كاش — query فريد + cacheEverything: false
        const gh = 'https://github.com/qqaaqqaaqqaawwsswwsswwss-hub/mdr-store/releases/download/v1.0.0/store-manifest.json?t=' + Date.now();
        const r = await fetch(gh, { redirect: 'follow', cf: { cacheEverything: false } });
        if (r.ok) {
          return new Response(r.body, {
            status: 200,
            headers: {
              'Content-Type': 'application/json; charset=utf-8',
              'Access-Control-Allow-Origin': '*',
              'Cache-Control': 'no-store, no-cache, must-revalidate, max-age=0',
              'Pragma': 'no-cache',
            },
          });
        }
      } catch (_) {}
    }

    return env.ASSETS.fetch(request);
  },
};
