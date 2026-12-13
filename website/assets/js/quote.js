/* Fee builder - /get-quote/ only, loaded through the page's `scripts` block.
   ---------------------------------------------------------------------------
   Every amount this file adds up is read from data-price attributes the build
   rendered out of website/data/pricing.json; there is no price table in here and
   no JSON payload to fetch, so a page and its arithmetic can never disagree and
   the first paint costs no extra request.

   Markup contract (website/pages/get-quote.html):
     [data-quote]              - the builder root, carries data-vat / data-version
     [data-quote-sector]       - sector <select>
     [data-quote-profession]   - profession <select>; options carry data-group
     [data-quote-package]      - radio per package, data-price / data-name / data-includes
     [data-quote-addon]        - checkbox per add-on, data-price / data-name
     [data-quote-row]          - the <li> around an add-on, data-groups
     [data-addon-price]        - the add-on's amount, hidden when the package covers it
     [data-addon-included]     - the "Included" badge, shown in place of the amount
     [data-quote-lines]        - summary list; one item per chosen line
     [data-quote-total]        - the annual total
     [data-quote-vat]          - the including-VAT line
     [data-quote-reset]        - start again

   The confirmation CTA is the site's ordinary [data-booking-open] button, so
   this script only seeds localStorage with the non-personal selection before
   the wizard opens. Leaving the page is safe: nothing was submitted. */

