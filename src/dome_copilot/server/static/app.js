// DOME Copilot, local page. Plain JavaScript with no build step. See docs/local-api.md.
'use strict';

(function () {
  const SCREENS = {
    setup: ['Paper and model', 'Add your paper and choose the large language model that drafts the DOME transparency report.'],
    draft: ['Drafting the answers', 'Copilot drafts the 21 answers from your paper, which takes a few minutes.'],
    check: ['Check the answers', 'Check each answer against its quote and edit any that are wrong.'],
    send: ['Download or save', 'Download the entry, or save it as a draft in DOME Registry to submit it there.'],
  };
  const ORDER = ['setup', 'draft', 'check', 'send'];
  const SAVED = 'dome-copilot-check';
  // The Registry draft that each run saved to, so that saving again fills the same draft.
  const DRAFTS = 'dome-copilot-drafts';
  const MB = 1024 * 1024;

  const state = {
    token: '',
    info: null,
    providers: [],
    settings: null,
    screen: 'setup',
    resolved: null,
    files: [],
    // The open PDF downloaded for the paper that was found, while it is in `files`.
    fetchedPdf: null,
    run: null,
    answers: {},
    exported: null,
    drafts: {},
    // Publication details the person typed on the last step, which win over the others.
    edits: {},
  };

  // Small helpers ---------------------------------------------------------------------------

  const $ = (id) => document.getElementById(id);

  // A copy on the web gives each browser its own session in place of the start-up token.
  const HOSTED = document.documentElement.hasAttribute('data-hosted');
  const NOT_ANSWERING = HOSTED
    ? 'DOME Copilot is not answering, so check your connection and try again.'
    : 'DOME Copilot is not answering, so check that its window is still open.';
  const CLOSED = HOSTED
    ? 'Your session has ended, so reload this page to start a new one.'
    : 'Open DOME Copilot from the address that the command line gave you.';

  // The ways Copilot drafts, by the id that a run reports with its version, such as large@1.0.0.
  // A copy on the web explains them on its About pages, and a copy on a computer links to GitHub.
  const MODES = {
    large: { label: 'Large model', readme: 'large-model' },
    small: { label: 'Small model', readme: 'small-model' },
    'short-context': { label: 'Short context', readme: 'short-context' },
    details: { label: 'Paper details', readme: 'paper-details' },
  };
  const PROMPTS_README = 'https://github.com/gavinf97/dome-copilot-local/blob/main/src/dome_copilot/core/prompts/README.md';

  function modeAbout(id) {
    return HOSTED ? `/about/how-it-works#${id}` : `${PROMPTS_README}#${MODES[id].readme}`;
  }

  // The mode and version of a run's prompts, or null for a version in another form.
  function modeOf(promptVersion) {
    const found = /^([a-z-]+)@(\d+\.\d+\.\d+)$/.exec(promptVersion || '');
    return found && MODES[found[1]] ? { id: found[1], version: found[2], ...MODES[found[1]] } : null;
  }

  const RENEWED =
    'Your session ended, so your key and token were deleted. Everything on this page is still here, so add them again and try once more.';

  function el(tag, attrs, ...children) {
    const node = document.createElement(tag);
    for (const [name, value] of Object.entries(attrs || {})) {
      if (value === null || value === undefined || value === false) continue;
      if (name === 'class') node.className = value;
      else if (name === 'text') node.textContent = value;
      else if (name.startsWith('on')) node.addEventListener(name.slice(2), value);
      else node.setAttribute(name, value === true ? '' : String(value));
    }
    for (const child of children.flat()) {
      if (child === null || child === undefined || child === false) continue;
      node.append(child instanceof Node ? child : document.createTextNode(String(child)));
    }
    return node;
  }

  const ICONS = {
    check: ['M4 12.5l5 5L20 6.5'],
    caution: ['M12 3.5L22 20.5H2z', 'M12 10v5', 'M12 17.5v0.5'],
    pencil: ['M4 20l1-4L16.5 4.5l3 3L8 19z', 'M14 7l3 3'],
    dash: ['M5 12h14'],
    cross: ['M6 6l12 12', 'M18 6L6 18'],
  };

  function icon(name) {
    const ns = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(ns, 'svg');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('aria-hidden', 'true');
    svg.setAttribute('focusable', 'false');
    for (const d of ICONS[name]) {
      const path = document.createElementNS(ns, 'path');
      path.setAttribute('d', d);
      path.setAttribute('fill', 'none');
      path.setAttribute('stroke', 'currentColor');
      path.setAttribute('stroke-width', '2.4');
      path.setAttribute('stroke-linecap', 'round');
      path.setAttribute('stroke-linejoin', 'round');
      svg.append(path);
    }
    return svg;
  }

  function mark(tone, iconName, words) {
    return el('span', { class: `state is-${tone}` }, icon(iconName), words);
  }

  function announce(text) {
    const live = $('live');
    live.textContent = '';
    window.setTimeout(() => {
      live.textContent = text;
    }, 50);
  }

  function setError(input, problemId, message) {
    const problem = $(problemId);
    problem.textContent = message || '';
    if (input) {
      if (message) input.setAttribute('aria-invalid', 'true');
      else input.removeAttribute('aria-invalid');
    }
    if (message && input) input.focus();
  }

  function showResult(box, tone, ...parts) {
    box.replaceChildren(...parts.filter(Boolean).map((p) => (p instanceof Node ? p : el('p', {}, p))));
    box.className = `result is-${tone}`;
    box.hidden = false;
  }

  function sizeText(bytes) {
    return bytes >= MB ? `${(bytes / MB).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`;
  }

  function isAddress(text) {
    return /^https?:\/\/[^\s]+$/i.test(text);
  }

  // Talking to the server --------------------------------------------------------------------

  class Problem extends Error {}

  function readToken() {
    const found = /(?:^#|&)token=([A-Za-z0-9_-]+)/.exec(window.location.hash);
    if (found) {
      sessionStorage.setItem('dome-copilot-token', found[1]);
      history.replaceState(null, '', window.location.pathname + window.location.search);
    }
    return sessionStorage.getItem('dome-copilot-token') || '';
  }

  function noToken() {
    document.querySelectorAll('.screen').forEach((s) => (s.hidden = true));
    $('no-token').hidden = false;
    $('title').textContent = 'DOME Copilot';
    $('intro').textContent = HOSTED ? 'Your session has ended.' : 'This page needs the address that the command line gave you.';
  }

  // What to tell the person when the server does not know this page. A copy on the web starts a new
  // session, so the paper and the answers on the page stay in view. Keys and tokens went with the
  // old session, and only the person can give them again.
  async function closed() {
    if (HOSTED) {
      try {
        const response = await fetch('/api/info', { credentials: 'same-origin', cache: 'no-store' });
        if (response.ok) {
          const settings = await fetch('/api/settings', { credentials: 'same-origin', cache: 'no-store' });
          if (settings.ok) {
            state.settings = await settings.json();
            $('key').placeholder = '';
            $('key-remove').hidden = true;
            $('registry-token').placeholder = '';
            if ($('notice-ok').checked) saveSettings({ noticeSeen: true }).catch(() => {});
            const problem = new Problem(RENEWED);
            problem.renewed = true;
            return problem;
          }
        }
      } catch {
        // The page that says the session has ended is shown below.
      }
    }
    noToken();
    return new Problem(CLOSED);
  }

  async function api(path, options) {
    const { method = 'GET', body } = options || {};
    const headers = { 'X-Dome-Token': state.token };
    if (body !== undefined) headers['Content-Type'] = 'application/json';
    let response;
    try {
      response = await fetch(path, {
        method,
        headers,
        body: body === undefined ? undefined : JSON.stringify(body),
        credentials: 'same-origin',
        cache: 'no-store',
      });
    } catch {
      const problem = new Problem(NOT_ANSWERING);
      problem.unknown = true;
      throw problem;
    }
    if (response.status === 401) throw await closed();
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const problem = new Problem(data.detail || 'Something went wrong, so please try again.');
      problem.data = data;
      throw problem;
    }
    return data;
  }

  async function saveSettings(change) {
    state.settings = await api('/api/settings', { method: 'PUT', body: change });
    return state.settings;
  }

  // Screens ----------------------------------------------------------------------------------

  function go(screen) {
    if ((screen === 'check' || screen === 'send') && !Object.keys(state.answers).length) screen = 'setup';
    state.screen = screen;
    for (const name of ORDER) $(`screen-${name}`).hidden = name !== screen;
    const at = ORDER.indexOf(screen);
    document.querySelectorAll('#steps li').forEach((item) => {
      const index = ORDER.indexOf(item.dataset.step);
      if (index === at) item.setAttribute('aria-current', 'step');
      else item.removeAttribute('aria-current');
      item.classList.toggle('is-done', index < at);
    });
    const [title, intro] = SCREENS[screen];
    $('title').textContent = title;
    $('intro').textContent = intro;
    document.title = `${title} - DOME Copilot`;
    if (screen === 'setup') showConsent();
    if (screen === 'check') renderCheck();
    if (screen === 'send') showFinish();
    window.scrollTo(0, 0);
    $('title').focus();
  }

  // A warning before the tab is closed with answers that were neither downloaded nor saved.
  window.addEventListener('beforeunload', (event) => {
    if (state.kept === false && state.answers && Object.keys(state.answers).length) {
      event.preventDefault();
      event.returnValue = '';
    }
  });

  document.addEventListener('click', (event) => {
    const target = event.target.closest('[data-go]');
    if (target) go(target.dataset.go);
  });

  // 1. Paper and model: the model ---------------------------------------------------------------------------------

  function provider() {
    return state.providers.find((p) => p.id === $('provider').value) || null;
  }

  function keySaved(p) {
    return !!(p && state.settings && state.settings.keysSet.includes(p.id));
  }

  function fillProviders() {
    const select = $('provider');
    select.replaceChildren();
    const groups = [
      ['On this computer', state.providers.filter((p) => p.local)],
      ['Online', state.providers.filter((p) => !p.local)],
    ];
    for (const [label, list] of groups) {
      if (!list.length) continue;
      const group = el('optgroup', { label });
      for (const p of list) {
        group.append(el('option', { value: p.id }, p.local ? `${p.label} (on this computer)` : p.label));
      }
      select.append(group);
    }
    const chosen = state.settings.provider;
    if (chosen && state.providers.some((p) => p.id === chosen)) select.value = chosen;
    fillPicker(groups);
  }

  // The provider picker. One click opens it, and it stays open until a choice, Escape or a click
  // outside it. It shows the main providers, and "More providers" opens the others.
  function fillPicker(groups) {
    const panel = $('provider-options');
    const anyMain = state.providers.some((p) => p.main);
    const isMain = (p) => !anyMain || p.main;
    const more = el('div', { id: 'provider-more', hidden: true });
    const count = state.providers.filter((p) => !isMain(p)).length;
    panel.replaceChildren();
    for (const [label, list] of groups) {
      const both = [
        [panel, label, list.filter(isMain)],
        [more, label, list.filter((p) => !isMain(p))],
      ];
      for (const [into, legend, some] of both) {
        if (some.length) {
          into.append(el('fieldset', { class: 'picker-group' }, el('legend', {}, legend), some.map(pickerOption)));
        }
      }
    }
    if (count) {
      const button = el(
        'button',
        {
          type: 'button',
          id: 'provider-more-toggle',
          class: 'picker-more',
          'aria-expanded': 'false',
          'aria-controls': 'provider-more',
          onclick: () => {
            showMore(more.hidden);
            if (!more.hidden) more.querySelector('input').focus();
          },
        },
        el('span', { id: 'provider-more-words' }),
      );
      button.dataset.count = String(count);
      panel.append(button, more);
      showMore(false);
    }
    showChosen();
  }

  function showMore(open) {
    const button = $('provider-more-toggle');
    if (!button) return;
    $('provider-more').hidden = !open;
    button.setAttribute('aria-expanded', String(open));
    $('provider-more-words').textContent = open ? 'Fewer providers' : `More providers (${button.dataset.count})`;
  }

  function pickerOption(p) {
    const radio = el('input', { type: 'radio', name: 'provider-choice', value: p.id, class: 'visually-hidden' });
    radio.checked = p.id === $('provider').value;
    // Arrow keys also make a click, with no pointer behind it, and only move the choice.
    radio.addEventListener('click', (event) => {
      if (event.detail > 0) choose(p.id);
    });
    radio.addEventListener('keydown', (event) => {
      if (event.key === 'Enter' || event.key === ' ') {
        event.preventDefault();
        choose(p.id);
      }
    });
    const tick = el('span', { class: 'picker-tick' }, icon('check'));
    return el('label', { class: 'picker-option' }, radio, logo(p), el('span', { class: 'picker-name' }, p.label), tick);
  }

  // The provider's logo, or its first letter when there is none. The name stands beside it.
  function logo(p) {
    return el(
      'span',
      { class: 'provider-logo', 'aria-hidden': 'true' },
      p.logo ? el('img', { src: `/static/logos/${p.id}.svg`, alt: '', width: 20, height: 20 }) : p.label.charAt(0).toUpperCase(),
    );
  }

  function showChosen() {
    const p = provider();
    const button = $('provider-chosen');
    if (!p) button.textContent = 'Choose a provider';
    else button.replaceChildren(logo(p), el('span', {}, p.local ? `${p.label} (on this computer)` : p.label));
  }

  function openPicker(open) {
    $('provider-options').hidden = !open;
    $('provider-chosen').setAttribute('aria-expanded', String(open));
    if (open) {
      const radios = [...$('provider-options').querySelectorAll('input')];
      // Arrow keys may have moved the choice before Escape, so the real one is shown again.
      for (const radio of radios) radio.checked = radio.value === $('provider').value;
      const checked = radios.find((radio) => radio.checked) || radios[0];
      const more = $('provider-more');
      showMore(!!(more && checked && more.contains(checked)));
      if (checked) checked.focus();
    }
  }

  function choose(id) {
    const select = $('provider');
    const changed = select.value !== id;
    select.value = id;
    showChosen();
    openPicker(false);
    $('provider-chosen').focus();
    if (changed) select.dispatchEvent(new Event('change'));
  }

  function showProvider(first) {
    const p = provider();
    if (!p) return;
    const keepSaved = first && state.settings.provider === p.id;
    $('base-url').value = keepSaved && state.settings.baseUrl ? state.settings.baseUrl : p.base_url || '';
    $('base-url-help').textContent = p.local
      ? 'The address where the model runs on this computer'
      : p.base_url
        ? 'Change it only if your provider gave you another address'
        : 'The address of any OpenAI-compatible API, starting with https://';
    $('provider-notes').textContent = p.notes || '';
    $('cap-field').hidden = p.adapter !== 'ollama';
    $('cap').value = state.settings.contextCap ? String(state.settings.contextCap) : '';
    setError($('cap'), 'cap-problem', '');
    $('model').value = keepSaved ? state.settings.model || '' : '';
    showKnown(p);
    $('probe-result').hidden = true;
    setError($('model'), 'model-problem', '');
    setError($('base-url'), 'base-url-problem', '');
    setError($('key'), 'key-problem', '');
    $('key').value = '';

    const field = $('key-field');
    field.hidden = p.key === 'none';
    $('key-optional').hidden = p.key !== 'optional';
    const saved = keySaved(p);
    $('key').placeholder = saved ? 'A key is saved, so leave this empty to keep it' : '';
    $('key-remove').hidden = !saved;
    const help = $('key-help');
    const where = HOSTED
      ? 'Held in memory for your session only, and never saved to disk'
      : state.settings.keysRemembered
      ? 'Saved in the keyring of this computer'
      : 'Kept until you close DOME Copilot';
    help.replaceChildren(where);
    if (p.key_url && isAddress(p.key_url)) {
      help.append(
        '. ',
        el(
          'a',
          { href: p.key_url, target: '_blank', rel: 'noopener noreferrer' },
          `Get your ${p.label} key`,
          el('span', { class: 'visually-hidden' }, ' (opens in a new tab)'),
        ),
      );
    }
    if (HOSTED) {
      help.append(
        '. ',
        el(
          'a',
          { href: '/about/api-keys', target: '_blank', rel: 'noopener' },
          'How we handle your key, and why to delete it after use',
          el('span', { class: 'visually-hidden' }, ' (opens in a new tab)'),
        ),
      );
    }
    if (p.key_env) help.append('. Or set ', el('code', {}, p.key_env), ' before you start DOME Copilot');
    $('models-load').hidden = p.lists === false;
    if (canList(p)) loadModels(true);
  }

  // Whether the service can be asked for its models now. Some answer without a key.
  function canList(p) {
    if (p.lists === false) return false;
    return p.key !== 'required' || p.open_list || keySaved(p) || !!$('key').value.trim();
  }

  // The names from the provider's documents, to pick from before there is a key.
  function showKnown(p) {
    const names = p.models || [];
    $('model-list').replaceChildren(...names.map((name) => el('option', { value: name })));
    const count = $('model-count');
    if (p.lists === false) {
      count.textContent = names.length
        ? `${names.length} ${p.label} models to pick from, or type another name`
        : `${p.label} does not list its models, so type the name`;
    } else if (canList(p)) count.textContent = '';
    else if (names.length) count.textContent = `${names.length} ${p.label} models to pick from, and your key loads the full list`;
    else count.textContent = `Add your ${p.label} key to load its models, or type a name`;
  }

  function modelBody(withModel) {
    const p = provider();
    const body = { provider: p.id, baseUrl: $('base-url').value.trim() };
    const key = $('key').value.trim();
    if (key) body.key = key;
    if (withModel) body.model = $('model').value.trim();
    const cap = capValue();
    if (p.adapter === 'ollama' && cap) body.contextCap = cap;
    return body;
  }

  // The context limit for Ollama: a whole number from 4096, or null when the field is empty.
  function capValue() {
    const text = $('cap').value.trim();
    return /^[0-9]{4,8}$/.test(text) && Number(text) >= 4096 ? Number(text) : null;
  }

  async function loadModels(quiet) {
    const count = $('model-count');
    const button = $('models-load');
    const p = provider();
    if (!canList(p)) {
      setError($('key'), 'key-problem', `Add your ${p.label} key to load its full list of models`);
      $('key').focus();
      return;
    }
    button.disabled = true;
    count.textContent = 'Loading the models';
    try {
      const { models } = await api('/api/models', { method: 'POST', body: modelBody(false) });
      if (provider() !== p) return;
      if (models.length) {
        $('model-list').replaceChildren(...models.map((name) => el('option', { value: name })));
        count.textContent = `${models.length} ${models.length === 1 ? 'model' : 'models'} found, so pick one or type a name`;
      } else if ((p.models || []).length) showKnown(p);
      else count.textContent = 'This provider does not list its models, so type the name';
    } catch (problem) {
      if (provider() !== p) return;
      if (quiet) showKnown(p);
      else count.textContent = problem.message;
    } finally {
      button.disabled = false;
    }
  }

  function checkModel() {
    const p = provider();
    let ok = true;
    const address = $('base-url').value.trim();
    if (!isAddress(address)) {
      setError($('base-url'), 'base-url-problem', 'Add an address that starts with https:// or http://');
      ok = false;
    } else setError($('base-url'), 'base-url-problem', '');
    if (p.key === 'required' && !$('key').value.trim() && !keySaved(p)) {
      setError($('key'), 'key-problem', `Add your ${p.label} key`);
      ok = false;
    } else setError($('key'), 'key-problem', '');
    if (p.adapter === 'ollama' && $('cap').value.trim() && !capValue()) {
      setError($('cap'), 'cap-problem', 'Add a whole number of tokens from 4096, or leave it empty');
      $('cap').closest('details').open = true;
      ok = false;
    } else setError($('cap'), 'cap-problem', '');
    if (!$('model').value.trim()) {
      setError($('model'), 'model-problem', 'Add the name of the model');
      ok = false;
    } else setError($('model'), 'model-problem', '');
    return ok;
  }

  async function probe() {
    if (!checkModel()) {
      focusProblem();
      return;
    }
    const box = $('probe-result');
    const button = $('probe');
    button.disabled = true;
    button.textContent = 'Testing';
    showResult(box, 'muted', 'Sending one short request to the model');
    try {
      const result = await api('/api/probe', { method: 'POST', body: modelBody(true) });
      const lines = [];
      if (result.ok) lines.push(el('p', {}, mark('positive', 'check', 'Connected'), ' ', result.message));
      else lines.push(el('p', {}, mark('danger', 'cross', 'Not connected'), ' ', result.message));
      if (result.contextSize) {
        lines.push(el('p', {}, `The model takes about ${result.contextSize.toLocaleString('en-GB')} tokens at once.`));
      }
      if (result.ok && result.jsonMode === false) {
        lines.push(el('p', {}, 'The model cannot be asked for JSON, so Copilot asks for it in the words of the request.'));
      }
      showResult(box, result.ok ? 'positive' : 'danger', ...lines);
    } catch (problem) {
      showResult(box, 'danger', problem.message);
    } finally {
      button.disabled = false;
      button.textContent = 'Test connection';
    }
  }

  function focusProblem() {
    const field = document.querySelector('#setup [aria-invalid="true"]');
    if (field) field.focus();
  }

  async function saveModel() {
    const p = provider();
    const change = {
      provider: p.id,
      model: $('model').value.trim(),
      baseUrl: $('base-url').value.trim(),
      mode: document.querySelector('input[name="mode"]:checked').value,
    };
    if (p.adapter === 'ollama') change.contextCap = capValue();
    const key = $('key').value.trim();
    if (key) change.keys = { [p.id]: key };
    await saveSettings(change);
    // The key is held by Copilot now, so the page shows that it is saved.
    if (key) showProvider(true);
  }

  // 1. Paper and model: the paper ---------------------------------------------------------------------------------

  // Who receives the text of the paper, or an empty text when it stays on this computer.
  function recipient() {
    const p = provider();
    let host = '';
    try {
      host = new URL($('base-url').value.trim()).hostname;
    } catch {
      // Checked when the draft starts.
    }
    if (p.local) return !host || /^(localhost|127\.[0-9.]+|\[::1\])$/.test(host) ? '' : host;
    return p.base_url ? p.label : host || 'the service at the address you give';
  }

  function showConsent() {
    const to = recipient();
    $('consent-field').hidden = !to;
    $('goes').textContent = to
      ? `The text of your paper goes to ${to}, under your own agreement with them.`
      : 'The model runs on this computer, so your paper does not leave it.';
    const label = `I am allowed to share this paper, and I agree to send its text to ${to}`;
    if ($('consent-label').textContent !== label) {
      // Agreement to one provider is not agreement to another.
      $('consent').checked = false;
      $('consent-label').textContent = label;
    }
  }

  async function find() {
    const input = $('identifier');
    const given = input.value.trim();
    if (!given) {
      setError(input, 'identifier-problem', 'Enter a DOI, a PMID or a PMCID');
      return;
    }
    const button = $('find');
    button.disabled = true;
    button.textContent = 'Looking';
    try {
      const found = await api('/api/resolve', { method: 'POST', body: { identifier: given } });
      dropFetched(false);
      state.resolved = found;
      setError(input, 'identifier-problem', '');
      showFound();
      announce(`Found ${state.resolved.publication.title || 'the paper'}`);
    } catch (problem) {
      dropFetched(false);
      state.resolved = null;
      showFound();
      setError(input, 'identifier-problem', problem.message);
    } finally {
      button.disabled = false;
      button.textContent = 'Find paper';
    }
  }

  function showFound() {
    const box = $('found');
    const r = state.resolved;
    if (!r) {
      box.hidden = true;
      box.replaceChildren();
      return;
    }
    const pub = r.publication;
    const facts = el('dl', { class: 'facts' });
    const add = (term, value) => value && facts.append(el('dt', {}, term), el('dd', {}, value));
    add('Year', pub.year || 'Not given');
    add('Journal', pub.journal);
    add('DOI', pub.doi);
    add('PMID', pub.pmid);
    add('PMCID', pub.pmcid);
    add('Licence', licenceText(r));
    add(
      'Full text',
      r.fullText
        ? 'Open full text is available, so you do not need a PDF'
        : 'No open full text was found, so add the PDF',
    );
    box.replaceChildren(
      el('h3', {}, pub.title || 'Untitled paper'),
      pub.authors ? el('p', {}, pub.authors) : null,
      facts,
      r.openPdf ? pdfOption() : null,
    );
    box.hidden = false;
  }

  // The licence in words, with its name linked to the deed when it is a Creative Commons licence.
  function licenceText(r) {
    const name = r.licence
      ? r.licenceUrl
        ? el(
            'a',
            { href: r.licenceUrl, target: '_blank', rel: 'noopener noreferrer' },
            r.licence,
            el('span', { class: 'visually-hidden' }, ' (opens in a new tab)'),
          )
        : r.licence
      : null;
    const unchecked = r.openAccess === null || r.openAccess === undefined;
    if (name && r.openAccess) return el('span', {}, name, ', open access');
    if (name && unchecked) return el('span', {}, name, ', but open access could not be checked');
    if (name) return el('span', {}, name, ', but not marked as open access, so check that you may share it');
    if (unchecked) return 'The licence could not be checked, so check that you may share it';
    return 'No open licence was found, so check that you may share it';
  }

  // The open PDF, off until the person ticks it. Then it is downloaded and added as the paper.
  function pdfOption() {
    const box = el('input', { type: 'checkbox', id: 'get-pdf', 'aria-describedby': 'get-pdf-help get-pdf-status get-pdf-problem' });
    box.checked = !!state.fetchedPdf;
    box.addEventListener('change', () => (box.checked ? getPdf() : dropFetched(true)));
    return el(
      'div',
      { class: 'field pdf-option' },
      el('div', { class: 'choice' }, box, el('label', { for: 'get-pdf' }, 'Download the open access PDF and add it as the paper')),
      el('p', { class: 'field-help', id: 'get-pdf-help' }, 'Copilot then drafts from the PDF instead of the open text'),
      el('p', { class: 'field-help', id: 'get-pdf-status', role: 'status' }, state.fetchedPdf ? `${state.fetchedPdf.name} is the paper` : ''),
      el('p', { class: 'field-error', id: 'get-pdf-problem' }),
    );
  }

  async function getPdf() {
    const r = state.resolved;
    const box = $('get-pdf');
    const status = $('get-pdf-status');
    const limits = state.info.limits;
    box.disabled = true;
    status.textContent = 'Downloading the PDF';
    setError(null, 'get-pdf-problem', '');
    try {
      if (state.files.length >= limits.files) throw new Problem(`Add at most ${limits.files} files`);
      let response;
      try {
        response = await fetch('/api/paper-pdf', {
          method: 'POST',
          headers: { 'X-Dome-Token': state.token, 'Content-Type': 'application/json' },
          body: JSON.stringify({ id: r.id }),
          credentials: 'same-origin',
          cache: 'no-store',
        });
      } catch {
        throw new Problem(NOT_ANSWERING);
      }
      if (response.status === 401) throw await closed();
      if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        throw new Problem(data.detail || 'The PDF could not be downloaded, so add it yourself.');
      }
      const blob = await response.blob();
      // Another paper was found while this one downloaded, so this PDF is not wanted.
      if (state.resolved !== r) return;
      const file = new File([blob], `${r.publication.pmcid || 'paper'}.pdf`, { type: 'application/pdf' });
      if (file.size > limits.fileMb * MB) throw new Problem(`The PDF is larger than ${limits.fileMb} MB, so add it yourself`);
      state.files.unshift(file);
      state.fetchedPdf = file;
      showFiles();
      status.textContent = `${file.name} is added as the paper`;
      setError($('pdfs'), 'pdfs-problem', '');
    } catch (problem) {
      if ($('get-pdf') === box) {
        box.checked = false;
        status.textContent = '';
        setError(null, 'get-pdf-problem', problem.message);
      }
    } finally {
      box.disabled = false;
    }
  }

  // The downloaded PDF belongs to the paper that was found, so it goes when that paper does.
  function dropFetched(announced) {
    const file = state.fetchedPdf;
    state.fetchedPdf = null;
    if ($('get-pdf')) {
      $('get-pdf').checked = false;
      $('get-pdf-status').textContent = '';
    }
    if (!file) return;
    const at = state.files.indexOf(file);
    if (at >= 0) state.files.splice(at, 1);
    showFiles();
    if (announced) announce(`${file.name} removed`);
  }

  function addFiles(list) {
    const limits = state.info.limits;
    const problems = [];
    for (const file of list) {
      const pdf = file.type === 'application/pdf' || /\.pdf$/i.test(file.name);
      if (!pdf) problems.push(`${file.name} is not a PDF`);
      else if (file.size > limits.fileMb * MB) problems.push(`${file.name} is larger than ${limits.fileMb} MB`);
      else if (state.files.length >= limits.files) problems.push(`Add at most ${limits.files} files`);
      else state.files.push(file);
    }
    setError(null, 'pdfs-problem', problems.join(', '));
    showFiles();
  }

  function showFiles() {
    const list = $('files');
    list.replaceChildren(
      ...state.files.map((file, index) => {
        const role = index === 0 ? 'Paper' : `Supplement ${index}`;
        return el(
          'li',
          {},
          el('span', { class: 'file-role' }, role),
          el('span', { class: 'file-name' }, file.name),
          el('span', { class: 'file-size' }, sizeText(file.size)),
          index > 0
            ? el('button', {
                type: 'button',
                class: 'button button-small',
                'aria-label': `Make ${file.name} the paper`,
                onclick: () => moveFirst(index),
                text: 'Make it the paper',
              })
            : null,
          el('button', {
            type: 'button',
            class: 'button button-small',
            'aria-label': `Remove ${file.name}`,
            onclick: () => removeFile(index),
            text: 'Remove',
          }),
        );
      }),
    );
  }

  function moveFirst(index) {
    const [file] = state.files.splice(index, 1);
    state.files.unshift(file);
    showFiles();
    announce(`${file.name} is now the paper`);
    list0Focus();
  }

  function removeFile(index) {
    const [file] = state.files.splice(index, 1);
    if (file === state.fetchedPdf) dropFetched(false);
    showFiles();
    announce(`${file.name} removed`);
    list0Focus();
  }

  function list0Focus() {
    const first = $('files').querySelector('button');
    (first || $('pdfs')).focus();
  }

  function checkPaper() {
    const total = state.files.reduce((sum, f) => sum + f.size, 0);
    const limits = state.info.limits;
    let problem = '';
    if (!state.files.length && !(state.resolved && state.resolved.fullText)) {
      problem = state.resolved
        ? 'No open full text was found for this paper, so add its PDF'
        : 'Add the PDF of the paper, or find an open access paper by its identifier';
    } else if (total > limits.totalMb * MB) problem = `The files are larger than ${limits.totalMb} MB together`;
    setError($('pdfs'), 'pdfs-problem', problem);
    return !problem;
  }

  function checkConsent() {
    const ok = !recipient() || $('consent').checked;
    setError($('consent'), 'consent-problem', ok ? '' : 'Confirm that you may send the paper');
    return ok;
  }

  // Everything is checked at once, so that a person sees all that is missing.
  async function draft() {
    const ready = [checkPaper(), checkModel(), checkConsent()].every(Boolean);
    if (!ready) {
      focusProblem();
      return;
    }
    const button = $('draft');
    const box = $('start-problem');
    box.hidden = true;
    button.disabled = true;
    try {
      await saveModel();
    } catch (problem) {
      box.replaceChildren(el('p', {}, problem.message));
      box.hidden = false;
      return;
    } finally {
      button.disabled = false;
    }
    startRun();
  }

  // 2. Draft -----------------------------------------------------------------------------------

  function newRun() {
    return {
      id: null,
      model: state.settings.model,
      provider: state.settings.provider,
      promptVersion: '',
      stage: 'Starting',
      done: 0,
      total: 21,
      warnings: [],
      reviews: [],
      errors: [],
      publication: {},
      fatal: null,
      finished: false,
      stopping: false,
      controller: null,
    };
  }

  function showRun() {
    const run = state.run;
    $('stage').textContent = run.stage;
    const done = Math.min(run.done, run.total);
    $('run-count').textContent = `${done} of ${run.total} questions done${run.model ? ` with ${run.model}` : ''}`;
    const mode = modeOf(run.promptVersion);
    const line = $('run-mode');
    line.hidden = !mode;
    if (mode) {
      line.replaceChildren(
        `${mode.label}, prompts version ${mode.version}. `,
        el('a', { href: modeAbout(mode.id), target: '_blank', rel: 'noopener' }, 'How this works', el('span', { class: 'visually-hidden', text: ' (opens in a new tab)' })),
      );
    }
    const track = $('track');
    track.setAttribute('aria-valuemax', String(run.total));
    track.setAttribute('aria-valuenow', String(done));
    track.firstElementChild.style.width = `${(100 * done) / run.total}%`;
    showNotes($('run-notes'), run, false);
  }

  function showNotes(list, run, withReviews) {
    const items = [];
    for (const w of run.warnings) {
      const where = w.page ? `, page ${w.page}` : '';
      const doc = w.document ? `supplement ${w.document}` : 'the paper';
      items.push(el('li', {}, mark('caution', 'caution', 'Warning'), ` ${w.message} (${doc}${where})`));
    }
    for (const e of run.errors) items.push(el('li', {}, mark('danger', 'cross', 'Problem'), ` ${e.message}`));
    if (withReviews) {
      for (const r of run.reviews.filter((r) => !r.paths || !r.paths.length)) {
        items.push(el('li', {}, mark('caution', 'caution', 'Copilot check'), ` ${r.reason}`));
      }
    }
    list.replaceChildren(...items);
  }

  function handle(event) {
    const run = state.run;
    switch (event.type) {
      case 'stage':
        run.stage = event.message || run.stage;
        announce(run.stage);
        break;
      case 'started':
        run.model = event.model || run.model;
        run.promptVersion = event.promptVersion || '';
        if (event.runId) run.id = event.runId;
        break;
      case 'warning':
        run.warnings.push(event);
        break;
      case 'answer':
        state.answers[event.path] = {
          value: event.value || '',
          quote: event.quote || null,
          page: event.page || null,
          document: event.document || 0,
          quoteVerified: event.quoteVerified === true,
          edited: false,
          original: event.value || '',
        };
        run.done = Math.max(run.done, Object.keys(state.answers).length);
        break;
      case 'review':
        run.reviews.push(event);
        break;
      case 'publication':
        if (event.field && event.value) run.publication[event.field] = event.value;
        break;
      case 'progress':
        run.done = Math.max(run.done, event.done || 0);
        run.total = event.total || run.total;
        break;
      case 'usage':
        run.usage = event;
        break;
      case 'error':
        if (event.fatal) run.fatal = event.message;
        else run.errors.push(event);
        break;
      case 'done':
        run.finished = true;
        state.kept = false;
        break;
      default:
        break;
    }
    showRun();
  }

  async function startRun() {
    state.run = newRun();
    state.answers = {};
    state.edits = {};
    state.exported = null;
    sessionStorage.removeItem(SAVED);
    $('run-end').hidden = true;
    $('cancel').hidden = false;
    $('cancel').disabled = false;
    $('cancel').textContent = 'Stop drafting';
    go('draft');
    showRun();

    const form = new FormData();
    form.append('provider', state.settings.provider);
    form.append('model', state.settings.model);
    form.append('baseUrl', state.settings.baseUrl || '');
    form.append('mode', state.settings.mode || 'large');
    if (state.resolved) form.append('resolved', state.resolved.id);
    for (const file of state.files) form.append('pdf', file, file.name);

    const run = state.run;
    run.controller = new AbortController();
    try {
      const response = await fetch('/api/runs', {
        method: 'POST',
        headers: { 'X-Dome-Token': state.token },
        body: form,
        signal: run.controller.signal,
        credentials: 'same-origin',
        cache: 'no-store',
      });
      if (response.status === 401) {
        const problem = await closed();
        if (!problem.renewed) return;
        run.fatal = problem.message;
      } else if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        run.fatal = data.detail || 'The run could not start, so please try again.';
      } else {
        run.id = response.headers.get('x-run-id') || run.id;
        await readStream(response.body, handle);
      }
    } catch (problem) {
      if (!run.stopping) run.fatal = 'The connection to DOME Copilot was lost, so please try again.';
    }
    endRun();
  }

  async function readStream(body, onEvent) {
    const reader = body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let cut;
      while ((cut = buffer.indexOf('\n')) >= 0) {
        const line = buffer.slice(0, cut).trim();
        buffer = buffer.slice(cut + 1);
        if (!line) continue;
        try {
          onEvent(JSON.parse(line));
        } catch {
          // A line that is not JSON is left out.
        }
      }
    }
  }

  function endRun() {
    const run = state.run;
    $('cancel').hidden = true;
    keepCheck();
    if (run.finished && !run.fatal) {
      announce('The answers are ready to check');
      go('check');
      return;
    }
    const count = Object.keys(state.answers).length;
    run.stage = run.stopping ? 'Drafting stopped' : 'Drafting did not finish';
    showRun();
    const box = $('run-end');
    const parts = [];
    if (run.fatal) parts.push(el('p', {}, run.fatal));
    parts.push(
      el(
        'p',
        {},
        count
          ? `${count} of 21 answers arrived, and you can check them now.`
          : 'No answers arrived.',
      ),
    );
    const buttons = el('div', { class: 'button-row' });
    buttons.append(el('button', { type: 'button', class: 'button button-primary', onclick: startRun, text: 'Try again' }));
    if (count) buttons.append(el('button', { type: 'button', class: 'button', onclick: () => go('check'), text: 'Check what was drafted' }));
    buttons.append(el('button', { type: 'button', class: 'button', onclick: anotherPaper, text: 'Use another paper' }));
    buttons.append(el('button', { type: 'button', class: 'button', onclick: () => go('setup'), text: 'Change the paper or model' }));
    parts.push(buttons);
    box.replaceChildren(...parts);
    box.className = run.fatal ? 'notice is-danger' : 'notice';
    box.setAttribute('role', run.fatal ? 'alert' : 'status');
    box.hidden = false;
    $('stage').focus();
  }

  async function cancelRun() {
    const run = state.run;
    if (!run || run.stopping) return;
    run.stopping = true;
    $('cancel').disabled = true;
    $('cancel').textContent = 'Stopping';
    try {
      await api('/api/runs/cancel', { method: 'POST', body: { runId: run.id || '' } });
    } catch {
      // The abort below stops the run on the server too.
    }
    window.setTimeout(() => run.controller && run.controller.abort(), 2000);
  }

  // 3. Check ---------------------------------------------------------------------------------

  function keepCheck() {
    if (!state.run) return;
    const run = state.run;
    const saved = {
      answers: state.answers,
      run: {
        id: run.id,
        model: run.model,
        provider: run.provider,
        promptVersion: run.promptVersion,
        warnings: run.warnings,
        reviews: run.reviews,
        errors: run.errors,
        publication: run.publication,
      },
      resolved: state.resolved,
      edits: state.edits,
    };
    try {
      sessionStorage.setItem(SAVED, JSON.stringify(saved));
    } catch {
      // Storage full: the answers stay on the page until it is closed.
    }
  }

  function restoreCheck() {
    try {
      const saved = JSON.parse(sessionStorage.getItem(SAVED) || 'null');
      if (!saved || !saved.answers) return false;
      state.answers = saved.answers;
      state.run = Object.assign(newRun(), saved.run, { finished: true });
      state.resolved = saved.resolved || null;
      state.edits = saved.edits && typeof saved.edits === 'object' ? saved.edits : {};
      return Object.keys(state.answers).length > 0;
    } catch {
      return false;
    }
  }

  function isReported(answer) {
    const text = (answer && answer.value || '').trim();
    return !!text && text !== state.info.nullText;
  }

  function answerFor(path) {
    if (!state.answers[path]) {
      state.answers[path] = { value: '', quote: null, page: null, document: 0, quoteVerified: false, edited: false, original: '' };
    }
    return state.answers[path];
  }

  function renderCheck() {
    renderSummaryOnly();
    showNotes($('check-notes'), state.run || newRun(), true);

    const root = $('answers');
    root.replaceChildren();
    for (const section of state.info.sections) {
      const block = el('section', { 'aria-labelledby': `section-${section.key}` });
      block.append(
        el(
          'div',
          { class: 'section-head' },
          el('span', { class: 'letter', 'aria-hidden': 'true' }, section.letter),
          el('div', {}, el('h2', { id: `section-${section.key}` }, section.label), el('p', {}, section.intro)),
        ),
      );
      for (const field of section.fields) block.append(answerCard(field));
      root.append(block);
    }
  }

  function evidence(answer) {
    if (answer.edited) {
      return el('p', { class: 'evidence' }, 'You edited this answer, so its quote is not kept');
    }
    if (answer.quote) {
      const where = answer.document ? `From supplement ${answer.document}` : 'From the paper';
      const page = answer.page ? `, page ${answer.page}` : '';
      return el(
        'figure',
        { class: 'evidence' },
        el('blockquote', {}, `"${answer.quote}"`),
        el(
          'figcaption',
          {},
          el('span', {}, `${where}${page}`),
          answer.quoteVerified
            ? mark('positive', 'check', 'Quote found in the paper')
            : mark('caution', 'caution', 'Quote not found in the paper, so check it'),
        ),
      );
    }
    if (!isReported(answer)) {
      return el('p', { class: 'evidence' }, mark('muted', 'dash', answer.value ? 'Not reported in the paper' : 'No answer yet'));
    }
    return el(
      'p',
      { class: 'evidence' },
      mark('caution', 'caution', 'No quote'),
      ' Copilot found no sentence in the paper to support this answer, so check it before you use it',
    );
  }

  // An answer as Copilot writes it: Markdown lists with bold labels. Built from elements only, so
  // nothing in an answer is ever read as HTML. Other text keeps its lines.
  function boldParts(text) {
    const out = [];
    let last = 0;
    for (const m of text.matchAll(/\*\*(?=\S)(.{1,400}?)\*\*/g)) {
      if (m.index > last) out.push(text.slice(last, m.index));
      out.push(el('strong', {}, m[1]));
      last = m.index + m[0].length;
    }
    if (last < text.length) out.push(text.slice(last));
    return out;
  }

  function answerBody(value, empty) {
    const box = el('div', { class: empty ? 'answer-value is-empty' : 'answer-value' });
    const lines = String(value).replace(/\r\n?/g, '\n').split('\n');
    const item = /^(\s*)[-*•]\s+(.*)$/;
    if (!lines.some((line) => item.test(line))) {
      box.classList.add('is-plain');
      box.append(...boldParts(String(value)));
      return box;
    }
    // A stack of open lists, one for each indent seen so far.
    const stack = [];
    let paragraph = null;
    for (const line of lines) {
      const m = item.exec(line);
      if (!m) {
        if (!line.trim()) continue;
        stack.length = 0;
        paragraph = el('p', {}, ...boldParts(line.trim()));
        box.append(paragraph);
        continue;
      }
      const indent = m[1].length;
      while (stack.length && stack[stack.length - 1].indent > indent) stack.pop();
      let top = stack[stack.length - 1];
      if (!top || top.indent < indent) {
        const list = el('ul', {});
        const parent = top && top.list.lastElementChild;
        (parent || box).append(list);
        top = { indent, list };
        stack.push(top);
      }
      top.list.append(el('li', {}, ...boldParts(m[2])));
    }
    return box;
  }

  function answerCard(field, editing) {
    const answer = answerFor(field.path);
    const id = field.path.replace('/', '-');
    const card = el('article', { class: 'answer', id: `answer-${id}`, 'aria-labelledby': `label-${id}` });
    const reviews = (state.run ? state.run.reviews : []).filter((r) => (r.paths || []).includes(field.path));
    card.append(
      el(
        'div',
        { class: 'answer-head' },
        el('h3', { id: `label-${id}` }, el('span', { class: 'code' }, field.code), field.label),
        answer.edited ? mark('muted', 'pencil', 'Edited') : null,
      ),
      el('p', { class: 'question' }, field.question),
    );
    if (editing) {
      const box = el('textarea', {
        class: 'answer-edit',
        id: `edit-${id}`,
        'aria-labelledby': `label-${id}`,
        'aria-describedby': `help-${id}`,
      });
      box.value = answer.value;
      card.append(
        el('p', { class: 'field-help', id: `help-${id}` }, field.help),
        box,
        el(
          'div',
          { class: 'answer-actions' },
          el('button', { type: 'button', class: 'button button-small button-primary', onclick: () => keepEdit(field, box.value), text: 'Keep this answer' }),
          el('button', { type: 'button', class: 'button button-small', onclick: () => replaceCard(field, false, 'edit'), text: 'Cancel' }),
        ),
      );
      return card;
    }
    card.append(
      answerBody(answer.value || 'No answer', !isReported(answer)),
      evidence(answer),
      ...reviews.map((r) => el('p', { class: 'review-note' }, mark('caution', 'caution', 'Copilot check'), ` ${r.reason}`)),
    );
    const actions = el('div', { class: 'answer-actions' });
    actions.append(
      el('button', {
        type: 'button',
        class: 'button button-small',
        'data-action': 'edit',
        'aria-label': `Edit ${field.label}`,
        onclick: () => replaceCard(field, true),
        text: 'Edit',
      }),
    );
    if (answer.edited) {
      actions.append(
        el('button', {
          type: 'button',
          class: 'button button-small',
          'data-action': 'undo',
          'aria-label': `Undo the edit of ${field.label}`,
          onclick: () => undoEdit(field),
          text: 'Undo edit',
        }),
      );
    }
    card.append(actions);
    return card;
  }

  function replaceCard(field, editing, focus) {
    const id = field.path.replace('/', '-');
    const old = $(`answer-${id}`);
    const fresh = answerCard(field, editing);
    old.replaceWith(fresh);
    if (editing) fresh.querySelector('textarea').focus();
    else (fresh.querySelector(`[data-action="${focus || 'edit'}"]`) || fresh.querySelector('button')).focus();
  }

  function keepEdit(field, text) {
    const answer = answerFor(field.path);
    const value = text.trim();
    if (value !== answer.value) {
      answer.value = value;
      answer.edited = value !== answer.original;
      state.exported = null;
      keepCheck();
      announce(answer.edited ? `${field.label} edited` : `${field.label} is back to the drafted answer`);
    }
    renderSummaryOnly();
    replaceCard(field, false, 'edit');
  }

  function undoEdit(field) {
    const answer = answerFor(field.path);
    answer.value = answer.original;
    answer.edited = false;
    state.exported = null;
    keepCheck();
    announce(`${field.label} is back to the drafted answer`);
    renderSummaryOnly();
    replaceCard(field, false, 'edit');
  }

  function renderSummaryOnly() {
    const answers = state.info.sections.flatMap((s) => s.fields.map((f) => state.answers[f.path]));
    const reported = answers.filter(isReported).length;
    const quoted = answers.filter((a) => a && a.quote && !a.edited);
    const found = quoted.filter((a) => a.quoteVerified).length;
    const edited = answers.filter((a) => a && a.edited).length;
    $('check-summary').textContent =
      `${reported} of 21 fields reported, ${found} of ${quoted.length} quotes found in the paper` +
      (edited ? `, ${edited} edited by you` : '');
  }

  // 4. Download or save --------------------------------------------------------------------------------

  // What the run and the lookup found, before the person's corrections.
  function foundPublication() {
    const run = state.run || newRun();
    const known = state.resolved ? state.resolved.publication : {};
    return Object.assign({}, run.publication, Object.fromEntries(Object.entries(known).filter(([, v]) => v)));
  }

  function showPaper() {
    const publication = Object.assign(foundPublication(), state.edits);
    document.querySelectorAll('#screen-send [data-field]').forEach((input) => {
      input.value = publication[input.dataset.field] || '';
    });
    const box = $('paper-warning');
    const said = ((state.run && state.run.warnings) || []).filter((w) => w.code === 'publication_mismatch').map((w) => el('p', {}, w.message));
    if (!publication.title) said.push(el('p', {}, 'No title was found, so add the title of the paper.'));
    box.replaceChildren(...said);
    box.hidden = !said.length;
  }

  function editPaper(event) {
    const input = event.target;
    state.edits[input.dataset.field] = input.value.trim();
    state.exported = null;
    keepCheck();
  }

  function finishBody() {
    const run = state.run || newRun();
    const publication = Object.assign(foundPublication(), state.edits);
    const answers = state.info.sections.flatMap((s) =>
      s.fields.map((f) => {
        const a = answerFor(f.path);
        return {
          path: f.path,
          value: a.value,
          quote: a.edited ? null : a.quote,
          page: a.edited ? null : a.page,
          document: a.document || 0,
          quoteVerified: !a.edited && a.quoteVerified,
          edited: a.edited,
        };
      }),
    );
    return {
      answers,
      publication,
      run: {
        provider: run.provider || '',
        model: run.model || '',
        promptVersion: run.promptVersion || '',
        warnings: run.warnings,
        reviews: run.reviews,
      },
    };
  }

  function showFinish() {
    showPaper();
    const url = state.settings.registryUrl || '';
    $('registry-url').value = url;
    $('registry-token').value = '';
    $('registry-token').placeholder = state.settings.registryTokenSet ? 'A token is saved, so leave this empty to keep it' : '';
    showRegistryKind();
    tokenLink();
    // Closed: the steps to get a token are there for those who open them.
    $('token-guide').open = false;
    $('download-problem').textContent = '';
    $('registry-result').hidden = true;
    showSaveNotice();
  }

  // Which Registry the token guide is for: "v1", the current DOME Registry with deposition
  // tokens (dome_), or "v3" with personal tokens (drs_). Set by DOME_COPILOT_REGISTRY_KIND.
  function registryKind() {
    return state.settings && state.settings.registryKind === 'v3' ? 'v3' : 'v1';
  }

  function showRegistryKind() {
    const v3 = registryKind() === 'v3';
    $('guide-v1').hidden = v3;
    $('guide-v3').hidden = !v3;
    $('registry-token-help').textContent = v3
      ? 'Starts with drs_ and can save drafts only'
      : 'A deposition token from DOME Registry, which starts with dome_';
    if (!$('registry-save').disabled) $('registry-save').textContent = saveLabel();
  }

  function saveLabel() {
    return registryKind() === 'v3' ? 'Save as a draft' : 'Save to DOME Registry';
  }

  function tokenLink() {
    const url = $('registry-url').value.trim().replace(/\/+$/, '');
    const links = registryKind() === 'v3'
      ? [['token-link', '/account#tokens'], ['sign-in-link', '/sign-in?returnTo=%2Faccount']]
      : [['token-link-v1', '/tokens'], ['sign-in-link-v1', '/api/auth/orcid']];
    for (const [id, path] of links) {
      const link = $(id);
      if (isAddress(url)) {
        link.href = url + path;
        link.removeAttribute('aria-disabled');
      } else {
        link.removeAttribute('href');
        link.setAttribute('aria-disabled', 'true');
      }
    }
  }

  async function exported() {
    const ask = () => api('/api/export', { method: 'POST', body: finishBody() });
    if (!state.exported) {
      // It needs no key, so a new session can answer it at once.
      state.exported = await ask().catch((problem) => {
        if (problem.renewed) return ask();
        throw problem;
      });
    }
    return state.exported;
  }

  // `content` is text, or bytes for the PDF.
  function download(name, content, type) {
    const url = URL.createObjectURL(new Blob([content], { type }));
    const link = el('a', { href: url, download: name });
    document.body.append(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  async function downloadPart(part) {
    try {
      const done = await exported();
      if (part === 'report') {
        const bytes = Uint8Array.from(atob(done.report), (c) => c.charCodeAt(0));
        download(done.files.report, bytes, 'application/pdf');
      } else if (part === 'table') {
        download(done.files.table, done.table, 'text/tab-separated-values;charset=utf-8');
      } else {
        download(done.files.entry, `${JSON.stringify(done.entry, null, 2)}\n`, 'application/json');
      }
      state.kept = true;
      $('download-problem').textContent = '';
      announce(`${done.files[part]} downloaded`);
    } catch (problem) {
      $('download-problem').textContent = problem.message;
    }
  }

  async function saveRegistrySettings() {
    const url = $('registry-url').value.trim();
    if (!isAddress(url)) throw new Problem('Add the address of the Registry, starting with https:// or http://');
    const change = { registryUrl: url };
    const token = $('registry-token').value.trim();
    if (token) change.registryToken = token;
    await saveSettings(change);
    $('registry-token').value = '';
    $('registry-token').placeholder = state.settings.registryTokenSet ? 'A token is saved, so leave this empty to keep it' : '';
  }

  async function registryTest() {
    const box = $('registry-result');
    try {
      await saveRegistrySettings();
      const check = await api('/api/registry/test', { method: 'POST', body: {} });
      const parts = [el('p', {}, check.ok ? mark('positive', 'check', 'Accepted') : mark('danger', 'cross', 'Refused'), ' ', check.message)];
      if (check.ok && check.expires) parts.push(el('p', {}, `The token lasts until ${check.expires}.`));
      showResult(box, check.ok ? 'positive' : 'danger', ...parts);
    } catch (problem) {
      showResult(box, 'danger', problem.message);
    }
  }

  // One draft for each run and paper: a changed identifier or title makes a new draft.
  function draftKey(body) {
    const p = body.publication || {};
    const run = state.run || {};
    return [run.id || 'no-run', p.doi || p.pmid || p.pmcid || p.title || ''].join('|');
  }

  function rememberDraft(key, id) {
    if (!id || typeof id !== 'string') return;
    state.drafts[key] = id;
    try {
      sessionStorage.setItem(DRAFTS, JSON.stringify(state.drafts));
    } catch {
      // Storage full: the id stays on the page until it is closed.
    }
  }

  function loadDrafts() {
    try {
      const found = JSON.parse(sessionStorage.getItem(DRAFTS) || '{}');
      state.drafts = found && typeof found === 'object' ? found : {};
    } catch {
      state.drafts = {};
    }
  }

  // What a save does, shown beside the button before it is pressed.
  function showSaveNotice() {
    const before = state.drafts[draftKey(finishBody())];
    let host = '';
    try {
      host = new URL($('registry-url').value.trim()).host;
    } catch {
      // The address is checked when the draft is saved.
    }
    $('save-does').textContent = registryKind() === 'v3'
      ? `${before ? 'This updates the draft you saved before' : 'This makes a draft'} on ${
          host || 'the Registry'
        }. It does not submit the entry.`
      : `This adds a private entry to your account on ${
          host || 'the Registry'
        }. Check it there and submit it to be reviewed.`;
    $('save-copy').hidden = !HOSTED;
  }

  async function registrySave(event) {
    event.preventDefault();
    const box = $('registry-result');
    const button = $('registry-save');
    button.disabled = true;
    button.textContent = 'Saving';
    showResult(box, 'muted', 'Saving the draft. Keep this page open.');
    const body = finishBody();
    const key = draftKey(body);
    if (state.drafts[key]) body.entryId = state.drafts[key];
    try {
      await saveRegistrySettings();
      const saved = await api('/api/registry/save', { method: 'POST', body });
      rememberDraft(key, saved.id);
      state.kept = true;
      const parts = [el('p', {}, mark('positive', 'check', 'Draft saved'), ' ', saved.message || 'The answers are saved as a draft.')];
      if (isAddress(saved.url)) {
        parts.push(
          el(
            'p',
            {},
            el(
              'a',
              { href: saved.url, target: '_blank', rel: 'noopener noreferrer', class: 'button button-primary' },
              'Open the draft on DOME Registry',
              el('span', { class: 'visually-hidden' }, ' (opens in a new tab)'),
            ),
          ),
        );
      }
      parts.push(el('p', {}, 'It is not submitted yet. Check the answers there, then send the entry for review.'));
      showResult(box, 'positive', ...parts);
      showSaveNotice();
      const link = box.querySelector('a');
      if (link) link.focus();
    } catch (problem) {
      // A draft made before the fault is filled by the next try, not made again.
      if (problem.data) rememberDraft(key, problem.data.id);
      const lost = problem.unknown
        ? 'The connection was lost, so look at your drafts on DOME Registry before you save again.'
        : problem.message;
      showResult(
        box,
        'danger',
        el('p', {}, mark('danger', 'cross', problem.unknown ? 'Not confirmed' : 'Draft not saved'), ' ', lost),
        problem.renewed ? '' : el('p', {}, 'Your answers are still on this page, and you can download them above.'),
      );
      announce(problem.unknown ? 'The save is not confirmed' : 'The draft was not saved');
      box.scrollIntoView({ block: 'nearest' });
      if (problem.renewed) $('registry-token').focus();
    } finally {
      button.disabled = false;
      button.textContent = saveLabel();
    }
  }

  // The drafted answers of this tab, on the page and in the tab's storage.
  function dropDraft() {
    state.answers = {};
    state.run = null;
    state.exported = null;
    sessionStorage.removeItem(SAVED);
  }

  function hasDraft() {
    return Object.keys(state.answers || {}).length > 0;
  }

  // Another paper: the paper that was looked up, any corrections and the draft no longer hold.
  function anotherPaper() {
    if (hasDraft() && !window.confirm('Using another paper removes the current draft. Continue?')) return;
    dropDraft();
    dropFetched(false);
    state.resolved = null;
    state.edits = {};
    $('identifier').value = '';
    showFound();
    go('setup');
  }

  function again() {
    state.files = [];
    state.fetchedPdf = null;
    state.resolved = null;
    state.edits = {};
    state.answers = {};
    state.run = null;
    state.exported = null;
    sessionStorage.removeItem(SAVED);
    $('identifier').value = '';
    $('consent').checked = false;
    showFound();
    showFiles();
    go('setup');
  }

  // The words of a copy on the web, where "this computer" would be wrong.
  function showHosted() {
    $('notice-sharing').textContent = 'The text of your paper goes to the provider you choose, under your own agreement with them.';
    $('notice-saved').textContent =
      'Your key, token and paper are held in memory for your session only, which ends after 2 hours without use.';
    $('provider-help').textContent = 'Use your own key with any of these providers';
    $('no-token-title').textContent = 'Your session has ended';
    $('no-token-text').textContent = 'Your keys have been deleted. Answers that were drafted in this tab come back when you reload the page.';
    $('no-token-reload').hidden = false;
    $('registry-url').readOnly = true;
    $('registry-url-help').textContent = 'Drafts go to this Registry';
    $('token-step').textContent = 'First, ';
    for (const step of document.querySelectorAll('.token-step')) step.textContent = 'First, ';
    $('footer-place').textContent = '';
    $('forget').hidden = false;
  }

  // Someone with no key of their own can draft in the Registry, after signing in there.
  function showNoKey() {
    // The panel offers the built-in models of DOME Registry v3, so it is shown only for v3.
    if (registryKind() !== 'v3') return;
    const url = (state.settings.registryUrl || '').replace(/\/+$/, '');
    if (!isAddress(url)) return;
    $('no-key-link').href = url + '/sign-in?returnTo=%2Fsubmit';
    $('no-key').hidden = false;
  }

  async function forget() {
    try {
      await api('/api/forget', { method: 'POST', body: {} });
    } catch (problem) {
      announce(problem.message);
      return;
    }
    // Ending the session takes the draft of this tab with it.
    dropDraft();
    state.drafts = {};
    sessionStorage.removeItem(DRAFTS);
    noToken();
    $('no-token-text').textContent = 'Your keys and the draft of this tab have been deleted.';
    $('title').focus();
  }

  // The form stays shut until the person has said that they understand the notice.
  function showNotice(agreed) {
    $('notice-ok').checked = agreed;
    $('setup').inert = !agreed;
  }

  // Start ------------------------------------------------------------------------------------

  async function start() {
    for (const link of document.querySelectorAll('a.mode-about')) link.href = modeAbout(link.dataset.mode);
    if (HOSTED) {
      showHosted();
      $('forget').addEventListener('click', forget);
      $('no-token-reload').addEventListener('click', () => window.location.reload());
    } else state.token = readToken();
    loadDrafts();
    if (!HOSTED && !state.token) {
      noToken();
      return;
    }
    try {
      // First on its own, because it starts the session of a copy on the web.
      const info = await api('/api/info');
      const [providers, settings] = await Promise.all([api('/api/providers'), api('/api/settings')]);
      state.info = info;
      state.providers = providers.providers;
      state.settings = settings;
      // The panel for people without a key is off for now. Call showNoKey() here to show it again.
    } catch (problem) {
      if (!$('no-token').hidden) return;
      $('intro').textContent = problem.message;
      return;
    }
    $('demo').hidden = !state.info.demo;
    $('pdfs-help').textContent =
      `Add the paper first, then any supplements, as PDFs of up to ${state.info.limits.fileMb} MB each`;
    showNotice(!!state.settings.noticeSeen);
    const mode = document.querySelector(`input[name="mode"][value="${state.settings.mode || 'large'}"]`);
    if (mode) mode.checked = true;
    fillProviders();
    showProvider(true);

    $('notice-ok').addEventListener('change', async () => {
      const agreed = $('notice-ok').checked;
      showNotice(agreed);
      try {
        await saveSettings({ noticeSeen: agreed });
      } catch {
        // Asked again next time.
      }
    });
    $('provider').addEventListener('change', () => {
      showProvider(false);
      showConsent();
    });
    $('provider-chosen').addEventListener('click', () => openPicker($('provider-options').hidden));
    $('provider-picker').addEventListener('keydown', (event) => {
      if (event.key === 'Escape' && !$('provider-options').hidden) {
        event.preventDefault();
        openPicker(false);
        $('provider-chosen').focus();
      }
    });
    document.addEventListener('click', (event) => {
      if (!$('provider-options').hidden && !$('provider-picker').contains(event.target)) openPicker(false);
    });
    $('models-load').addEventListener('click', () => loadModels(false));
    // A key that was typed loads the full list by itself.
    $('key').addEventListener('change', () => {
      setError($('key'), 'key-problem', '');
      if ($('key').value.trim() && canList(provider())) loadModels(false);
    });
    $('probe').addEventListener('click', probe);
    $('key-remove').addEventListener('click', async () => {
      const p = provider();
      try {
        await saveSettings({ keys: { [p.id]: '' } });
        showProvider(false);
        announce('The saved key was removed');
        $('key').focus();
      } catch (problem) {
        setError($('key'), 'key-problem', problem.message);
      }
    });
    $('find').addEventListener('click', find);
    $('identifier').addEventListener('keydown', (event) => {
      if (event.key === 'Enter') {
        event.preventDefault();
        find();
      }
    });
    $('identifier').addEventListener('input', () => {
      if (state.resolved) {
        dropFetched(false);
        state.resolved = null;
        showFound();
      }
    });
    $('pdfs').addEventListener('change', (event) => {
      addFiles(Array.from(event.target.files || []));
      event.target.value = '';
    });
    $('draft').addEventListener('click', draft);
    $('setup').addEventListener('submit', (event) => event.preventDefault());
    $('base-url').addEventListener('input', showConsent);
    $('consent').addEventListener('change', () => setError($('consent'), 'consent-problem', ''));
    $('cancel').addEventListener('click', cancelRun);
    $('download-entry').addEventListener('click', () => downloadPart('entry'));
    $('download-report').addEventListener('click', () => downloadPart('report'));
    $('download-table').addEventListener('click', () => downloadPart('table'));
    $('registry-url').addEventListener('input', () => {
      tokenLink();
      showSaveNotice();
    });
    $('registry-test').addEventListener('click', registryTest);
    $('registry-form').addEventListener('submit', registrySave);
    $('again').addEventListener('click', again);
    $('another-paper').addEventListener('click', anotherPaper);
    document.querySelectorAll('#screen-send [data-field]').forEach((input) => input.addEventListener('input', editPaper));

    if (restoreCheck()) {
      showFound();
      go('check');
    } else {
      go('setup');
    }
  }

  start();
})();
