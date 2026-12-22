/* SIAL Accountants - one handler for every lead form on the site.
   Loaded once for all pages from partials/_scripts.html, so a new form on a new
   page costs zero extra JavaScript.

   Markup contract:
     <form data-lead-form
           action="https://api.../api/v1/public/leads"
           method="post"
           data-form-key="free_consultation|enquiry_card|contact_enquiry"
           data-recaptcha-site-key="6Ld..."
           data-source-page="/sector/gp-partners/"
           data-lead-endpoint="https://api.../api/v1/public/leads">

   Every form posts JSON to the CRM API (data-lead-endpoint): the submission is
   stored as a lead there, scored there, and shown to staff there. The action
   attribute repeats the same URL only so a browser without JavaScript reaches
   the API instead of hanging on the marketing page.

   The four core fields are mapped to their API names below; every other named
   field is forwarded as-is (see collect()), so markup can gain a field without
   touching this file. Multi-select services arrive as name="services". The
   honeypot is name="company" and must stay visually hidden, never required.

   On a 2xx the handler shows the thank-you and, unless the API answered
   accepted:false, pushes one `sial_form_success` event to dataLayer for GA4
   (see the GA4 block just below): form_type is `free_consultation`, `contact`,
   `contact_pop`, `sector_enquiry` or `booking`, form_page_path is
   location.pathname. */

/* GA4 success contract. The API owns the inbox and the spam verdict; GA4 owns
   the funnel, so the browser reports an accepted submission once per form and
   never on the error path. Each surface has its own type so a report can tell
   where the form was submitted: the inline free consultation card in the hero
   of every sector and service page reports as `free_consultation`, the /contact/
   page form as `contact`, the contact popup dialog as `contact_pop` and the
   detailed form on sector and service pages as `sector_enquiry`.

   The mapping is keyed on data-form-key, the same enum the backend validates
   (libs/contracts/models/form_submission.py, FORM_KEYS), so a form that gains a
   key on one side is visibly missing here rather than silently miscounted.
   The popup shares the `free_consultation` key with the hero card (the CRM
   enum has no separate popup key), so its type is resolved from the DOM in
   sialFormType() by checking whether the form sits inside #consultModal. */
