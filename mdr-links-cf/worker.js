/* ═══════════════════════════════════════════════════════════
   MDR Links — Cloudflare Worker
   مختصر روابط + رموز QR — يعمل عالمياً على شبكة Cloudflare
   D1 (SQLite) + Workers KV-less design + Web Crypto
   ═══════════════════════════════════════════════════════════ */

const CORS = {
  'Access-Control-Allow-Origin': '*',
  'Access-Control-Allow-Methods': 'GET,POST,PATCH,DELETE,OPTIONS',
  'Access-Control-Allow-Headers': 'Content-Type,Authorization,X-MDR-Device',
};

/* ────────────── أدوات مساعدة ────────────── */
const json = (data, status = 200) =>
  new Response(JSON.stringify(data), {
    status,
    headers: { 'content-type': 'application/json; charset=utf-8', ...CORS },
  });

const err = (code, message, status = 400, extra) =>
  json({ error: code, message, ...(extra || {}) }, status);

const uid = (p) => p + crypto.randomUUID().replace(/-/g, '').slice(0, 20);
const rid = () => Math.random().toString(36).slice(2, 10);

async function hash(s) {
  const buf = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(s));
  return [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, '0')).join('');
}

function base64url(bytes) {
  return btoa(String.fromCharCode(...bytes)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

/* ────────────── هوية الزائر ────────────── */
function deviceId(req) {
  return req.headers.get('X-MDR-Device') || 'anon';
}

function parseUA(ua) {
  ua = ua || '';
  const device = /Mobile|Android|iPhone/i.test(ua) ? 'mobile' : /Tablet|iPad/i.test(ua) ? 'tablet' : 'desktop';
  const browser = /Edg\//.test(ua) ? 'Edge'
    : /Chrome\//.test(ua) ? 'Chrome'
    : /Safari\//.test(ua) && !/Chrome/.test(ua) ? 'Safari'
    : /Firefox\//.test(ua) ? 'Firefox'
    : 'other';
  const os = /Android/.test(ua) ? 'Android'
    : /iPhone|iPad|iOS/.test(ua) ? 'iOS'
    : /Windows/.test(ua) ? 'Windows'
    : /Mac OS/.test(ua) ? 'macOS'
    : /Linux/.test(ua) ? 'Linux'
    : 'other';
  return { device, browser, os };
}

/* ────────────── جلسات المستخدم ────────────── */
async function currentUser(req, env) {
  const auth = req.headers.get('Authorization') || '';
  if (auth.startsWith('Bearer ')) {
    const token = auth.slice(7);
    const th = await hash(token);
    const row = await env.DB.prepare(
      `SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id
       WHERE s.token_hash = ? AND s.expires_at > datetime('now')`
    ).bind(th).first();
    if (row) return row;
  }
  return null;
}

/* ═══════════════════════════════════════════════════════════
   الموزّع الرئيسي
   ═══════════════════════════════════════════════════════════ */
export default {
  async fetch(req, env) {
    const url = new URL(req.url);
    const path = url.pathname;
    const method = req.method;

    if (method === 'OPTIONS') return new Response(null, { headers: CORS });

    try {
      /* ────── API ────── */
      if (path.startsWith('/api/v1')) {
        return await api(req, env, url, path.slice(7), method);
      }

      /* ────── تحويل الرابط المختصر ────── */
      if (path !== '/' && !path.startsWith('/p/') && !path.startsWith('/qr/')) {
        const code = path.slice(1);
        if (/^[A-Za-z0-9_-]{2,64}$/.test(code)) {
          return await redirectShort(env, code, req);
        }
      }

      /* ────── صفحة Bio ────── */
      if (path.startsWith('/p/')) {
        return await bioPage(env, path.slice(3), req);
      }

      /* ────── QR ────── */
      if (path.startsWith('/qr/')) {
        return await qrPage(env, path.slice(4), req);
      }

      /* ────── الواجهة ────── */
      return await renderApp(env, req);
    } catch (e) {
      console.error('FATAL', e);
      return err('server_error', String(e.message || e), 500);
    }
  },
};

/* ═══════════════════════════════════════════════════════════
   API
   ═══════════════════════════════════════════════════════════ */
async function api(req, env, url, p, method) {
  const user = await currentUser(req, env);
  const ws = user ? user.workspace_id : 'public';
  const dev = deviceId(req);

  /* ─── التمهيد / الحالة ─── */
  if (method === 'GET' && p === '/bootstrap') {
    return json({ ok: true, user: user ? { id: user.id, email: user.email, name: user.name, plan: user.plan, role: user.role } : null });
  }

  /* ─── تسجيل الدخول ─── */
  if (method === 'POST' && p === '/auth/register') {
    const b = await req.json();
    if (!b.email || !b.password) return err('invalid_input', 'البريد وكلمة المرور مطلوبان');
    if (b.password.length < 6) return err('weak_password', 'كلمة المرور 6 أحرف على الأقل');
    const exists = await env.DB.prepare('SELECT id FROM users WHERE email = ?').bind(b.email.toLowerCase()).first();
    if (exists) return err('email_taken', 'البريد مسجّل مسبقاً');
    const wid = uid('ws_'), uid_ = uid('u_');
    await env.DB.prepare('INSERT INTO workspaces (id, name) VALUES (?, ?)').bind(wid, b.name || 'مساحتي').run();
    const ph = await hash(b.password + '::mdr');
    await env.DB.prepare(
      'INSERT INTO users (id, workspace_id, email, password_hash, name, role) VALUES (?,?,?,?,?,?)'
    ).bind(uid_, wid, b.email.toLowerCase(), ph, b.name || '', 'user').run();
    const token = await createSession(env, uid_);
    return json({ token, user: { id: uid_, email: b.email, name: b.name || '', plan: 'free', role: 'user' } });
  }

  if (method === 'POST' && p === '/auth/login') {
    const b = await req.json();
    const ph = await hash((b.password || '') + '::mdr');
    const u = await env.DB.prepare('SELECT * FROM users WHERE email = ? AND password_hash = ?')
      .bind((b.email || '').toLowerCase(), ph).first();
    if (!u) return err('invalid_credentials', 'البريد أو كلمة المرور غير صحيحة', 401);
    const token = await createSession(env, u.id);
    return json({ token, user: { id: u.id, email: u.email, name: u.name, plan: u.plan, role: u.role } });
  }

  if (method === 'GET' && p === '/auth/me') {
    if (!user) return err('unauthorized', 'يلزم تسجيل الدخول', 401);
    return json({ id: user.id, email: user.email, name: user.name, plan: user.plan, role: user.role });
  }

  if (method === 'POST' && p === '/auth/logout') {
    const auth = req.headers.get('Authorization') || '';
    if (auth.startsWith('Bearer ')) {
      const th = await hash(auth.slice(7));
      await env.DB.prepare('DELETE FROM sessions WHERE token_hash = ?').bind(th).run();
    }
    return json({ ok: true });
  }

  /* ─── الروابط ─── */
  if (method === 'POST' && p === '/links') {
    const b = await req.json();
    const longUrl = b.url || b.longUrl;
    if (!longUrl) return err('invalid_url', 'الرابط مطلوب');
    if (!/^https?:\/\//i.test(longUrl)) return err('invalid_url', 'الرابط يجب أن يبدأ بـ http:// أو https://');

    let code = (b.alias || b.customAlias || '').trim();
    if (code) {
      if (!/^[A-Za-z0-9_-]{2,64}$/.test(code)) return err('invalid_alias', 'الاسم المخصص غير صالح (2-64 حرفاً)');
      const dup = await env.DB.prepare('SELECT id FROM links WHERE code = ?').bind(code).first();
      if (dup) return err('alias_taken', 'هذا الاسم مستخدم');
    } else {
      for (let i = 0; i < 5; i++) {
        code = rid();
        const dup = await env.DB.prepare('SELECT id FROM links WHERE code = ?').bind(code).first();
        if (!dup) break;
      }
    }

    const id = uid('l_');
    const pw = b.password ? await hash(b.password + '::link') : null;
    await env.DB.prepare(
      `INSERT INTO links (id, workspace_id, user_id, code, url, title, tags, password_hash,
        expires_at, max_clicks, one_time, redirect_type, meta)
       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)`
    ).bind(
      id, ws, user ? user.id : null, code, longUrl,
      b.title || '', b.tags || '', pw,
      b.expiresAt || null, b.maxClicks || null, b.oneTime ? 1 : 0,
      b.redirectType || 'direct', '{}'
    ).run();

    const link = await env.DB.prepare('SELECT * FROM links WHERE id = ?').bind(id).first();
    return json(shape(link, url.origin));
  }

  if (method === 'GET' && p === '/links') {
    const q = url.searchParams.get('q') || '';
    const status = url.searchParams.get('status') || '';
    let sql = 'SELECT * FROM links WHERE workspace_id = ?';
    const args = [ws];
    if (q) { sql += ' AND (title LIKE ? OR url LIKE ? OR code LIKE ?)'; args.push(`%${q}%`, `%${q}%`, `%${q}%`); }
    if (status) { sql += ' AND status = ?'; args.push(status); }
    sql += ' ORDER BY created_at DESC LIMIT 500';
    const { results } = await env.DB.prepare(sql).bind(...args).all();
    return json({ links: (results || []).map((l) => shape(l, url.origin)), total: (results || []).length });
  }

  if (method === 'GET' && p === '/links/check-alias') {
    const alias = url.searchParams.get('alias') || url.searchParams.get('code') || '';
    if (!/^[A-Za-z0-9_-]{2,64}$/.test(alias)) return json({ available: false, reason: 'invalid' });
    const dup = await env.DB.prepare('SELECT id FROM links WHERE code = ?').bind(alias).first();
    return json({ available: !dup });
  }

  // /links/:id/analytics
  const anaM = p.match(/^\/links\/([^/]+)\/analytics$/);
  if (method === 'GET' && anaM) {
    const link = await env.DB.prepare('SELECT * FROM links WHERE id = ? OR code = ?')
      .bind(anaM[1], anaM[1]).first();
    if (!link) return err('not_found', 'الرابط غير موجود', 404);
    const byDayR = await env.DB.prepare(
      `SELECT substr(ts,1,10) d, COUNT(*) c FROM clicks WHERE link_id = ? GROUP BY d ORDER BY d`
    ).bind(link.id).all();
    const byDevR = await env.DB.prepare(
      `SELECT device, COUNT(*) c FROM clicks WHERE link_id = ? GROUP BY device`
    ).bind(link.id).all();
    const byCountryR = await env.DB.prepare(
      `SELECT country, COUNT(*) c FROM clicks WHERE link_id = ? AND country != '' GROUP BY country ORDER BY c DESC LIMIT 10`
    ).bind(link.id).all();
    return json({
      link: shape(link, url.origin),
      total: link.clicks, unique: link.unique_clicks,
      byDay: byDayR.results || [], days: byDayR.results || [],
      byDevice: (byDevR.results || []).map((r) => ({ device: r.device, clicks: r.c })),
      byCountry: (byCountryR.results || []).map((r) => ({ country: r.country, clicks: r.c })),
    });
  }

  const linkM = p.match(/^\/links\/([^/]+)$/);
  if (linkM) {
    const link = await env.DB.prepare('SELECT * FROM links WHERE id = ? OR code = ?')
      .bind(linkM[1], linkM[1]).first();
    if (!link) return err('not_found', 'الرابط غير موجود', 404);
    if (method === 'GET') return json(shape(link, url.origin));
    if (method === 'PATCH') {
      const b = await req.json();
      const fields = [];
      const vals = [];
      if (b.title !== undefined) { fields.push('title = ?'); vals.push(b.title); }
      if (b.url !== undefined) { fields.push('url = ?'); vals.push(b.url); }
      if (b.tags !== undefined) { fields.push('tags = ?'); vals.push(b.tags); }
      if (b.status !== undefined) { fields.push('status = ?'); vals.push(b.status); }
      if (fields.length) {
        vals.push(link.id);
        await env.DB.prepare(`UPDATE links SET ${fields.join(', ')} WHERE id = ?`).bind(...vals).run();
      }
      const up = await env.DB.prepare('SELECT * FROM links WHERE id = ?').bind(link.id).first();
      return json(shape(up, url.origin));
    }
    if (method === 'DELETE') {
      await env.DB.prepare('DELETE FROM clicks WHERE link_id = ?').bind(link.id).run();
      await env.DB.prepare('DELETE FROM links WHERE id = ?').bind(link.id).run();
      return json({ deleted: true, id: link.id });
    }
  }

  /* ─── التحليلات ─── */
  if (method === 'GET' && p === '/analytics/overview') {
    const tot = await env.DB.prepare(
      `SELECT COUNT(*) n, COALESCE(SUM(clicks),0) c, COALESCE(SUM(unique_clicks),0) u FROM links WHERE workspace_id = ?`
    ).bind(ws).first();
    const qrN = await env.DB.prepare('SELECT COUNT(*) n FROM qr_codes WHERE workspace_id = ?').bind(ws).first();
    const days = [];
    for (let i = 6; i >= 0; i--) {
      const d = new Date(Date.now() - i * 864e5).toISOString().slice(0, 10);
      const row = await env.DB.prepare(
        `SELECT COUNT(*) c FROM clicks c JOIN links l ON l.id = c.link_id
         WHERE l.workspace_id = ? AND substr(c.ts,1,10) = ?`
      ).bind(ws, d).first();
      days.push({ date: d, clicks: row ? row.c : 0 });
    }
    const top = await env.DB.prepare(
      `SELECT * FROM links WHERE workspace_id = ? ORDER BY clicks DESC LIMIT 5`
    ).bind(ws).all();
    return json({
      totalLinks: tot.n, totalClicks: tot.c, uniqueClicks: tot.u,
      qrCodes: qrN.n, series: days,
      topLinks: (top.results || []).map((l) => shape(l, url.origin)),
    });
  }

  if (method === 'GET' && p === '/analytics/realtime') {
    const r = await env.DB.prepare(
      `SELECT COUNT(*) n FROM clicks c JOIN links l ON l.id = c.link_id
       WHERE l.workspace_id = ? AND c.ts > datetime('now','-30 minutes')`
    ).bind(ws).first();
    return json({ activeVisitors: r.n, last30min: r.n });
  }

  /* ─── QR ─── */
  if (method === 'GET' && p === '/qr/types') {
    return json({ types: [
      { id: 'url', name: 'رابط', icon: '🔗' }, { id: 'text', name: 'نص', icon: '📝' },
      { id: 'email', name: 'بريد', icon: '✉️' }, { id: 'phone', name: 'هاتف', icon: '📞' },
      { id: 'sms', name: 'SMS', icon: '💬' }, { id: 'whatsapp', name: 'واتساب', icon: '🟢' },
      { id: 'wifi', name: 'واي فاي', icon: '📶' }, { id: 'vcard', name: 'بطاقة', icon: '👤' },
      { id: 'geo', name: 'موقع', icon: '📍' }, { id: 'event', name: 'حدث', icon: '📅' },
    ]});
  }

  if (method === 'POST' && p === '/qr') {
    const b = await req.json();
    if (!b.content && !b.text) return err('invalid_input', 'المحتوى مطلوب');
    const id = uid('qr_');
    const slug = rid();
    await env.DB.prepare(
      'INSERT INTO qr_codes (id, workspace_id, slug, type, content, title, style) VALUES (?,?,?,?,?,?,?)'
    ).bind(id, ws, slug, b.type || 'url', b.content || b.text, b.title || '', JSON.stringify(b.style || {})).run();
    const q = await env.DB.prepare('SELECT * FROM qr_codes WHERE id = ?').bind(id).first();
    return json({ ...q, url: `${url.origin}/qr/${slug}`, shortUrl: `${url.origin}/qr/${slug}` });
  }

  if (method === 'GET' && p === '/qr') {
    const { results } = await env.DB.prepare('SELECT * FROM qr_codes WHERE workspace_id = ? ORDER BY created_at DESC')
      .bind(ws).all();
    return json({ qr: (results || []).map((q) => ({ ...q, url: `${url.origin}/qr/${q.slug}` })) });
  }

  const qrM = p.match(/^\/qr\/([^/]+)$/);
  if (qrM) {
    const q = await env.DB.prepare('SELECT * FROM qr_codes WHERE id = ? OR slug = ?')
      .bind(qrM[1], qrM[1]).first();
    if (!q) return err('not_found', 'الرمز غير موجود', 404);
    if (method === 'GET') return json(q);
    if (method === 'DELETE') {
      await env.DB.prepare('DELETE FROM qr_codes WHERE id = ?').bind(q.id).run();
      return json({ deleted: true });
    }
  }

  /* ─── Bio ─── */
  if (method === 'POST' && p === '/pages') {
    const b = await req.json();
    const slug = (b.slug || '').toLowerCase().trim();
    if (!/^[a-z0-9_-]{2,40}$/.test(slug)) return err('invalid_slug', 'الرابط المختصر غير صالح');
    const dup = await env.DB.prepare('SELECT id FROM bio_pages WHERE slug = ?').bind(slug).first();
    if (dup) return err('slug_taken', 'هذا الرابط مستخدم');
    const id = uid('p_');
    await env.DB.prepare(
      'INSERT INTO bio_pages (id, workspace_id, slug, title, bio, theme, links_json) VALUES (?,?,?,?,?,?,?)'
    ).bind(id, ws, slug, b.title || '', b.bio || '', b.theme || 'aurora', JSON.stringify(b.links || [])).run();
    const pg = await env.DB.prepare('SELECT * FROM bio_pages WHERE id = ?').bind(id).first();
    return json({ ...pg, url: `${url.origin}/p/${slug}` });
  }

  if (method === 'GET' && p === '/pages') {
    const { results } = await env.DB.prepare('SELECT * FROM bio_pages WHERE workspace_id = ?').bind(ws).all();
    return json({ pages: (results || []).map((pg) => ({ ...pg, url: `${url.origin}/p/${pg.slug}` })) });
  }

  const pubM = p.match(/^\/pages\/public\/([^/]+)$/);
  if (method === 'GET' && pubM) {
    const pg = await env.DB.prepare('SELECT * FROM bio_pages WHERE slug = ? AND published = 1')
      .bind(pubM[1]).first();
    if (!pg) return err('not_found', 'الصفحة غير موجودة', 404);
    return json(pg);
  }

  const pgM = p.match(/^\/pages\/([^/]+)$/);
  if (pgM) {
    const pg = await env.DB.prepare('SELECT * FROM bio_pages WHERE id = ? OR slug = ?')
      .bind(pgM[1], pgM[1]).first();
    if (!pg) return err('not_found', 'الصفحة غير موجودة', 404);
    if (method === 'PATCH') {
      const b = await req.json();
      const f = [], v = [];
      if (b.title !== undefined) { f.push('title = ?'); v.push(b.title); }
      if (b.bio !== undefined) { f.push('bio = ?'); v.push(b.bio); }
      if (b.theme !== undefined) { f.push('theme = ?'); v.push(b.theme); }
      if (b.links !== undefined) { f.push('links_json = ?'); v.push(JSON.stringify(b.links)); }
      if (f.length) { v.push(pg.id); await env.DB.prepare(`UPDATE bio_pages SET ${f.join(', ')} WHERE id = ?`).bind(...v).run(); }
      const up = await env.DB.prepare('SELECT * FROM bio_pages WHERE id = ?').bind(pg.id).first();
      return json(up);
    }
    if (method === 'DELETE') {
      await env.DB.prepare('DELETE FROM bio_pages WHERE id = ?').bind(pg.id).run();
      return json({ deleted: true });
    }
  }

  /* ─── تصدير ─── */
  if (method === 'GET' && p === '/export/links') {
    const { results } = await env.DB.prepare('SELECT * FROM links WHERE workspace_id = ?').bind(ws).all();
    const rows = (results || []).map((l) => `${l.code},"${l.url.replace(/"/g, '""')}","${l.title.replace(/"/g, '""')}",${l.clicks},${l.created_at}`);
    return json({ csv: 'code,url,title,clicks,created_at\n' + rows.join('\n'), filename: 'mdr-links.csv' });
  }

  /* ─── إحصاء نقر ─── */
  if (method === 'POST' && p === '/hit') {
    const b = await req.json();
    const link = await env.DB.prepare('SELECT * FROM links WHERE id = ? OR code = ?').bind(b.id || '', b.code || '').first();
    if (!link) return err('not_found', 'غير موجود', 404);
    await env.DB.prepare('UPDATE links SET clicks = clicks + 1 WHERE id = ?').bind(link.id).run();
    return json({ ok: true, clicks: link.clicks + 1 });
  }

  return err('not_found', `المسار غير موجود: ${method} ${p}`, 404);
}

async function createSession(env, userId) {
  const token = base64url(crypto.getRandomValues(new Uint8Array(32)));
  const th = await hash(token);
  await env.DB.prepare(
    `INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (?, ?, datetime('now','+90 days'))`
  ).bind(th, userId).run();
  return token;
}

function shape(l, origin) {
  if (!l) return null;
  return {
    id: l.id, code: l.code, shortUrl: `${origin}/${l.code}`, url: l.url,
    title: l.title, tags: l.tags, status: l.status,
    clicks: l.clicks, unique_clicks: l.unique_clicks,
    one_time: l.one_time, expires_at: l.expires_at, max_clicks: l.max_clicks,
    redirect_type: l.redirect_type, created_at: l.created_at,
    hasPassword: !!l.password_hash,
  };
}

/* ═══════════════════════════════════════════════════════════
   التحويل
   ═══════════════════════════════════════════════════════════ */
async function redirectShort(env, code, req) {
  const link = await env.DB.prepare('SELECT * FROM links WHERE code = ?').bind(code).first();
  if (!link || link.status !== 'active') {
    return new Response(notFoundHTML(code), {
      status: 404,
      headers: { 'content-type': 'text/html; charset=utf-8' },
    });
  }
  if (link.expires_at && new Date(link.expires_at) < new Date()) {
    return new Response(expiredHTML(), { status: 410, headers: { 'content-type': 'text/html; charset=utf-8' } });
  }
  if (link.max_clicks && link.clicks >= link.max_clicks) {
    return new Response(expiredHTML('انتهت مرات الاستخدام'), { status: 410, headers: { 'content-type': 'text/html; charset=utf-8' } });
  }
  if (link.password_hash) {
    return new Response(passwordHTML(code), { status: 401, headers: { 'content-type': 'text/html; charset=utf-8' } });
  }

  // سجّل النقر (لا يعطّل التحويل)
  const ua = req.headers.get('User-Agent') || '';
  const { device, browser, os } = parseUA(ua);
  const cf = req.cf || {};
  const ctx = { waitUntil: () => {} };
  try {
    await env.DB.prepare(
      `INSERT INTO clicks (id, link_id, device_id, country, city, device, browser, os, referrer, ua, ip_hash)
       VALUES (?,?,?,?,?,?,?,?,?,?,?)`
    ).bind(
      uid('c_'), link.id, deviceId(req),
      cf.country || '', cf.city || '', device, browser, os,
      req.headers.get('Referer') || 'direct', ua.slice(0, 200),
      await hash((req.headers.get('CF-Connecting-IP') || '') + '::mdr')
    ).run();
    await env.DB.prepare('UPDATE links SET clicks = clicks + 1 WHERE id = ?').bind(link.id).run();
  } catch (e) { console.error('click log failed', e); }

  return Response.redirect(link.url, 302);
}

function notFoundHTML(code) {
  return `<!doctype html><html lang="ar" dir="rtl"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>رابط غير موجود — MDR Links</title>
<style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#070b14;color:#e8eefc;
font-family:system-ui,Tahoma,sans-serif;text-align:center;padding:24px}
.b{max-width:420px}.i{font-size:56px;margin-bottom:8px}h1{font-size:22px;margin:0 0 10px}
p{color:#94a3b8;font-size:14px;line-height:1.7;margin:0 0 22px}
a{display:inline-block;padding:13px 28px;background:linear-gradient(180deg,#22c55e,#16a34a);
color:#04220f;font-weight:800;border-radius:12px;text-decoration:none;font-size:14px}
code{background:#111a2e;padding:2px 8px;border-radius:6px;color:#22c55e;font-size:13px}</style>
<div class="b"><div class="i">🔗</div><h1>هذا الرابط غير موجود</h1>
<p>الكود <code>${code}</code> غير مسجّل في MDR Links، أو تم حذفه.<br>تأكد من الرابط أو أنشئ رابطاً جديداً.</p>
<a href="/">إنشاء رابط مختصر</a></div></html>`;
}

function expiredHTML(msg) {
  return `<!doctype html><html lang="ar" dir="rtl"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>انتهت صلاحية الرابط</title>
<style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#070b14;color:#e8eefc;
font-family:system-ui,Tahoma,sans-serif;text-align:center;padding:24px}
h1{font-size:22px;margin:0 0 10px}p{color:#94a3b8;font-size:14px;margin:0 0 22px}
a{display:inline-block;padding:13px 28px;background:#22c55e;color:#04220f;font-weight:800;
border-radius:12px;text-decoration:none;font-size:14px}</style>
<div><div style="font-size:56px">⏰</div><h1>${msg || 'انتهت صلاحية هذا الرابط'}</h1>
<p>اطلب رابطاً جديداً من مُنشئ الرابط.</p><a href="/">الصفحة الرئيسية</a></div></html>`;
}

function passwordHTML(code) {
  return `<!doctype html><html lang="ar" dir="rtl"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>رابط محمي</title>
<style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#070b14;color:#e8eefc;
font-family:system-ui,Tahoma,sans-serif;padding:24px}
.c{background:#111a2e;border:1px solid #1e293b;border-radius:18px;padding:28px;max-width:360px;width:100%;text-align:center}
h1{font-size:19px;margin:0 0 8px}p{color:#94a3b8;font-size:13px;margin:0 0 18px}
input{width:100%;padding:14px;border-radius:12px;border:1px solid #334155;background:#0b1220;
color:#fff;font-size:16px;margin-bottom:12px;box-sizing:border-box}
button{width:100%;padding:14px;border:none;border-radius:12px;background:#22c55e;color:#04220f;
font-weight:800;font-size:15px;cursor:pointer}</style>
<div class="c"><div style="font-size:44px;margin-bottom:6px">🔒</div><h1>هذا الرابط محمي</h1>
<p>أدخل كلمة المرور للمتابعة</p><form method="GET" onsubmit="return false">
<input type="password" id="pw" placeholder="كلمة المرور" autofocus>
<button onclick="unlock()">فتح الرابط</button></form></div>
<script>function unlock(){var p=document.getElementById('pw').value;
fetch('/api/v1/unlock',{method:'POST',headers:{'Content-Type':'application/json'},
body:JSON.stringify({code:'${code}',password:p})}).then(r=>r.json()).then(d=>{
if(d.url){location.replace(d.url)}else{alert('كلمة المرور غير صحيحة')}})}</script></html>`;
}

/* ═══════════════════════════════════════════════════════════
   صفحة Bio
   ═══════════════════════════════════════════════════════════ */
async function bioPage(env, slug) {
  const pg = await env.DB.prepare('SELECT * FROM bio_pages WHERE slug = ? AND published = 1').bind(slug).first();
  if (!pg) return new Response(notFoundHTML(slug), { status: 404, headers: { 'content-type': 'text/html; charset=utf-8' } });
  let links = [];
  try { links = JSON.parse(pg.links_json || '[]'); } catch (e) {}
  const linkHTML = links.map((l) =>
    `<a class="lnk" href="${esc(l.url)}" target="_blank" rel="noopener">${esc(l.icon || '🔗')} ${esc(l.label || l.url)}</a>`
  ).join('');
  const html = `<!doctype html><html lang="ar" dir="rtl"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>${esc(pg.title)} — MDR Links</title>
<meta property="og:title" content="${esc(pg.title)}"><meta property="og:description" content="${esc(pg.bio)}">
<style>*{box-sizing:border-box}body{margin:0;min-height:100vh;background:
radial-gradient(1000px 500px at 80% -10%,#12203a 0%,transparent 60%),
radial-gradient(700px 400px at 10% 110%,#0c2b22 0%,transparent 55%),#070b14;
color:#e8eefc;font-family:system-ui,Tahoma,sans-serif;padding:40px 20px 60px;text-align:center}
.w{max-width:420px;margin:0 auto}
.av{width:92px;height:92px;border-radius:50%;margin:0 auto 16px;display:grid;place-items:center;
background:linear-gradient(145deg,#22c55e,#0ea5e9);font-size:36px;font-weight:800;color:#04220f;
box-shadow:0 16px 40px -14px #22c55e}
h1{margin:0 0 8px;font-size:22px}p.bio{color:#94a3b8;font-size:14px;margin:0 0 26px;line-height:1.6}
.lnk{display:block;padding:16px 20px;margin-bottom:11px;background:rgba(17,26,46,.85);
border:1px solid #1e293b;border-radius:14px;color:#e8eefc;text-decoration:none;font-weight:600;
font-size:14.5px;transition:.18s}
.lnk:hover{border-color:#22c55e;background:rgba(34,197,94,.1);transform:translateY(-1px)}
.ft{margin-top:34px;color:#475569;font-size:12px}
.ft a{color:#22c55e;text-decoration:none}</style>
<div class="w"><div class="av">${esc((pg.title || 'M')[0])}</div>
<h1>${esc(pg.title)}</h1><p class="bio">${esc(pg.bio)}</p>${linkHTML}
<div class="ft">أُنشئت بواسطة <a href="/">MDR Links</a></div></div></html>`;
  return new Response(html, { headers: { 'content-type': 'text/html; charset=utf-8' } });
}

/* ═══════════════════════════════════════════════════════════
   QR
   ═══════════════════════════════════════════════════════════ */
async function qrPage(env, slug) {
  const q = await env.DB.prepare('SELECT * FROM qr_codes WHERE slug = ?').bind(slug).first();
  if (!q) return new Response(notFoundHTML(slug), { status: 404, headers: { 'content-type': 'text/html; charset=utf-8' } });
  await env.DB.prepare('UPDATE qr_codes SET clicks = clicks + 1 WHERE id = ?').bind(q.id).run();
  if (/^https?:\/\//i.test(q.content)) return Response.redirect(q.content, 302);
  const html = `<!doctype html><html lang="ar" dir="rtl"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>QR — MDR Links</title>
<style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#070b14;color:#e8eefc;
font-family:system-ui,Tahoma,sans-serif;padding:24px;text-align:center}
.c{background:#111a2e;border:1px solid #1e293b;border-radius:20px;padding:32px;max-width:420px}
pre{white-space:pre-wrap;word-break:break-all;background:#0b1220;padding:16px;border-radius:12px;
color:#22c55e;font-size:14px;text-align:left;direction:ltr}</style>
<div class="c"><div style="font-size:40px;margin-bottom:12px">📱</div>
<h2 style="margin:0 0 16px">${esc(q.title || 'محتوى رمز QR')}</h2>
<pre>${esc(q.content)}</pre></div></html>`;
  return new Response(html, { headers: { 'content-type': 'text/html; charset=utf-8' } });
}

function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, (c) =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

/* ═══════════════════════════════════════════════════════════
   الواجهة الكاملة
   ═══════════════════════════════════════════════════════════ */
async function renderApp(env, req) {
  const html = `<!doctype html><html lang="ar" dir="rtl"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>MDR Links — اختصر روابطك ورموز QR</title>
<meta name="description" content="منصة عربية لاختصار الروابط ورموز QR — مجانية وسريعة وآمنة">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'%3E%3Crect width='100' height='100' rx='22' fill='%2322c55e'/%3E%3Cpath d='M40 60a14 14 0 0 0 20 0l14-14a14 14 0 0 0-20-20l-7 7M60 40a14 14 0 0 0-20 0L26 54a14 14 0 0 0 20 20l7-7' stroke='%2304220f' stroke-width='8' fill='none' stroke-linecap='round'/%3E%3C/svg%3E">
<style>
*{box-sizing:border-box;margin:0;padding:0}
:root{--bg:#070b14;--card:#111a2e;--card2:#16213a;--line:rgba(148,163,184,.16);
--tx:#e8eefc;--tx2:#94a3b8;--tx3:#64748b;--acc:#22c55e;--acc2:#16a34a;--accSoft:rgba(34,197,94,.14)}
body{background:radial-gradient(1200px 600px at 80% -10%,#12203a 0%,transparent 60%),
radial-gradient(800px 500px at 10% 110%,#0c2b22 0%,transparent 55%),var(--bg);
color:var(--tx);font-family:system-ui,-apple-system,"Segoe UI",Tahoma,sans-serif;min-height:100vh;line-height:1.6}
.wrap{max-width:760px;margin:0 auto;padding:0 18px}
header{padding:22px 0;border-bottom:1px solid var(--line);margin-bottom:44px}
.hd{display:flex;align-items:center;gap:13px}
.logo{width:44px;height:44px;border-radius:14px;display:grid;place-items:center;
background:linear-gradient(145deg,var(--acc),#0ea5e9);box-shadow:0 8px 24px -8px var(--acc);flex:none}
.logo svg{width:25px;height:25px}
.brand b{font-size:18px;display:block;line-height:1.2}
.brand span{font-size:12px;color:var(--tx3)}
.sp{flex:1}
.btn{padding:12px 22px;border-radius:12px;background:linear-gradient(180deg,var(--acc),var(--acc2));
color:#04220f;font-weight:800;font-size:14.5px;border:none;cursor:pointer;font-family:inherit;
display:inline-flex;align-items:center;gap:8px;transition:.16s;box-shadow:0 10px 26px -12px var(--acc)}
.btn:hover{transform:translateY(-1px);box-shadow:0 14px 32px -12px var(--acc)}
.btn:active{transform:scale(.985)}
.btn.ghost{background:var(--card2);color:var(--tx);border:1px solid var(--line);box-shadow:none}
.btn.ghost:hover{border-color:rgba(148,163,184,.3)}
.hero{text-align:center;margin-bottom:38px}
.hero h1{font-size:clamp(28px,5.5vw,42px);line-height:1.25;letter-spacing:-.8px;margin-bottom:14px}
.hero h1 em{font-style:normal;background:linear-gradient(90deg,var(--acc),#0ea5e9);
-webkit-background-clip:text;background-clip:text;-webkit-text-fill-color:transparent}
.hero p{color:var(--tx2);font-size:15.5px;max-width:520px;margin:0 auto}
.shorten{background:var(--card);border:1px solid var(--line);border-radius:22px;padding:24px;
box-shadow:0 24px 60px -24px rgba(0,0,0,.8);margin-bottom:20px}
.srow{display:flex;gap:10px;flex-wrap:wrap}
.srow input{flex:1;min-width:220px;padding:16px 18px;border-radius:14px;border:1px solid var(--line);
background:var(--card2);color:var(--tx);font-size:16px;font-family:inherit;outline:none;transition:.16s}
.srow input:focus{border-color:var(--acc);box-shadow:0 0 0 3px var(--accSoft)}
.srow .btn{padding:16px 26px;flex:none}
::placeholder{color:var(--tx3)}
.adv{margin-top:14px;display:none;gap:10px;grid-template-columns:1fr 1fr}
.adv.on{display:grid}
.adv input{padding:13px 16px;border-radius:12px;border:1px solid var(--line);background:var(--card2);
color:var(--tx);font-size:14px;font-family:inherit;outline:none}
.adv input:focus{border-color:var(--acc)}
.toggle-adv{margin-top:12px;font-size:13px;color:var(--tx3);cursor:pointer;user-select:none;
display:inline-flex;align-items:center;gap:6px;background:none;border:none;font-family:inherit}
.toggle-adv:hover{color:var(--acc)}
.result{margin-top:16px;padding:18px;border-radius:16px;background:var(--accSoft);
border:1px dashed rgba(34,197,94,.5);display:none}
.result.on{display:block;animation:fade .3s}
@keyframes fade{from{opacity:0;transform:translateY(6px)}}
.result .lbl{font-size:12px;color:var(--acc);font-weight:700;margin-bottom:8px}
.urlbox{display:flex;gap:8px;align-items:center;margin-bottom:12px;flex-wrap:wrap}
.urlbox input{flex:1;min-width:200px;padding:13px 16px;border-radius:12px;background:var(--card2);
border:1px solid rgba(34,197,94,.3);color:var(--acc);font-size:15px;font-weight:700;
font-family:ui-monospace,monospace;direction:ltr;text-align:left;outline:none}
.urlbox .btn{padding:13px 18px;font-size:13.5px}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:12px;margin:36px 0}
.stat{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:20px;text-align:center}
.stat .n{font-size:30px;font-weight:800;letter-spacing:-1px;color:var(--acc)}
.stat .k{font-size:12.5px;color:var(--tx3);margin-top:2px}
.section-title{font-size:19px;margin:38px 0 16px;display:flex;align-items:center;gap:9px}
.link-item{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px;
margin-bottom:10px;display:flex;gap:13px;align-items:center}
.link-item .ico{width:42px;height:42px;border-radius:12px;background:var(--card2);display:grid;
place-items:center;flex:none;font-size:18px;border:1px solid var(--line)}
.link-item .info{flex:1;min-width:0}
.link-item .info b{display:block;font-size:14.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.link-item .info span{font-size:12px;color:var(--tx3);white-space:nowrap;overflow:hidden;
text-overflow:ellipsis;display:block;direction:ltr;text-align:right}
.link-item .clicks{font-size:12px;font-weight:700;color:var(--acc);background:var(--accSoft);
padding:5px 11px;border-radius:999px;flex:none}
footer{text-align:center;padding:50px 0 40px;color:var(--tx3);font-size:12.5px;border-top:1px solid var(--line);margin-top:50px}
footer a{color:var(--acc);text-decoration:none}
.toast{position:fixed;left:50%;bottom:26px;transform:translateX(-50%) translateY(90px);
background:#0f1c33;border:1px solid var(--line);color:var(--tx);padding:13px 22px;border-radius:999px;
font-size:13.5px;font-weight:600;box-shadow:0 18px 44px -12px #000;opacity:0;transition:.28s;
z-index:99;pointer-events:none;max-width:90vw;text-align:center}
.toast.on{opacity:1;transform:translateX(-50%) translateY(0)}
.empty{text-align:center;padding:40px 20px;color:var(--tx3);font-size:13.5px}
.empty div{font-size:42px;margin-bottom:10px;opacity:.5}
.spinner{display:inline-block;width:16px;height:16px;border:2px solid rgba(4,34,15,.3);
border-top-color:#04220f;border-radius:50%;animation:spin .7s linear infinite}
@keyframes spin{to{transform:rotate(360deg)}}
@media(max-width:600px){
.srow{flex-direction:column}.srow .btn{width:100%;justify-content:center}
.adv{grid-template-columns:1fr}
}
</style></head><body>
<header><div class="wrap"><div class="hd">
<div class="logo"><svg viewBox="0 0 24 24" fill="none" stroke="#04220f" stroke-width="2.4" stroke-linecap="round">
<path d="M10 14a4.5 4.5 0 0 0 6.4 0l3-3a4.5 4.5 0 0 0-6.4-6.4L11.5 6"/>
<path d="M14 10a4.5 4.5 0 0 0-6.4 0l-3 3a4.5 4.5 0 0 0 6.4 6.4l1.5-1.4"/></svg></div>
<div class="brand"><b>MDR Links</b><span>مختصر الروابط ورموز QR</span></div>
<div class="sp"></div>
<button class="btn ghost" id="loginBtn">دخول</button>
</div></div></header>

<div class="wrap">
<div class="hero">
<h1>اختصر روابطك <em>في لحظة</em></h1>
<p>روابط قصيرة أنيقة + رموز QR احترافية + تحليلات حيّة. مجاني تماماً، بلا إعلانات.</p>
</div>

<div class="shorten">
<div class="srow">
<input id="longUrl" type="url" placeholder="الصق رابطك الطويل هنا…" autocomplete="off" spellcheck="false">
<button class="btn" id="shortenBtn">اختصر الآن</button>
</div>
<button class="toggle-adv" id="advToggle">⚙️ خيارات متقدمة</button>
<div class="adv" id="advBox">
<input id="alias" placeholder="اسم مخصص (my-link)" autocomplete="off" spellcheck="false">
<input id="title" placeholder="عنوان الرابط (اختياري)">
</div>
<div class="result" id="resultBox">
<div class="lbl">✓ رابطك الجاهز</div>
<div class="urlbox">
<input id="shortOut" readonly>
<button class="btn ghost" id="copyBtn">نسخ</button>
<button class="btn ghost" id="qrBtn">QR</button>
</div>
<div style="font-size:12.5px;color:var(--tx3)">شارك هذا الرابط — يعمل من أي جهاز في العالم 🌍</div>
</div>
</div>

<div class="stats">
<div class="stat"><div class="n" id="stLinks">—</div><div class="k">روابطك</div></div>
<div class="stat"><div class="n" id="stClicks">—</div><div class="k">النقرات</div></div>
<div class="stat"><div class="n" id="stUnique">—</div><div class="k">زائر فريد</div></div>
<div class="stat"><div class="n" id="stQr">—</div><div class="k">رموز QR</div></div>
</div>

<h2 class="section-title">🔗 روابطك</h2>
<div id="linksList"><div class="empty"><div>🔗</div>لا روابط بعد — أنشئ أول رابط</div></div>
</div>

<footer><div class="wrap">
MDR Links — مختصر الروابط العربي<br>
<span style="opacity:.6">مبني على Cloudflare Workers · سرعة عالمية · مجاني للأبد</span>
</div></footer>

<div class="toast" id="toast"></div>

<script>
(function(){
'use strict';
const $ = s => document.querySelector(s);
const API = '/api/v1';
let devId = localStorage.getItem('mdr:device');
if (!devId) { devId = crypto.randomUUID(); localStorage.setItem('mdr:device', devId); }
let token = localStorage.getItem('mdr:token') || '';

async function api(path, opts = {}) {
  const headers = { 'X-MDR-Device': devId, ...(opts.headers || {}) };
  if (token) headers.Authorization = 'Bearer ' + token;
  if (opts.body && typeof opts.body !== 'string') {
    headers['Content-Type'] = 'application/json';
    opts.body = JSON.stringify(opts.body);
  }
  const r = await fetch(API + path, { ...opts, headers });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(d.message || 'حدث خطأ'), { status: r.status, data: d });
  return d;
}

function toast(msg, dur) {
  const t = $('#toast'); t.textContent = msg; t.classList.add('on');
  clearTimeout(t._h); t._h = setTimeout(() => t.classList.remove('on'), dur || 2400);
}

function esc(s){return String(s||'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}

// خيارات متقدمة
$('#advToggle').addEventListener('click', () => {
  $('#advBox').classList.toggle('on');
});

let lastShort = '';
$('#shortenBtn').addEventListener('click', async () => {
  const url = $('#longUrl').value.trim();
  if (!url) { toast('الصق رابطاً أولاً'); $('#longUrl').focus(); return; }
  if (!/^https?:\\/\\//i.test(url)) { toast('الرابط يجب أن يبدأ بـ http:// أو https://'); return; }
  const btn = $('#shortenBtn');
  btn.disabled = true; btn.innerHTML = '<span class="spinner"></span> جارٍ…';
  try {
    const body = { url, title: $('#title').value.trim() };
    const alias = $('#alias').value.trim();
    if (alias) body.alias = alias;
    const link = await api('/links', { method: 'POST', body });
    lastShort = link.shortUrl;
    $('#shortOut').value = lastShort;
    $('#resultBox').classList.add('on');
    $('#longUrl').value = ''; $('#alias').value = ''; $('#title').value = '';
    toast('✓ تم إنشاء رابطك القصير');
    loadData();
  } catch (e) {
    toast(e.message || 'تعذّر إنشاء الرابط');
  } finally {
    btn.disabled = false; btn.textContent = 'اختصر الآن';
  }
});
$('#longUrl').addEventListener('keydown', e => { if (e.key === 'Enter') $('#shortenBtn').click(); });

$('#copyBtn').addEventListener('click', async () => {
  try { await navigator.clipboard.writeText(lastShort); toast('✓ تم النسخ'); }
  catch(e) { $('#shortOut').select(); document.execCommand('copy'); toast('✓ تم النسخ'); }
});

$('#qrBtn').addEventListener('click', () => {
  const url = 'https://api.qrserver.com/v1/create-qr-code/?size=500x500&margin=12&data=' + encodeURIComponent(lastShort);
  window.open(url, '_blank');
});

async function loadData() {
  try {
    const ov = await api('/analytics/overview');
    $('#stLinks').textContent = ov.totalLinks;
    $('#stClicks').textContent = ov.totalClicks;
    $('#stUnique').textContent = ov.uniqueClicks;
    $('#stQr').textContent = ov.qrCodes;
    const d = await api('/links');
    const el = $('#linksList');
    if (!d.links.length) {
      el.innerHTML = '<div class="empty"><div>🔗</div>لا روابط بعد — أنشئ أول رابط</div>';
      return;
    }
    el.innerHTML = d.links.map(l => \`
      <div class="link-item">
        <div class="ico">\${l.status === 'active' ? '🟢' : '⚪'}</div>
        <div class="info">
          <b>\${esc(l.title || l.code)}</b>
          <span>\${esc(l.shortUrl)} → \${esc(l.url)}</span>
        </div>
        <div class="clicks">\${l.clicks || 0}</div>
      </div>\`).join('');
  } catch (e) {
    console.error(e);
  }
}

$('#loginBtn').addEventListener('click', () => {
  if (token) {
    token = ''; localStorage.removeItem('mdr:token');
    $('#loginBtn').textContent = 'دخول';
    toast('تم تسجيل الخروج');
    loadData();
    return;
  }
  const email = prompt('البريد الإلكتروني:');
  if (!email) return;
  const pass = prompt('كلمة المرور (6 أحرف على الأقل):');
  if (!pass || pass.length < 6) { toast('كلمة المرور قصيرة'); return; }
  api('/auth/login', { method: 'POST', body: { email, password: pass } })
    .catch(err => {
      if (err.data && err.data.error === 'invalid_credentials') {
        if (!confirm('لا حساب بهذا البريد. إنشاء حساب جديد؟')) throw err;
        return api('/auth/register', { method: 'POST', body: { email, password: pass, name: email.split('@')[0] } });
      }
      throw err;
    })
    .then(res => {
      token = res.token;
      localStorage.setItem('mdr:token', token);
      $('#loginBtn').textContent = 'خروج';
      toast('✓ مرحباً ' + (res.user.name || res.user.email));
      loadData();
    })
    .catch(err => {
      if (err && err.message && !/undefined/.test(err.message)) toast(err.message);
    });
});

// تمهيد
(async () => {
  try {
    const b = await api('/bootstrap');
    if (b.user) $('#loginBtn').textContent = 'خروج';
  } catch (e) {}
  loadData();
})();
})();
</script></body></html>`;
  return new Response(html, {
    headers: { 'content-type': 'text/html; charset=utf-8', 'cache-control': 'public, max-age=60' },
  });
}
