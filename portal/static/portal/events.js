(() => {
  const list = document.getElementById('event-list');
  const toggle = document.getElementById('auto-refresh');
  const status = document.getElementById('refresh-status');
  if (!list || !toggle || !status) return;
  let busy = false;
  const reading = () => list.contains(document.activeElement) || Boolean(list.querySelector('details[open]'));
  toggle.addEventListener('change', () => {
    status.textContent = toggle.checked ? 'Pembaruan otomatis aktif saat tab terlihat. Matikan untuk menjeda.' : 'Pembaruan otomatis dijeda.';
  });
  setInterval(async () => {
    if (!toggle.checked || document.hidden || busy || reading()) return;
    busy = true;
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 10000);
    try {
      const response = await fetch(list.dataset.refreshUrl, { cache: 'no-store', credentials: 'same-origin', redirect: 'error', signal: controller.signal });
      if (!response.ok || !response.headers.get('content-type')?.includes('application/json')) throw new Error('refresh_failed');
      const data = await response.json();
      if (typeof data.html !== 'string') throw new Error('invalid_response');
      if (!toggle.checked || document.hidden || reading()) return;
      list.innerHTML = data.html;
      status.textContent = 'Daftar diperbarui. Detail yang sedang dibuka akan menunda pembaruan berikutnya.';
    } catch {
      toggle.checked = false;
      status.textContent = 'Pembaruan berhenti. Periksa koneksi atau muat ulang halaman untuk memeriksa sesi login.';
    } finally {
      clearTimeout(timeout);
      busy = false;
    }
  }, 15000);
})();
