// Theme persistence and toggle handling
(function() {
    function applyTheme() {
        const savedTheme = localStorage.getItem('winter_arc_theme') || 'dark';
        document.documentElement.setAttribute('data-theme', savedTheme);
        const toggleBtn = document.getElementById('theme-toggle');
        if (toggleBtn) {
            toggleBtn.innerHTML = savedTheme === 'dark' ? '☀️ Light' : '🌙 Dark';
        }
    }

    // Apply theme immediately
    applyTheme();

    document.addEventListener('DOMContentLoaded', function() {
        applyTheme();
        const toggleBtn = document.getElementById('theme-toggle');
        if (toggleBtn) {
            toggleBtn.addEventListener('click', function() {
                const currentTheme = document.documentElement.getAttribute('data-theme') || 'dark';
                const newTheme = currentTheme === 'dark' ? 'light' : 'dark';
                document.documentElement.setAttribute('data-theme', newTheme);
                localStorage.setItem('winter_arc_theme', newTheme);
                toggleBtn.innerHTML = newTheme === 'dark' ? '☀️ Light' : '🌙 Dark';
            });
        }
    });
})();
