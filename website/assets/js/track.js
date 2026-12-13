/* SIAL Accountants — first-party visitor tracking.

   This file is the system of record for visitor identity and journey data. It
   is NOT a tag manager: Google Tag Manager loads the vendor tags and only
   reads what is pushed to `dataLayer` here (sial_ready, sial_visitor_id,
   sial_consent, sial_event). See "Client-side tracking" in
   project_architecture.md for the full contract.

   Rules this file must keep:
   - No storage and no network before analytics consent is granted. The
     consent decision itself is stored (strictly necessary) and posted.
   - Transport is `sendBeacon` with a plain string body, which the browser
     sends as `text/plain` and therefore needs no CORS preflight; a Blob of
     `application/json` would require one and be dropped. `fetch(keepalive)`
     is the fallback.
   - Every failure is swallowed: a 404 from an endpoint that is not deployed
     yet, or a blocked request, must never reach the visitor or break the page.
   - `data-enabled="false"` (site.json -> tracking.enabled) makes the file a
     no-op apart from the public API, so it can ship before the API exists.

   Consent validity: a decision is trusted for six calendar months from the day
   it was made (decided_at), not from the last visit. readConsent() derives the
   missing fields of older records from the timestamp they do carry, and every
   reader below sees a lapsed decision as no permission at all.

   Public API:
     SialTrack.consent({analytics, personalization, adsStorage, adUserData,
                        adPersonalization, source, noticeVersion, decidedAt,
                        expired})
     SialTrack.track('cta_click', {element_key: 'hero-cta'})
     SialTrack.optOut()
     SialTrack.flush()
     SialTrack.decision()         // stored choice, expiry included
     SialTrack.state()            // debugging only
*/
(function () {
  'use strict';

  if (window.__sialTrack) return;
  window.__sialTrack = true;

  var VERSION = '1.0.0';
  var COOKIE_VISITOR = 'sial_vid';
  var LS_VISITOR = 'sial_vid_ls';
  var LS_CONSENT = 'sial_cs_v1';
  var CONSENT_MONTHS = 6;              /* validity of a consent decision */
  var NOTICE_VERSION = '2';
  var SS_SESSION = 'sial_sid';
  var SS_LANDING = 'sial_landing';
  var VISITOR_TTL = 31536000;          /* 1 year, seconds */
  var SESSION_TTL = 30 * 60 * 1000;    /* 30 min inactivity */
  var BATCH_MAX = 20;
  var FLUSH_DELAY = 5000;
  var LANDING_PARAMS = [
    'gclid', 'gbraid', 'wbraid', 'gad_source', 'fbclid',
    'utm_source', 'utm_medium', 'utm_campaign', 'utm_id', 'utm_term', 'utm_content'
  ];

  var script = document.currentScript;
  if (!script) {
    var scripts = document.getElementsByTagName('script');
    for (var i = scripts.length - 1; i >= 0; i--) {
      if (scripts[i].src && scripts[i].src.indexOf('track.js') !== -1) {
        script = scripts[i];
        break;
      }
    }
  }

  var cfg = {
    site: attr('data-site') || 'sial',
    endpoint: attr('data-endpoint') || '',
    consentEndpoint: attr('data-consent-endpoint') || '',
    enabled: attr('data-enabled') !== 'false'
  };

  /* A relative endpoint would post to the cPanel host, not the API. */
  var canSend = cfg.enabled &&
    /^https?:\/\//i.test(cfg.endpoint) &&
    /^https?:\/\//i.test(cfg.consentEndpoint);

  var state = {
    started: false,
    bound: false,
    visitorId: null,
    session: null,
    pageViewId: null,
    pageStartedAt: null,
    device: null,
    landing: null,
    queue: [],
    timer: null
  };

  /* --- configuration --------------------------------------------------- */

  function attr(name) {
    return script ? script.getAttribute(name) : null;
  }

  /* --- storage --------------------------------------------------------- */

  function lsGet(key) {
    try { return window.localStorage.getItem(key); } catch (e) { return null; }
  }
  function lsSet(key, value) {
    try { window.localStorage.setItem(key, value); } catch (e) {}
  }
  function lsDel(key) {
    try { window.localStorage.removeItem(key); } catch (e) {}
  }
  function ssGet(key) {
    try { return window.sessionStorage.getItem(key); } catch (e) { return null; }
  }
  function ssSet(key, value) {
    try { window.sessionStorage.setItem(key, value); } catch (e) {}
  }
  function ssDel(key) {
    try { window.sessionStorage.removeItem(key); } catch (e) {}
  }
  function cookieGet(name) {
    try {
      var parts = document.cookie ? document.cookie.split('; ') : [];
      for (var i = 0; i < parts.length; i++) {
        if (parts[i].indexOf(name + '=') === 0) {
          return decodeURIComponent(parts[i].slice(name.length + 1));
        }
      }
    } catch (e) {}
    return null;
  }
  function cookieSet(name, value, maxAge) {
    try {
      var secure = location.protocol === 'https:' ? '; Secure' : '';
      document.cookie = name + '=' + encodeURIComponent(value) +
        '; Path=/; Max-Age=' + maxAge + '; SameSite=Lax' + secure;
    } catch (e) {}
  }

  /* --- primitives ------------------------------------------------------ */

  function isUuid(value) {
    return typeof value === 'string' &&
      /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(value);
  }

  function uid() {
    try {
      if (window.crypto && typeof window.crypto.randomUUID === 'function') {
        return window.crypto.randomUUID();
      }
    } catch (e) {}
    var bytes = new Uint8Array(16);
    try {
      window.crypto.getRandomValues(bytes);
    } catch (e) {
      for (var i = 0; i < 16; i++) bytes[i] = Math.floor(Math.random() * 256);
    }
    bytes[6] = (bytes[6] & 0x0f) | 0x40;
    bytes[8] = (bytes[8] & 0x3f) | 0x80;
    var hex = [];
    for (var j = 0; j < 16; j++) hex.push((bytes[j] + 0x100).toString(16).slice(1));
    return hex.slice(0, 4).join('') + '-' + hex.slice(4, 6).join('') + '-' +
      hex.slice(6, 8).join('') + '-' + hex.slice(8, 10).join('') + '-' +
      hex.slice(10, 16).join('');
  }

  function nowIso() {
    return new Date().toISOString();
  }

  function dayKey() {
    var d = new Date();
    return d.getFullYear() + '-' + (d.getMonth() + 1) + '-' + d.getDate();
  }

  function pushLayer(event, detail) {
    try {
      var layer = window.dataLayer = window.dataLayer || [];
      var entry = { event: event };
      if (detail) {
        for (var key in detail) {
          if (Object.prototype.hasOwnProperty.call(detail, key)) entry[key] = detail[key];
        }
      }
      layer.push(entry);
    } catch (e) {}
  }

  /* --- consent --------------------------------------------------------- */

  /* Calendar months, clamped to the target month's length, so the period is
     real months rather than 180 days. */
  function monthsLater(iso, months) {
    var base = new Date(iso);
    var day = base.getUTCDate();
    base.setUTCDate(1);
    base.setUTCMonth(base.getUTCMonth() + months);
    var end = new Date(
      Date.UTC(base.getUTCFullYear(), base.getUTCMonth() + 1, 0)
    ).getUTCDate();
    base.setUTCDate(Math.min(day, end));
    return base.toISOString();
  }

  function parseIso(value) {
    var stamp = Date.parse(value);
    return isNaN(stamp) ? null : stamp;
  }

  /* A record written before the six-month rule has no decided_at/expires_at:
     both are derived from the decision it actually recorded, never from now, so
     an existing consent or rejection keeps its original validity. The migration
     is in memory only; the next decision writes it to storage. */
  function readConsent() {
    var raw = lsGet(LS_CONSENT);
    if (!raw) return null;
    try {
      var value = JSON.parse(raw);
      if (!value || typeof value.analytics !== 'boolean') return null;
      if (!value.decided_at) value.decided_at = value.ts || null;
      if (!value.expires_at && parseIso(value.decided_at) !== null) {
        value.expires_at = monthsLater(value.decided_at, CONSENT_MONTHS);
      }
      return value;
    } catch (e) {
      return null;
    }
  }

  function writeConsent(consent) {
    lsSet(LS_CONSENT, JSON.stringify(consent));
  }

  function consentExpired(consent) {
    if (!consent) return true;
    if (consent.status === 'expired') return true;
    var expires = parseIso(consent.expires_at);
    return expires === null ? false : expires <= Date.now();
  }

  /* Every reader downstream (GTM, forms.js, the API) sees a category as granted
     only while the decision is inside its six months. */
  function consentSnapshot() {
    var c = readConsent() || {};
    var live = !consentExpired(c);
    return {
      analytics: live && c.analytics === true,
      personalization: live && c.personalization === true,
      ads_storage: live && c.ads_storage === true,
      ad_user_data: live && c.ad_user_data === true,
      ad_personalization: live && c.ad_personalization === true
    };
  }

  /* GTM Consent Mode is updated from the same call that writes
     tracking_consent_events, so the two can never disagree. */
  function setConsent(input) {
    if (!input || typeof input !== 'object') return false;
    var decidedAt = parseIso(input.decidedAt) !== null ? input.decidedAt : nowIso();
    var consent = {
      v: 2,
      analytics: !!input.analytics,
      personalization: !!input.personalization,
      ads_storage: !!input.adsStorage,
      ad_user_data: !!input.adUserData,
      ad_personalization: !!input.adPersonalization,
      source: typeof input.source === 'string' ? input.source.slice(0, 80) : 'sialtrack',
      notice_version: typeof input.noticeVersion === 'string'
        ? input.noticeVersion.slice(0, 80)
        : NOTICE_VERSION,
      /* An expiry sweep keeps the original decision date, so the record stays
         outside its validity and nothing optional may run again. */
      status: input.expired === true ? 'expired' : 'answered',
      decided_at: decidedAt,
      expires_at: monthsLater(decidedAt, CONSENT_MONTHS),
      /* When the record was written, which is what the API stores. */
      ts: nowIso()
    };

    writeConsent(consent);

    try {
      if (typeof window.gtag === 'function') {
        window.gtag('consent', 'update', {
          analytics_storage: consent.analytics ? 'granted' : 'denied',
          personalization_storage: consent.personalization ? 'granted' : 'denied',
          ad_storage: consent.ads_storage ? 'granted' : 'denied',
          ad_user_data: consent.ad_user_data ? 'granted' : 'denied',
          ad_personalization: consent.ad_personalization ? 'granted' : 'denied'
        });
      }
    } catch (e) {}

    pushLayer('sial_consent', { sial_consent: consentSnapshot() });

    /* Announced, not polled: assets/js/forms.js keeps the conversions Consent
       Mode dropped while the decision was unknown, and replays them the moment
       it is granted. The update above has already run, so a replayed hit is
       sent consented. track.js stays the only writer of the decision. */
    try {
      document.dispatchEvent(
        new CustomEvent('sial:consent', { detail: consentSnapshot() })
      );
    } catch (e) {}

    if (consent.analytics) start(); else stop();
    postConsent(consent);
    return true;
  }

  function postConsent(consent) {
    if (!canSend) return;
    var body = {
      site: cfg.site,
      version: VERSION,
      source: consent.source,
      notice_version: consent.notice_version,
      recorded_at: consent.ts,
      analytics_allowed: consent.analytics,
      personalization_allowed: consent.personalization,
      ads_storage_allowed: consent.ads_storage,
      ad_user_data_allowed: consent.ad_user_data,
      ad_personalization_allowed: consent.ad_personalization,
      /* Never attach an id to the record of a rejection. */
      visitor_id: consent.analytics ? state.visitorId : null,
      session_id: consent.analytics && state.session ? state.session.id : null,
      page: pagePayload()
    };
    send(cfg.consentEndpoint, body);
  }

  /* --- identity -------------------------------------------------------- */

  function loadVisitor() {
    var id = cookieGet(COOKIE_VISITOR) || lsGet(LS_VISITOR);
    if (!isUuid(id)) id = uid();
    cookieSet(COOKIE_VISITOR, id, VISITOR_TTL);
    lsSet(LS_VISITOR, id);
    return id;
  }

  function forgetVisitor() {
    cookieSet(COOKIE_VISITOR, '', 0);
    lsDel(LS_VISITOR);
    ssDel(SS_SESSION);
    state.visitorId = null;
    state.session = null;
  }

  function loadSession() {
    var raw = ssGet(SS_SESSION);
    var now = Date.now();
    var session = null;
    try { session = raw ? JSON.parse(raw) : null; } catch (e) { session = null; }

    if (!session || !isUuid(session.id) || !session.last ||
        now - session.last > SESSION_TTL || session.day !== dayKey()) {
      session = { id: uid(), started: now, last: now, day: dayKey(), land: false };
    }
    session.last = now;
    ssSet(SS_SESSION, JSON.stringify(session));
    return session;
  }

  function touchSession() {
    if (!state.session) return;
    state.session.last = Date.now();
    ssSet(SS_SESSION, JSON.stringify(state.session));
  }

  /* Only the landing page carries the campaign parameters, and the site is
     multi-page. Captured after consent, never before: writing this to the
     device is part of what the choice permits. The `_head.html` bootstrap does
     the same for a visitor who already has a stored decision. */
  function captureLanding() {
    if (ssGet(SS_LANDING)) return false;
    var record = { url: pageUrl(), ref: document.referrer || '', ts: Date.now() };
    try {
      var query = new URLSearchParams(location.search);
      for (var i = 0; i < LANDING_PARAMS.length; i++) {
        var value = query.get(LANDING_PARAMS[i]);
        if (value) record[LANDING_PARAMS[i]] = String(value).slice(0, 2048);
      }
    } catch (e) {}
    ssSet(SS_LANDING, JSON.stringify(record));
    return true;
  }

  /* Written by the inline bootstrap in _head.html when a decision is already
     stored, or by captureLanding() above on the landing page. The fallback
     covers pages where that bootstrap is not deployed yet. */
  function loadLanding() {
    var raw = ssGet(SS_LANDING);
    var landing = null;
    try { landing = raw ? JSON.parse(raw) : null; } catch (e) { landing = null; }
    if (!landing || typeof landing !== 'object') {
      landing = { url: pageUrl(), ref: document.referrer || '', ts: Date.now() };
      ssSet(SS_LANDING, JSON.stringify(landing));
    }
    return landing;
  }

  function describeDevice() {
    var ua = navigator.userAgent || '';
    var mobile = /Mobi|Android|iPhone|iPod/i.test(ua);
    var tablet = /iPad|Tablet/i.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1);
    var browser = 'Other';
    if (/Edg\//.test(ua)) browser = 'Edge';
    else if (/OPR\//.test(ua)) browser = 'Opera';
    else if (/Chrome\//.test(ua)) browser = 'Chrome';
    else if (/Firefox\//.test(ua)) browser = 'Firefox';
    else if (/Safari\//.test(ua)) browser = 'Safari';

    var os = 'Other';
    if (/Android/.test(ua)) os = 'Android';
    else if (/iPhone|iPad|iPod/.test(ua)) os = 'iOS';
    else if (/Windows/.test(ua)) os = 'Windows';
    else if (/Mac OS X/.test(ua)) os = 'macOS';
    else if (/Linux/.test(ua)) os = 'Linux';

    var screen = window.screen || {};
    return {
      type: tablet ? 'tablet' : (mobile ? 'mobile' : 'desktop'),
      browser: browser,
      os: os,
      screen_w: screen.width || null,
      screen_h: screen.height || null,
      dpr: window.devicePixelRatio || 1
    };
  }

  /* --- collection ------------------------------------------------------ */

  function pageUrl() {
    return String(location.href || '').split('#')[0].slice(0, 2048);
  }

  function pagePayload() {
    return {
      path: String(location.pathname || '/').slice(0, 512),
      url: pageUrl(),
      title: String(document.title || '').slice(0, 500),
      referrer: String(document.referrer || '').slice(0, 2048)
    };
  }

  function start() {
    if (state.started || !canSend) return;
    var consent = readConsent();
    if (!consent || !consent.analytics) return;

    state.started = true;
    state.visitorId = loadVisitor();
    state.session = loadSession();
    state.pageViewId = uid();
    state.pageStartedAt = nowIso();
    state.device = describeDevice();
    /* Before loadLanding(): accepting on the landing page must keep the
       gclid/fbclid that is still in the address bar. */
    captureLanding();
    state.landing = loadLanding();

    pushLayer('sial_ready', {
      sial_visitor_id: state.visitorId,
      sial_session_id: state.session.id,
      sial_page_view_id: state.pageViewId,
      sial_consent: consentSnapshot()
    });

    var page = pagePayload();
    enqueue({
      type: 'page_view',
      id: state.pageViewId,
      started_at: state.pageStartedAt,
      path: page.path,
      url: page.url,
      title: page.title,
      referrer: page.referrer
    });

    bindLifecycle();
    whenIdle(function () { flush(); });
  }

  function stop() {
    state.started = false;
    state.queue.length = 0;
    if (state.timer) {
      clearTimeout(state.timer);
      state.timer = null;
    }
    forgetVisitor();
  }

  function enqueue(event) {
    if (!state.started) return;
    state.queue.push(event);
    if (state.queue.length >= BATCH_MAX) {
      flush();
    } else if (!state.timer) {
      state.timer = setTimeout(function () {
        state.timer = null;
        flush();
      }, FLUSH_DELAY);
    }
  }

  /* Allowlisted custom events. Properties must never carry submitted PII —
     enquiry fields belong to form_submissions only. */
  function track(name, properties) {
    if (!state.started || typeof name !== 'string' || !name) return false;
    var clean = {};
    var count = 0;
    if (properties && typeof properties === 'object') {
      for (var key in properties) {
        if (!Object.prototype.hasOwnProperty.call(properties, key)) continue;
        if (count++ >= 20) break;
        var value = properties[key];
        var safeKey = String(key).slice(0, 40);
        if (typeof value === 'number' || typeof value === 'boolean') clean[safeKey] = value;
        else if (typeof value === 'string') clean[safeKey] = value.slice(0, 200);
      }
    }

    var eventName = name.slice(0, 100);
    enqueue({ type: 'event', name: eventName, occurred_at: nowIso(), properties: clean });
    pushLayer('sial_event', { sial_event: eventName, sial_props: clean });
    return true;
  }

  function payload(batch) {
    var body = {
      site: cfg.site,
      version: VERSION,
      sent_at: nowIso(),
      visitor_id: state.visitorId,
      session_id: state.session ? state.session.id : null,
      page_view_id: state.pageViewId,
      consent: consentSnapshot(),
      device: state.device || describeDevice(),
      page: pagePayload(),
      events: batch
    };

    /* The landing record is one marketing touch per session. */
    if (state.session && !state.session.land) {
      body.landing = state.landing || loadLanding();
      state.session.land = true;
      ssSet(SS_SESSION, JSON.stringify(state.session));
    }
    return body;
  }

  function flush() {
    if (!state.started) return;
    if (state.timer) {
      clearTimeout(state.timer);
      state.timer = null;
    }
    if (!state.queue.length) {
      touchSession();
      return;
    }

    var batch = state.queue.splice(0, BATCH_MAX);
    send(cfg.endpoint, payload(batch));
    touchSession();

    if (state.queue.length && !state.timer) {
      state.timer = setTimeout(function () {
        state.timer = null;
        flush();
      }, FLUSH_DELAY);
    }
  }

  /* Plain string body -> `text/plain;charset=UTF-8` -> CORS-safelisted, so a
     beacon can send it without a preflight it cannot perform. */
  function send(url, body) {
    if (!canSend || !url) return false;
    var text;
    try { text = JSON.stringify(body); } catch (e) { return false; }

    try {
      if (navigator.sendBeacon && navigator.sendBeacon(url, text)) return true;
    } catch (e) {}

    try {
      if (window.fetch) {
        var request = fetch(url, {
          method: 'POST',
          body: text,
          headers: { 'Content-Type': 'text/plain;charset=UTF-8' },
          mode: 'cors',
          credentials: 'omit',
          keepalive: true
        });
        if (request && typeof request.catch === 'function') {
          request.catch(function () {});
        }
        return true;
      }
    } catch (e) {}
    return false;
  }

  function whenIdle(callback) {
    try {
      if (typeof window.requestIdleCallback === 'function') {
        window.requestIdleCallback(callback, { timeout: 3000 });
        return;
      }
    } catch (e) {}
    setTimeout(callback, 1000);
  }

  function bindLifecycle() {
    if (state.bound) return;
    state.bound = true;
    window.addEventListener('pagehide', function () { flush(); });
    document.addEventListener('visibilitychange', function () {
      if (document.visibilityState === 'hidden') flush();
    });
  }

  /* --- bootstrap -------------------------------------------------------- */

  function init() {
    try {
      if (!canSend) return;
      var consent = readConsent();
      /* A decision from an earlier visit is honoured without asking again —
         unless its six months have run out, in which case nothing optional may
         start until the visitor answers the banner again. */
      if (consent && consent.analytics && !consentExpired(consent)) start();
    } catch (e) {}
  }

  window.SialTrack = {
    version: VERSION,
    enabled: canSend,
    consent: setConsent,
    track: track,
    captureLanding: captureLanding,
    /* What assets/js/forms.js posts with an enquiry: the ids the collector
       already owns plus the landing record, so the lead and the journey join
       on the same keys. Null without analytics consent. */
    attribution: function () {
      if (!state.started) return null;
      return {
        visitor_id: state.visitorId,
        session_id: state.session ? state.session.id : null,
        page_view_id: state.pageViewId,
        landing: state.landing || loadLanding()
      };
    },
    optOut: function () {
      return setConsent({ analytics: false });
    },
    /* The stored decision in one shape, expiry included. consent.js is the only
       caller: it decides whether to show the banner and what to preselect. */
    decision: function () {
      var c = readConsent();
      if (!c) return null;
      return {
        present: true,
        analytics: c.analytics === true,
        personalization: c.personalization === true,
        adsStorage: c.ads_storage === true,
        adUserData: c.ad_user_data === true,
        adPersonalization: c.ad_personalization === true,
        decidedAt: c.decided_at || null,
        expiresAt: c.expires_at || null,
        noticeVersion: c.notice_version || '',
        expired: consentExpired(c)
      };
    },
    flush: function () { flush(); },
    state: function () {
      return {
        started: state.started,
        visitor_id: state.visitorId,
        session_id: state.session ? state.session.id : null,
        page_view_id: state.pageViewId,
        queued: state.queue.length,
        consent: readConsent()
      };
    }
  };

  try {
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', init);
    } else {
      init();
    }
  } catch (e) {}
})();
