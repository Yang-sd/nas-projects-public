(() => {
  'use strict';

  const metrics = {};
  let sent = false;

  function observe(type, callback, options = {}) {
    try {
      const observer = new PerformanceObserver((list) => callback(list.getEntries()));
      observer.observe({ type, buffered: true, ...options });
    } catch (_error) {
      // Older browsers simply omit unsupported metrics.
    }
  }

  observe('largest-contentful-paint', (entries) => {
    const last = entries[entries.length - 1];
    if (last) metrics.LCP = Math.round(last.startTime);
  });

  let cumulativeLayoutShift = 0;
  observe('layout-shift', (entries) => {
    entries.forEach((entry) => {
      if (!entry.hadRecentInput) cumulativeLayoutShift += entry.value;
    });
    metrics.CLS = Number(cumulativeLayoutShift.toFixed(4));
  });

  observe('event', (entries) => {
    entries.forEach((entry) => {
      if (entry.interactionId) metrics.INP = Math.max(metrics.INP || 0, entry.duration);
    });
  }, { durationThreshold: 40 });

  function flush() {
    if (sent || !Object.keys(metrics).length) return;
    sent = true;
    const body = JSON.stringify({ metrics });
    if (navigator.sendBeacon) {
      navigator.sendBeacon('/api/metrics/web-vitals', new Blob([body], { type: 'application/json' }));
      return;
    }
    fetch('/api/metrics/web-vitals', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body,
      keepalive: true,
    }).catch(() => {});
  }

  window.addEventListener('pagehide', flush, { once: true });
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'hidden') flush();
  });
  window.setTimeout(flush, 10000);
})();