(function () {
  'use strict';

  var GA4_FORM_TYPES = {
    free_consultation: 'free_consultation',
    contact_enquiry: 'contact',
    enquiry_card: 'sector_enquiry',
    /* A confirmed booking is its own conversion, not an enquiry: keeping the
       key here mirrors FORM_KEYS on the backend and stops a booking being
       counted as a contact form in GA4. */
    booking_request: 'booking'
  };

  /* Written by track.js and consent.js, read here: same key, so the banner and
     this queue can never disagree about whether analytics is allowed. A choice
     older than its six months is not permission: track.js treats it the same
     way, so a replayed conversion cannot outlive the decision behind it. */
  var CONSENT_KEY = 'sial_cs_v1';
  var CONSENT_MONTHS = 6;
  var PENDING_KEY = 'sial_pending_conversions';
  var MAX_PENDING = 8;

  function analyticsGranted() {
    try {
      var raw = window.localStorage.getItem(CONSENT_KEY);
      var consent = raw ? JSON.parse(raw) : null;
      if (!consent || consent.analytics !== true) return false;
      if (consent.status === 'expired') return false;
      var expires = Date.parse(consent.expires_at || '');
      if (isNaN(expires)) {
        var decided = Date.parse(consent.decided_at || consent.ts || '');
        if (isNaN(decided)) return true;
        var base = new Date(decided);
        base.setMonth(base.getMonth() + CONSENT_MONTHS);
        expires = base.getTime();
      }
      return expires > Date.now();
    } catch (e) {
      return false;
    }
  }

  function readPending() {
    try {
      var list = JSON.parse(window.sessionStorage.getItem(PENDING_KEY) || '[]');
      return Object.prototype.toString.call(list) === '[object Array]' ? list : [];
    } catch (e) {
      return [];
    }
  }

  function writePending(list) {
    try {
      window.sessionStorage.setItem(PENDING_KEY, JSON.stringify(list.slice(-MAX_PENDING)));
    } catch (e) {}
  }

  /* A push into the local queue: no storage and no network here, so it is safe
     before the visitor has answered the banner. GTM reads the event and
     Consent Mode decides whether the GA4 tag may send it. */
  window.trackSialFormSuccess = function (formType) {
    var entry = {
      event: 'sial_form_success',
      form_type: formType,
      form_page_path: window.location.pathname
    };
    window.dataLayer = window.dataLayer || [];
    window.dataLayer.push(entry);
    /* Consent Mode drops the hit while storage is denied, so an enquiry filed
       before the banner was answered would vanish even if the visitor accepts
       a minute later. Keep the entry for the rest of the session instead: the
       buffer is local, carries no identifier, and is replayed only once the
       decision is granted. */
    if (!analyticsGranted()) writePending(readPending().concat(entry));
  };

  /* Replays buffered conversions exactly once. Called when track.js announces
     the decision and on load, so a reload in the same tab flushes too.
     sessionStorage is the boundary on purpose: a conversion older than the tab
     belongs in the first-party count, not in GA4. */
  window.flushSialFormSuccess = function () {
    if (!analyticsGranted()) return;
    var pending = readPending();
    if (!pending.length) return;
    writePending([]);
    for (var i = 0; i < pending.length; i++) {
      window.dataLayer.push(pending[i]);
    }
  };

  document.addEventListener('sial:consent', function () {
    window.flushSialFormSuccess();
  });
  window.flushSialFormSuccess();

  window.sialFormType = function (formKey, form) {
    /* The contact popup renders the shared contact form with the
       free_consultation key, so the surface comes from the markup: a form
       inside the #consultModal dialog is the popup, everything else carrying
       that key is the inline hero card. */
    if (formKey === 'free_consultation' && form && typeof form.closest === 'function' &&
        form.closest('#consultModal')) {
      return 'contact_pop';
    }
    return Object.prototype.hasOwnProperty.call(GA4_FORM_TYPES, formKey)
      ? GA4_FORM_TYPES[formKey]
      : '';
  };
})();

