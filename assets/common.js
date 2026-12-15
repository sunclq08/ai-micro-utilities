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
    const category = document.querySelector('[data-tool-category-filter]');
    const reset = document.querySelector('[data-tool-reset]');
    const normalize = value => value.normalize('NFKC').toLocaleLowerCase('ko').replace(/[^\p{L}\p{N}]/gu, '');

    function filterTools() {
      const terms = search.value.normalize('NFKC').split(/\s+/).map(normalize).filter(Boolean);
      let visible = 0;
      for (const card of cards) {
        const matchesCategory = !category?.value || card.dataset.toolCategory === category.value;
        const text = normalize(card.textContent + (card.dataset.toolSlug ?? ''));
        card.hidden = !matchesCategory || !terms.every(term => text.includes(term));
        if (!card.hidden) visible++;
      }
      status.textContent = `${visible}개 도구`;
      empty.hidden = visible > 0;
      empty.textContent = cards.length ? '검색 결과가 없습니다.' : '아직 등록된 도구가 없습니다.';
      if (reset) reset.disabled = !search.value && !category.value;
    }

    search.addEventListener('input', filterTools);
    category?.addEventListener('change', filterTools);
    reset?.addEventListener('click', () => {
      search.value = '';
      category.value = '';
      filterTools();
      search.focus();
    });
    const filters = document.querySelector('[data-tool-filters]');
    if (filters) filters.hidden = false;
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
