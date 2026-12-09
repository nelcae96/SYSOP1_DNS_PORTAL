'use strict';
const form = document.querySelector('form');
const submit = form.querySelector('button[type="submit"]');
form.addEventListener('submit', (event) => {
    if (submit.disabled) {
        event.preventDefault();
        return;
    }
    submit.disabled = true;
    submit.textContent = 'Submitting…';
});
window.addEventListener('pageshow', () => {
    submit.disabled = false;
    submit.textContent = 'Submit';
});
