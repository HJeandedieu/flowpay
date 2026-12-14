(() => {
  'use strict';

  const prefersReducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  if ('IntersectionObserver' in window && !prefersReducedMotion) {
    document.documentElement.classList.add('js-motion');
    const observer = new IntersectionObserver(entries => {
      for (const entry of entries) {
        if (entry.isIntersecting) {
          entry.target.classList.add('visible');
          observer.unobserve(entry.target);
        }
      }
    }, { threshold: 0.08 });
    document.querySelectorAll('.reveal').forEach(element => observer.observe(element));
  }

  const menuButton = document.querySelector('.menu-toggle');
  const mobileMenu = document.querySelector('#mobile-nav');
  const closeMenu = () => {
    mobileMenu.hidden = true;
    menuButton.setAttribute('aria-expanded', 'false');
    menuButton.setAttribute('aria-label', 'Open navigation');
  };
  menuButton.addEventListener('click', () => {
    const opening = menuButton.getAttribute('aria-expanded') !== 'true';
    menuButton.setAttribute('aria-expanded', String(opening));
    menuButton.setAttribute('aria-label', opening ? 'Close navigation' : 'Open navigation');
    mobileMenu.hidden = !opening;
  });
  mobileMenu.querySelectorAll('a').forEach(link => link.addEventListener('click', closeMenu));
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && !mobileMenu.hidden) { closeMenu(); menuButton.focus(); }
  });
  window.matchMedia('(min-width: 601px)').addEventListener('change', closeMenu);

  const tabs = [...document.querySelectorAll('[role="tab"]')];
  const content = {
    'household-tab': {
      heading: 'Your water.<br>A little clearer.',
      description: 'A simple space for the things that matter. Check your balance, understand your day and top up with confidence.',
      benefits: ['Applied credit, clearly separated from pending top-ups', 'Usage history that makes sense at a glance', 'Help and service updates, connected to your meter']
    },
    'utility-tab': {
      heading: 'Connected meters.<br>A clearer picture.',
      description: 'Bring your service area into focus. Follow your fleet, spot what needs attention and connect the right people to the next step.',
      benefits: ['A scoped view of meters, payments and service incidents', 'Assigned work and evidence for technician visits', 'A shared timeline from reported problem to resolution']
    }
  };
  const activateTab = tab => {
    for (const item of tabs) {
      const active = item === tab;
      item.setAttribute('aria-selected', String(active));
      item.tabIndex = active ? 0 : -1;
      const panel = document.getElementById(item.getAttribute('aria-controls'));
      panel.hidden = !active;
      panel.classList.toggle('panel-enter', active);
    }
    const selected = content[tab.id];
    document.querySelector('#experience-title').innerHTML = selected.heading;
    document.querySelector('#audience-description').textContent = selected.description;
    const benefits = document.querySelectorAll('#benefits li');
    selected.benefits.forEach((text, index) => { benefits[index].lastChild.textContent = ' ' + text; });
  };
  tabs.forEach((tab, index) => {
    tab.addEventListener('click', () => activateTab(tab));
    tab.addEventListener('keydown', event => {
      if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
      event.preventDefault();
      const next = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1 : (index + (event.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length;
      activateTab(tabs[next]);
      tabs[next].focus();
    });
  });

  const demo = document.querySelector('#demo-dialog');
  const info = document.querySelector('#info-dialog');
  let dialogTrigger;
  let step = 0;
  const next = document.querySelector('#demo-next');
  const reset = document.querySelector('#demo-reset');
  const updateDemo = () => {
    const messages = [
      '500 RWF at an illustrative tariff of 100 RWF/L adds 5.0 L. Applied credit stays separate from a pending top-up.',
      'Payment verified. Your 5.0 L top-up is pending device confirmation. Applied water credit is still 4.5 L.',
      'Device receipt confirmed. The 5.0 L top-up is now applied: 9.5 L is available. No real payment or device action has occurred.'
    ];
    document.querySelector('#demo-message').textContent = messages[step];
    document.querySelector('#demo-balance').innerHTML = `${step === 2 ? '9.5' : '4.5'} <span>L</span>`;
    document.querySelector('#demo-supply').textContent = step === 1 ? '5.0 L pending · Applied balance unchanged' : 'Supply available · Illustrative state';
    next.innerHTML = `${step === 0 ? 'Simulate a 500 RWF payment' : step === 1 ? 'Simulate device confirmation' : 'Explore again'} <svg><use href="#i-arrow"/></svg>`;
    reset.hidden = step === 0;
    document.querySelectorAll('[data-demo-step]').forEach(element => {
      const index = Number(element.dataset.demoStep);
      element.classList.toggle('current', index === step);
      element.classList.toggle('done', index < step);
    });
  };
  const openDialog = (dialog, trigger) => {
    closeMenu();
    dialogTrigger = trigger;
    if (dialog === demo) { step = 0; updateDemo(); }
    dialog.showModal();
    document.body.classList.add('modal-open');
  };
  document.querySelectorAll('[data-open-demo]').forEach(button => button.addEventListener('click', () => openDialog(demo, button)));
  document.querySelectorAll('[data-open-info]').forEach(button => button.addEventListener('click', () => openDialog(info, button)));
  next.addEventListener('click', () => { step = step === 2 ? 0 : step + 1; updateDemo(); });
  reset.addEventListener('click', () => { step = 0; updateDemo(); next.focus(); });
  [demo, info].forEach(dialog => {
    dialog.querySelector('[data-close-dialog]').addEventListener('click', () => dialog.close());
    dialog.addEventListener('click', event => {
      if (event.target !== dialog) return;
      const rect = dialog.getBoundingClientRect();
      if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) dialog.close();
    });
    dialog.addEventListener('close', () => { document.body.classList.remove('modal-open'); dialogTrigger?.focus(); });
  });
  document.querySelector('#year').textContent = String(new Date().getFullYear());
})();
