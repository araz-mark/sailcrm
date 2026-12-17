/* SIAL Accountants - booking wizard modal.
   Loaded once for every page from partials/_scripts.html, because the modal
   itself is in base.html and every page carries "Discuss your query" CTAs.

   Markup contract (partials/_booking_modal.html):
     [data-booking-open]           - any CTA that opens #bookingModal
     [data-booking-close]          - the close button inside the modal
     [data-booking-panel]          - one <section> per step, in order, optional
                                     data-title / data-help to swap the header,
                                     data-booking-wide to widen the modal and
                                     data-booking-inline to let the step carry
                                     its own Next instead of the footer button
     [data-booking-form]           - the form inside a panel; its fields are the
                                     step's answers
     [data-booking-sector]         - step 1's sector dropdown
     [data-booking-profession]     - step 1's profession dropdown, filled from
                                     [data-booking-catalog] for the sector
     [data-booking-availability]   - step 2's diary (booking.json availability)
     [data-booking-questions]      - step 4's question set (booking_form.json)
     [data-booking-questions-body] - the container booking.js fills with fields
     [data-booking-next|back]      - the footer controls
     [data-booking-status]         - the aria-live line that announces a step
     [data-booking-error]          - the visible line a failed confirm writes to
     data-booking-api              - the booking API base URL (.../api/v1)
     data-booking-site-key         - reCAPTCHA v3 key the confirm is scored with
     data-booking-phone[-display]  - what the error state offers instead
     data-booking-autoopen         - open on load (the /book-a-call/ page)

   The wizard advances through whatever panels exist: sector, availability,
   details and the qualification questions. Step 2's slots come from
   GET /public/booking/availability, because Calendly is the diary. The answers
   are autosaved as a draft (POST /public/booking/drafts, resumed from
   GET /draft), and the last panel's button books through
   POST /public/booking/confirm before handing the visitor to the confirmation
   page. data-booking-fallback (the external calendar) is used only when the API
   or its verifier cannot be reached, so the visitor never leaves the site
   unless we cannot honour the booking ourselves.

   Choices are kept in the form elements themselves: a hidden panel keeps its
   inputs mounted, so going to and fro never loses work and no separate state
   object can fall out of step with what is shown. */
