const $ = (selector) => document.querySelector(selector);
let selected = null;
let editingId = null;
let lastSearch = null;
let requestVersion = 0;

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: { 'Content-Type': 'application/json', ...options.headers },
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || 'Request failed. Please try again.');
  return data;
}

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function render(documents, ranked) {
  $('#results').replaceChildren();
  for (const doc of documents) {
    const card = element('article', undefined, 'card');
    const top = element('div', undefined, 'card-top');
    const title = element('div');
    title.append(element('h2', doc.name), element('span', doc.category, 'muted'));
    top.append(title);
    if (ranked) top.append(element('span', `Score ${doc.score.toFixed(2)}`, 'badge'));
    card.append(top, element('p', doc.description));
    if (ranked) {
      card.append(element('p', doc.snippet, 'snippet'));
      const details = element('details', undefined, 'why');
      details.append(element('summary', 'Why this matched'));
      const list = element('ul');
      for (const reason of doc.explanation) list.append(element('li', reason));
      details.append(list);
      card.append(details);
    }
    const open = element('button', 'Open document', 'secondary');
    open.addEventListener('click', () => openDocument(doc.id));
    card.append(open);
    $('#results').append(card);
  }
}

async function loadResults() {
  const version = ++requestVersion;
  $('#status').textContent = 'Loading documents…';
  try {
    let data;
    if (lastSearch) {
      data = lastSearch.mode === 'question'
        ? await api('/documents/query', { method: 'POST', body: JSON.stringify({ query: lastSearch.query }) })
        : await api(`/documents/search?q=${encodeURIComponent(lastSearch.query)}`);
    } else data = await api('/documents');
    // An earlier request can finish after the user submits another query.
    if (version !== requestVersion) return;
    render(lastSearch ? data.results : data.documents, Boolean(lastSearch));
    $('#status').textContent = data.count
      ? `${data.count} document${data.count === 1 ? '' : 's'} ${lastSearch ? 'matched · highest score first' : 'in your library'}`
      : lastSearch ? 'No relevant documents found. Try another keyword or browse the library.' : 'Your library is empty. Add a document to get started.';
  } catch (error) {
    if (version !== requestVersion) return;
    $('#results').replaceChildren();
    $('#status').textContent = error.message;
  }
}

async function openDocument(id) {
  try {
    selected = await api(`/documents/${id}`);
    $('#view-name').textContent = selected.name;
    $('#view-meta').textContent = selected.category;
    $('#view-description').textContent = selected.description;
    $('#view-content').textContent = selected.content;
    $('#view-dates').textContent = `Created ${new Date(selected.created_at).toLocaleString()} · Updated ${new Date(selected.updated_at).toLocaleString()}`;
    $('#viewer').showModal();
  } catch (error) { $('#status').textContent = error.message; }
}

function openEditor(doc = null) {
  editingId = doc ? doc.id : null;
  $('#document-form').reset();
  for (const field of ['name', 'category', 'description', 'content']) {
    $(`#${field}`).value = doc ? doc[field] : '';
  }
  $('#editor-title').textContent = doc ? 'Edit document' : 'Add document';
  $('#form-error').textContent = '';
  $('#editor').showModal();
}

$('#search-form').addEventListener('submit', (event) => {
  event.preventDefault();
  lastSearch = { query: $('#query').value.trim(), mode: $('input[name=mode]:checked').value };
  loadResults();
});
$('#browse').addEventListener('click', () => { lastSearch = null; $('#query').value = ''; loadResults(); });
$('#new-document').addEventListener('click', () => openEditor());
for (const button of document.querySelectorAll('[data-close]')) {
  button.addEventListener('click', () => $(`#${button.dataset.close}`).close());
}
$('#edit-document').addEventListener('click', () => { $('#viewer').close(); openEditor(selected); });
$('#delete-document').addEventListener('click', async () => {
  if (!selected || !confirm(`Delete "${selected.name}"? This cannot be undone.`)) return;
  $('#delete-document').disabled = true;
  try {
    await api(`/documents/${selected.id}`, { method: 'DELETE' });
    $('#viewer').close();
    await loadResults();
  } catch (error) {
    $('#viewer').close();
    $('#status').textContent = error.message;
  } finally { $('#delete-document').disabled = false; }
});
$('#document-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const payload = Object.fromEntries(new FormData(event.target));
  $('#save-document').disabled = true;
  $('#form-error').textContent = '';
  try {
    await api(editingId ? `/documents/${editingId}` : '/documents', {
      method: editingId ? 'PUT' : 'POST', body: JSON.stringify(payload),
    });
    $('#editor').close();
    await loadResults();
  } catch (error) { $('#form-error').textContent = error.message; }
  finally { $('#save-document').disabled = false; }
});
loadResults();
