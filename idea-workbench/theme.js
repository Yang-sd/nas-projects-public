(() => {
  'use strict';
  const value = localStorage.getItem('ideas-theme');
  if (value === 'light' || value === 'dark') {
    document.documentElement.dataset.theme = value;
  }
})();
