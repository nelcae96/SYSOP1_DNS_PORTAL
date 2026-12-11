'use strict';

for (const form of document.forms) {
    form.addEventListener('submit', (event) => {
        if (form.dataset.busy) {
            event.preventDefault();
            return;
        }
        // Keep the submitter enabled so its action is included in the POST.
        form.dataset.busy = 'true';
        form.setAttribute('aria-busy', 'true');
    });
}
window.addEventListener('pageshow', () => {
    for (const form of document.forms) {
        delete form.dataset.busy;
        form.removeAttribute('aria-busy');
    }
});