(function () {
  'use strict';

  var forms = document.querySelectorAll('[data-lead-form]');
  if (!forms.length) return;

  var FIELD_MAP = {
    first: 'first_name',
    last: 'last_name',
    phone: 'telephone',
    email: 'email',
    practice: 'practice_name',
    sector: 'sector',
    message: 'message'
  };

  var FALLBACK_ERROR = 'Something went wrong sending that. Call 0208 532 9999 and we will pick it up.';

  function uid() {
    if (window.crypto && typeof crypto.randomUUID === 'function') return crypto.randomUUID();
    return 'f' + Date.now().toString(36) + Math.random().toString(36).slice(2, 10);
  }

  /* Pull a human sentence out of the API envelope: the platform sends
     {error, error_code, details} and FastAPI's own validation sends {detail:"…"}
     or a 422 array. */
  function messageFrom(parsed) {
    if (!parsed) return '';
    if (parsed.errors && parsed.errors.length) {
      return parsed.errors.map(function (err) { return err.message || err.field || ''; })
        .filter(Boolean).join('. ');
    }
    var detail = parsed.error || parsed.detail;
    if (Array.isArray(detail)) {
      return detail.map(function (err) { return (err && err.msg) || ''; })
        .filter(Boolean).join('. ');
    }
    return typeof detail === 'string' ? detail : '';
  }

  /* reCAPTCHA v3 is pulled in on first interaction with a form rather than
     from <head>: a third-party script that every page waits for before it can
     paint costs more than the score it protects. Tokens are minted at submit
     time anyway (they expire after two minutes), so warming the script on
     focus/pointerdown leaves it ready by the time someone presses send.

     The site key is registered for the public domains only. On a loopback
     preview (the docker stack on :8080, build_site.py --serve) Google will not
     mint a token and paints its own "Please complete the reCAPTCHA" challenge
     instead, which nobody can satisfy, so the widget is never loaded there.
     That is not a hole in the guard: the API stores a tokenless submission as
     *unscored*, and the honeypot and fill timer still apply. */
  var captchaLoading = null;

  function captchaApplies() {
    var host = (location.hostname || '').toLowerCase();
    if (!host) return false;
    return host !== 'localhost'
      && host !== '127.0.0.1'
      && host !== '::1'
      && host !== '[::1]'
      && !/\.(localhost|local|test)$/.test(host);
  }

  function loadCaptcha(siteKey) {
    if (!siteKey || !captchaApplies()) return Promise.resolve();
    /* api.js is a stub: it defines ready() and fetches the real release from
       gstatic, and only that release defines execute(). */
    if (window.grecaptcha && typeof window.grecaptcha.ready === 'function') {
      return Promise.resolve();
    }
    if (!captchaLoading) {
      captchaLoading = new Promise(function (resolve) {
        var script = document.createElement('script');
        script.src = 'https://www.google.com/recaptcha/api.js?render=' + encodeURIComponent(siteKey);
        script.async = true;
        script.onload = function () { resolve(); };
        script.onerror = function () { resolve(); };
        document.head.appendChild(script);
        /* A blocked or slow request must never hold up the submit. */
        setTimeout(resolve, 10000);
      });
    }
    return captchaLoading;
  }

  /* reCAPTCHA v3 tokens are single-use and expire after two minutes, so they are
     minted at submit time rather than on load. No key, blocked script or
     failure resolves to an empty token and the post still goes out: the API
     stores an unscored submission rather than refusing a visitor whose browser
     could not reach Google. */
  function captchaToken(siteKey, actionName) {
    return new Promise(function (resolve) {
      if (!siteKey || !captchaApplies()) {
        resolve('');
        return;
      }
      /* One answer, delivered once. A key Google refuses can leave ready()
         never firing, so the token is abandoned on a timer as well: the
         enquiry goes out unscored rather than never going out at all. */
      var settled = false;
      function done(token) {
        if (settled) return;
        settled = true;
        resolve(token || '');
      }
      setTimeout(function () { done(''); }, 20000);
      loadCaptcha(siteKey).then(function () {
        if (!window.grecaptcha || typeof window.grecaptcha.ready !== 'function') {
          done('');
          return;
        }
        /* ready() fires when the gstatic release boots, which is also when
           execute() starts existing. Testing execute() before this raced the
           boot and left every cold submission unscored. */
        window.grecaptcha.ready(function () {
          if (typeof window.grecaptcha.execute !== 'function') {
            done('');
            return;
          }
          window.grecaptcha.execute(siteKey, { action: actionName }).then(
            function (token) { done(token); },
            function () { done(''); }
          );
        });
      });
    });
  }

  /* Build the JSON body. Unknown fields go into `extra` so the backend never
     has to reject a form because the markup grew a field. */
  function collect(form) {
    var data = new FormData(form);
    var payload = { extra: {}, services: data.getAll('services').map(String) };

    Object.keys(FIELD_MAP).forEach(function (key) {
      var value = (data.get(key) || '').toString().trim();
      if (value) payload[FIELD_MAP[key]] = value;
    });

    data.forEach(function (value, key) {
      if (FIELD_MAP[key] || key === 'services' || key === 'company') return;
      if (typeof value === 'string' && value.trim()) payload.extra[key] = value.trim();
    });

    return payload;
  }

  /* Checkbox pill groups cannot use the `required` attribute (it would demand
     every box), so "pick at least one" is enforced here. */
  function groupsValid(form) {
    var firstInvalid = null;

    Array.prototype.forEach.call(form.querySelectorAll('[data-required-group]'), function (group) {
      var chosen = !!group.querySelector('input[type="checkbox"]:checked');
      group.classList.toggle('is-invalid', !chosen);

      var error = group.querySelector('[data-group-error]');
      if (error) error.hidden = chosen;

      if (!chosen && !firstInvalid) firstInvalid = group;
    });

    if (firstInvalid) {
      var box = firstInvalid.querySelector('input[type="checkbox"]');
      if (box) box.focus();
    }

    return !firstInvalid;
  }

  function setBusy(form, busy) {
    var button = form.querySelector('[type="submit"]');
    if (busy) form.setAttribute('aria-busy', 'true');
    else form.removeAttribute('aria-busy');
    if (button) button.disabled = busy;
  }

  Array.prototype.forEach.call(forms, function (form) {
    var status = form.querySelector('[data-form-status]');
    var button = form.querySelector('[type="submit"]');
    var endpoint = form.getAttribute('data-lead-endpoint');
    var siteKey = form.getAttribute('data-recaptcha-site-key') || '';
    var sourcePage = form.getAttribute('data-source-page') || location.pathname;
    var formKey = form.getAttribute('data-form-key') || 'enquiry';
    var gaFormType = typeof window.sialFormType === 'function' ? window.sialFormType(formKey, form) : '';
    /* Keep the markup, not just the text: the contact card's submit button
       carries an inline arrow that textContent would wipe out for good. */
    var submitHTML = button ? button.innerHTML : '';
    var started = Date.now();
    var sending = false;
    var reported = false;

    if (!endpoint) return;

    /* Warm the captcha script on the first sign of intent, so the token round
       trip does not start from cold when the form is submitted. */
    if (siteKey) {
      form.addEventListener('focusin', function () { loadCaptcha(siteKey); }, { once: true });
      form.addEventListener('pointerdown', function () { loadCaptcha(siteKey); }, { once: true });
    }

    function say(message, ok) {
      if (!status) return;
      status.textContent = message;
      status.classList.add('is-visible');
      status.classList.toggle('is-error', !ok);
    }

    form.addEventListener('submit', function (event) {
      event.preventDefault();
      if (sending) return;

      if (!groupsValid(form)) return;
      if (!form.checkValidity()) {
        form.reportValidity();
        return;
      }

      var attribution = window.SialTrack && typeof window.SialTrack.attribution === 'function'
        ? window.SialTrack.attribution()
        : null;

      sending = true;
      setBusy(form, true);
      if (button) button.textContent = 'Sending...';

      var controller = 'AbortController' in window ? new AbortController() : null;
      var timer = controller ? setTimeout(function () { controller.abort(); }, 12000) : 0;
      var signal = controller ? controller.signal : undefined;
      var payload = collect(form);

      payload.form_key = formKey;
      payload.source_page = sourcePage;
      payload.page_url = location.href;
      payload.referrer = document.referrer || '';
      payload.submitted_in_ms = Date.now() - started;
      payload.submitted_at = new Date().toISOString();
      payload.idempotency_key = uid();
      payload.honeypot = (new FormData(form).get('company') || '').toString();

      /* Null until analytics consent is granted; the backend then falls back
         to the posted page_url and referrer. */
      if (attribution) {
        if (attribution.visitor_id) payload.visitor_id = attribution.visitor_id;
        if (attribution.session_id) payload.session_id = attribution.session_id;
        if (attribution.page_view_id) payload.page_view_id = attribution.page_view_id;
        if (attribution.landing) payload.landing = attribution.landing;
      }

      /* The token is minted first and travels in the JSON body: the API verifies
         it once, on the server, and turns a low score into its own spam signal.
         An empty token is sent as such rather than blocking the submit. */
      var request = captchaToken(siteKey, formKey).then(function (token) {
        if (token) payload.recaptcha_token = token;

        return fetch(endpoint, {
          method: 'POST',
          mode: 'cors',
          credentials: 'omit',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
          signal: signal
        });
      });

      request
        .then(function (response) {
          return response.text().then(function (body) {
            var parsed = {};
            try { parsed = body ? JSON.parse(body) : {}; } catch (err) {}
            if (!response.ok) {
              throw new Error(messageFrom(parsed) || FALLBACK_ERROR);
            }
            form.reset();
            /* Report the accepted submission once, and only from here: the
               server said yes, so GA4 counts enquiries rather than clicks.
               accepted:false means the API filed it under spam (honeypot, an
               instant submit or a low reCAPTCHA score) and it must not be
               counted as a conversion, though the visitor is still thanked. */
            if (!reported && gaFormType && parsed.accepted !== false &&
                typeof window.trackSialFormSuccess === 'function') {
              reported = true;
              window.trackSialFormSuccess(gaFormType);
            }
            say('Thanks - your enquiry is with us. We reply within one working day.', true);
            /* Stay blocked after a success so a double click cannot file the
               same enquiry twice; the button is the only visible cue. */
            sending = true;
            form.removeAttribute('aria-busy');
            if (button) {
              button.disabled = true;
              button.textContent = 'Enquiry received';
            }
          });
        })
        .catch(function (error) {
          sending = false;
          setBusy(form, false);
          if (button) button.innerHTML = submitHTML;
          say(error && error.name !== 'AbortError' && error.message ? error.message : FALLBACK_ERROR, false);
        })
        .then(function () {
          if (timer) clearTimeout(timer);
        });
    });
  });
})();

