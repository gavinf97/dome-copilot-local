// The menu button on a small screen, and the strip of About pages. Loaded before the page is drawn,
// so that the menu does not flash open. Without it, the links are simply in view.
'use strict';

document.documentElement.classList.add('js');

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

  // The strip scrolls sideways on a small screen, so the current page is brought into it.
  const strip = document.querySelector('.side-nav ul');
  const here = strip && strip.querySelector('[aria-current]');
  if (here && strip.scrollWidth > strip.clientWidth) {
    strip.scrollLeft = here.offsetLeft - strip.offsetLeft - (strip.clientWidth - here.offsetWidth) / 2;
  }
});
