/* SIAL Accountants — video hero: the card shows the video's own still behind a
   play button and the player itself opens in a <dialog>.

   Keeping the iframe out of the page until the button is pressed means the card
   carries no YouTube chrome (its title bar, share icons and "Watch on YouTube"
   link) and the page makes no third-party request or sets no cookie before an
   explicit action. The embed URL lives in data-src and only the click adds
   autoplay, so the markup keeps a plain shareable URL.

   Closing removes the src again: a hidden <dialog> is still loaded, so without
   that the audio would keep playing behind the page.

   Markup contract (partials/_consult_form.html, video branch):
     [data-video-open]  - the play button that opens #videoModal
     [data-video-close] - the close button inside the modal
     [data-video-embed] - the iframe, with its embed URL in data-src
   Escape and a backdrop click close it too. <dialog> keeps focus inside the
   modal while it is open, so only the fallback path (older browsers) has to do
   its own focus handling. */
(function () {
  'use strict';

  var modal = document.getElementById('videoModal');
  if (!modal) return;

  var embed = modal.querySelector('[data-video-embed]');
  var base = embed ? embed.getAttribute('data-src') || '' : '';
  var native = typeof modal.showModal === 'function';
  var panel = modal.querySelector('.profile-modal__panel');
  var lastFocus = null;

  function isOpen() {
    return native ? modal.hasAttribute('open') : modal.classList.contains('is-open');
  }

  function play() {
    if (!embed || !base || embed.getAttribute('src')) return;
    embed.setAttribute(
      'src',
      base + (base.indexOf('?') === -1 ? '?' : '&') + 'autoplay=1&rel=0'
    );
  }

  function stop() {
    if (embed) embed.removeAttribute('src');
  }

  function open() {
    if (isOpen()) return;
    lastFocus = document.activeElement;
    if (native) modal.showModal();
    else {
      modal.setAttribute('open', '');
      modal.classList.add('is-open');
    }
    play();
    document.body.classList.add('is-locked');
    if (panel) panel.scrollTop = 0;
    var close = modal.querySelector('[data-video-close]');
    if (close) close.focus({ preventScroll: true });
  }

  function close() {
    if (!isOpen()) return;
    if (native) modal.close();
    else {
      modal.classList.remove('is-open');
      modal.removeAttribute('open');
    }
    document.body.classList.remove('is-locked');
    stop();
  }

  document.addEventListener('click', function (event) {
    var opener = event.target.closest('[data-video-open]');
    if (opener) {
      event.preventDefault();
      open();
      return;
    }
    if (event.target.closest('[data-video-close]')) {
      event.preventDefault();
      close();
    }
  });

  /* A click whose target is the dialog itself landed on the backdrop. */
  modal.addEventListener('click', function (event) {
    if (event.target === modal) close();
  });

  modal.addEventListener('close', function () {
    document.body.classList.remove('is-locked');
    stop();
    /* Hand the focus back to the play button, which is what a keyboard user
       expects after dismissing a modal. */
    if (lastFocus && typeof lastFocus.focus === 'function') {
      lastFocus.focus({ preventScroll: true });
    }
  });

  /* Escape is native while the dialog is modal; the fallback needs it too. */
  document.addEventListener('keydown', function (event) {
    if (event.key === 'Escape' && !native && isOpen()) close();
  });
})();
