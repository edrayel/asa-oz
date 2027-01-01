/* Asa-OZ™ shared site behavior (replaces legacy shared.js client-side chrome).
 * Server now renders header/footer/mobile menu; this wires interactions.
 */
(function () {
  'use strict';

  // Year in footer
  var yearEl = document.getElementById('year');
  if (yearEl) yearEl.textContent = new Date().getFullYear();

  // ---- Phone (assembled here so the number is not in the raw HTML) ----
  (function () {
    var nodes = document.querySelectorAll('.phone-obf[data-tel]');
    if (!nodes.length) return;
    nodes.forEach(function (el) {
      var pretty = '';
      try { pretty = decodeURIComponent(escape(window.atob(el.getAttribute('data-tel')))); } catch (e) {}
      if (!pretty) { if (el.parentNode) el.parentNode.removeChild(el); return; }
      var a = document.createElement('a');
      a.href = 'tel:' + pretty.replace(/[^0-9+]/g, '');
      a.textContent = pretty;
      a.rel = 'nofollow';
      el.appendChild(a);
    });
  })();

  // ---- Back to top ----
  (function () {
    var btn = document.getElementById('backToTop');
    if (!btn) return;
    var threshold = 600;
    function update() {
      btn.classList.toggle('visible', window.scrollY > threshold);
    }
    update();
    window.addEventListener('scroll', update, { passive: true });
    btn.addEventListener('click', function () { window.scrollTo({ top: 0, behavior: 'smooth' }); });
  })();

  // ---- Sticky header state ----
  (function () {
    var header = document.getElementById('siteHeader');
    if (!header) return;
    var ticking = false;
    function apply() {
      header.classList.toggle('is-scrolled', window.scrollY > 12);
      ticking = false;
    }
    function onScroll() {
      if (ticking) return;
      ticking = true;
      window.requestAnimationFrame(apply);
    }
    apply();
    window.addEventListener('scroll', onScroll, { passive: true });
  })();

  // ---- Mobile menu ----
  (function () {
    var menu = document.getElementById('mobileMenu');
    var toggle = document.getElementById('menuToggle');
    var close = document.getElementById('menuClose');
    if (!menu || !toggle || !close) return;

    function openMenu() {
      menu.classList.add('is-open');
      menu.setAttribute('aria-hidden', 'false');
      toggle.setAttribute('aria-expanded', 'true');
      document.body.style.overflow = 'hidden';
    }
    function closeMenu() {
      menu.classList.remove('is-open');
      menu.setAttribute('aria-hidden', 'true');
      toggle.setAttribute('aria-expanded', 'false');
      document.body.style.overflow = '';
    }
    toggle.addEventListener('click', function () {
      if (menu.classList.contains('is-open')) closeMenu(); else openMenu();
    });
    close.addEventListener('click', closeMenu);
    menu.addEventListener('click', function (e) { if (e.target === menu) closeMenu(); });
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && menu.classList.contains('is-open')) { closeMenu(); toggle.focus(); }
    });
    menu.querySelectorAll('.mobile-menu-nav a').forEach(function (link) {
      link.addEventListener('click', closeMenu);
    });
  })();

  // ---- Cart drawer ----
  (function () {
    var drawer = document.getElementById('cartDrawer');
    var overlay = document.getElementById('cartOverlay');
    var toggle = document.getElementById('cartToggle');
    var close = document.getElementById('cartClose');
    if (!drawer || !overlay) return;

    function openCart() {
      drawer.classList.add('open');
      overlay.classList.add('open');
      document.body.style.overflow = 'hidden';
    }
    function closeCart() {
      drawer.classList.remove('open');
      overlay.classList.remove('open');
      document.body.style.overflow = '';
    }
    if (toggle) toggle.addEventListener('click', openCart);
    if (close) close.addEventListener('click', closeCart);
    overlay.addEventListener('click', closeCart);
    document.addEventListener('keydown', function (e) { if (e.key === 'Escape') closeCart(); });

    // Refresh the cart count badge after any htmx swap touches the cart.
    document.body.addEventListener('htmx:afterSwap', function (e) {
      var isCartOp = e.detail && e.detail.target && e.detail.target.id === 'cartBody';
      if (isCartOp) {
        var countBadge = document.getElementById('cartCount');
        var count = document.querySelectorAll('#cartBody .cart-item').length;
        if (countBadge) {
          countBadge.textContent = count;
          countBadge.style.display = (count > 0) ? '' : 'none';
        }
        // Open the drawer when an item is added.
        if (e.detail && e.detail.requestConfig && /\/cart\/add/.test(e.detail.requestConfig.path)) {
          openCart();
        }
      }
    });
  })();

  // ---- Booking overlay ----
  (function () {
    var overlay = document.getElementById('bookingOverlay');
    if (!overlay) return;
    var form = document.getElementById('bookingForm');
    var closeBtn = document.getElementById('bookingClose');
    var cancelBtn = document.getElementById('bookingCancel');
    var headerTrigger = document.getElementById('headerBookingTrigger');

    function openBooking() {
      overlay.classList.add('open');
      document.body.style.overflow = 'hidden';
    }
    function closeBooking() {
      overlay.classList.remove('open');
      document.body.style.overflow = '';
    }
    function resetForm() {
      if (!form) return;
      form.reset();
      Object.keys(form.elements).forEach(function (k) {
        var el = form.elements[k];
        var field = el.closest ? el.closest('.booking-field') : null;
        if (field) field.classList.remove('is-invalid');
      });
    }

    document.addEventListener('click', function (e) {
      var topicLink = e.target && e.target.closest ? e.target.closest('[data-booking-topic]') : null;
      if (topicLink) {
        e.preventDefault();
        var topicSelect = document.getElementById('bTopic');
        if (topicSelect) topicSelect.value = topicLink.getAttribute('data-booking-topic');
        var interest = topicLink.getAttribute('data-booking-interest');
        if (interest) {
          var msgField = document.getElementById('bMessage');
          if (msgField) msgField.value = "I'm interested in " + interest + ". ";
        }
        openBooking();
        return;
      }
      if (e.target && e.target.classList && e.target.classList.contains('pricing-btn')) {
        e.preventDefault(); openBooking();
      }
      if (e.target && e.target.id === 'bookingTrigger') { e.preventDefault(); openBooking(); }
    });
    if (headerTrigger) {
      headerTrigger.addEventListener('click', function (e) { e.preventDefault(); openBooking(); });
      headerTrigger.addEventListener('keydown', function (e) {
        if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openBooking(); }
      });
    }
    if (closeBtn) closeBtn.addEventListener('click', function () { closeBooking(); resetForm(); });
    if (cancelBtn) cancelBtn.addEventListener('click', function () { closeBooking(); resetForm(); });
    overlay.addEventListener('click', function (e) { if (e.target === overlay) { closeBooking(); resetForm(); } });

    if (form) {
      function validateField(field) {
        var input = field.querySelector('input, select');
        if (!input) return true;
        if (input.hasAttribute('required') && !input.value.trim()) { field.classList.add('is-invalid'); return false; }
        if (input.type === 'email' && input.value.trim()) {
          if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(input.value.trim())) { field.classList.add('is-invalid'); return false; }
        }
        field.classList.remove('is-invalid');
        return true;
      }
      form.addEventListener('input', function () {
        form.querySelectorAll('.booking-field').forEach(function (f) { validateField(f); });
      });
      form.addEventListener('submit', function (e) {
        // Validate first: when a required field is empty the captcha driver
        // bails without preventing the native submit, so an invalid form
        // must be stopped here or it posts to the server as-is.
        var fields = form.querySelectorAll('.booking-field');
        var valid = true;
        fields.forEach(function (f) { if (!validateField(f)) valid = false; });
        if (!valid) { e.preventDefault(); return; }
        // If a captcha is attached, let the captcha driver solve it first
        // (same pattern as wireAjaxForm) and only submit on the real attempt.
        var widget = form.querySelector('altcha-widget');
        if (widget && form.dataset.captchaVerified !== '1') {
          return;
        }
        e.preventDefault();
        var fd = new FormData(form);
        fetch(form.action || '/booking', { method: 'POST', body: fd, headers: { 'X-HTML': '1' } })
          .then(function (res) { return res.text(); })
          .then(function (html) {
            var body = document.getElementById('bookingBody');
            if (body) body.innerHTML = html;
            setTimeout(closeBooking, 4000);
          })
          .catch(function () {
            var body = document.getElementById('bookingBody');
            if (body) body.innerHTML = '<div class="booking-confirmation" style="display:flex;"><p>Something went wrong. Please email <a href="mailto:info@asa-oz.com">info@asa-oz.com</a>.</p></div>';
          });
      });
    }
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && overlay.classList.contains('open')) { closeBooking(); resetForm(); }
    });
  })();

  // ---- Photo marquees: pause the decorative animation off-screen or for reduced motion ----
  (function () {
    var marquees = Array.prototype.slice.call(
      document.querySelectorAll('.hero-marquee, .moments-marquee')
    );
    if (!marquees.length) return;
    var reduceMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)');
    function isReduced() {
      return !!(reduceMotion && reduceMotion.matches);
    }
    function pauseAll(paused) {
      marquees.forEach(function (el) {
        el.classList.toggle('is-paused', paused);
      });
    }
    if (isReduced()) pauseAll(true);
    if (!('IntersectionObserver' in window)) return;
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (isReduced()) return;
        entry.target.classList.toggle('is-paused', !entry.isIntersecting);
      });
    }, { threshold: 0 });
    function observe() {
      marquees.forEach(function (el) { io.observe(el); });
    }
    if (!isReduced()) observe();
    if (reduceMotion && reduceMotion.addEventListener) {
      reduceMotion.addEventListener('change', function () {
        if (isReduced()) {
          io.disconnect();
          pauseAll(true);
        } else {
          pauseAll(false);
          observe();
        }
      });
    }
  })();

  // ---- Cookie consent (GDPR / Google Consent Mode v2) ----
  (function () {
    var STORE_KEY = 'asa-oz-consent';
    var COOKIE_NAME = 'asa-oz-consent';
    var COOKIE_MAX_AGE = 60 * 60 * 24 * 180; // 180 days
    var bar = document.getElementById('cookieBar');
    if (!bar) return;

    function setCookie(name, value, maxAge) {
      try {
        document.cookie = name + '=' + encodeURIComponent(value) + '; path=/; max-age=' + maxAge + '; SameSite=Lax';
      } catch (e) {}
    }
    function loadGA() {
      // GA4 loads only after affirmative consent (ePrivacy).
      if (!window.ASA_GA_ID) return;
      if (document.getElementById('asa-ga')) return;
      var s = document.createElement('script');
      s.id = 'asa-ga';
      s.async = true;
      s.src = 'https://www.googletagmanager.com/gtag/js?id=' + window.ASA_GA_ID;
      document.head.appendChild(s);
      s.onload = function () {
        if (typeof window.gtag === 'function') {
          gtag('config', window.ASA_GA_ID, { send_page_view: true });
        }
      };
    }
    function loadAds() {
      // AdSense loads only after affirmative consent (ePrivacy).
      if (!window.ASA_ADSENSE_PUB_ID) return;
      if (document.getElementById('asa-adsense')) return;
      var s = document.createElement('script');
      s.id = 'asa-adsense';
      s.async = true;
      s.crossOrigin = 'anonymous';
      s.src = 'https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client=ca-' + window.ASA_ADSENSE_PUB_ID;
      document.head.appendChild(s);
    }
    function applyConsent(value) {
      // Mirror to both localStorage and a first-party cookie so AdSense and
      // any future third-party SDKs see a consistent state.
      try { localStorage.setItem(STORE_KEY, value); } catch (e) {}
      setCookie(COOKIE_NAME, value, COOKIE_MAX_AGE);
      if (typeof window.gtag === 'function') {
        if (value === 'all') {
          gtag('consent', 'update', {
            ad_storage: 'granted',
            ad_user_data: 'granted',
            ad_personalization: 'granted',
            analytics_storage: 'granted'
          });
          loadGA();
          loadAds();
        } else {
          gtag('consent', 'update', {
            ad_storage: 'denied',
            ad_user_data: 'denied',
            ad_personalization: 'denied',
            analytics_storage: 'denied'
          });
        }
      }
    }
    function setConsent(value) {
      bar.classList.remove('show');
      bar.classList.add('is-hidden');
      applyConsent(value);
    }
    // The bar is anchored to the bottom of the viewport (see .cookie-bar in
    // shared.css), so no header offset is needed.
    var stored = null;
    try { stored = localStorage.getItem(STORE_KEY); } catch (e) {}
    if (stored === 'all') {
      // Apply granted signals for returning users who accepted previously.
      applyConsent('all');
      bar.classList.add('is-hidden');
    } else if (stored === 'necessary') {
      bar.classList.add('is-hidden');
    } else {
      requestAnimationFrame(function () {
        requestAnimationFrame(function () { bar.classList.add('show'); });
      });
    }
    var accept = document.getElementById('ckAccept');
    var reject = document.getElementById('ckReject');
    if (accept) accept.addEventListener('click', function () { setConsent('all'); });
    if (reject) reject.addEventListener('click', function () { setConsent('necessary'); });
    // Footer "Cookie preferences" reopens the banner without clearing the choice.
    document.querySelectorAll('[data-cookie-prefs]').forEach(function (el) {
      el.addEventListener('click', function (e) {
        e.preventDefault();
        bar.classList.remove('is-hidden');
        bar.classList.add('show');
      });
    });
  })();

  // ---- Scroll reveal ----
  var items = document.querySelectorAll('.reveal');
  if ('IntersectionObserver' in window) {
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (e) {
        if (e.isIntersecting) {
          var el = e.target;
          el.classList.add('in');
          io.unobserve(el);
        }
      });
    }, { threshold: 0.01, rootMargin: '0px 0px 80px 0px' });
    items.forEach(function (el) { io.observe(el); });
  } else {
    items.forEach(function (el) { el.classList.add('in'); });
  }

  // ---- Story card share / copy link ----
  (function () {
    var buttons = document.querySelectorAll('.blog-share, .shop-share');
    if (!buttons.length) return;
    var status = document.getElementById('shareStatus');
    var timers = new WeakMap();

    function announce(message) {
      if (!status) return;
      // Clear first so a repeat of the same message is still read out.
      status.textContent = '';
      window.setTimeout(function () { status.textContent = message; }, 60);
    }

    function markCopied(btn, label) {
      btn.classList.add('is-copied');
      btn.setAttribute('aria-label', 'Link copied');
      var pending = timers.get(btn);
      if (pending) window.clearTimeout(pending);
      timers.set(btn, window.setTimeout(function () {
        btn.classList.remove('is-copied');
        btn.setAttribute('aria-label', label);
      }, 2400));
    }

    function legacyCopy(url) {
      var field = document.createElement('textarea');
      field.value = url;
      field.setAttribute('readonly', '');
      field.style.position = 'fixed';
      field.style.opacity = '0';
      document.body.appendChild(field);
      field.select();
      var ok = false;
      try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
      document.body.removeChild(field);
      return ok;
    }

    function copy(url, title, btn, label) {
      function done() {
        markCopied(btn, label);
        announce('Link to ' + title + ' copied to clipboard');
      }
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(url).then(done, function () {
          if (legacyCopy(url)) done();
          else announce('Could not copy the link. Please copy it from the address bar.');
        });
        return;
      }
      if (legacyCopy(url)) done();
      else announce('Could not copy the link. Please copy it from the address bar.');
    }

    buttons.forEach(function (btn) {
      btn.addEventListener('click', function (e) {
        e.preventDefault();
        e.stopPropagation();
        var url = btn.getAttribute('data-share-url');
        if (!url) return;
        var title = btn.getAttribute('data-share-title') || document.title;
        var label = btn.getAttribute('data-share-label') || 'Copy link';

        // Native share sheet where it exists (mobile, and Safari on desktop),
        // clipboard everywhere else.
        if (navigator.share) {
          navigator.share({ title: title, url: url }).catch(function (err) {
            if (err && err.name === 'AbortError') return;
            copy(url, title, btn, label);
          });
          return;
        }
        copy(url, title, btn, label);
      });
    });
  })();

  // ---- Waitlist / feedback / contact forms (server-driven) ----
  function wireAjaxForm(formId, msgId) {
    var form = document.getElementById(formId);
    if (!form) return;
    form.addEventListener('submit', function (e) {
      // If a captcha is attached, solve it first. The captcha driver
      // (captcha.js) does the solving and then re-submits the form, so
      // this listener is only reached on the second attempt.
      var widget = form.nextElementSibling;
      while (widget && widget.tagName !== 'ALTCHA-WIDGET') {
        widget = widget.nextElementSibling;
      }
      if (widget && form.dataset.captchaVerified !== '1') {
        // The captcha driver will handle this submit. Let it.
        return;
      }
      e.preventDefault();
      var msg = document.getElementById(msgId);
      var fd = new FormData(form);
      fetch(form.action, { method: 'POST', body: fd })
        .then(function (r) { return r.text(); })
        .then(function (html) {
          if (msg) msg.innerHTML = html;
          form.reset && form.reset();
        })
        .catch(function () { if (msg) msg.innerHTML = '<p class="msg" style="color:#b5482c;">Something went wrong. Please try again.</p>'; });
    });
  }
  wireAjaxForm('waitform', 'waitlistMsg');
  wireAjaxForm('feedbackForm', 'feedbackMsg');
  wireAjaxForm('contactForm', 'contactMsg');

  // ---- Journey form feedback (htmx-driven) ----
  // htmx swaps the server reply into #formMsg but leaves it at opacity 0 (see
  // .signup .msg in index.css), so the submission succeeded with no visible
  // feedback. Add .show so the reply fades in.
  var journeyForm = document.getElementById('journeyform');
  if (journeyForm) {
    journeyForm.addEventListener('htmx:afterSwap', function () {
      var m = document.getElementById('formMsg');
      if (m) m.classList.add('show');
    });
    var journeyClose = document.querySelector('.join-close');
    if (journeyClose) journeyClose.addEventListener('click', function () { var m = document.getElementById('formMsg'); if (m) m.innerHTML = ''; });
  }

  // ---- Offerings dropdown ----
  (function () {
    var offerings = document.querySelector('.nav-offerings');
    if (!offerings) return;
    var trigger = offerings.querySelector('.nav-offerings-trigger');
    var dropdown = offerings.querySelector('.nav-offerings-dropdown');
    if (!trigger || !dropdown) return;

    function openDropdown() {
      offerings.setAttribute('aria-expanded', 'true');
    }
    function closeDropdown() {
      offerings.setAttribute('aria-expanded', 'false');
    }
    trigger.addEventListener('click', function (e) {
      e.stopPropagation();
      if (offerings.getAttribute('aria-expanded') === 'true') closeDropdown(); else openDropdown();
    });
    document.addEventListener('click', function (e) {
      if (!offerings.contains(e.target)) closeDropdown();
    });
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') { closeDropdown(); trigger.focus(); }
    });
    // Close on link click
    dropdown.querySelectorAll('a').forEach(function (link) {
      link.addEventListener('click', closeDropdown);
    });
  })();
})();