(function () {
  'use strict';

  var root = document.querySelector('[data-quote]');
  if (!root) return;

  var sectorSelect = root.querySelector('[data-quote-sector]');
  var professionSelect = root.querySelector('[data-quote-profession]');
  var linesEl = root.querySelector('[data-quote-lines]');
  if (!sectorSelect || !professionSelect || !linesEl) return;

  var packageInputs = toArray(root.querySelectorAll('[data-quote-package]'));
  var addonInputs = toArray(root.querySelectorAll('[data-quote-addon]'));
  var addonRows = toArray(root.querySelectorAll('[data-quote-row]'));
  var packageNameEl = root.querySelector('[data-quote-package-name]');
  var packagePriceEl = root.querySelector('[data-quote-package-price]');
  var totalEl = root.querySelector('[data-quote-total]');
  var vatEl = root.querySelector('[data-quote-vat]');
  var resetButton = root.querySelector('[data-quote-reset]');
  var confirmButton = root.querySelector('[data-booking-open]');

  var vatRate = parseFloat(root.getAttribute('data-vat')) || 0;
  var version = root.getAttribute('data-version') || '';
  var seedKey = 'sial_quote_seed';

  /* Sector -> its professions. Captured from the rendered <select> before the
     list is ever rewritten, so the taxonomy still comes from booking.json. */
  var professionsByGroup = {};
  toArray(professionSelect.options).forEach(function (option) {
    var group = option.getAttribute('data-group') || '';
    if (!professionsByGroup[group]) professionsByGroup[group] = [];
    professionsByGroup[group].push({ value: option.value, label: option.textContent });
  });

  var chosenProfession = {};
  /* What the reader ticked themselves, so a package change can re-derive the
     included rows without discarding a deliberate choice. */
  var manualAddons = {};
  var initialGroup = sectorSelect.value;
  var initialProfession = professionSelect.value;

  function toArray(list) {
    return Array.prototype.slice.call(list);
  }

  function money(value, decimals) {
    var places = decimals || 0;
    return '\u00A3' + Number(value).toLocaleString('en-GB', {
      minimumFractionDigits: places,
      maximumFractionDigits: places
    });
  }

  function selectedPackage() {
    for (var i = 0; i < packageInputs.length; i += 1) {
      if (packageInputs[i].checked) return packageInputs[i];
    }
    return packageInputs[0] || null;
  }

  /* The add-ons a sector may buy. An add-on with no data-groups applies to
     every sector; one that applies is shown, one that does not is hidden and
     unticked so it can never be counted invisibly. */
  function servesGroup(row, group) {
    var raw = row.getAttribute('data-groups') || '';
    if (!raw) return true;
    return raw.split(',').indexOf(group) !== -1;
  }

  function applyAddons(group) {
    addonRows.forEach(function (row) {
      var visible = servesGroup(row, group);
      var input = row.querySelector('[data-quote-addon]');
      row.hidden = !visible;
      if (visible || !input) return;
      input.checked = false;
      manualAddons[input.value] = false;
    });
  }

  function renderProfessions(group, preferred) {
    if (!professionsByGroup[group]) return;
    var keep = preferred || chosenProfession[group];
    professionSelect.textContent = '';
    professionsByGroup[group].forEach(function (item) {
      var option = document.createElement('option');
      option.value = item.value;
      option.textContent = item.label;
      professionSelect.appendChild(option);
    });
    var list = professionsByGroup[group];
    professionSelect.value = keep && professionSelect.querySelector('option[value="' + keep + '"]')
      ? keep
      : list[0].value;
    chosenProfession[group] = professionSelect.value;
  }

  function markedPackage(chosen) {
    packageInputs.forEach(function (input) {
      var card = input.closest('.quote-package') || input.parentNode;
      if (input === chosen) card.setAttribute('data-selected', 'true');
      else card.removeAttribute('data-selected');
    });
  }

  function addonLine(input, price) {
    var item = document.createElement('li');
    item.setAttribute('data-quote-line', input.value);
    var name = document.createElement('span');
    name.textContent = input.getAttribute('data-name');
    var amount = document.createElement('span');
    amount.textContent = money(price);
    item.appendChild(name);
    item.appendChild(amount);
    return item;
  }

  /* The add-ons a package already covers. Rendered out of pricing.json into
     data-includes, so the fee list stays the single source of truth. */
  function includedIds(chosen) {
    var raw = chosen.getAttribute('data-includes') || '';
    return raw ? raw.split(',') : [];
  }

  /* An included row is ticked, locked and swapped from its amount to an
     "Included" badge; its cost is already inside the package price, so it must
     never be added again. */
  function markIncluded(input, included) {
    var row = input.closest('[data-quote-row]');
    if (!row) return;
    var priceEl = row.querySelector('[data-addon-price]');
    var badgeEl = row.querySelector('[data-addon-included]');
    input.disabled = included;
    if (included) row.setAttribute('data-included', 'true');
    else row.removeAttribute('data-included');
    if (priceEl) priceEl.hidden = included;
    if (badgeEl) badgeEl.hidden = !included;
  }

  function recalc() {
    var chosen = selectedPackage();
    if (!chosen) return;

    var includes = includedIds(chosen);
    var subtotal = Number(chosen.getAttribute('data-price')) || 0;
    markedPackage(chosen);

    if (packageNameEl) packageNameEl.textContent = chosen.getAttribute('data-name') + ' package';
    if (packagePriceEl) packagePriceEl.textContent = money(subtotal);

    toArray(linesEl.querySelectorAll('[data-quote-line]')).forEach(function (node) {
      linesEl.removeChild(node);
    });

    addonInputs.forEach(function (input) {
      var row = input.closest('[data-quote-row]');
      var included = includes.indexOf(input.value) !== -1;
      markIncluded(input, included);
      /* A deliberate tick survives a package change; an included row is ticked
         for the reader and unticked again when the package stops covering it. */
      input.checked = included || manualAddons[input.value] === true;
      if (included || !input.checked || (row && row.hidden)) return;
      var price = Number(input.getAttribute('data-price')) || 0;
      subtotal += price;
      linesEl.appendChild(addonLine(input, price));
    });

    if (totalEl) totalEl.textContent = money(subtotal);
    if (vatEl) vatEl.textContent = money(subtotal * (1 + vatRate / 100), 2) + ' per year including VAT';
  }

  /* What the wizard may want to know later: which sector, profession, package
     and add-ons produced the number on screen. No name, email or phone number
     is ever put here, and nothing is sent anywhere. */
  function seed() {
    var chosen = selectedPackage();
    var includes = chosen ? includedIds(chosen) : [];
    return {
      version: version,
      verified_at: new Date().toISOString(),
      group: sectorSelect.value,
      profession: professionSelect.value,
      package: chosen ? chosen.value : '',
      addons: addonInputs
        .filter(function (input) {
          var row = input.closest('[data-quote-row]');
          if (!input.checked || (row && row.hidden)) return false;
          /* Covered by the package rather than bought on top of it. */
          return includes.indexOf(input.value) === -1;
        })
        .map(function (input) {
          return input.value;
        })
    };
  }

  function store() {
    try {
      window.localStorage.setItem(seedKey, JSON.stringify(seed()));
    } catch (err) {
      /* Private mode or a blocked storage: the wizard still opens, it simply
         starts without the pre-filled selection. */
    }
  }

  function reset() {
    sectorSelect.value = initialGroup;
    renderProfessions(initialGroup, initialProfession);
    applyAddons(initialGroup);
    manualAddons = {};
    addonInputs.forEach(function (input) {
      input.checked = false;
    });
    /* defaultChecked is the package the build marked as chosen, so "start
       again" returns to the published default rather than to nothing. */
    packageInputs.forEach(function (input) {
      input.checked = input.defaultChecked;
    });
    recalc();
  }

  sectorSelect.addEventListener('change', function () {
    renderProfessions(sectorSelect.value);
    applyAddons(sectorSelect.value);
    recalc();
  });

  professionSelect.addEventListener('change', function () {
    chosenProfession[sectorSelect.value] = professionSelect.value;
  });

  packageInputs.forEach(function (input) {
    input.addEventListener('change', recalc);
  });

  addonInputs.forEach(function (input) {
    input.addEventListener('change', function () {
      manualAddons[input.value] = input.checked;
      recalc();
    });
  });

  if (resetButton) resetButton.addEventListener('click', reset);
  if (confirmButton) confirmButton.addEventListener('click', store);

  /* A restored form state (back button, bfcache) can disagree with the sector
     dropdown, so both lists are reconciled against the current selection once
     on load rather than trusted. */
  renderProfessions(sectorSelect.value, professionSelect.value);
  applyAddons(sectorSelect.value);
  recalc();
})();
