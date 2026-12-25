/**
 * Moduli pubblici usabili da tastiera e con un lettore di schermo.
 */

/**
 * Zona degli allegati: il campo vero è nascosto dentro il riquadro ma riceve il focus.
 * In pagina servono #file-list, #file-row (template di una riga), #file-status e il posto
 * dell'errore, con l'id del campo seguito da -error.
 */
function setupFileZone(input, { maxTotalMB = Infinity, maxFileMB = Infinity }) {
    const MB = 1024 * 1024;
    const zone = input.nextElementSibling;
    const list = document.getElementById('file-list');
    const row = document.getElementById('file-row');
    const status = document.getElementById('file-status');
    const error = document.getElementById(`${input.id}-error`);
    const extensions = input.accept.split(',');
    let files = [];

    function whyRefused(file) {
        if (!extensions.some(ext => file.name.toLowerCase().endsWith(ext))) return 'il formato non è ammesso';
        if (file.size > maxFileMB * MB) return `supera i ${maxFileMB} MB`;
        const total = files.reduce((sum, f) => sum + f.size, file.size);
        if (total > maxTotalMB * MB) return `gli allegati supererebbero i ${maxTotalMB} MB in totale`;
        return '';
    }

    function add(chosen) {
        const added = [], refused = [];
        for (const file of chosen) {
            const reason = whyRefused(file);
            if (reason) {
                refused.push(`${file.name} non è stato aggiunto: ${reason}.`);
            } else {
                files.push(file);
                added.push(file.name);
            }
        }
        clearFieldError(input);
        error.textContent = refused.join(' ');
        render([
            ...refused, added.length ? `${added.length === 1 ? 'Aggiunto' : 'Aggiunti'} ${added.join(', ')}.` : '',
        ].filter(Boolean).join(' '));
    }

    function remove(index) {
        const [file] = files.splice(index, 1);
        clearFieldError(input);
        render(`Rimosso ${file.name}.`);
        const buttons = list.querySelectorAll('button');
        (buttons[Math.min(index, buttons.length - 1)] || input).focus();
    }

    function render(message) {
        // Il campo segue l'elenco: è quello che il modulo spedisce e che si sente leggere
        const data = new DataTransfer();
        files.forEach(file => data.items.add(file));
        input.files = data.files;

        list.replaceChildren(...files.map((file, i) => {
            const item = row.content.cloneNode(true);
            item.querySelector('[data-file-name]').textContent = file.name;
            const size = item.querySelector('[data-file-size]');
            if (size) size.textContent = `(${(file.size / MB).toFixed(2)} MB)`;
            const button = item.querySelector('button');
            button.setAttribute('aria-label', `Rimuovi ${file.name}`);
            button.addEventListener('click', () => remove(i));
            return item;
        }));
        if (typeof lucide !== 'undefined') lucide.createIcons();

        const count = files.length === 0 ? 'Nessun allegato.'
            : files.length === 1 ? '1 allegato.' : `${files.length} allegati.`;
        if (message) status.textContent = `${message} ${count}`;
    }

    input.addEventListener('change', () => add([...input.files]));
    zone.addEventListener('click', () => input.click());

    const highlight = on => ['border-brand-accent', 'bg-brand-accent/5'].forEach(c => zone.classList.toggle(c, on));
    zone.addEventListener('dragover', e => { e.preventDefault(); highlight(true); });
    zone.addEventListener('dragleave', () => highlight(false));
    zone.addEventListener('drop', e => {
        e.preventDefault();
        highlight(false);
        add([...e.dataTransfer.files]);
    });
}

/**
 * Errori scritti sotto i campi, al posto dei fumetti del browser che spariscono da soli.
 */
function setupFormErrors(form) {
    form.noValidate = true;
    form.addEventListener('input', e => {
        if (e.target.matches('[aria-invalid]') && e.target.validity.valid) clearFieldError(e.target);
    });
}

function showFieldError(field, message) {
    const id = `${field.id}-error`;
    let error = document.getElementById(id);
    if (!error) {
        error = document.createElement('p');
        error.id = id;
        error.className = 'mt-1 text-xs font-semibold text-brand-accent';
        (field.closest('label') || field).after(error);
        field.setAttribute('aria-describedby', id);
    }
    error.textContent = message;
    field.setAttribute('aria-invalid', 'true');
}

function clearFieldError(field) {
    const error = document.getElementById(`${field.id}-error`);
    if (error) error.textContent = '';
    field.removeAttribute('aria-invalid');
}

function fieldProblem(field) {
    const { validity, type } = field;
    if (validity.badInput) {
        return type === 'time' ? 'Scrivi ore e minuti.' : 'Scrivi una data completa: giorno, mese e anno.';
    }
    if (validity.valueMissing) {
        return type === 'checkbox' ? 'Per inviare la richiesta serve il tuo consenso.'
            : type === 'select-one' ? 'Scegli una voce dall’elenco.' : 'Questo campo è obbligatorio.';
    }
    if (type === 'email') return 'Scrivi un indirizzo email completo, ad esempio nome@example.com.';
    return field.validationMessage;
}

/** Controlla il modulo, scrive gli errori e ritorna i campi da correggere, in ordine di pagina. */
function validateForm(form) {
    return [...form.querySelectorAll('input, select, textarea')].filter(field => {
        // Avvisa anche la pagina, che apre la sezione chiusa in cui si trova il campo
        if (field.checkValidity()) {
            clearFieldError(field);
            return false;
        }
        showFieldError(field, fieldProblem(field));
        return true;
    });
}

/** Porta il focus sul primo punto da correggere e dice quanti sono. */
function reportProblems(targets, status) {
    targets[0].focus();
    status.textContent = `Richiesta non inviata: ${
        targets.length === 1 ? '1 punto' : `${targets.length} punti`} da correggere.`;
}