/* Footer newsletter signup. Same API host and attribution as the lead forms,
   but a narrower body: an address plus the optional interest slugs, no name,
   message or idempotency key. The address is the identity, so a repeat signup
   updates the interests instead of creating a second subscriber.

   Markup contract:
     <form data-newsletter
           data-newsletter-endpoint="https://api.../api/v1/public/newsletter"
           data-source-page="/insights/"> */
(function () {
  'use strict';

  var form = document.querySelector('[data-newsletter]');
  if (!form) return;

  var endpoint = form.getAttribute('data-newsletter-endpoint');
  if (!endpoint) return;

  var note = form.querySelector('[data-newsletter-status]');
  var button = form.querySelector('[type="submit"]');
  var submitLabel = button ? button.textContent : '';
  var started = Date.now();
  var sending = false;

  /* Declared here rather than shared with the lead-form IIFE above: each block
     is self-contained so a page that ships only one of them still works. */
  var FALLBACK = 'Sorry, that did not go through. Call 0208 532 9999 and we will add you.';

  function say(message, ok) {
    if (!note) return;
    note.textContent = message;
    note.classList.toggle('is-error', !ok);
  }

  form.addEventListener('submit', function (event) {
    event.preventDefault();
    if (sending) return;

    if (!form.checkValidity()) {
      form.reportValidity();
      return;
    }

    var data = new FormData(form);
    var payload = {
      email: (data.get('email') || '').toString().trim(),
      sectors: data.getAll('sectors').map(String),
      source_page: form.getAttribute('data-source-page') || location.pathname,
      page_url: location.href,
      referrer: document.referrer || '',
      honeypot: (data.get('company') || '').toString(),
      submitted_in_ms: Date.now() - started
    };

    /* Join the signup to the journey track.js recorded, exactly as the enquiry
       forms do. Absent until analytics consent is granted. */
    var attribution = window.SialTrack && typeof window.SialTrack.attribution === 'function'
      ? window.SialTrack.attribution()
      : null;
    if (attribution) {
      if (attribution.visitor_id) payload.visitor_id = attribution.visitor_id;
      if (attribution.session_id) payload.session_id = attribution.session_id;
      if (attribution.page_view_id) payload.page_view_id = attribution.page_view_id;
    }

    sending = true;
    say('', true);
    if (button) {
      button.disabled = true;
      button.textContent = 'Subscribing...';
    }

    fetch(endpoint, {
      method: 'POST',
      mode: 'cors',
      credentials: 'omit',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    })
      .then(function (response) {
        return response.text().then(function (body) {
          var parsed = {};
          try { parsed = body ? JSON.parse(body) : {}; } catch (err) {}
          if (!response.ok) {
            throw new Error(parsed.error || parsed.detail || FALLBACK);
          }
          form.reset();
          say('Thanks - you are on the list. We only send what matters.', true);
          /* Stay blocked so a double click cannot re-post the same address;
             the label is the only visible cue. */
          if (button) button.textContent = 'Subscribed';
        });
      })
      .catch(function (error) {
        sending = false;
        if (button) {
          button.disabled = false;
          button.textContent = submitLabel || 'Subscribe';
        }
        say(error && error.name !== 'AbortError' && error.message ? error.message : FALLBACK, false);
      });
  });
})();