(function () {
  'use strict';

  var modal = document.getElementById('bookingModal');
  if (!modal) return;

  var native = typeof modal.showModal === 'function';
  var panel = modal.querySelector('.profile-modal__panel');
  var body = modal.querySelector('.booking-modal__body');
  var titleEl = modal.querySelector('[data-booking-title]');
  var helpEl = modal.querySelector('[data-booking-help]');
  var statusEl = modal.querySelector('[data-booking-status]');
  var nextBtn = modal.querySelector('[data-booking-next]');
  var backBtn = modal.querySelector('[data-booking-back]');
  var confirmEl = modal.querySelector('#bookingConfirm');
  var confirmBook = confirmEl ? confirmEl.querySelector('[data-confirm-book]') : null;
  var confirmCancel = confirmEl ? confirmEl.querySelector('[data-confirm-cancel]') : null;
  var confirmClose = confirmEl ? confirmEl.querySelector('[data-confirm-close]') : null;
  var steps = Array.prototype.slice.call(modal.querySelectorAll('[data-booking-panel]'));
  var fallback = modal.getAttribute('data-booking-fallback') || '';
  var thanks = modal.getAttribute('data-booking-thanks') || '';
  var sourcePage = modal.getAttribute('data-booking-source') || location.pathname;
  var apiBase = (modal.getAttribute('data-booking-api') || '').replace(/\/+$/, '');
  var siteKey = modal.getAttribute('data-booking-site-key') || '';
  var phoneHref = modal.getAttribute('data-booking-phone') || '';
  var phoneText = modal.getAttribute('data-booking-phone-display') || 'us';
  var autoOpen = modal.hasAttribute('data-booking-autoopen');
  var errorEl = modal.querySelector('[data-booking-error]');
  var current = 0;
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

  if (!steps.length) return;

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
  var sectorSel = modal.querySelector('[data-booking-sector]');
  var professionSel = modal.querySelector('[data-booking-profession]');
  var catalog = readJson('[data-booking-catalog]', []);
  var diary = readJson('[data-booking-availability]', {});
  var qConfig = readJson('[data-booking-questions]', null);

  /* Step 4 is the last step, so its footer button is the one that books the
     meeting. It never sits disabled: answering nothing is allowed. */
  var questionsPanel = null;
  steps.forEach(function (el) {
    if (el.getAttribute('data-booking-panel') === 'questions') questionsPanel = el;
  });

  var SLOT_MINUTES = diary.duration_minutes || 30;
  var BASE_ZONE = diary.timezone || 'Europe/London';
  var HORIZON_DAYS = diary.horizon_days || 60;
  var DAY_MS = 86400000;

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
  var summaryWhen = modal.querySelector('[data-summary-when]');
  var summaryZone = modal.querySelector('[data-summary-zone]');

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

  /* A diary wall-clock time as a real instant, clock changes included. The offset
     is read twice because the first guess can land on the other side of a change. */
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
  function request(method, path, body, headers) {
    if (!apiBase) return Promise.reject(new Error('Booking is not available right now.'));

    var options = {
      method: method,
      mode: 'cors',
      credentials: 'omit',
      headers: { Accept: 'application/json' }
    };
    if (body !== null && body !== undefined) {
      options.headers['Content-Type'] = 'application/json';
      options.body = JSON.stringify(body);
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
        renderSummary();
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

  /* The slot a resumed draft chose, re-ticked once its window is loaded. It is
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

    selectedDate = key;
    view = { y: p.y, m: p.m };
    renderSlots(key);
    markSlot(slotsList ? slotsList.querySelector('input[value="' + iso + '"]') : null);
    renderSummary();
  }

  /* Shown instead of an empty month when the diary cannot be read: the two ways
     to book that do not depend on this API, and a retry. */
  function availabilityFallback(fromKey) {
    var wrap = document.createElement('p');
    wrap.className = 'booking-slots__empty';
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
    retry.className = 'booking-slots__retry';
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
      blank.className = 'booking-day is-blank';
      calendarGrid.appendChild(blank);
    }

    var days = new Date(Date.UTC(view.y, view.m + 1, 0)).getUTCDate();
    var today = todayInDiary().key;

    for (var d = 1; d <= days; d += 1) {
      var key = dateKey(view.y, view.m, d);
      var cell = document.createElement('button');
      cell.type = 'button';
      cell.className = 'booking-day';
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

  function markSlot(target) {
    var rows = slotsList ? slotsList.querySelectorAll('.booking-slot') : [];
    Array.prototype.forEach.call(rows, function (row) {
      var input = row.querySelector('input');
      row.classList.toggle('is-selected', !!input && input === target);
    });
  }

  function renderSlots(key) {
    if (!slotsList) return;

    /* The chosen time lives in the radio that renders below, so rebuilding the
       list has to remember it: otherwise a refresh would silently drop the
       visitor's slot. */
    var previous = slotsList.querySelector('input[name="slot_start"]:checked');
    var previousValue = previous ? previous.value : '';

    slotsList.textContent = '';
    if (slotsDayEl) slotsDayEl.textContent = key ? formatDay(key) : 'Select a date';

    if (availabilityError) {
      slotsList.appendChild(availabilityFallback(key));
      syncControls();
      return;
    }

    var list = key ? slotsFor(key) : [];

    if (!list.length) {
      var empty = document.createElement('p');
      empty.className = 'booking-slots__empty';
      if (availabilityLoading) empty.textContent = 'Loading available times...';
      else if (key) empty.textContent = 'That day has no times left. Try another date.';
      else empty.textContent = 'Choose a date to see the times.';
      slotsList.appendChild(empty);
      syncControls();
      return;
    }

    list.forEach(function (instant) {
      var row = document.createElement('div');
      row.className = 'booking-slot';

      var label = document.createElement('label');
      label.className = 'booking-slot__label';

      var input = document.createElement('input');
      input.type = 'radio';
      input.name = 'slot_start';
      input.required = true;
      input.value = isoOf(instant);
      if (input.value === previousValue) input.checked = true;

      var pick = document.createElement('span');
      pick.className = 'booking-slot__pick';
      pick.textContent = formatTime(instant);

      label.appendChild(input);
      label.appendChild(pick);

      var next = document.createElement('button');
      next.type = 'submit';
      next.className = 'booking-slot__next';
      next.textContent = 'Next';

      row.appendChild(label);
      row.appendChild(next);
      slotsList.appendChild(row);

      if (input.checked) markSlot(input);
    });

    syncControls();
  }

  function selectDate(key) {
    selectedDate = key;
    renderCalendar();
    renderSlots(key);
    if (key) announce(formatDay(key) + ', ' + slotsFor(key).length + ' times');
  }

  /* --------------------------------------------------------------- summary -- */
  /* Step 3 restates the appointment from the radio that is actually checked
     rather than a copy taken when Next was pressed, so going back and choosing
     another slot always updates the card. */
  function chosenSlot() {
    var form = formFor(1);
    var input = form ? form.querySelector('input[name="slot_start"]:checked') : null;
    return input ? input.value : '';
  }

  function formatFullDate(ts) {
    return new Intl.DateTimeFormat('en-GB', {
      timeZone: BASE_ZONE, weekday: 'long', day: 'numeric', month: 'long', year: 'numeric'
    }).format(new Date(ts));
  }

  function renderSummary() {
    if (summaryZone) summaryZone.textContent = zoneLabel();
    if (!summaryWhen) return;
    var iso = chosenSlot();
    var start = iso ? Date.parse(iso) : 0;
    summaryWhen.textContent = start
      ? formatTime(start) + ' \u2013 ' + formatTime(start + SLOT_MINUTES * 60000)
        + ', ' + formatFullDate(start)
      : 'Choose a date and time';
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
    }
  }

  /* ------------------------------------------------------------ professions -- */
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

  /* A sector owns one profession list, so the second dropdown is rebuilt rather
     than left holding the previous sector's answers. */
  function fillProfessions(sector, selected) {
    if (!professionSel) return;
    var group = groupFor(sector);
    professionSel.textContent = '';
    professionSel.appendChild(new Option(group ? 'Select a profession' : 'Choose a sector first', ''));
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
    var form = formFor(0);
    var defaultId = (form && form.getAttribute('data-booking-default')) || '';
    var group = defaultId ? groupForProfession(defaultId) : null;
    var sector = (sectorSel && sectorSel.value) || (group ? group.sector : '');
    if (sectorSel && sector) sectorSel.value = sector;
    fillProfessions(sector, group && group.sector === sector ? defaultId : '');
  }

  /* -------------------------------------------------------------- questions -- */
  /* Step 4 is generated, not authored: booking_form.json holds the
     universal questions, a section per profession and the rules that decide
     what is visible. Every answer keeps its stable field id as its input name,
     so what the visitor ticks is already the shape a CRM or booking endpoint
     wants (medical_profession, services_required, engagement_timeframe, ...). */
  var questionsForm = modal.querySelector('#bookingQuestionsForm');
  var questionsBody = modal.querySelector('[data-booking-questions-body]');
  var QUOTE = (qConfig && qConfig.quote) || {};
  var quoteOn = !!(QUOTE.enabled && QUOTE.url);

  /* One entry per rendered question: the node, its selectable options and any
     conditional follow-up, so show/hide never has to re-read the DOM. */
  var questionNodes = [];
  var questionsKey = '';

  function mark(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text) node.textContent = text;
    return node;
  }

  function quoteButton() {
    var link = document.createElement('a');
    link.className = 'btn btn--outline-ink btn--sm booking-q__quote';
    link.href = QUOTE.url;
    link.textContent = QUOTE.label || 'Get a quote';
    return link;
  }

  function buildQuestion(question, section) {
    var field = document.createElement('fieldset');
    field.className = 'booking-q';
    field.setAttribute('data-q', question.id);

    var entry = {
      question: question,
      node: field,
      fields: [],
      options: [],
      other: null,
      notes: null,
      num: null,
      dd: null,
      value: null
    };

    /* The number is written by renumber(), which counts only the questions
       currently on screen, so a conditional question leaves no gap. It sits
       inside the label text so a wrapping question keeps it on the first line. */
    var legend = mark('legend', 'booking-q__label');
    var legendText = mark('span', 'booking-q__text');
    entry.num = mark('span', 'booking-q__num', '');
    entry.num.setAttribute('aria-hidden', 'true');
    legendText.appendChild(entry.num);
    legendText.appendChild(document.createTextNode(question.label));
    legend.appendChild(legendText);
    field.appendChild(legend);

    /* The Get a Quote sentence only makes sense once that page exists, so it
       travels with the same switch as the button itself. */
    var help = question.help || '';
    if (quoteOn && question.quote_help) {
      help = (help ? help + ' ' : '') + question.quote_help;
    }
    if (help) field.appendChild(mark('p', 'booking-q__help', help));

    /* The circumstances example is written per profession, so it wins over the
       generic one carried by the universal question. */
    var placeholder = (question.id === 'additional_circumstances'
      && section
      && section.circumstances_example)
      || question.placeholder
      || '';

    if (question.type === 'text' || question.type === 'number') {
      var input = document.createElement('input');
      input.type = question.type;
      input.name = question.id;
      input.className = 'booking-q__input';
      input.autocomplete = 'off';
      if (question.type === 'number') {
        input.min = '0';
        input.step = '1';
        input.inputMode = 'numeric';
      }
      if (placeholder) input.placeholder = placeholder;
      field.appendChild(input);
      entry.fields.push(input);
    } else if (question.type === 'textarea') {
      var area = document.createElement('textarea');
      area.name = question.id;
      area.rows = 3;
      area.className = 'booking-q__area';
      if (placeholder) area.placeholder = placeholder;
      field.appendChild(area);
      entry.fields.push(area);
    } else {
      /* Answers sit in a collapsed disclosure, so the step stays a scannable
         list of questions instead of a wall of options. It is a <details>, so
         it opens without JavaScript, and the real radio/checkbox inputs stay
         in the DOM: conditionals, exclusive ticks and the field ids a booking
         endpoint will read all keep working unchanged. */
      var dd = document.createElement('details');
      dd.className = 'booking-dd';

      var control = document.createElement('summary');
      control.className = 'booking-dd__control';
      entry.value = mark(
        'span',
        'booking-dd__value',
        question.type === 'multi' ? 'Select one or more' : 'Select an option'
      );
      control.appendChild(entry.value);
      var chevron = mark('span', 'booking-dd__chevron');
      chevron.setAttribute('aria-hidden', 'true');
      control.appendChild(chevron);
      dd.appendChild(control);

      var opts = mark('div', 'booking-dd__panel');
      dd.appendChild(opts);
      entry.dd = dd;

      (question.options || []).forEach(function (option) {
        var label = document.createElement('label');
        label.className = 'booking-opt';

        var box = document.createElement('input');
        box.type = question.type === 'multi' ? 'checkbox' : 'radio';
        box.name = question.id;
        box.value = option.value;

        label.appendChild(box);
        label.appendChild(mark('span', 'booking-opt__text', option.label));
        opts.appendChild(label);
        entry.options.push({ opt: option, label: label, input: box });
      });

      /* The follow-up box belongs beside the option that asked for it, so it
         lives inside the panel rather than below a collapsed control. */
      if (entry.options.some(function (option) { return option.opt.other; })) {
        var otherWrap = mark('div', 'booking-q__other');
        var otherInput = document.createElement('input');
        otherInput.type = 'text';
        otherInput.name = question.id + '_other';
        otherInput.className = 'booking-q__input';
        otherInput.placeholder = 'Please specify';
        otherWrap.appendChild(otherInput);
        otherWrap.hidden = true;
        opts.appendChild(otherWrap);
        entry.other = { wrap: otherWrap, input: otherInput };
      }

      field.appendChild(dd);

      var notes = mark('div', 'booking-q__notes');
      field.appendChild(notes);
      entry.notes = notes;

      if (quoteOn && question.quote) field.appendChild(quoteButton());
    }

    return entry;
  }

  function chosenValues(name) {
    var values = [];
    if (!questionsForm) return values;
    var inputs = questionsForm.querySelectorAll('[name="' + name + '"]');
    Array.prototype.forEach.call(inputs, function (input) {
      if (input.checked && !input.disabled) values.push(input.value);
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
      if (!option.input.checked || option.label.hidden) return;
      var note = option.opt.note || '';
      var wantsQuote = !!option.opt.quote && quoteOn;
      /* A note that offers the quote facility is useless while that page is
         switched off, so the switch hides the sentence with the button. */
      if (option.opt.quote && !quoteOn) note = '';
      if (!note && !wantsQuote) return;
      if (note) entry.notes.appendChild(mark('p', 'booking-q__note', note));
      if (wantsQuote) {
        var link = quoteButton();
        link.className = 'booking-q__quote';
        entry.notes.appendChild(link);
      }
    });
  }

  /* The summary repeats the answer, so a collapsed dropdown still reads like a
     filled-in form: the chosen label, or "label +N" for a multiple answer. */
  function updateSummary(entry) {
    if (!entry.value) return;
    var labels = [];
    entry.options.forEach(function (option) {
      if (!option.input.checked || option.input.disabled) return;
      labels.push(option.opt.label);
    });
    var text = labels[0] || (entry.question.type === 'multi'
      ? 'Select one or more'
      : 'Select an option');
    if (labels.length > 1) text = labels[0] + ' +' + (labels.length - 1);
    entry.value.textContent = text;
    entry.value.title = labels.join(', ');
    if (entry.dd) entry.dd.classList.toggle('is-filled', labels.length > 0);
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
        option.label.hidden = !keep;
        option.input.disabled = !keep;
        if (!keep && option.input.checked) option.input.checked = false;
        if (keep) shown += 1;
      });

      if (entry.other) {
        var wantsOther = visible && entry.options.some(function (option) {
          return option.opt.other && option.input.checked && !option.input.disabled;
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

      if (entry.dd) {
        if (!visible) entry.dd.open = false;
        updateSummary(entry);
      }
    });

    renumber();
  }

  function entryFor(name) {
    for (var i = 0; i < questionNodes.length; i += 1) {
      if (questionNodes[i].question.id === name) return questionNodes[i];
    }
    return null;
  }

  /* "None", "Unsure" and "Not applicable" describe the absence of the other
     answers, so they clear the rest of the group and the rest clears them. */
  function applyExclusive(input) {
    if (!input || input.type !== 'checkbox' || !input.checked) return;
    var entry = entryFor(input.name);
    if (!entry) return;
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

  /* The list is rebuilt only when the profession actually changes, so going
     back to step 1 and returning keeps every answer, while switching
     profession drops the block that belonged to the old one. */
  function renderQuestions() {
    if (!qConfig || !questionsForm || !questionsBody) return;
    var key = (sectorSel ? sectorSel.value : '') + '|' + (professionSel ? professionSel.value : '');
    if (key === questionsKey) return;
    questionsKey = key;

    questionsBody.textContent = '';
    questionNodes = [];

    var section = (qConfig.sections && professionSel && professionSel.value)
      ? qConfig.sections[professionSel.value]
      : null;
    var replaced = (section && section.replaces) || [];

    if (qConfig.intro) questionsBody.appendChild(mark('p', 'booking-questions__intro', qConfig.intro));
    addQuestions(qConfig.universal, replaced, section);

    if (section && (section.questions || []).length) {
      questionsBody.appendChild(mark(
        'p',
        'booking-questions__heading',
        section.title || 'About your work'
      ));
      addQuestions(section.questions, [], section);
    }

    applyVisibility();
    syncControls();
  }

  /* The structured answer set, keyed by the ids in booking_form.json.
     Nothing is transmitted yet; this is the payload a draft/booking endpoint
     will accept unchanged. */
  function collectAnswers() {
    var answers = {};
    if (sectorSel && sectorSel.value) answers.sector = sectorSel.value;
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
        entry.options.forEach(function (option) {
          if (option.input.checked && !option.input.disabled) answers[question.id] = option.input.value;
        });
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
  /* A draft is the half-finished wizard on the server: created once step 1 is
     answered, patched on every later change and confirmed at the end. Nothing
     here creates a lead (D7), and the browser only ever holds the opaque token. */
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
    var form = formFor(2);
    if (!form) return null;
    var location = form.querySelector('input[name="location"]:checked');
    var name = splitName(form.querySelector('[name="name"]').value);
    return {
      first_name: name.first_name,
      last_name: name.last_name,
      email: (form.querySelector('[name="email"]').value || '').trim(),
      telephone: (form.querySelector('[name="telephone"]').value || '').trim(),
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
    var body = {
      source_page: sourcePage,
      page_url: location.href,
      referrer: document.referrer || null
    };
    if (professionSel && professionSel.value) body.profession = professionSel.value;
    if (draftToken) body.token = draftToken;

    var slot = chosenSlot();
    if (slot) body.slot_start = slot;

    var contact = contactBlock();
    if (contact && (!contact.email || EMAIL_LIKE.test(contact.email))) {
      body.method = contact.method;
      body.contact = {
        first_name: contact.first_name,
        last_name: contact.last_name,
        email: contact.email,
        telephone: contact.telephone
      };
    }

    var answers = collectAnswers();
    if (Object.keys(answers).length) body.answers = answers;
    return body;
  }

  /* Autosave is debounced because each save re-checks the slot against the
     diary; an immediate save is the one the final button awaits. */
  function saveDraft(immediate) {
    if (!apiBase || busy) return Promise.resolve(null);
    var body = draftPayload();
    if (!body.profession) return Promise.resolve(null);

    var signature = JSON.stringify(body);
    if (!immediate && signature === lastSaved) return Promise.resolve(null);

    clearTimeout(saveTimer);
    saveTimer = 0;

    if (!immediate) {
      saveTimer = setTimeout(function () {
        saveTimer = 0;
        sendDraft(body);
      }, 900);
      return Promise.resolve(null);
    }
    return sendDraft(body);
  }

  function sendDraft(body) {
    return request('POST', '/public/booking/drafts', body).then(function (data) {
      if (data && data.token) {
        draftToken = data.token;
        draftStore(data.token);
      }
      lastSaved = JSON.stringify(body);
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

      if (entry.options.length) {
        var picked = Object.prototype.toString.call(value) === '[object Array]'
          ? value
          : (value === undefined || value === null ? [] : [String(value)]);
        entry.options.forEach(function (option) {
          option.input.checked = picked.indexOf(option.input.value) !== -1;
        });
        if (entry.other && extra) {
          entry.other.input.value = String(extra);
          entry.other.wrap.hidden = false;
        }
      } else if (entry.fields[0] && value !== undefined) {
        entry.fields[0].value = String(value);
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
        if (sectorSel) sectorSel.value = group.sector;
        fillProfessions(group.sector, state.profession);
        questionsKey = '';
        renderQuestions();
      }
    }

    var form = formFor(2);
    if (form) {
      var full = [contact.first_name || '', contact.last_name || ''].join(' ').trim();
      if (full) form.querySelector('[name="name"]').value = full;
      if (contact.email) form.querySelector('[name="email"]').value = contact.email;
      if (contact.telephone) form.querySelector('[name="telephone"]').value = contact.telephone;
      if (state.method) {
        var methodInput = form.querySelector('input[name="location"][value="' + state.method + '"]');
        if (methodInput) methodInput.checked = true;
      }
    }

    applyAnswers(state.answers || {});
    syncPhoneRequirement();

    if (state.slot_start) {
      var ts = Date.parse(state.slot_start);
      pendingSlot = ts ? isoOf(ts) : '';
    }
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

  /* A phone call needs a number we can dial; every other method does not. */
  function syncPhoneRequirement() {
    var form = formFor(2);
    if (!form) return;
    var phone = form.querySelector('[name="telephone"]');
    if (!phone) return;
    var choice = form.querySelector('input[name="location"]:checked');
    var needed = !!choice && choice.value === 'phone';
    phone.required = needed;

    var hint = modal.querySelector('[data-phone-hint]');
    if (hint) {
      hint.textContent = needed
        ? 'We will call this number at the time you choose'
        : 'Only needed if we are calling you';
    }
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

    var details = formFor(2);
    if (details && !details.checkValidity()) {
      show(2, true);
      details.reportValidity();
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
    notifyWithWays('Your call is booked. Your invitation is on its way by email.');
  }

  function onConfirmError(error) {
    var code = (error && error.code) || '';

    if (code === 'SLOT_UNAVAILABLE') {
      notify('That time was just taken. Choose another slot - everything else is kept.');
      pendingSlot = '';
      loadedRange = null;
      show(1, true);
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

    /* Validation names the field the API refused; step 3 owns all of them. */
    if (error && error.status === 400) {
      var field = error.details && error.details.field ? String(error.details.field) : '';
      notify(error.message || 'Please check your details and try again.');
      if (field.indexOf('contact.') === 0 || field === 'method' || field === 'slot_start') {
        show(2, true);
      }
      return;
    }

    if (code === 'DRAFT_NOT_FOUND' || code === 'DRAFT_EXPIRED' || code === 'NO_DRAFT') {
      draftToken = '';
      draftStore(null);
      notifyWithWays('Your booking session ended. Start again, or');
      show(0, true);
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

  function formFor(index) {
    return steps[index] ? steps[index].querySelector('[data-booking-form]') : null;
  }

  /* A step with no form is a step we cannot judge, so it passes. The sector and
     profession selects and the slot radios are the only required controls in the
     wizard; the profession select stays disabled until a sector is picked, and a
     disabled control is barred from validation, so an empty sector alone is what
     keeps step 1 invalid. Every question on step 4 is optional by design. */
  function stepValid(index) {
    var form = formFor(index);
    return form ? form.checkValidity() : true;
  }

  function syncControls() {
    var step = steps[current];
    var form = formFor(current);

    if (nextBtn) {
      /* A step that carries its own Next hides the footer one, so there is never
         a second way to continue on screen. The questions are the last step, so
         there the same button books the meeting and names itself after it. While
         a booking is in flight it says so and cannot be pressed twice. */
      nextBtn.hidden = !!(step && step.hasAttribute('data-booking-inline'));
      nextBtn.disabled = busy || !stepValid(current);
      nextBtn.textContent = busy
        ? 'Booking...'
        : (step === questionsPanel ? 'Book Meeting' : 'Continue');
      if (form && form.id) nextBtn.setAttribute('form', form.id);
    }
    if (backBtn) {
      backBtn.hidden = current === 0;
      backBtn.disabled = busy;
    }
    /* The steps carry their own submit buttons (the slot chips' Next, the
       details' Next, Book Meeting); barring them while a booking is in flight
       is what stops one press becoming two bookings. */
    Array.prototype.forEach.call(
      modal.querySelectorAll('[data-booking-form] button[type="submit"]'),
      function (button) { button.disabled = busy; }
    );
    if (step) modal.classList.toggle('is-wide', step.hasAttribute('data-booking-wide'));
  }

  function show(index, moveFocus) {
    if (index < 0 || index >= steps.length) return;
    current = index;

    steps.forEach(function (el, i) { el.hidden = i !== index; });

    var active = steps[index];
    var title = active.getAttribute('data-title');
    var help = active.getAttribute('data-help');
    if (titleEl && title) titleEl.textContent = title;
    if (helpEl && help) helpEl.textContent = help;

    if (index === 1) initCalendar();
    if (index === 2) {
      renderSummary();
      syncPhoneRequirement();
    }
    if (steps[index] === questionsPanel) renderQuestions();

    if (body) body.scrollTop = 0;
    syncControls();
    if (title) announce(title);

    if (moveFocus) {
      var target = active.querySelector('.booking-day.is-selected')
        || active.querySelector('select:not([disabled]), input, button, a');
      if (target) target.focus({ preventScroll: true });
    }
  }

  /* Options live inside collapsed dropdowns, and a browser cannot report or
     scroll to a control it cannot see, so every closed dropdown holding a
     missing answer is opened before the native message is shown. */
  function openInvalidDropdowns(form) {
    if (!form) return;
    var controls = form.querySelectorAll('input, textarea, select');
    Array.prototype.forEach.call(controls, function (control) {
      if (!control.willValidate || control.disabled || control.checkValidity()) return;
      var dd = control.closest('details.booking-dd');
      if (dd && !dd.open) dd.open = true;
    });
  }

  function advance() {
    if (busy) return;
    var form = formFor(current);
    if (form && !form.checkValidity()) {
      openInvalidDropdowns(form);
      form.reportValidity();
      return;
    }
    if (current + 1 < steps.length) {
      /* Step 1 creates the draft (a profession is the first thing the server
         needs); every later step patches it, so a closed tab can be resumed. */
      saveDraft(current === 0);
      show(current + 1, true);
    } else {
      confirmBooking(false);
    }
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
    show(current, true);
    /* Warm Google's reCAPTCHA script while the visitor works through the
       steps, so confirming does not pay for a cold script load. */
    loadCaptcha(siteKey);
  }

  function closeNow() {
    if (!isOpen()) return;
    if (native) modal.close();
    else {
      modal.classList.remove('is-open');
      modal.removeAttribute('open');
    }
    document.body.classList.remove('is-locked');
  }

  /* Backing out of step 4 is where a long list of questions costs the meeting,
     so the close button and Back ask once whether to keep the booking. */
  function close() {
    if (!isOpen()) return;
    if (onQuestions() && showConfirm()) return;
    closeNow();
  }

  function onQuestions() {
    return !!questionsPanel && steps[current] === questionsPanel;
  }

  /* Cancel leaves the visitor on the questions; Book Meeting carries on to the
     calendar with whatever has been answered, which is the whole point of the
     prompt. */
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

  modal.addEventListener('click', function (event) {
    /* A click whose target is the dialog itself landed on the backdrop. */
    if (event.target === modal) {
      close();
      return;
    }

    /* An open disclosure closes when the click lands anywhere outside it,
       which is what a dropdown is expected to do. */
    Array.prototype.forEach.call(modal.querySelectorAll('details.booking-dd[open]'), function (dd) {
      if (!dd.contains(event.target)) dd.open = false;
    });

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
    if (event.target.closest('[data-calendar-next]')) moveMonth(1);
  });

  modal.addEventListener('change', function (event) {
    var target = event.target;
    if (!target || !target.closest('[data-booking-form]')) return;

    /* Picking a sector rebuilds the profession list; a slot only needs the row
       it belongs to marked as chosen. */
    if (target === sectorSel && sectorSel) fillProfessions(sectorSel.value, '');
    if (target === sectorSel || target === professionSel) renderQuestions();
    if (target.name === 'slot_start') markSlot(target);

    if (questionsForm && questionsForm.contains(target)) {
      applyExclusive(target);
      applyVisibility();

      /* One answer means the dropdown has done its job, so it folds away and
         the summary shows the choice. "Other" is the exception: the visitor
         still has a box to type in, so the list stays open and the caret lands
         in that box, whether the question takes one answer or several. */
      var entry = entryFor(target.name);
      if (entry && entry.dd) {
        var chosen = null;
        entry.options.forEach(function (option) {
          if (option.input === target) chosen = option;
        });
        if (chosen && chosen.opt.other && target.checked && entry.other) {
          entry.other.input.focus();
        } else if (target.type === 'radio') {
          entry.dd.open = false;
        }
      }
    }
    if (target.name === 'location') syncPhoneRequirement();
    saveDraft(false);
    syncControls();
  });

  /* Text fields only fire `input`; the debounce inside saveDraft keeps typing
     from hammering the API, and an unchanged payload is never sent. */
  modal.addEventListener('input', function (event) {
    if (event.target && event.target.closest('[data-booking-form]')) saveDraft(false);
  });

  modal.addEventListener('submit', function (event) {
    if (!event.target.closest('[data-booking-form]')) return;
    event.preventDefault();
    advance();
  });

  if (backBtn) {
    backBtn.addEventListener('click', function () {
      if (busy) return;
      if (onQuestions() && showConfirm()) return;
      show(current - 1, true);
      saveDraft(false);
    });
  }

  if (confirmBook) {
    confirmBook.addEventListener('click', function () {
      hideConfirm();
      confirmBooking(true);
    });
  }

  if (confirmCancel) {
    confirmCancel.addEventListener('click', hideConfirm);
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
    document.body.classList.remove('is-locked');
    /* Hand focus back to the button that opened the dialog, which is what a
       keyboard user expects after dismissing a modal. */
    if (lastFocus && typeof lastFocus.focus === 'function') {
      lastFocus.focus({ preventScroll: true });
    }
  });

  /* Escape folds the prompt first, then an open dropdown, and only then asks its
     question, so one key never skips two steps and the answers are never lost by
     accident. */
  modal.addEventListener('keydown', function (event) {
    if (event.key !== 'Escape') return;
    if (confirmEl && !confirmEl.hidden) {
      hideConfirm();
      event.preventDefault();
      return;
    }
    var open = modal.querySelector('details.booking-dd[open]');
    if (!open) return;
    open.open = false;
    event.preventDefault();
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
     the visitor touching anything, so the dropdowns and the footer have to start
     in the right state. The calendar waits until its step is opened. */
  initProfessions();
  syncPhoneRequirement();
  syncControls();

  /* A draft this browser left behind is resumed in the background; the visitor
     never has to remember that a half-finished booking exists. */
  resumeDraft();

  /* /book-a-call/ opens the wizard over its own hero so the visitor starts at
     step 1 without a second click; every other page waits for a CTA. */
  if (autoOpen) {
    window.setTimeout(function () { open(); }, 0);
  }
})();
