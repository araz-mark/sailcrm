/* Book a call wizard - the two-column dialog in partials/_booking_modal.html.

   Loaded once for every page from partials/_scripts.html, because the modal
   itself is in base.html and every page carries "Discuss your query" CTAs.

   Markup contract (partials/_booking_modal.html):
     [data-booking-open]           - any CTA that opens #bookingModal
     [data-booking-close]          - the close button inside the modal
     [data-booking-panel]          - one section per screen, in order, with
                                     optional data-eyebrow / data-title /
                                     data-help to fill the header
     [data-booking-step]           - sidebar tracker entries, keyed by step id
     [data-booking-start]          - the primary card on the welcome screen
     [data-booking-form]           - the form inside a panel; its fields are the
                                     step's answers
     [data-booking-profession]     - profession dropdown, filled from
                                     [data-booking-catalog] for the sector
     [data-booking-availability]   - the diary (booking.json availability)
     [data-booking-questions]      - the question set (booking_form.json)
     [data-booking-questions-body] - the container booking.js fills with fields
     [data-booking-recap]          - pills restating sector + profession
     [data-booking-summary]        - the rows on the booked screen
     [data-booking-next|back]      - the footer controls
     [data-booking-status]         - aria-live line that announces a step
     [data-booking-error]          - visible line a failed confirm writes to
     data-booking-api              - booking API base URL (.../api/v1)
     data-booking-site-key         - reCAPTCHA v3 key the confirm is scored with
     data-booking-phone[-display]  - what the error state offers instead
     data-booking-autoopen         - open on load (the /book-a-call/ page)
     data-booking-fallback         - external calendar (static-only deploys)
     data-booking-thanks           - confirmation page slug

   The wizard walks choose -> time -> details -> about -> questions and, as a
   fallback after a confirmed booking when storage refused the record, done.
   Step 1's slots come from GET /public/booking/availability, because Calendly
   is the diary. The answers are autosaved as a draft (POST
   /public/booking/drafts, resumed from GET /draft), and the last panel's button
   books through POST /public/booking/confirm before handing the visitor to the
   confirmation page. Choices live in the form elements themselves, so going to
   and fro never loses work and no separate state object can fall out of step
   with what is shown (the chosen slot is the one exception, kept in
   selectedSlot). */
