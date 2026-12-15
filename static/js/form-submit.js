// Server request keys remain authoritative; this only provides immediate feedback.
document.addEventListener('submit', (event) => {
    const form = event.target;
    if (!form.matches('form[data-prevent-repeat]')) return;
    if (form.dataset.submitting === 'true') {
        event.preventDefault();
        return;
    }
    form.dataset.submitting = 'true';
    form.setAttribute('aria-busy', 'true');
    form.querySelectorAll('button[type="submit"]').forEach((button) => {
        button.dataset.originalLabel = button.textContent;
        button.disabled = true;
        button.textContent = 'Procesando…';
    });
});
window.addEventListener('pageshow', () => {
    document.querySelectorAll('form[data-submitting="true"]').forEach((form) => {
        delete form.dataset.submitting;
        form.removeAttribute('aria-busy');
        form.querySelectorAll('button[data-original-label]').forEach((button) => {
            button.disabled = false;
            button.textContent = button.dataset.originalLabel;
            delete button.dataset.originalLabel;
        });
    });
});
