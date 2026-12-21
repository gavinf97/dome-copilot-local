// The menu button on a small screen, and the strip of About pages. Loaded before the page is drawn,
// so that the menu does not flash open. Without it, the links are simply in view.
'use strict';

document.documentElement.classList.add('js');

// An address of a copy on a person's own computer with its start-up token, from before the
// Copilot page moved to /use, still opens the Copilot page.
if (window.location.pathname === '/' && /(?:^#|&)token=/.test(window.location.hash)) {
  window.location.replace('/use' + window.location.hash);
}

document.addEventListener('DOMContentLoaded', () => {
  const button = document.getElementById('menu-button');
  const menu = document.getElementById('site-menu');
  const open = (on) => {
    button.setAttribute('aria-expanded', String(on));
    button.firstElementChild.className = `icon icon-${on ? 'times' : 'bars'}`;
    menu.classList.toggle('is-open', on);
  };
  button.addEventListener('click', () => open(button.getAttribute('aria-expanded') !== 'true'));
  document.addEventListener('keydown', (event) => {
    if (event.key !== 'Escape' || !menu.classList.contains('is-open')) return;
    open(false);
    button.focus();
  });

  // A button that copies each command, where the browser allows it.
  for (const code of navigator.clipboard ? document.querySelectorAll('.numbered pre') : []) {
    const box = document.createElement('div');
    box.className = 'code';
    const copy = document.createElement('button');
    copy.type = 'button';
    copy.className = 'copy';
    copy.textContent = 'Copy';
    code.replaceWith(box);
    box.append(code, copy);
    copy.addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(code.textContent);
        copy.textContent = 'Copied';
      } catch {
        copy.textContent = 'Not copied';
      }
      setTimeout(() => { copy.textContent = 'Copy'; }, 2000);
    });
  }

  // The strip scrolls sideways on a small screen, so the current page is brought into it.
  const strip = document.querySelector('.side-nav ul');
  const here = strip && strip.querySelector('[aria-current]');
  if (here && strip.scrollWidth > strip.clientWidth) {
    strip.scrollLeft = here.offsetLeft - strip.offsetLeft - (strip.clientWidth - here.offsetWidth) / 2;
  }
});
