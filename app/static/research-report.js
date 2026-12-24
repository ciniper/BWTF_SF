/* Load the large Drive report only on request, in bounded authenticated chunks. */
(() => {
  const button = document.getElementById('research-open');
  if (!button) return;
  const view = document.getElementById('research-view');
  const frame = document.getElementById('research-frame');
  const status = document.getElementById('research-status');
  let loaded = false;
  async function get(url) {
    const response = await fetch(url, {credentials: 'same-origin', cache: 'no-store'});
    if (!response.ok) throw new Error('Report unavailable');
    return response;
  }
  button.addEventListener('click', async () => {
    if (loaded) {
      view.hidden = !view.hidden;
      button.setAttribute('aria-expanded', String(!view.hidden));
      button.textContent = view.hidden ? 'Open research report' : 'Hide research report';
      return;
    }
    button.disabled = true;
    status.hidden = false;
    status.textContent = 'Loading report from Drive…';
    try {
      const meta = await (await get('/api/record/manage/research')).json();
      const parts = [], count = Math.ceil(meta.size / meta.chunkSize);
      for (let index = 0; index < count; index++) {
        parts.push(await (await get(`/api/record/manage/research/chunk?index=${index}`)).arrayBuffer());
        status.textContent = `Loading report… ${Math.round((index + 1) / count * 100)}%`;
      }
      const bytes = await new Blob(parts).arrayBuffer();
      const digest = [...new Uint8Array(await crypto.subtle.digest('SHA-256', bytes))]
        .map(b => b.toString(16).padStart(2, '0')).join('');
      if (bytes.byteLength !== meta.size || digest !== meta.sha256) throw new Error('Report changed');
      // No same-origin permission: report scripts cannot read the admin session or parent DOM.
      // Block network requests inside the document; source links still open in a new tab.
      const policy = `<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">`;
      frame.srcdoc = new TextDecoder().decode(bytes).replace('<head>', '<head>' + policy);
      loaded = true;
      view.hidden = false;
      status.hidden = true;
      button.textContent = 'Hide research report';
      button.setAttribute('aria-expanded', 'true');
    } catch (_) {
      status.textContent = 'Could not load the report. Try again, or open the file in Drive.';
    } finally {
      button.disabled = false;
    }
  });
})();
