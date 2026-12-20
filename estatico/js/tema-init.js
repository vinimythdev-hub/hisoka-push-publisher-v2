(function () {
    const theme = localStorage.getItem('wp-pub-theme') || 'light';
    document.documentElement.setAttribute('data-theme', theme);
})();
