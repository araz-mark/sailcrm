/* Thank-you page -------------------------------------------------------------
   The booking wizard stores the appointment it just made in this tab and then
   navigates here, so this page never needs a query string: no name, email or
   qualification answer ends up in a URL that gets logged or shared. Everything
   below is derived from that one record, which is why the confirmation always
   describes the slot the visitor actually picked.

   No record means no claim: the template's "we cannot find a booking" state is
   what a direct visit, a bookmark or a cleared tab gets. */
(function () {
  'use strict';

  var card = document.querySelector('[data-thanks]');
  if (!card) return;

  var ready = card.querySelector('[data-thanks-ready]');
  var empty = card.querySelector('[data-thanks-empty]');
  var whenEl = card.querySelector('[data-thanks-when]');
  var zoneEl = card.querySelector('[data-thanks-zone]');
  var whereEl = card.querySelector('[data-thanks-where]');
  var calendarLink = card.querySelector('[data-thanks-calendar]');

  var ZONE = card.getAttribute('data-thanks-zone') || 'Europe/London';
  var MINUTES = parseInt(card.getAttribute('data-thanks-minutes'), 10) || 30;
  var EVENT = card.getAttribute('data-thanks-event') || 'Discovery call';
  var HOST = card.getAttribute('data-thanks-host') || '';
  var NOTE = card.getAttribute('data-thanks-note') || '';

  function stored() {
    var raw;
    try {
      raw = window.sessionStorage.getItem('sial_booking');
    } catch (error) {
      return null;
    }
    if (!raw) return null;
    try {
      return JSON.parse(raw);
    } catch (error) {
      return null;
    }
  }

  function clock(ts) {
    return new Intl.DateTimeFormat('en-GB', {
      timeZone: ZONE, hour: 'numeric', minute: '2-digit', hour12: true
    }).format(new Date(ts)).replace(/\s/g, '');
  }

  function day(ts) {
    return new Intl.DateTimeFormat('en-GB', {
      timeZone: ZONE, weekday: 'long', day: 'numeric', month: 'long', year: 'numeric'
    }).format(new Date(ts));
  }

  /* Where the call happens, in the words the visitor chose in step 3. */
  function whereText(location) {
    if (location === 'phone') return 'We will call you on the number you gave us.';
    if (location === 'zoom') return 'Zoom \u2014 the joining link will be in your invitation.';
    if (location === 'teams') return 'Microsoft Teams \u2014 the joining link will be in your invitation.';
    return 'Web conferencing details to follow.';
  }

  /* Google Calendar reads the same template link in every browser, which is why
     it is offered instead of an .ics this page would have to build by hand. */
  function calendarUrl(start, where) {
    function stamp(ts) {
      return new Date(ts).toISOString().replace(/[-:]/g, '').replace(/\.\d{3}/, '');
    }
    return 'https://calendar.google.com/calendar/render?action=TEMPLATE'
      + '&text=' + encodeURIComponent(EVENT + (HOST ? ' with ' + HOST : ''))
      + '&dates=' + stamp(start) + '/' + stamp(start + MINUTES * 60000)
      + '&details=' + encodeURIComponent(NOTE)
      + '&location=' + encodeURIComponent(where);
  }

  function render(booking) {
    var start = booking && booking.slot_start ? Date.parse(booking.slot_start) : NaN;
    if (!start) return false;

    if (whenEl) {
      whenEl.textContent = clock(start) + ' \u2013 ' + clock(start + MINUTES * 60000)
        + ', ' + day(start);
    }
    if (zoneEl && booking.zone) zoneEl.textContent = booking.zone;

    var where = whereText(booking.location);
    if (whereEl) whereEl.textContent = where;
    if (calendarLink) {
      calendarLink.href = calendarUrl(start, where);
      calendarLink.hidden = false;
    }

    if (empty) empty.hidden = true;
    if (ready) ready.hidden = false;
    return true;
  }

  render(stored());
}());
