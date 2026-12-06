(() => {
  'use strict';

  function track(name, detail = {}) {
    document.dispatchEvent(new CustomEvent('utility:analytics', {
      detail: { event: name, ...detail },
    }));
  }

  function initializeSearch() {
    const search = document.querySelector('[data-tool-search]');
    if (!search) return;

    const cards = [...document.querySelectorAll('[data-tool-card]')];
    const status = document.querySelector('[data-tool-status]');
    const empty = document.querySelector('[data-tool-empty]');

    function filterTools() {
      const terms = search.value.normalize('NFKC').toLocaleLowerCase('ko').trim().split(/\s+/);
      let visible = 0;
      for (const card of cards) {
        const text = card.textContent.normalize('NFKC').toLocaleLowerCase('ko');
        card.hidden = !terms.every((term) => text.includes(term));
        if (!card.hidden) visible++;
      }
      status.textContent = `${visible}개 도구`;
      empty.hidden = visible > 0;
      empty.textContent = cards.length ? '검색 결과가 없습니다.' : '아직 등록된 도구가 없습니다.';
    }

    search.addEventListener('input', filterTools);
    filterTools();
  }

  function initializeWebAnalytics() {
    if (location.origin !== 'https://ai-micro-utilities.pages.dev' || document.querySelector('script[data-cf-beacon]')) return;

    const beacon = document.createElement('script');
    beacon.type = 'module';
    beacon.src = 'https://static.cloudflareinsights.com/beacon.min.js';
    beacon.dataset.cfBeacon = JSON.stringify({ token: '9b0ece55cb134a06b007f220ea714fe6' });
    document.body.append(beacon);
  }

  function initialize() {
    initializeSearch();
    initializeWebAnalytics();
    track('page_view', { path: location.pathname });
    for (const slot of document.querySelectorAll('[data-ad-slot]')) {
      document.dispatchEvent(new CustomEvent('utility:ad-slot', {
        detail: { name: slot.dataset.adSlot, element: slot },
      }));
    }
  }

  window.utilityHub = Object.freeze({ track });
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initialize, { once: true });
  } else {
    initialize();
  }
})();