(function () {
  'use strict';

  var modal = document.getElementById('bookingModal');
  if (!modal) return;

  var native = typeof modal.showModal === 'function';
  var panel = modal.querySelector('.profile-modal__panel');
  var body = modal.querySelector('[data-booking-body]');
  var eyebrowEl = modal.querySelector('[data-booking-eyebrow]');
  var titleEl = modal.querySelector('[data-booking-title]');
  var helpEl = modal.querySelector('[data-booking-help]');
  var statusEl = modal.querySelector('[data-booking-status]');
  var nextBtn = modal.querySelector('[data-booking-next]');
  var backBtn = modal.querySelector('[data-booking-back]');
  var hintEl = modal.querySelector('[data-booking-hint]');
  var footEl = modal.querySelector('[data-booking-foot]');
  var barsEl = modal.querySelector('[data-booking-bars]');
  var errorEl = modal.querySelector('[data-booking-error]');
  var confirmEl = modal.querySelector('#bookingConfirm');
  var confirmBook = confirmEl ? confirmEl.querySelector('[data-confirm-book]') : null;
  var confirmCancel = confirmEl ? confirmEl.querySelector('[data-confirm-cancel]') : null;
  var confirmBack = confirmEl ? confirmEl.querySelector('[data-confirm-back]') : null;
  var confirmClose = confirmEl ? confirmEl.querySelector('[data-confirm-close]') : null;
  var fallback = modal.getAttribute('data-booking-fallback') || '';
  var thanks = modal.getAttribute('data-booking-thanks') || '';
  var sourcePage = modal.getAttribute('data-booking-source') || location.pathname;
  var apiBase = (modal.getAttribute('data-booking-api') || '').replace(/\/+$/, '');
  var siteKey = modal.getAttribute('data-booking-site-key') || '';
  var phoneHref = modal.getAttribute('data-booking-phone') || '';
  var phoneText = modal.getAttribute('data-booking-phone-display') || 'us';
  var autoOpen = modal.hasAttribute('data-booking-autoopen');

  /* The four tracked steps in flow order. "choose" opens the dialog and "done"
     closes a booking when the confirmation page cannot be used. */
  var FLOW = ['time', 'details', 'about', 'questions'];
  var panels = {};
  Array.prototype.forEach.call(modal.querySelectorAll('[data-booking-panel]'), function (el) {
    panels[el.getAttribute('data-booking-panel')] = el;
  });
  if (!panels.choose && !panels.time) return;
  var stepEls = Array.prototype.slice.call(modal.querySelectorAll('[data-booking-step]'));
  var barEls = barsEl ? Array.prototype.slice.call(barsEl.children) : [];
  var currentKey = 'choose';
  var lastFocus = null;
  var busy = false;

  /* The draft is the half-finished wizard on the server; its opaque token lives
     in localStorage so a return visit can resume it. Names, email, phone and
     answers never come back from the browser: GET /draft is asked. */
  var DRAFT_KEY = 'sial_booking_draft';
  var draftToken = '';
  var lastSaved = '';
  var saveTimer = 0;
  var pendingSlot = '';
  var selectedSlot = '';

  function readJson(selector, empty) {
    var el = modal.querySelector(selector);
    if (!el) return empty;
    try {
      return JSON.parse(el.textContent) || empty;
    } catch (error) {
      return empty;
    }
  }

  /* ------------------------------------------------------------------ data -- */
  var detailsForm = modal.querySelector('#bookingDetailsForm');
  var aboutForm = modal.querySelector('#bookingAboutForm');
  var questionsForm = modal.querySelector('#bookingQuestionsForm');
  var questionsBody = modal.querySelector('[data-booking-questions-body]');
  var recapEl = modal.querySelector('[data-booking-recap]');
  var summaryEl = modal.querySelector('[data-booking-summary]');
  var professionSel = modal.querySelector('[data-booking-profession]');
  var profBlock = modal.querySelector('[data-prof-block]');
  var catalog = readJson('[data-booking-catalog]', []);
  var diary = readJson('[data-booking-availability]', {});
  var qConfig = readJson('[data-booking-questions]', null);

  var SLOT_MINUTES = diary.duration_minutes || 30;
  var BASE_ZONE = diary.timezone || 'Europe/London';
  var HORIZON_DAYS = diary.horizon_days || 60;
  var DAY_MS = 86400000;

  function formFor(key) {
    var p = panels[key];
    return p ? p.querySelector('[data-booking-form]') : null;
  }

  /* The diary itself comes from the API. Slots are bucketed by the London date
     the visitor reads on screen, and stored as UTC instants because that is
     what /availability answers with and what /confirm expects back. */
  var slotsByDay = {};
  var loadedRange = null;   /* { from, to, at }: the window already fetched */
  var availabilityLoading = false;
  var availabilityError = false;

  var calendarGrid = modal.querySelector('[data-calendar-grid]');
  var calendarMonth = modal.querySelector('[data-calendar-month]');
  var calendarPrev = modal.querySelector('[data-calendar-prev]');
  var calendarNext = modal.querySelector('[data-calendar-next]');
  var zoneEl = modal.querySelector('[data-calendar-zone]');
  var clockEl = modal.querySelector('[data-calendar-clock]');
  var slotsDayEl = modal.querySelector('[data-slots-day]');
  var slotsList = modal.querySelector('[data-slots-list]');

  /* Every time on screen is office time (Europe/London), never the visitor's own
     zone: one clock for everyone means a visitor abroad and the team reading the
     same row of numbers. The line under the calendar names that zone. */
  var view = null;          /* month on screen: { y, m }, m 0-based */
  var selectedDate = '';    /* YYYY-MM-DD in the diary's time zone */

  /* -------------------------------------------------------------- calendar -- */
  function pad2(value) {
    return value < 10 ? '0' + value : '' + value;
  }

  function dateKey(y, m, d) {
    return y + '-' + pad2(m + 1) + '-' + pad2(d);
  }

  function keyParts(key) {
    var parts = key.split('-');
    return { y: +parts[0], m: +parts[1] - 1, d: +parts[2] };
  }

  /* The wall clock a person reads in `zone` at that instant. */
  function zoneParts(ts, zone) {
    var parts = new Intl.DateTimeFormat('en-GB', {
      timeZone: zone, hour12: false,
      year: 'numeric', month: '2-digit', day: '2-digit',
      hour: '2-digit', minute: '2-digit'
    }).formatToParts(new Date(ts));
    var out = {};
    parts.forEach(function (part) {
      if (part.type !== 'literal') out[part.type] = part.value;
    });
    return { y: +out.year, m: +out.month - 1, d: +out.day, hh: +out.hour % 24, mm: +out.minute };
  }

  /* How many minutes `zone` is ahead of UTC at that instant (60 in BST, 0 in GMT). */
  function zoneOffset(ts, zone) {
    var p = zoneParts(ts, zone);
    var wall = Date.UTC(p.y, p.m, p.d, p.hh, p.mm);
    return wall - Math.floor(ts / 60000) * 60000;
  }

  function todayInDiary() {
    var p = zoneParts(Date.now(), BASE_ZONE);
    return { y: p.y, m: p.m, d: p.d, key: dateKey(p.y, p.m, p.d) };
  }

  /* The instants booked on one London date. Nothing is invented here: a day is
     bookable exactly when the diary has a free slot on it. */
  function slotsFor(key) {
    return slotsByDay[key] || [];
  }

  /* The API answers UTC instants; this turns them into the London dates the
     calendar shows, which is the only place the time zone is applied. */
  function bucketSlots(slots) {
    var next = {};
    (slots || []).forEach(function (iso) {
      var ts = Date.parse(iso);
      if (!ts) return;
      var p = zoneParts(ts, BASE_ZONE);
      var key = dateKey(p.y, p.m, p.d);
      (next[key] || (next[key] = [])).push(ts);
    });
    Object.keys(next).forEach(function (key) {
      next[key].sort(function (a, b) { return a - b; });
    });
    return next;
  }

  /* A fetched window replaces that window and nothing else: a later month is
     fetched on demand without dropping the days already on screen. */
  function mergeSlots(slots, fromKey) {
    var next = bucketSlots(slots);
    Object.keys(slotsByDay).forEach(function (key) {
      if (key >= fromKey) delete slotsByDay[key];
    });
    Object.keys(next).forEach(function (key) {
      slotsByDay[key] = next[key];
    });
  }

  function isoOf(ts) {
    return new Date(ts).toISOString();
  }

  function formatTime(ts) {
    return new Intl.DateTimeFormat('en-GB', {
      timeZone: BASE_ZONE, hour: 'numeric', minute: '2-digit', hour12: true
    }).format(new Date(ts));
  }

  function formatDay(key) {
    var p = keyParts(key);
    return new Intl.DateTimeFormat('en-GB', {
      timeZone: 'UTC', weekday: 'long', day: 'numeric', month: 'long'
    }).format(new Date(Date.UTC(p.y, p.m, p.d, 12)));
  }

  function formatFullDate(ts) {
    return new Intl.DateTimeFormat('en-GB', {
      timeZone: BASE_ZONE, weekday: 'long', day: 'numeric', month: 'long', year: 'numeric'
    }).format(new Date(ts));
  }

  function formatShortDate(ts) {
    return new Intl.DateTimeFormat('en-GB', {
      timeZone: BASE_ZONE, weekday: 'short', day: 'numeric', month: 'short'
    }).format(new Date(ts));
  }

  function formatMonth(y, m) {
    return new Intl.DateTimeFormat('en-GB', {
      timeZone: 'UTC', month: 'long', year: 'numeric'
    }).format(new Date(Date.UTC(y, m, 1, 12)));
  }

  /* The panel names the zone the way a booking page does: the region, then its
     distance from GMT right now, so "UK, Ireland GMT+00:00" in winter becomes
     GMT+01:00 once the clocks go forward. */
  function zoneLabel() {
    var minutes = Math.round(zoneOffset(Date.now(), BASE_ZONE) / 60000);
    var abs = Math.abs(minutes);
    return 'UK, Ireland GMT' + (minutes < 0 ? '-' : '+')
      + pad2(Math.floor(abs / 60)) + ':' + pad2(abs % 60);
  }

  function monthBounds() {
    var today = todayInDiary();
    var last = new Date(Date.UTC(today.y, today.m, today.d) + HORIZON_DAYS * DAY_MS);
    return {
      min: today.y * 12 + today.m,
      max: last.getUTCFullYear() * 12 + last.getUTCMonth()
    };
  }

  function moveMonth(step) {
    if (!view) return;
    var index = view.y * 12 + view.m + step;
    var bounds = monthBounds();
    if (index < bounds.min || index > bounds.max) return;
    view = { y: Math.floor(index / 12), m: index % 12 };
    renderCalendar();
    ensureMonth(view);
  }

  /* ----------------------------------------------------------- availability -- */
  /* One JSON call to the booking API. Rejects with an Error carrying the HTTP
     status and the platform's error_code, so a caller can tell a lost slot from
     a diary that is down without parsing prose. */
  function request(method, path, reqBody, headers) {
    if (!apiBase) return Promise.reject(new Error('Booking is not available right now.'));

    var options = {
      method: method,
      mode: 'cors',
      credentials: 'omit',
      headers: { Accept: 'application/json' }
    };
    if (reqBody !== null && reqBody !== undefined) {
      options.headers['Content-Type'] = 'application/json';
      options.body = JSON.stringify(reqBody);
    }
    if (headers) {
      Object.keys(headers).forEach(function (name) { options.headers[name] = headers[name]; });
    }

    return fetch(apiBase + path, options).then(function (response) {
      return response.text().then(function (text) {
        var data = {};
        try { data = text ? JSON.parse(text) : {}; } catch (ignored) {}
        if (!response.ok) {
          var detail = data.error || data.detail;
          if (Object.prototype.toString.call(detail) === '[object Array]') {
            detail = detail.map(function (item) { return (item && item.msg) || ''; }).join('. ');
          }
          var error = new Error(detail || 'That did not work. Please try again.');
          error.status = response.status;
          error.code = data.error_code || '';
          error.details = data.details || null;
          throw error;
        }
        return data;
      });
    });
  }

  /* 31 days is Calendly's own ceiling for one window, and the service answers
     503 (with Retry-After) when the calendar cannot be read; that is the cue to
     offer the phone number and the external calendar rather than an empty month. */
  var AVAILABILITY_DAYS = 31;
  var AVAILABILITY_TTL_MS = 50000;

  function loadAvailability(fromKey, force) {
    if (!apiBase) {
      availabilityLoading = false;
      availabilityError = true;
      renderCalendar();
      renderSlots(selectedDate);
      return;
    }
    if (availabilityLoading) return;
    if (!force && loadedRange && fromKey >= loadedRange.from
      && Date.now() - loadedRange.at < AVAILABILITY_TTL_MS) {
      applyPendingSlot();
      renderSlots(selectedDate);
      syncControls();
      return;
    }

    availabilityLoading = true;
    availabilityError = false;
    renderCalendar();
    renderSlots(selectedDate);

    request('GET', '/public/booking/availability?from=' + encodeURIComponent(fromKey)
      + '&days=' + AVAILABILITY_DAYS)
      .then(function (data) {
        if (data.timezone) BASE_ZONE = data.timezone;
        if (data.duration_minutes) SLOT_MINUTES = data.duration_minutes;
        mergeSlots(data.slots, fromKey);

        var last = new Date(Date.parse(fromKey + 'T12:00:00Z') + (AVAILABILITY_DAYS - 1) * DAY_MS);
        loadedRange = {
          from: fromKey,
          to: dateKey(last.getUTCFullYear(), last.getUTCMonth(), last.getUTCDate()),
          at: Date.now()
        };

        applyPendingSlot();
        if (!selectedDate) selectedDate = firstOpenDay();
        if (selectedDate) {
          var p = keyParts(selectedDate);
          view = { y: p.y, m: p.m };
        }
        renderCalendar();
        renderSlots(selectedDate);
      })
      .catch(function () {
        availabilityError = true;
        renderCalendar();
        renderSlots(selectedDate);
      })
      .then(function () {
        availabilityLoading = false;
        syncControls();
      });
  }

  /* The visible month is loaded on demand: the first window covers five weeks
     from today, and paging past it fetches the next one rather than pretending
     those days are empty. */
  function ensureMonth(target) {
    if (!target) return;
    var from = dateKey(target.y, target.m, 1);
    var days = new Date(Date.UTC(target.y, target.m + 1, 0)).getUTCDate();
    var to = dateKey(target.y, target.m, days);
    if (loadedRange && from >= loadedRange.from && to <= loadedRange.to) return;
    loadAvailability(from);
  }

  function firstOpenDay() {
    var today = todayInDiary();
    var base = Date.UTC(today.y, today.m, today.d);
    for (var i = 0; i <= HORIZON_DAYS; i += 1) {
      var probe = new Date(base + i * DAY_MS);
      var key = dateKey(probe.getUTCFullYear(), probe.getUTCMonth(), probe.getUTCDate());
      if (slotsFor(key).length) return key;
    }
    return '';
  }

  /* The slot a resumed draft chose, re-selected once its window is loaded. It is
     dropped when the diary no longer offers it, because a stale draft must never
     pretend a taken time is still free. */
  function applyPendingSlot() {
    if (!pendingSlot) return;
    var ts = Date.parse(pendingSlot);
    pendingSlot = '';
    if (!ts) return;

    var p = zoneParts(ts, BASE_ZONE);
    var key = dateKey(p.y, p.m, p.d);
    var iso = isoOf(ts);
    var found = slotsFor(key).some(function (slot) { return isoOf(slot) === iso; });
    if (!found) {
      notify('The time saved with your answers is no longer free. Please choose another.');
      return;
    }

    selectedSlot = iso;
    selectedDate = key;
    view = { y: p.y, m: p.m };
    renderCalendar();
    renderSlots(key);
  }

  /* Shown instead of an empty month when the diary cannot be read: the two ways
     to book that do not depend on this API, and a retry. */
  function availabilityFallback(fromKey) {
    var wrap = document.createElement('p');
    wrap.className = 'bc-slots__empty';
    wrap.appendChild(document.createTextNode('We cannot read the diary right now. '));

    if (phoneHref) {
      var tel = document.createElement('a');
      tel.href = phoneHref;
      tel.textContent = 'Call ' + phoneText;
      wrap.appendChild(tel);
      wrap.appendChild(document.createTextNode(fallback ? ' or ' : '. '));
    }
    if (fallback) {
      var cal = document.createElement('a');
      cal.href = fallback;
      cal.target = '_blank';
      cal.rel = 'noopener';
      cal.textContent = 'use our calendar';
      wrap.appendChild(cal);
      wrap.appendChild(document.createTextNode('. '));
    }

    var retry = document.createElement('button');
    retry.type = 'button';
    retry.className = 'bc-slots__retry';
    retry.setAttribute('data-booking-retry', fromKey || todayInDiary().key);
    retry.textContent = 'Try again';
    wrap.appendChild(retry);
    return wrap;
  }

  function renderCalendar() {
    if (!calendarGrid || !view) return;

    calendarMonth.textContent = formatMonth(view.y, view.m);
    calendarGrid.textContent = '';

    /* Monday-first: shift Sunday (0) to the end of the week. */
    var blanks = (new Date(Date.UTC(view.y, view.m, 1)).getUTCDay() + 6) % 7;
    for (var b = 0; b < blanks; b += 1) {
      var blank = document.createElement('span');
      blank.className = 'bc-day is-blank';
      calendarGrid.appendChild(blank);
    }

    var days = new Date(Date.UTC(view.y, view.m + 1, 0)).getUTCDate();
    var today = todayInDiary().key;

    for (var d = 1; d <= days; d += 1) {
      var key = dateKey(view.y, view.m, d);
      var cell = document.createElement('button');
      cell.type = 'button';
      cell.className = 'bc-day';
      cell.textContent = d;
      cell.setAttribute('data-date', key);
      cell.setAttribute('aria-label', formatDay(key));

      if (key === today) cell.classList.add('is-today');
      if (key === selectedDate) {
        cell.classList.add('is-selected');
        cell.setAttribute('aria-pressed', 'true');
      }
      if (slotsFor(key).length) cell.classList.add('is-open');
      else cell.disabled = true;

      calendarGrid.appendChild(cell);
    }

    var index = view.y * 12 + view.m;
    var bounds = monthBounds();
    if (calendarPrev) calendarPrev.disabled = index <= bounds.min;
    if (calendarNext) calendarNext.disabled = index >= bounds.max;
  }

  function markSlot() {
    if (!slotsList) return;
    Array.prototype.forEach.call(slotsList.querySelectorAll('[data-slot]'), function (btn) {
      var on = btn.getAttribute('data-slot') === selectedSlot;
      btn.classList.toggle('is-selected', on);
      btn.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
  }

  function renderSlots(key) {
    if (!slotsList) return;
    slotsList.textContent = '';
    if (slotsDayEl) slotsDayEl.textContent = key ? formatDay(key) : 'Choose a date';

    if (availabilityError) {
      slotsList.appendChild(availabilityFallback(key));
      syncControls();
      return;
    }

    var list = key ? slotsFor(key) : [];
    if (!list.length) {
      var empty = document.createElement('p');
      empty.className = 'bc-slots__empty';
      if (availabilityLoading) empty.textContent = 'Loading available times...';
      else if (key) empty.textContent = 'That day has no times left. Try another date.';
      else empty.textContent = 'Choose a date to see the times.';
      slotsList.appendChild(empty);
      syncControls();
      return;
    }

    list.forEach(function (instant) {
      var iso = isoOf(instant);
      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'bc-slot' + (iso === selectedSlot ? ' is-selected' : '');
      btn.setAttribute('data-slot', iso);
      btn.setAttribute('aria-pressed', iso === selectedSlot ? 'true' : 'false');
      btn.textContent = formatTime(instant);
      slotsList.appendChild(btn);
    });
    syncControls();
  }

  function selectDate(key) {
    /* A slot belongs to one day: moving to another day drops it, so Next can
       never carry a time from a day the visitor is no longer looking at. */
    if (selectedSlot) {
      var p = zoneParts(Date.parse(selectedSlot), BASE_ZONE);
      if (dateKey(p.y, p.m, p.d) !== key) selectedSlot = '';
    }
    selectedDate = key;
    renderCalendar();
    renderSlots(key);
    if (key) announce(formatDay(key) + ', ' + slotsFor(key).length + ' times');
  }

  /* Opens on the day the visitor already chose, else the first bookable day, so
     the right-hand column is never empty for no reason. The diary is re-read
     when the step is opened again after a while, because Calendly's cache is
     short-lived and a slot may have gone. */
  function initCalendar() {
    if (!calendarGrid) return;

    if (zoneEl) zoneEl.textContent = zoneLabel();
    if (clockEl) {
      clockEl.textContent = '(' + new Intl.DateTimeFormat('en-GB', {
        timeZone: BASE_ZONE, hour: 'numeric', minute: '2-digit', hour12: true
      }).format(new Date()) + ')';
    }

    var today = todayInDiary();
    if (!view) {
      var anchor = selectedDate ? keyParts(selectedDate) : today;
      view = { y: anchor.y, m: anchor.m };
    }
    renderCalendar();

    if (!loadedRange) loadAvailability(today.key);
    else if (Date.now() - loadedRange.at > AVAILABILITY_TTL_MS) loadAvailability(today.key, true);
    else {
      applyPendingSlot();
      renderSlots(selectedDate);
      syncControls();
    }
  }

  /* ------------------------------------------------------------ professions -- */
  function selectedSector() {
    var input = aboutForm ? aboutForm.querySelector('input[name="sector"]:checked') : null;
    return input ? input.value : '';
  }

  function groupFor(sector) {
    for (var i = 0; i < catalog.length; i += 1) {
      if (catalog[i].sector === sector) return catalog[i];
    }
    return null;
  }

  function groupForProfession(id) {
    for (var i = 0; i < catalog.length; i += 1) {
      var list = catalog[i].professions || [];
      for (var j = 0; j < list.length; j += 1) {
        if (list[j].id === id) return catalog[i];
      }
    }
    return null;
  }

  /* A sector owns one profession list, so the dropdown is rebuilt rather than
     left holding the previous sector's answers. */
  function fillProfessions(sector, selected) {
    if (!professionSel) return;
    var group = groupFor(sector);
    if (profBlock) profBlock.hidden = !group;
    professionSel.textContent = '';
    professionSel.appendChild(new Option(group ? 'Please select' : 'Choose a sector first', ''));
    if (!group) {
      professionSel.disabled = true;
      return;
    }
    (group.professions || []).forEach(function (profession) {
      professionSel.appendChild(new Option(profession.label, profession.id));
    });
    professionSel.disabled = false;
    if (selected) professionSel.value = selected;
  }

  /* Opens with the visitor's own answer when the page has one (booking.json
     page_defaults), and honours a sector the browser restored on back-nav. */
  function initProfessions() {
    var defaultId = (aboutForm && aboutForm.getAttribute('data-booking-default')) || '';
    var group = defaultId ? groupForProfession(defaultId) : null;
    var sector = selectedSector() || (group ? group.sector : '');
    if (sector && aboutForm) {
      var radio = aboutForm.querySelector('input[name="sector"][value="' + sector + '"]');
      if (radio) radio.checked = true;
    }
    fillProfessions(sector, group && group.sector === sector ? defaultId : '');
  }

  /* -------------------------------------------------------------- questions -- */
  /* Step 4 is generated, not authored: booking_form.json holds the universal
     questions, a section per profession and the rules that decide what is
     visible. Every answer keeps its stable field id as its input name, so what
     the visitor picks is already the shape a CRM or booking endpoint wants
     (medical_profession, services_required, engagement_timeframe, ...). */
  var QUOTE = (qConfig && qConfig.quote) || {};
  var quoteOn = !!(QUOTE.enabled && QUOTE.url);
  var questionNodes = [];
  var questionsKey = '';

  function mark(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text) node.textContent = text;
    return node;
  }

  function tickIcon() {
    var ns = 'http://www.w3.org/2000/svg';
    var svg = document.createElementNS(ns, 'svg');
    svg.setAttribute('width', '12');
    svg.setAttribute('height', '12');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('fill', 'none');
    svg.setAttribute('stroke', 'currentColor');
    svg.setAttribute('stroke-width', '3.4');
    svg.setAttribute('stroke-linecap', 'round');
    svg.setAttribute('stroke-linejoin', 'round');
    svg.setAttribute('aria-hidden', 'true');
    var path = document.createElementNS(ns, 'path');
    path.setAttribute('d', 'M5 12.5l4.5 4.5L19 7.5');
    svg.appendChild(path);
    return svg;
  }

  function quoteButton(extraClass) {
    var link = document.createElement('a');
    link.className = extraClass || 'bc-q__quote';
    link.href = QUOTE.url;
    link.textContent = QUOTE.label || 'Get a quote';
    return link;
  }

  /* ------------------------------------------------------ custom dropdowns -- */
  /* A native <select> popup is drawn by the OS and cannot be styled, so each
     .bc-select is paired with a listbox button that carries the form's look.
     The real select stays in the DOM, invisible, as the source of truth for
     validation, values and the wizard's own change handlers. */
  var dropdowns = [];
  var dropSeq = 0;

  function chevronIcon() {
    var ns = 'http://www.w3.org/2000/svg';
    var svg = document.createElementNS(ns, 'svg');
    svg.setAttribute('class', 'bc-drop__arw');
    svg.setAttribute('width', '18');
    svg.setAttribute('height', '18');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('fill', 'none');
    svg.setAttribute('stroke', 'currentColor');
    svg.setAttribute('stroke-width', '2.4');
    svg.setAttribute('stroke-linecap', 'round');
    svg.setAttribute('stroke-linejoin', 'round');
    svg.setAttribute('aria-hidden', 'true');
    var path = document.createElementNS(ns, 'path');
    path.setAttribute('d', 'm6 9 6 6 6-6');
    svg.appendChild(path);
    return svg;
  }

  function enhanceSelect(select) {
    if (!select || select.hasAttribute('data-bc-drop')) return;
    select.setAttribute('data-bc-drop', '1');

    var wrap = mark('div', 'bc-drop');
    select.parentNode.insertBefore(wrap, select);
    wrap.appendChild(select);

    var btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'bc-drop__btn';
    btn.setAttribute('aria-haspopup', 'listbox');
    btn.setAttribute('aria-expanded', 'false');
    btn.setAttribute('aria-label', select.getAttribute('aria-label') || select.name || 'Choose an option');
    var label = mark('span', 'bc-drop__label');
    btn.appendChild(label);
    btn.appendChild(chevronIcon());

    var menu = mark('div', 'bc-drop__menu');
    menu.id = 'bcDropMenu' + (dropSeq += 1);
    menu.setAttribute('role', 'listbox');
    menu.setAttribute('aria-label', btn.getAttribute('aria-label'));
    menu.hidden = true;
    btn.setAttribute('aria-controls', menu.id);
    wrap.appendChild(btn);
    wrap.appendChild(menu);

    var drop = {
      select: select, wrap: wrap, btn: btn, label: label, menu: menu, open: false
    };

    function optionButtons() {
      return Array.prototype.slice.call(menu.querySelectorAll('.bc-drop__opt'));
    }

    function focusOption(index) {
      var items = optionButtons();
      if (!items.length) return;
      items[Math.max(0, Math.min(items.length - 1, index))].focus();
    }

    function closeMenu(returnFocus) {
      if (!drop.open) return;
      drop.open = false;
      wrap.classList.remove('is-open');
      wrap.classList.remove('is-up');
      btn.setAttribute('aria-expanded', 'false');
      menu.hidden = true;
      if (returnFocus) btn.focus();
    }

    function buildMenu() {
      menu.textContent = '';
      var selectedAt = -1;
      Array.prototype.forEach.call(select.options, function (opt, index) {
        if (opt.hidden || opt.disabled) return;
        var item = document.createElement('button');
        item.type = 'button';
        item.className = 'bc-drop__opt' + (opt.value === '' ? ' bc-drop__opt--ph' : '');
        item.setAttribute('role', 'option');
        item.setAttribute('data-index', String(index));
        var isSelected = index === select.selectedIndex;
        item.setAttribute('aria-selected', isSelected ? 'true' : 'false');
        item.appendChild(mark('span', 'bc-drop__opt-label', opt.textContent));
        var tick = mark('span', 'bc-drop__tick');
        tick.setAttribute('aria-hidden', 'true');
        tick.appendChild(tickIcon());
        item.appendChild(tick);
        if (isSelected) selectedAt = menu.children.length;
        menu.appendChild(item);
      });
      return selectedAt;
    }

    function openMenu(preferLast) {
      if (select.disabled || drop.open) return;
      closeDropdowns();
      var selectedAt = buildMenu();
      drop.open = true;
      wrap.classList.add('is-open');
      btn.setAttribute('aria-expanded', 'true');
      menu.hidden = false;
      /* The list opens upward when it would be clipped by the panel's scroll
         area below the trigger (the profession picker sits right above the
         footer), so every option stays reachable without hunting for it. */
      var scroller = select.closest('[data-booking-body]');
      var bounds = (scroller || document.documentElement).getBoundingClientRect();
      var trigger = btn.getBoundingClientRect();
      var spaceBelow = bounds.bottom - trigger.bottom - 12;
      var spaceAbove = trigger.top - bounds.top - 12;
      if (spaceBelow < menu.offsetHeight && spaceAbove > spaceBelow) {
        wrap.classList.add('is-up');
      }
      var items = optionButtons();
      if (!items.length) {
        closeMenu(false);
        return;
      }
      focusOption(selectedAt >= 0 ? selectedAt : (preferLast ? items.length - 1 : 0));
    }

    function pick(index) {
      var changed = select.selectedIndex !== index;
      select.selectedIndex = index;
      syncLabel();
      closeMenu(true);
      if (changed) select.dispatchEvent(new Event('change', { bubbles: true }));
    }

    function syncLabel() {
      var opt = select.options[select.selectedIndex] || select.options[0];
      label.textContent = opt ? opt.textContent : '';
      label.classList.toggle('is-placeholder', !select.value);
      btn.disabled = !!select.disabled;
      wrap.classList.toggle('is-disabled', !!select.disabled);
      if (select.disabled) closeMenu(false);
    }

    drop.sync = syncLabel;
    drop.close = closeMenu;

    btn.addEventListener('click', function () {
      if (drop.open) closeMenu(true);
      else openMenu(false);
    });

    btn.addEventListener('keydown', function (event) {
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault();
        openMenu(event.key === 'ArrowUp');
      }
    });

    menu.addEventListener('click', function (event) {
      var item = event.target.closest('.bc-drop__opt');
      if (!item) return;
      pick(parseInt(item.getAttribute('data-index'), 10));
    });

    menu.addEventListener('keydown', function (event) {
      var items = optionButtons();
      var at = items.indexOf(document.activeElement);
      if (event.key === 'ArrowDown') {
        event.preventDefault();
        focusOption(at + 1);
      } else if (event.key === 'ArrowUp') {
        event.preventDefault();
        focusOption(at - 1);
      } else if (event.key === 'Home') {
        event.preventDefault();
        focusOption(0);
      } else if (event.key === 'End') {
        event.preventDefault();
        focusOption(items.length - 1);
      } else if (event.key === 'Escape') {
        event.preventDefault();
        event.stopPropagation();
        closeMenu(true);
      } else if (event.key === 'Tab') {
        closeMenu(false);
      }
    });

    /* The wizard rebuilds the options, hides conditional ones and toggles the
       select's disabled flag, so the trigger re-reads them as they change. */
    if (window.MutationObserver) {
      new MutationObserver(syncLabel).observe(select, {
        childList: true,
        subtree: true,
        attributes: true,
        attributeFilter: ['disabled', 'hidden']
      });
    }

    dropdowns.push(drop);
    syncLabel();
  }

  function closeDropdowns() {
    dropdowns.forEach(function (drop) { drop.close(false); });
  }

  function syncDropdowns() {
    dropdowns.forEach(function (drop) { drop.sync(); });
  }

  function entryFor(name) {
    for (var i = 0; i < questionNodes.length; i += 1) {
      if (questionNodes[i].question.id === name) return questionNodes[i];
    }
    return null;
  }

  function isSelected(entry, option) {
    if (entry.select) return entry.select.value === option.opt.value;
    return !!(option.input && option.input.checked);
  }

  function isAvailable(entry, option) {
    if (entry.select) return !option.optionEl.disabled && !option.optionEl.hidden;
    return !option.label.hidden && !option.input.disabled;
  }

  function addOtherField(entry, field) {
    if (!entry.options.some(function (option) { return option.opt.other; })) return;
    var wrap = mark('div', 'bc-fld bc-q__other');
    var input = document.createElement('input');
    input.type = 'text';
    input.name = entry.question.id + '_other';
    input.className = 'bc-input';
    input.placeholder = 'Please specify';
    wrap.appendChild(input);
    wrap.hidden = true;
    field.appendChild(wrap);
    entry.other = { wrap: wrap, input: input };
  }

  function buildQuestion(question, section) {
    var field = document.createElement('fieldset');
    field.className = 'bc-q';
    field.setAttribute('data-q', question.id);

    var entry = {
      question: question, node: field, fields: [], options: [], select: null,
      other: null, notes: null, num: null
    };

    /* The number is written by renumber(), which counts only the questions
       currently on screen, so a conditional question leaves no gap. */
    var legend = mark('legend', 'bc-qt');
    entry.num = mark('span', 'bc-qn');
    entry.num.setAttribute('aria-hidden', 'true');
    legend.appendChild(entry.num);
    legend.appendChild(document.createTextNode(question.label));
    field.appendChild(legend);

    /* The Get a Quote sentence only makes sense once that page exists, so it
       travels with the same switch as the button itself. */
    var help = question.help || '';
    if (quoteOn && question.quote_help) {
      help = (help ? help + ' ' : '') + question.quote_help;
    }
    if (help) field.appendChild(mark('p', 'bc-qs', help));

    /* The circumstances example is written per profession, so it wins over the
       generic one carried by the universal question. */
    var placeholder = (question.id === 'additional_circumstances'
      && section && section.circumstances_example)
      || question.placeholder || '';

    var options = question.options || [];

    if (question.type === 'text' || question.type === 'number') {
      var wrap = mark('div', 'bc-fld');
      var input = document.createElement('input');
      input.type = question.type;
      input.name = question.id;
      input.className = 'bc-input';
      input.autocomplete = 'off';
      if (question.type === 'number') {
        input.min = '0';
        input.step = '1';
        input.inputMode = 'numeric';
      }
      if (placeholder) input.placeholder = placeholder;
      wrap.appendChild(input);
      field.appendChild(wrap);
      entry.fields.push(input);
    } else if (question.type === 'textarea') {
      var areaWrap = mark('div', 'bc-fld');
      var area = document.createElement('textarea');
      area.name = question.id;
      area.rows = 3;
      area.className = 'bc-area';
      if (placeholder) area.placeholder = placeholder;
      areaWrap.appendChild(area);
      field.appendChild(areaWrap);
      entry.fields.push(area);
    } else if (question.type === 'single') {
      var selWrap = mark('div', 'bc-fld bc-fld--select');
      var select = document.createElement('select');
      select.name = question.id;
      select.className = 'bc-select';
      select.setAttribute('aria-label', question.label);
      select.appendChild(new Option('Please select', ''));
      options.forEach(function (option) {
        var optionEl = new Option(option.label, option.value);
        select.appendChild(optionEl);
        entry.options.push({ opt: option, optionEl: optionEl, label: null, input: null });
      });
      selWrap.appendChild(select);
      field.appendChild(selWrap);
      enhanceSelect(select);
      entry.select = select;
      entry.fields.push(select);
      addOtherField(entry, field);
    } else {
      /* Multiple answers stay real checkboxes inside option buttons: the tick
         state, focus ring and label click are the browser's job, and the
         field names a booking endpoint reads stay unchanged. */
      var opts = mark('div', 'bc-opts');
      options.forEach(function (option) {
        var label = document.createElement('label');
        label.className = 'bc-op';
        var box = document.createElement('input');
        box.type = 'checkbox';
        box.name = question.id;
        box.value = option.value;
        box.className = 'bc-sr';
        var ck = mark('span', 'bc-ck');
        ck.setAttribute('aria-hidden', 'true');
        ck.appendChild(tickIcon());
        label.appendChild(box);
        label.appendChild(mark('span', 'bc-op__t', option.label));
        label.appendChild(ck);
        opts.appendChild(label);
        entry.options.push({ opt: option, optionEl: null, label: label, input: box });
      });
      field.appendChild(opts);
      addOtherField(entry, field);
    }

    var notes = mark('div', 'bc-q__notes');
    field.appendChild(notes);
    entry.notes = notes;

    if (quoteOn && question.quote) field.appendChild(quoteButton());

    return entry;
  }

  function chosenValues(name) {
    var entry = entryFor(name);
    if (!entry) return [];
    if (entry.select) return entry.select.value && !entry.select.disabled ? [entry.select.value] : [];
    var values = [];
    entry.options.forEach(function (option) {
      if (option.input.checked && !option.input.disabled) values.push(option.input.value);
    });
    return values;
  }

  /* A rule is { question, in: [values] } and passes when any chosen value of
     that question is in the list, which covers single and multiple selection
     with one shape. */
  function ruleMatches(rule) {
    if (!rule || !rule.question) return true;
    var wanted = rule['in'] || [];
    var values = chosenValues(rule.question);
    for (var i = 0; i < values.length; i += 1) {
      if (wanted.indexOf(values[i]) !== -1) return true;
    }
    return false;
  }

  function fillNotes(entry) {
    if (!entry.notes) return;
    entry.options.forEach(function (option) {
      if (!isSelected(entry, option) || !isAvailable(entry, option)) return;
      var note = option.opt.note || '';
      var wantsQuote = !!option.opt.quote && quoteOn;
      /* A note that offers the quote facility is useless while that page is
         switched off, so the switch hides the sentence with the button. */
      if (option.opt.quote && !quoteOn) note = '';
      if (note) entry.notes.appendChild(mark('p', 'bc-qnote', note));
      if (wantsQuote) entry.notes.appendChild(quoteButton('bc-q__quote'));
    });
  }

  /* Numbering runs over the visible questions only, so a conditional question
     that stopped applying leaves no gap in the sequence. */
  function renumber() {
    var total = 0;
    questionNodes.forEach(function (entry) {
      if (entry.node.hidden) {
        entry.num.textContent = '';
        return;
      }
      total += 1;
      entry.num.textContent = String(total);
    });
  }

  /* Everything conditional is re-derived here after any change: a question
     whose rule no longer matches is hidden and its controls disabled (so a
     hidden answer can never be validated or submitted), an option that stopped
     applying is unticked, and follow-ups follow their parent. */
  function applyVisibility() {
    questionNodes.forEach(function (entry) {
      var visible = ruleMatches(entry.question.show_if);
      entry.node.hidden = !visible;

      entry.fields.forEach(function (field) { field.disabled = !visible; });

      var shown = 0;
      entry.options.forEach(function (option) {
        /* An option without hide_if always applies; with one, it is kept while
           the rule does NOT match (the rule names when it stops applying). */
        var keep = visible && (!option.opt.hide_if || !ruleMatches(option.opt.hide_if));
        if (entry.select) {
          option.optionEl.hidden = !keep;
          option.optionEl.disabled = !keep;
          if (!keep && entry.select.value === option.opt.value) entry.select.value = '';
        } else {
          option.label.hidden = !keep;
          option.input.disabled = !keep;
          if (!keep && option.input.checked) option.input.checked = false;
        }
        if (keep) shown += 1;
      });

      if (entry.other) {
        var wantsOther = visible && entry.options.some(function (option) {
          return option.opt.other && isSelected(entry, option) && isAvailable(entry, option);
        });
        entry.other.wrap.hidden = !wantsOther;
        entry.other.input.disabled = !wantsOther;
        if (!wantsOther) entry.other.input.value = '';
      }

      if (entry.notes) {
        entry.notes.textContent = '';
        if (visible) fillNotes(entry);
      }

      /* A question with nothing left to choose is not a question. */
      if (entry.options.length && !shown) entry.node.hidden = true;
    });

    renumber();
  }

  /* "None", "Unsure" and "Not applicable" describe the absence of the other
     answers, so they clear the rest of the group and the rest clears them. */
  function applyExclusive(input) {
    if (!input || input.type !== 'checkbox' || !input.checked) return;
    var entry = entryFor(input.name);
    if (!entry || !entry.options.length) return;
    var picked = null;
    entry.options.forEach(function (option) {
      if (option.input === input) picked = option.opt;
    });
    if (!picked) return;
    entry.options.forEach(function (option) {
      if (option.input === input) return;
      if (picked.exclusive || option.opt.exclusive) option.input.checked = false;
    });
  }

  function addQuestions(list, skip, section) {
    (list || []).forEach(function (question) {
      if (skip.indexOf(question.id) !== -1 || question.enabled === false) return;
      var entry = buildQuestion(question, section);
      questionsBody.appendChild(entry.node);
      questionNodes.push(entry);
    });
  }

  /* The list is rebuilt only when the sector or profession actually changes, so
     going back and returning keeps every answer, while switching profession
     drops the block that belonged to the old one. */
  function renderQuestions() {
    if (!qConfig || !questionsForm || !questionsBody) return;
    var key = selectedSector() + '|' + (professionSel ? professionSel.value : '');
    if (key === questionsKey) return;
    questionsKey = key;

    questionsBody.textContent = '';
    questionNodes = [];
    /* Rebuilt questions retire their old dropdowns so the registry only ever
       holds controls that are still on screen. */
    dropdowns = dropdowns.filter(function (drop) {
      return drop.select === professionSel || questionsForm.contains(drop.select);
    });

    var section = (qConfig.sections && professionSel && professionSel.value)
      ? qConfig.sections[professionSel.value]
      : null;
    var replaced = (section && section.replaces) || [];

    if (qConfig.intro) questionsBody.appendChild(mark('p', 'bc-qintro', qConfig.intro));
    addQuestions(qConfig.universal, replaced, section);

    if (section && (section.questions || []).length) {
      questionsBody.appendChild(mark(
        'p',
        'bc-qheading',
        section.title || 'About your work'
      ));
      addQuestions(section.questions, [], section);
    }

    applyVisibility();
    syncControls();
  }

  /* The structured answer set, keyed by the ids in booking_form.json. */
  function collectAnswers() {
    var answers = {};
    var sector = selectedSector();
    if (sector) answers.sector = sector;
    if (professionSel && professionSel.value) answers.medical_profession = professionSel.value;

    questionNodes.forEach(function (entry) {
      var question = entry.question;
      if (entry.node.hidden) return;

      if (question.type === 'multi') {
        var picked = [];
        entry.options.forEach(function (option) {
          if (option.input.checked && !option.input.disabled) picked.push(option.input.value);
        });
        if (picked.length) answers[question.id] = picked;
      } else if (question.type === 'single') {
        if (entry.select && entry.select.value) answers[question.id] = entry.select.value;
      } else if (entry.fields[0]) {
        var value = entry.fields[0].value.trim();
        if (value) answers[question.id] = value;
      }

      if (entry.other && !entry.other.wrap.hidden) {
        var otherText = entry.other.input.value.trim();
        if (otherText) answers[question.id + '_other'] = otherText;
      }
    });

    return answers;
  }

  /* ----------------------------------------------------------------- draft -- */
  /* A draft is the half-finished wizard on the server: created once the
     profession is answered, patched on every later change and confirmed at the
     end. Nothing here creates a lead (D7), and the browser only ever holds the
     opaque token. */
  function draftStore(value) {
    try {
      if (value === null) window.localStorage.removeItem(DRAFT_KEY);
      else window.localStorage.setItem(DRAFT_KEY, value);
    } catch (ignored) {}
  }

  function draftStored() {
    try {
      return window.localStorage.getItem(DRAFT_KEY) || '';
    } catch (ignored) {
      return '';
    }
  }

  function splitName(full) {
    var parts = (full || '').trim().split(/\s+/);
    if (!parts.length || !parts[0]) return { first_name: '', last_name: '' };
    return { first_name: parts[0], last_name: parts.slice(1).join(' ') };
  }

  function contactBlock() {
    if (!detailsForm) return null;
    var location = detailsForm.querySelector('input[name="location"]:checked');
    var name = splitName(detailsForm.querySelector('[name="name"]').value);
    return {
      first_name: name.first_name,
      last_name: name.last_name,
      email: (detailsForm.querySelector('[name="email"]').value || '').trim(),
      telephone: (detailsForm.querySelector('[name="telephone"]').value || '').trim(),
      method: location ? location.value : ''
    };
  }

  /* A contact block is only sent once the email could plausibly be one: the
     API refuses an incomplete address, and an autosave must never turn a
     half-typed "ali@" into an error the visitor sees. */
  var EMAIL_LIKE = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

  function draftPayload() {
    /* The wizard is opened from any page, so the page it was opened on and the
       page the visitor arrived from travel with every save. The API keeps them
       as the lead's tracking evidence and silently drops anything that is not
       an http(s) URL. */
    var payload = {
      source_page: sourcePage,
      page_url: location.href,
      referrer: document.referrer || null
    };
    if (professionSel && professionSel.value) payload.profession = professionSel.value;
    if (draftToken) payload.token = draftToken;

    if (selectedSlot) payload.slot_start = selectedSlot;

    var contact = contactBlock();
    if (contact && (!contact.email || EMAIL_LIKE.test(contact.email))) {
      payload.method = contact.method;
      payload.contact = {
        first_name: contact.first_name,
        last_name: contact.last_name,
        email: contact.email,
        telephone: contact.telephone
      };
    }

    var answers = collectAnswers();
    if (Object.keys(answers).length) payload.answers = answers;
    return payload;
  }

  /* Autosave is debounced because each save re-checks the slot against the
     diary; an immediate save is the one the final button awaits. */
  function saveDraft(immediate) {
    if (!apiBase || busy) return Promise.resolve(null);
    var payload = draftPayload();
    if (!payload.profession) return Promise.resolve(null);

    var signature = JSON.stringify(payload);
    if (!immediate && signature === lastSaved) return Promise.resolve(null);

    clearTimeout(saveTimer);
    saveTimer = 0;

    if (!immediate) {
      saveTimer = setTimeout(function () {
        saveTimer = 0;
        sendDraft(payload);
      }, 900);
      return Promise.resolve(null);
    }
    return sendDraft(payload);
  }

  function sendDraft(payload) {
    return request('POST', '/public/booking/drafts', payload).then(function (data) {
      if (data && data.token) {
        draftToken = data.token;
        draftStore(data.token);
      }
      lastSaved = JSON.stringify(payload);
      return data;
    }, function (error) {
      /* An expired or unknown draft is not something the visitor has to solve:
         drop the token and let the next save create a fresh one. Any other
         refusal (an answer the API would not store, a slot that went) leaves
         the draft in place, because it is still the same booking. */
      var code = (error && error.code) || '';
      if (error && (error.status === 404 || code === 'DRAFT_NOT_FOUND' || code === 'DRAFT_EXPIRED')) {
        draftToken = '';
        draftStore(null);
        lastSaved = '';
      }
      return null;
    });
  }

  /* The saved answers are put back into the assembled question fields, which is
     why this runs after renderQuestions() has rebuilt them. The API stores every
     answer as a list, single-choice ones included. */
  function applyAnswers(answers) {
    if (!answers || !questionsForm) return;
    questionNodes.forEach(function (entry) {
      var id = entry.question.id;
      var value = answers[id];
      var extra = answers[id + '_other'];
      if (value === undefined && extra === undefined) return;

      var picked = Object.prototype.toString.call(value) === '[object Array]'
        ? value
        : (value === undefined || value === null ? [] : [String(value)]);

      if (entry.select) {
        var wanted = picked.length ? String(picked[0]) : '';
        var known = entry.options.some(function (option) { return option.opt.value === wanted; });
        entry.select.value = known ? wanted : '';
      } else if (entry.options.length) {
        entry.options.forEach(function (option) {
          option.input.checked = picked.indexOf(option.input.value) !== -1;
        });
      } else if (entry.fields[0] && value !== undefined) {
        entry.fields[0].value = String(value);
      }

      if (entry.other && extra) {
        entry.other.input.value = String(extra);
        entry.other.wrap.hidden = false;
      }
    });
    applyVisibility();
    syncControls();
  }

  function fillDraft(state) {
    if (!state || state.status !== 'draft') {
      draftStore(null);
      return;
    }

    var contact = state.contact || {};
    if (state.profession && professionSel) {
      var group = groupForProfession(state.profession);
      if (group) {
        if (aboutForm) {
          var radio = aboutForm.querySelector('input[name="sector"][value="' + group.sector + '"]');
          if (radio) radio.checked = true;
        }
        fillProfessions(group.sector, state.profession);
        questionsKey = '';
        renderQuestions();
      }
    }

    if (detailsForm) {
      var full = [contact.first_name || '', contact.last_name || ''].join(' ').trim();
      if (full) detailsForm.querySelector('[name="name"]').value = full;
      if (contact.email) detailsForm.querySelector('[name="email"]').value = contact.email;
      if (contact.telephone) detailsForm.querySelector('[name="telephone"]').value = contact.telephone;
      if (state.method) {
        var methodInput = detailsForm.querySelector('input[name="location"][value="' + state.method + '"]');
        if (methodInput) methodInput.checked = true;
      }
    }

    applyAnswers(state.answers || {});
    syncPhoneRequirement();

    if (state.slot_start) {
      var ts = Date.parse(state.slot_start);
      pendingSlot = ts ? isoOf(ts) : '';
    }
    syncControls();
  }

  var resumeAsked = false;

  function resumeDraft() {
    if (resumeAsked || !apiBase) return;
    resumeAsked = true;

    var token = draftStored();
    if (!token) return;
    draftToken = token;

    request('GET', '/public/booking/draft', null, { 'X-Booking-Draft': token })
      .then(fillDraft, function (error) {
        /* 404/400 means the fortnight is up or the token was invented; either
           way there is nothing to resume and the visitor starts clean. */
        if (!error || error.status === 404 || error.status === 400) {
          draftToken = '';
          draftStore(null);
        }
      });
  }

  /* ----------------------------------------------------------------- errors -- */
  function notify(message) {
    if (!errorEl) return;
    errorEl.textContent = message || '';
    errorEl.hidden = !message;
    if (message) announce(message);
  }

  /* The same sentence plus the two ways to book that do not depend on the API. */
  function notifyWithWays(message) {
    if (!errorEl) return;
    errorEl.textContent = '';
    errorEl.hidden = false;
    errorEl.appendChild(document.createTextNode(message + ' '));

    if (phoneHref) {
      var tel = document.createElement('a');
      tel.href = phoneHref;
      tel.textContent = 'Call ' + phoneText;
      errorEl.appendChild(tel);
      errorEl.appendChild(document.createTextNode(fallback ? ' or ' : '.'));
    }
    if (fallback) {
      var cal = document.createElement('a');
      cal.href = fallback;
      cal.target = '_blank';
      cal.rel = 'noopener';
      cal.textContent = 'book on our calendar';
      errorEl.appendChild(cal);
      errorEl.appendChild(document.createTextNode('.'));
    }
    announce(message);
  }

  /* A phone call needs a number we can dial; every other method does not. The
     field only shows for a telephone call, so it is hidden (and not required)
     until that card is picked. */
  function syncPhoneRequirement() {
    if (!detailsForm) return;
    var phone = detailsForm.querySelector('[name="telephone"]');
    var field = modal.querySelector('[data-phone-field]');
    var choice = detailsForm.querySelector('input[name="location"]:checked');
    var needed = !!choice && choice.value === 'phone';
    if (phone) phone.required = needed;
    if (field) field.hidden = !needed;
  }

  /* ---------------------------------------------------------------- confirm -- */
  /* reCAPTCHA v3 is pulled in on demand, not from <head>: a third-party script
     every page waits for before it can paint costs more than the score it
     protects. Tokens are single-use and expire after two minutes, so one is
     minted at the moment the button is pressed.

     The key is registered for the public domains only, so on a loopback
     preview (the docker stack on :8080) Google refuses to mint a token and
     paints its own "Please complete the reCAPTCHA" challenge, which nobody can
     satisfy. Not loading the widget there keeps the wizard usable: the API
     skips the check when no secret is configured in development. */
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

  function loadCaptcha(key) {
    if (!key || !captchaApplies()) return Promise.resolve();
    /* api.js is a stub: it defines ready() and fetches the real release from
       gstatic, and only that release defines execute(). Guarding on execute()
       here appended a second script tag on every call. */
    if (window.grecaptcha && typeof window.grecaptcha.ready === 'function') {
      return Promise.resolve();
    }
    if (!captchaLoading) {
      captchaLoading = new Promise(function (resolve) {
        var script = document.createElement('script');
        script.src = 'https://www.google.com/recaptcha/api.js?render=' + encodeURIComponent(key);
        script.async = true;
        script.onload = function () { resolve(); };
        script.onerror = function () {
          /* Google's script itself did not load: a blocker, or a CSP. */
          if (window.console && console.warn) console.warn('booking: reCAPTCHA script failed to load');
          resolve();
        };
        document.head.appendChild(script);
        setTimeout(resolve, 10000);
      });
    }
    return captchaLoading;
  }

  function captchaToken(key, actionName) {
    return new Promise(function (resolve) {
      if (!key || !captchaApplies()) { resolve(''); return; }
      /* One answer, delivered once: a key Google refuses can leave ready()
         never firing, and a stuck token must not strand the wizard. The
         ceiling has to cover a cold cache, where api.js only queues ready()
         and the release script still has to arrive from gstatic. */
      var settled = false;
      function done(token) {
        if (settled) return;
        settled = true;
        resolve(token || '');
      }
      setTimeout(function () {
        if (window.console && console.warn) console.warn('booking: reCAPTCHA token timed out');
        done('');
      }, 20000);
      loadCaptcha(key).then(function () {
        if (!window.grecaptcha || typeof window.grecaptcha.ready !== 'function') {
          if (window.console && console.warn) console.warn('booking: reCAPTCHA script unavailable');
          done('');
          return;
        }
        /* Testing execute() before ready() races the gstatic boot and gave up
           in the same tick, so every cold visit sent an empty token. */
        window.grecaptcha.ready(function () {
          if (typeof window.grecaptcha.execute !== 'function') {
            done('');
            return;
          }
          window.grecaptcha.execute(key, { action: actionName }).then(
            function (token) { done(token); },
            function (error) {
              /* Domain/key mismatch lands here; Google states the reason in the
                 console, which is what makes a "missing token" diagnosable. */
              if (window.console && console.warn) console.warn('booking: reCAPTCHA execute failed', error);
              done('');
            }
          );
        });
      });
    });
  }

  function setBusy(value) {
    busy = value;
    if (value) modal.setAttribute('aria-busy', 'true');
    else modal.removeAttribute('aria-busy');
    syncControls();
  }

  function confirmBooking(skipQuestions) {
    if (busy) return;

    /* A static-only build has no booking API: the external calendar is still a
       real booking, which is exactly what this branch did before. */
    if (!apiBase) {
      fallbackToCalendar();
      return;
    }

    if (!selectedSlot) {
      notify('Choose a time for your call before confirming.');
      show('time', true);
      return;
    }
    if (detailsForm && !detailsForm.checkValidity()) {
      show('details', true);
      detailsForm.reportValidity();
      return;
    }

    notify('');
    setBusy(true);
    announce('Booking your call');

    /* The answers live in the draft, so the confirm cannot disagree with what
       was autosaved: this last save is awaited before the call is made. The
       captcha token is minted at the same time rather than after the save:
       the two calls are independent, so the visitor waits once, not twice. */
    var saved = saveDraft(true).then(function () {
      if (!draftToken) {
        var missing = new Error('We could not save your answers.');
        missing.code = 'NO_DRAFT';
        throw missing;
      }
    });
    var tokenReady = captchaToken(siteKey, 'booking_confirm');
    Promise.all([saved, tokenReady]).then(function (results) {
      var token = results[1];
      /* A page that ships the key but cannot mint a token (ad blocker, Google
         rejecting the key's domain) would otherwise spend a confirm attempt on
         a request the API must refuse. Say what to do instead. */
      if (!token && siteKey && captchaApplies()) {
        var blocked = new Error('We could not load the security check. Turn off any ad blocker, reload the page and try again.');
        blocked.code = 'CAPTCHA_EMPTY';
        throw blocked;
      }
      return request('POST', '/public/booking/confirm', {
        token: draftToken,
        consent: true,
        skip_questions: !!skipQuestions,
        recaptcha_token: token
      }, { 'X-Booking-Draft': draftToken });
    }).then(function (booking) {
      onBooked(booking);
    }, function (error) {
      onConfirmError(error);
    }).then(function () {
      setBusy(false);
    });
  }

  function onBooked(booking) {
    var contact = contactBlock();
    var record = {
      slot_start: booking.start_utc,
      duration_minutes: booking.duration_minutes || SLOT_MINUTES,
      zone: zoneLabel(),
      location: contact ? contact.method : '',
      name: contact ? [contact.first_name, contact.last_name].join(' ').replace(/\s+/g, ' ').trim() : '',
      email: contact ? contact.email : '',
      booking_ref: booking.booking_ref || ''
    };

    /* The confirmation page reads this one record; it is never put in a URL,
       because content.md forbids names, emails and answers in a query string. */
    var kept = true;
    try {
      window.sessionStorage.setItem('sial_booking', JSON.stringify(record));
    } catch (ignored) {
      kept = false;
    }

    draftToken = '';
    draftStore(null);

    if (typeof window.trackSialFormSuccess === 'function') {
      window.trackSialFormSuccess('booking');
    }

    if (kept && thanks) {
      announce('Booking confirmed');
      window.location.assign(thanks);
      return;
    }

    /* Storage refused: the booking exists, so say so here rather than sending
       the visitor to a page that would deny it. */
    announce('Booking confirmed');
    notify('');
    show('done', true);
  }

  function onConfirmError(error) {
    var code = (error && error.code) || '';

    if (code === 'SLOT_UNAVAILABLE') {
      notify('That time was just taken. Choose another slot - everything else is kept.');
      pendingSlot = '';
      selectedSlot = '';
      loadedRange = null;
      show('time', true);
      loadAvailability(todayInDiary().key, true);
      return;
    }
    if (code === 'BOOKING_ALREADY_CONFIRMED') {
      notifyWithWays('This call is already booked. Check your email for the invitation, or');
      return;
    }
    if (code === 'BOOKING_IN_PROGRESS') {
      notifyWithWays('We are still confirming your call. Give it a minute and check your email, or');
      return;
    }
    if (code === 'BOOKING_UNCERTAIN') {
      notifyWithWays('We have your request. We will confirm it by phone shortly, or');
      return;
    }

    if (code === 'CAPTCHA_EMPTY') {
      notifyWithWays(error.message);
      return;
    }

    /* Confirm is limited to 5 attempts a minute per visitor; now that the 429
       carries CORS headers the wizard can say so instead of a generic failure. */
    if (error && error.status === 429) {
      notifyWithWays('Too many booking attempts just now. Wait a minute and try again, or');
      return;
    }

    /* A 503 is the API saying it cannot safely take a booking (verifier or
       calendar unavailable). Show its own wording instead of a generic line. */
    if (error && (error.status === 503 || code === 'BOOKING_UNAVAILABLE'
      || code === 'CALENDAR_UNAVAILABLE')) {
      notifyWithWays(error.message || 'Online booking is temporarily unavailable.');
      return;
    }

    /* Validation names the field the API refused; each one belongs to a step. */
    if (error && error.status === 400) {
      var field = error.details && error.details.field ? String(error.details.field) : '';
      notify(error.message || 'Please check your details and try again.');
      if (field.indexOf('contact.') === 0 || field === 'method') show('details', true);
      else if (field === 'slot_start') show('time', true);
      else if (field === 'profession') show('about', true);
      return;
    }

    if (code === 'DRAFT_NOT_FOUND' || code === 'DRAFT_EXPIRED' || code === 'NO_DRAFT') {
      draftToken = '';
      draftStore(null);
      notifyWithWays('Your booking session ended. Start again, or');
      show('choose', true);
      return;
    }

    notifyWithWays('We could not complete the booking.');
  }

  /* ---------------------------------------------------------------- wizard -- */
  function isOpen() {
    return native ? modal.hasAttribute('open') : modal.classList.contains('is-open');
  }

  function announce(message) {
    if (statusEl) statusEl.textContent = message || '';
  }

  function flowPosition(key) {
    return FLOW.indexOf(key);
  }

  function stepValid(key) {
    if (key === 'choose' || key === 'done') return true;
    if (key === 'time') return !!selectedSlot;
    var form = formFor(key);
    return form ? form.checkValidity() : true;
  }

  function methodLabel() {
    if (!detailsForm) return '';
    var choice = detailsForm.querySelector('input[name="location"]:checked');
    if (!choice) return '';
    if (choice.value === 'phone') return 'Telephone call';
    if (choice.value === 'teams') return 'Microsoft Teams';
    if (choice.value === 'zoom') return 'Zoom';
    return '';
  }

  function sectorProfLabel() {
    var group = groupFor(selectedSector());
    if (!group || !professionSel || !professionSel.value) return '';
    var label = '';
    (group.professions || []).forEach(function (profession) {
      if (profession.id === professionSel.value) label = profession.label;
    });
    return label ? group.label + ' \u00b7 ' + label : '';
  }

  function shortSlotText() {
    if (!selectedSlot) return '';
    var ts = Date.parse(selectedSlot);
    return ts ? formatShortDate(ts) + ', ' + formatTime(ts) : '';
  }

  function stepValue(key) {
    if (key === 'time') return shortSlotText();
    if (key === 'details') return methodLabel();
    if (key === 'about') return sectorProfLabel();
    return '';
  }

  /* The rail restates what has been answered so far: tick the finished steps,
     mark the current one and show the value each finished step collected. */
  function syncSteps() {
    var position = currentKey === 'done' ? FLOW.length : flowPosition(currentKey);
    stepEls.forEach(function (el) {
      var key = el.getAttribute('data-booking-step');
      var pos = flowPosition(key);
      var done = currentKey === 'done' || (position >= 0 && pos >= 0 && pos < position);
      var current = position >= 0 && position < FLOW.length && pos === position;
      el.classList.toggle('is-done', done);
      el.classList.toggle('is-current', current);

      var num = el.querySelector('.bc-step__num');
      if (num) num.textContent = done ? '\u2713' : (pos >= 0 ? String(pos + 1) : '');

      var val = el.querySelector('.bc-step__val');
      var sub = el.querySelector('.bc-step__u');
      var text = done ? stepValue(key) : '';
      if (val) {
        val.textContent = text;
        val.hidden = !text;
      }
      if (sub) sub.hidden = !!text;
    });
  }

  function syncBars() {
    if (!barsEl) return;
    var flow = currentKey !== 'choose' && currentKey !== 'done';
    barsEl.hidden = !flow;
    if (!flow) return;
    var position = flowPosition(currentKey);
    barEls.forEach(function (bar, i) {
      bar.classList.toggle('on', i <= position);
    });
  }

  var recapKey = '';

  function syncRecap() {
    if (!recapEl) return;
    var group = groupFor(selectedSector());
    var profLabel = '';
    if (group && professionSel && professionSel.value) {
      (group.professions || []).forEach(function (profession) {
        if (profession.id === professionSel.value) profLabel = profession.label;
      });
    }
    var key = group && profLabel ? group.label + '|' + profLabel : '';
    if (key === recapKey) return;
    recapKey = key;
    recapEl.textContent = '';
    if (!key) {
      recapEl.hidden = true;
      return;
    }
    recapEl.hidden = false;
    recapEl.appendChild(mark('span', '', group.label));
    recapEl.appendChild(mark('span', '', profLabel));
  }

  function renderDoneSummary() {
    if (!summaryEl) return;
    summaryEl.textContent = '';
    var start = selectedSlot ? Date.parse(selectedSlot) : 0;
    var when = start ? formatFullDate(start) + ', ' + formatTime(start) : 'Not chosen';
    var rows = [
      ['Date and time', when],
      ['Length', SLOT_MINUTES + ' minutes'],
      ['How we\u2019ll meet', methodLabel() || 'Not chosen'],
      ['About you', sectorProfLabel() || 'Not chosen']
    ];
    rows.forEach(function (row) {
      var line = document.createElement('div');
      line.appendChild(mark('span', '', row[0]));
      line.appendChild(mark('b', '', row[1]));
      summaryEl.appendChild(line);
    });
  }

  function syncControls() {
    var flow = currentKey !== 'choose' && currentKey !== 'done';
    var valid = stepValid(currentKey);

    if (footEl) footEl.hidden = currentKey === 'choose';
    if (nextBtn) {
      if (currentKey === 'done') {
        nextBtn.disabled = false;
        nextBtn.textContent = 'Close';
      } else {
        nextBtn.disabled = busy || (currentKey !== 'choose' && !valid);
        nextBtn.textContent = busy
          ? 'Booking...'
          : (currentKey === 'questions' ? 'Confirm booking' : 'Next');
      }
    }
    if (backBtn) {
      backBtn.hidden = currentKey === 'choose' || currentKey === 'done';
      backBtn.disabled = busy;
    }
    if (hintEl) {
      hintEl.textContent = flow && !busy && !valid ? 'Please complete the required fields' : '';
    }
    syncBars();
    syncSteps();
    syncRecap();
    syncDropdowns();
  }

  function show(key, moveFocus) {
    if (!panels[key]) return;
    closeDropdowns();
    currentKey = key;

    Object.keys(panels).forEach(function (name) { panels[name].hidden = name !== key; });

    var active = panels[key];
    var title = active.getAttribute('data-title') || '';
    var help = active.getAttribute('data-help') || '';
    var eyebrow = active.getAttribute('data-eyebrow') || '';
    var position = flowPosition(key);
    if (position >= 0) eyebrow = 'Step ' + (position + 1) + ' of ' + FLOW.length;

    if (eyebrowEl) eyebrowEl.textContent = eyebrow;
    if (titleEl && title) titleEl.textContent = title;
    if (helpEl && help) helpEl.textContent = help;

    if (key === 'time') initCalendar();
    if (key === 'details') syncPhoneRequirement();
    if (key === 'questions') renderQuestions();
    if (key === 'done') renderDoneSummary();

    if (body) body.scrollTop = 0;
    syncControls();
    if (title) announce(title);

    if (moveFocus) {
      var target = active.querySelector('.bc-day.is-selected')
        || active.querySelector('.bc-card')
        || active.querySelector('button:not([disabled]), a[href], select:not([disabled]), input:not([disabled]), textarea:not([disabled])');
      if (target) target.focus({ preventScroll: true });
    }
  }

  function advance() {
    if (busy) return;
    if (currentKey === 'choose') {
      show('time', true);
      return;
    }
    if (currentKey === 'done') {
      closeNow();
      return;
    }
    if (currentKey === 'time') {
      if (!selectedSlot) {
        syncControls();
        return;
      }
      show('details', true);
      saveDraft(false);
      return;
    }

    var form = formFor(currentKey);
    if (form && !form.checkValidity()) {
      form.reportValidity();
      return;
    }

    if (currentKey === 'details') {
      show('about', true);
      saveDraft(false);
      return;
    }
    if (currentKey === 'about') {
      /* The profession is the first thing the server needs, so the draft is
         created on leaving this step; every later step patches it. */
      saveDraft(!draftToken);
      show('questions', true);
      return;
    }
    confirmBooking(false);
  }

  function goBack() {
    if (busy) return;
    if (onQuestions() && showConfirm()) return;
    var position = flowPosition(currentKey);
    if (position < 0) return;
    show(position === 0 ? 'choose' : FLOW[position - 1], true);
    saveDraft(false);
  }

  /* No booking API (a static-only deploy): the external calendar is still a real
     booking, with the month the visitor was looking at so they do not have to
     find it again. */
  function fallbackToCalendar() {
    if (!fallback) {
      closeNow();
      return;
    }
    announce('Opening our calendar');
    var url = fallback;
    if (selectedDate) {
      url += (url.indexOf('?') === -1 ? '?' : '&') + 'month=' + selectedDate.slice(0, 7);
    }
    window.location.assign(url);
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
    show(currentKey, true);
    /* Warm Google's reCAPTCHA script while the visitor works through the
       steps, so confirming does not pay for a cold script load. */
    loadCaptcha(siteKey);
  }

  function closeNow() {
    if (!isOpen()) return;
    closeDropdowns();
    if (native) modal.close();
    else {
      modal.classList.remove('is-open');
      modal.removeAttribute('open');
    }
    document.body.classList.remove('is-locked');
    if (currentKey === 'done') currentKey = 'choose';
  }

  /* Backing out of step 4 is where a long list of questions costs the meeting,
     so the close button and Back ask once whether to keep the booking. */
  function close() {
    if (!isOpen()) return;
    if (onQuestions() && showConfirm()) return;
    closeNow();
  }

  function onQuestions() {
    return currentKey === 'questions';
  }

  /* Cancel leaves the visitor on the questions; Go back a step returns to the
     previous step to change details; Book Meeting carries on with whatever
     has been answered, which is the whole point of the prompt. */
  function showConfirm() {
    if (!confirmEl) return false;
    confirmEl.hidden = false;
    if (confirmCancel) confirmCancel.focus({ preventScroll: true });
    return true;
  }

  function hideConfirm() {
    if (confirmEl) confirmEl.hidden = true;
  }

  /* ---------------------------------------------------------------- events -- */
  document.addEventListener('click', function (event) {
    var opener = event.target.closest('[data-booking-open]');
    if (opener) {
      event.preventDefault();
      open();
      return;
    }
    if (event.target.closest('[data-booking-close]')) {
      event.preventDefault();
      close();
    }
  });

  /* A click anywhere else folds an open list back into its trigger. */
  document.addEventListener('click', function (event) {
    dropdowns.forEach(function (drop) {
      if (drop.open && !drop.wrap.contains(event.target)) drop.close(false);
    });
  });

  modal.addEventListener('click', function (event) {
    /* A click whose target is the dialog itself landed on the backdrop. */
    if (event.target === modal) {
      close();
      return;
    }

    if (event.target.closest('[data-booking-start]')) {
      advance();
      return;
    }

    var enquiry = event.target.closest('[data-booking-enquiry]');
    if (enquiry) {
      event.preventDefault();
      var contactHref = enquiry.getAttribute('href') || '/contact/';
      closeNow();
      if (typeof window.sialOpenContactModal === 'function') {
        window.sialOpenContactModal();
      } else {
        window.location.assign(contactHref);
      }
      return;
    }

    var retry = event.target.closest('[data-booking-retry]');
    if (retry) {
      loadAvailability(retry.getAttribute('data-booking-retry') || todayInDiary().key, true);
      return;
    }

    var day = event.target.closest('[data-date]');
    if (day && !day.disabled) {
      selectDate(day.getAttribute('data-date'));
      return;
    }

    if (event.target.closest('[data-calendar-prev]')) {
      moveMonth(-1);
      return;
    }
    if (event.target.closest('[data-calendar-next]')) {
      moveMonth(1);
      return;
    }

    var slot = event.target.closest('[data-slot]');
    if (slot && !busy) {
      selectedSlot = slot.getAttribute('data-slot') || '';
      markSlot();
      syncControls();
      saveDraft(false);
      if (selectedSlot) announce('Selected ' + shortSlotText());
    }
  });

  modal.addEventListener('change', function (event) {
    var target = event.target;
    if (!target || !target.closest('[data-booking-form]')) return;

    if (target === professionSel) {
      renderQuestions();
    } else if (target.name === 'sector' && target.type === 'radio') {
      /* Picking a sector rebuilds the profession list for it. */
      fillProfessions(target.value, '');
      renderQuestions();
    } else if (target.name === 'location' && detailsForm && detailsForm.contains(target)) {
      syncPhoneRequirement();
    } else if (questionsForm && questionsForm.contains(target)) {
      applyExclusive(target);
      applyVisibility();
      /* "Other" is the exception: the visitor still has a box to type in, so
         the caret lands in that box as soon as the option is ticked. */
      if (target.type === 'checkbox' && target.checked) {
        var entry = entryFor(target.name);
        if (entry && entry.other) {
          var chosen = null;
          entry.options.forEach(function (option) {
            if (option.input === target) chosen = option;
          });
          if (chosen && chosen.opt.other) entry.other.input.focus();
        }
      }
    }
    saveDraft(false);
    syncControls();
  });

  /* Text fields only fire `input`; the debounce inside saveDraft keeps typing
     from hammering the API, and an unchanged payload is never sent. The footer
     button also re-checks as the visitor types, so it unfreezes immediately. */
  modal.addEventListener('input', function (event) {
    if (event.target && event.target.closest('[data-booking-form]')) {
      saveDraft(false);
      syncControls();
    }
  });

  modal.addEventListener('submit', function (event) {
    if (!event.target.closest('[data-booking-form]')) return;
    event.preventDefault();
    advance();
  });

  if (nextBtn) nextBtn.addEventListener('click', advance);
  if (backBtn) backBtn.addEventListener('click', goBack);

  if (confirmBook) {
    confirmBook.addEventListener('click', function () {
      hideConfirm();
      confirmBooking(true);
    });
  }

  if (confirmCancel) {
    confirmCancel.addEventListener('click', hideConfirm);
  }

  /* The way back the questions step otherwise lacks: step to the previous
     panel with every answer and the chosen slot still in place. */
  if (confirmBack) {
    confirmBack.addEventListener('click', function () {
      hideConfirm();
      var position = flowPosition(currentKey);
      if (position > 0) {
        show(FLOW[position - 1], true);
        saveDraft(false);
      }
    });
  }

  /* "Close form" is the plain way out of the wizard: nothing kept, nothing
     booked, no second prompt. */
  if (confirmClose) {
    confirmClose.addEventListener('click', function () {
      hideConfirm();
      closeNow();
    });
  }

  if (confirmEl) {
    /* A click on the dimmed area cancels, like every other dialog here. */
    confirmEl.addEventListener('click', function (event) {
      if (event.target === confirmEl) hideConfirm();
    });
  }

  modal.addEventListener('close', function () {
    /* The contact popup can be opened as this dialog closes (Send an enquiry),
       so only unlock the page when no dialog is still open. */
    if (!document.querySelector('dialog[open]')) {
      document.body.classList.remove('is-locked');
    }
    /* Hand focus back to the button that opened the dialog, which is what a
       keyboard user expects after dismissing a modal. */
    if (lastFocus && typeof lastFocus.focus === 'function') {
      lastFocus.focus({ preventScroll: true });
    }
  });

  /* Escape closes the confirmation prompt first, and only then asks its
     question, so one key never skips two steps and answers are never lost by
     accident. */
  modal.addEventListener('keydown', function (event) {
    if (event.key !== 'Escape') return;
    if (confirmEl && !confirmEl.hidden) {
      hideConfirm();
      event.preventDefault();
    }
  });

  /* A native dialog closes itself on Escape through this event; intercepting it
     is what makes the questions step ask instead of vanishing. */
  modal.addEventListener('cancel', function (event) {
    event.preventDefault();
    if (confirmEl && !confirmEl.hidden) hideConfirm();
    else if (onQuestions()) showConfirm();
    else closeNow();
  });

  /* Escape is native while the dialog is modal; the fallback needs it too. */
  document.addEventListener('keydown', function (event) {
    if (event.key === 'Escape' && !native && isOpen()) close();
  });

  /* A page can pre-select the sector (see booking.json page_defaults) without
     the visitor touching anything, so the sector tiles, profession dropdown and
     questions have to start in the right state. The calendar waits until its
     step is opened. */
  if (professionSel) enhanceSelect(professionSel);
  initProfessions();
  renderQuestions();
  syncPhoneRequirement();
  syncControls();

  /* A draft this browser left behind is resumed in the background; the visitor
     never has to remember that a half-finished booking exists. */
  resumeDraft();

  /* /book-a-call/ opens the wizard over its own hero; every other page waits
     for a CTA. */
  if (autoOpen) {
    window.setTimeout(function () { open(); }, 0);
  }
})();