/* Question card -> dialog. Most sector and service pages put the contact form in
   the hero card itself, so there is no dialog on them and this IIFE returns at
   once. The pages that set `consult_modal` (only /services/tax-returns/, whose
   card leads with a video) render the "Submit your question" button and a
   dialog holding the same form. Submitting is not handled here: the dialog's
   form is in the DOM at load, so the lead-form block above already owns it.

   Markup contract:
     [data-consult-open]  - any element that opens #consultModal
     [data-consult-close] - the close button inside the modal
   Escape and a backdrop click close it too. <dialog> keeps focus inside the
   modal while it is open, so only the fallback path (older browsers) has to do
   its own focus handling. */
(function () {
  'use strict';

  var modal = document.getElementById('consultModal');
  if (!modal) return;

  var native = typeof modal.showModal === 'function';
  var panel = modal.querySelector('.profile-modal__panel');
  var lastFocus = null;

  function isOpen() {
    return native ? modal.hasAttribute('open') : modal.classList.contains('is-open');
  }

  function open() {
    if (isOpen()) return;
    lastFocus = document.activeElement;
    if (native) modal.showModal();
    else {
      modal.setAttribute('open', '');
      modal.classList.add('is-open');
    }
    document.body.classList.add('is-locked');
    if (panel) panel.scrollTop = 0;
    var first = modal.querySelector('input:not([type="hidden"])');
    if (first) first.focus({ preventScroll: true });
  }

  function close() {
    if (!isOpen()) return;
    if (native) modal.close();
    else {
      modal.classList.remove('is-open');
      modal.removeAttribute('open');
    }
    document.body.classList.remove('is-locked');
  }

  document.addEventListener('click', function (event) {
    var opener = event.target.closest('[data-consult-open]');
    if (opener) {
      event.preventDefault();
      open();
      return;
    }
    if (event.target.closest('[data-consult-close]')) {
      event.preventDefault();
      close();
    }
  });

  /* The booking wizard's "Send an enquiry" card closes its own dialog and calls
     this to open the contact popup in place, without leaving the page. */
  window.sialOpenContactModal = open;

  /* A click whose target is the dialog itself landed on the backdrop. */
  modal.addEventListener('click', function (event) {
    if (event.target === modal) close();
  });

  modal.addEventListener('close', function () {
    /* The booking dialog may hand over to this popup, so only unlock the page
       when no dialog is still open. */
    if (!document.querySelector('dialog[open]')) {
      document.body.classList.remove('is-locked');
    }
    /* Hand the focus back to the button that opened the dialog, which is what a
       keyboard user expects after dismissing a modal. */
    if (lastFocus && typeof lastFocus.focus === 'function') {
      lastFocus.focus({ preventScroll: true });
    }
  });

  /* Escape is native while the dialog is modal; the fallback needs it too. */
  document.addEventListener('keydown', function (event) {
    if (event.key === 'Escape' && !native && isOpen()) close();
  });
})();
