/* SIAL Accountants — small progressive enhancements that must run after the
   server-rendered layout exists. Mega-nav, header stickiness and form handling
   live in main.js; this file only covers footer/third-party behaviour that used
   to be part of the old runtime-injected layout.js. */
(function () {
  'use strict';

  /* Footer year ------------------------------------------------------- */
  var year = String(new Date().getFullYear());
  Array.prototype.forEach.call(document.querySelectorAll('[data-year]'), function (el) {
    el.textContent = year;
  });

  /* Medics Money reviews widget --------------------------------------- */
  /* The Medics Money script only writes into #mmreviews (the id is baked
     into the remote file), so the proof-strip badge mirrors the footer's
     DOM once the widget arrives. One script and one request feed both
     badges, keeping the review count in step everywhere it appears. */
  var mount = document.getElementById('mmreviews');
  if (!mount) return;

  var mirrors = document.querySelectorAll('[data-mmreviews-mirror]');

  function decorate(el) {
    var link = el.querySelector('a');
    if (!link) return;
    link.setAttribute('rel', 'noopener');
    var text = (link.textContent || '').replace(/\s+/g, ' ').trim();
    if (text) link.setAttribute('aria-label', 'Read our ' + text + ' on Medics Money');
  }

  function mirror() {
    var link = mount.querySelector('a');
    if (!link || (' ' + link.className + ' ').indexOf(' mmedic-review-widget ') === -1) return;
    var html = mount.innerHTML;
    Array.prototype.forEach.call(mirrors, function (el) {
      if (el.getAttribute('data-mm-synced') === 'true') return;
      el.innerHTML = html;
      el.setAttribute('data-mm-synced', 'true');
    });
    decorate(mount);
    Array.prototype.forEach.call(mirrors, decorate);
  }

  try {
    new MutationObserver(mirror).observe(mount, { childList: true, subtree: true });
  } catch (err) {
    /* Older browsers: the fallback link below still works. */
  }
  mirror();

  var script = document.createElement('script');
  script.src = 'https://connect.medicsmoney.co.uk/reviews/js/da1813ba-9e30-5f2d-944b-afe7284e1432';
  script.async = true;
  document.head.appendChild(script);

  setTimeout(function () {
    if (mount.querySelector('a')) return;
    var fallback = document.createElement('a');
    fallback.className = 'mmreviews__fallback';
    fallback.href = 'https://medicsmoney.co.uk/accountant/sial-accountants';
    fallback.target = '_blank';
    fallback.rel = 'noopener';
    fallback.textContent = 'Read our reviews on Medics Money';
    mount.replaceChildren(fallback);
  }, 6000);
})();
