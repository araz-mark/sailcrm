/* SIAL Accountants — cookie consent banner.

   The banner is the only place a visitor can make the choice; track.js is the
   only place it is stored and reported (window.SialTrack.consent writes
   localStorage, GTM Consent Mode and POST /api/v1/public/consent together).

   Three optional purposes are kept apart — analytics, personalisation and
   marketing. Nothing is derived from another category, so accepting marketing
   never switches analytics on, and a visitor who accepted analytics before
   personalisation existed does not silently gain it.

   A decision is valid for six calendar months from the day it was made, not
   from the last visit. An expired record is turned off here and the banner
   asks for a review, using the stored decision date so the period is never
   extended by a returning visitor.

   Expanding the preferences panel never answers the question. The panel can be
   minimised back to the compact card, and only the three explicit buttons
   (accept all, reject non-essential, save my preferences) write a decision.

   The banner is rendered hidden in the markup and revealed below, so a
   returning visitor never sees a flash of a question they already answered.
*/
(function () {
  'use strict';

  var banner = document.getElementById('consent');
  if (!banner) return;

  var prefs = document.getElementById('consent-preferences');
  var introFirst = banner.querySelector('[data-consent-intro="first"]');
  var introRenew = banner.querySelector('[data-consent-intro="renew"]');
  var settingsButton = banner.querySelector('[data-consent-choice="settings"]');
  var analyticsToggle = banner.querySelector('[data-consent-toggle="analytics"]');
  var personalizationToggle = banner.querySelector('[data-consent-toggle="personalization"]');
  var marketingToggle = banner.querySelector('[data-consent-toggle="marketing"]');
  var lastFocus = null;

  /* Mirrors the key track.js writes. Used only when the collector did not load
     at all (blocked request), so the visitor is not asked again on every page;
     nothing is sent anywhere in that case. */
  var CONSENT_KEY = 'sial_cs_v1';
  var NOTICE_VERSION = '2';
  var VALID_MONTHS = 6;

  /* Calendar months, clamped to the length of the target month, so 30 November
     plus six months is 30 May and 31 August plus six months is 28 February. */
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

  /* One shape for a record read from either writer. `ts` is when the record was
     written (an expiry sweep writes a fresh record now), `decided_at` is when
     the visitor actually chose, which is what the six months run from. */
  function normalise(record) {
    if (!record || typeof record !== 'object') return null;
    var decidedAt = record.decided_at || record.ts || null;
    if (!decidedAt || isNaN(Date.parse(decidedAt))) return null;
    var expiresAt = record.expires_at || monthsLater(decidedAt, VALID_MONTHS);
    return {
      present: true,
      analytics: record.analytics === true,
      personalization: record.personalization === true,
      adsStorage: record.ads_storage === true,
      adUserData: record.ad_user_data === true,
      adPersonalization: record.ad_personalization === true,
      decidedAt: decidedAt,
      expiresAt: expiresAt,
      noticeVersion: typeof record.notice_version === 'string' ? record.notice_version : '',
      expired: record.status === 'expired' || Date.parse(expiresAt) <= Date.now()
    };
  }

  function decision() {
    try {
      if (window.SialTrack && typeof window.SialTrack.decision === 'function') {
        return window.SialTrack.decision();
      }
    } catch (e) {}
    try {
      var raw = window.localStorage.getItem(CONSENT_KEY);
      return normalise(raw ? JSON.parse(raw) : null);
    } catch (e) {
      return null;
    }
  }

  function persistWithoutCollector(analytics, personalization, marketing, source, decidedAt, expired) {
    var decided = decidedAt && !isNaN(Date.parse(decidedAt))
      ? decidedAt
      : new Date().toISOString();
    try {
      window.localStorage.setItem(CONSENT_KEY, JSON.stringify({
        v: 2,
        analytics: !!analytics,
        personalization: !!personalization,
        ads_storage: !!marketing,
        ad_user_data: !!marketing,
        ad_personalization: !!marketing,
        source: source,
        notice_version: NOTICE_VERSION,
        status: expired ? 'expired' : 'answered',
        decided_at: decided,
        expires_at: monthsLater(decided, VALID_MONTHS),
        ts: new Date().toISOString()
      }));
    } catch (e) {}
  }

  function decide(analytics, personalization, marketing, source) {
    try {
      if (window.SialTrack && typeof window.SialTrack.consent === 'function') {
        window.SialTrack.consent({
          analytics: !!analytics,
          personalization: !!personalization,
          adsStorage: !!marketing,
          adUserData: !!marketing,
          adPersonalization: !!marketing,
          source: source,
          noticeVersion: NOTICE_VERSION
        });
      } else {
        persistWithoutCollector(analytics, personalization, marketing, source);
      }
    } catch (e) {}
    hide();
  }

  /* Optional technologies must be off the moment the period lapses, even if the
     collector already started with the stale record on this page load. Recording
     it through the single writer stops collection, clears the visitor
     identifiers and leaves an audit row; passing the original decision date
     keeps the expiry in the past, so the banner is not pushed out six months. */
  function expire(current) {
    try {
      if (window.SialTrack && typeof window.SialTrack.consent === 'function') {
        window.SialTrack.consent({
          analytics: false,
          personalization: false,
          adsStorage: false,
          adUserData: false,
          adPersonalization: false,
          source: 'expiry',
          noticeVersion: NOTICE_VERSION,
          decidedAt: current.decidedAt,
          expired: true
        });
      } else {
        persistWithoutCollector(false, false, false, 'expiry', current.decidedAt, true);
      }
    } catch (e) {}
  }

  function syncToggles() {
    var current = decision();
    var live = current && !current.expired;
    if (analyticsToggle) analyticsToggle.checked = !!(live && current.analytics);
    if (personalizationToggle) personalizationToggle.checked = !!(live && current.personalization);
    if (marketingToggle) marketingToggle.checked = !!(live && current.adsStorage);
  }

  function openPrefs(forceOpen) {
    if (!prefs) return;
    var open = typeof forceOpen === 'boolean' ? forceOpen : prefs.hidden;
    if (open) syncToggles();
    prefs.hidden = !open;
    if (settingsButton) settingsButton.setAttribute('aria-expanded', open ? 'true' : 'false');
    /* The panel continues below paragraphs the visitor has just read, so bring
       its first row into view rather than leaving the card scrolled to copy
       they have already seen. */
    if (open && prefs.offsetParent === banner) {
      banner.scrollTop = Math.max(0, prefs.offsetTop);
    }
  }

  /* Back to the compact card. Collapsing answers nothing: no decision is written
     here, so a visitor who changes their mind is never recorded as a rejection. */
  function collapsePrefs() {
    openPrefs(false);
    banner.scrollTop = 0;
    if (settingsButton && typeof settingsButton.focus === 'function') {
      try {
        settingsButton.focus({ preventScroll: true });
      } catch (e) {}
    }
  }

  function show(variant) {
    lastFocus = document.activeElement;
    var renew = variant === 'renew';
    if (introFirst) introFirst.hidden = renew;
    if (introRenew) introRenew.hidden = !renew;
    banner.setAttribute('aria-labelledby', renew ? 'consent-renew-title' : 'consent-title');
    banner.setAttribute('aria-describedby', renew ? 'consent-renew-text' : 'consent-text');
    syncToggles();
    banner.hidden = false;
    document.body.classList.add('has-consent');
    var accept = banner.querySelector('[data-consent-choice="all"]');
    if (accept) {
      try {
        accept.focus({ preventScroll: true });
      } catch (e) {
        accept.focus();
      }
    }
  }

  function hide() {
    banner.hidden = true;
    banner.scrollTop = 0;
    document.body.classList.remove('has-consent');
    if (prefs) prefs.hidden = true;
    if (settingsButton) settingsButton.setAttribute('aria-expanded', 'false');
    if (lastFocus && typeof lastFocus.focus === 'function') {
      try {
        lastFocus.focus({ preventScroll: true });
      } catch (e) {}
    }
  }

  banner.addEventListener('click', function (event) {
    var button = event.target.closest ? event.target.closest('[data-consent-choice]') : null;
    if (!button || !banner.contains(button)) return;

    var choice = button.getAttribute('data-consent-choice');
    if (choice === 'all') {
      decide(true, true, true, 'banner');
    } else if (choice === 'essential') {
      decide(false, false, false, 'banner');
    } else if (choice === 'settings') {
      /* Disclosure semantics: the same control collapses it again. */
      if (prefs && !prefs.hidden) {
        collapsePrefs();
        return;
      }
      openPrefs(true);
      var firstToggle = prefs ? prefs.querySelector('[data-consent-toggle]') : null;
      if (firstToggle) {
        try {
          firstToggle.focus({ preventScroll: true });
        } catch (e) {}
      }
    } else if (choice === 'save') {
      decide(
        !!(analyticsToggle && analyticsToggle.checked),
        !!(personalizationToggle && personalizationToggle.checked),
        !!(marketingToggle && marketingToggle.checked),
        'preferences_panel'
      );
    } else if (choice === 'collapse') {
      collapsePrefs();
    }
  });

  /* "Cookie settings" in the footer re-opens the banner, not a modal, and opens
     the panel on the stored choice so a withdrawal is one click. */
  document.addEventListener('click', function (event) {
    var opener = event.target.closest ? event.target.closest('[data-consent-open]') : null;
    if (!opener) return;
    event.preventDefault();
    var current = decision();
    show(current && current.expired ? 'renew' : 'first');
    openPrefs(true);
  });

  /* Escape closes the preferences panel only; the question itself still needs
     an answer, because rejecting is as easy as accepting. */
  banner.addEventListener('keydown', function (event) {
    if (event.key === 'Escape' && prefs && !prefs.hidden) {
      collapsePrefs();
    }
  });

  function init() {
    var current = decision();
    if (!current) {
      show('first');
      return;
    }
    if (!current.expired) return;   /* Honour a valid saved choice silently. */
    expire(current);
    show('renew');
  }

  init();
})();
