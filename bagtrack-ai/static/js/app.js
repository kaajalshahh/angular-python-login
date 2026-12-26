async function apiFetch(url, options = {}) {
  const opts = {
    credentials: 'same-origin',
    headers: {
      ...(options.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }),
      ...(options.headers || {}),
    },
    ...options,
  };
  const res = await fetch(url, opts);
  const contentType = res.headers.get('content-type') || '';
  const data = contentType.includes('application/json') ? await res.json() : await res.text();
  if (!res.ok) {
    const msg = (data && data.detail) ? (typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail)) : 'Request failed';
    throw new Error(msg);
  }
  return data;
}

async function logoutUser() {
  try {
    await apiFetch('/api/auth/logout', { method: 'POST' });
  } catch (_) {}
  window.location.href = '/login';
}

function showToast(message, type = 'info') {
  const el = document.getElementById('toast');
  if (!el) return;
  el.textContent = message;
  el.className = `fixed bottom-5 right-5 z-50 px-4 py-3 rounded-lg shadow-lg text-sm font-semibold ${
    type === 'error' ? 'bg-red-600 text-white' : 'bg-gradient-to-r from-blue-700 to-violet-700 text-white border border-yellow-300'
  }`;
  el.classList.remove('hidden');
  setTimeout(() => el.classList.add('hidden'), 3500);
}

let activeSidebarPassengerId = null;

async function loadRightSidebar(passengerId = null) {
  const usersEl = document.getElementById('rs-users');
  if (!usersEl) return;
  if (passengerId) activeSidebarPassengerId = passengerId;

  try {
    const qs = activeSidebarPassengerId ? `?passenger_id=${activeSidebarPassengerId}` : '';
    const res = await apiFetch(`/api/passengers/sidebar-summary${qs}`);
    const users = res.users || [];
    const p = res.active;

    usersEl.innerHTML = users.map(u => `
      <button type="button" onclick="loadRightSidebar(${u.id})"
        class="px-2.5 py-1 rounded-lg font-semibold transition ${
          p && p.id === u.id ? 'bg-yellow-400 text-slate-950' : 'bg-white/20 text-white hover:bg-white/30'
        }">
        ${u.full_name.split(' ')[0]} (${u.pnr})
      </button>
    `).join('') || '<span class="text-white/80">No user records</span>';

    if (!p) return;

    document.getElementById('rs-files').innerHTML = (p.files && p.files.length)
      ? p.files.map(f => `
          <div class="p-2 rounded-lg bg-white/80 border border-blue-200 flex justify-between items-center">
            <div><strong>${f.case_code}</strong> · ${f.type}</div>
            <span class="px-2 py-0.5 rounded bg-yellow-300 text-slate-950 font-bold text-[10px]">${f.status}</span>
          </div>
        `).join('')
      : '<div class="p-2 rounded-lg bg-white/70">Profile File #BT-' + p.id + ' · Active (No open cases)</div>';

    document.getElementById('rs-customer').innerHTML = `
      <div><strong>Name:</strong> ${p.full_name} (${p.frequent_flyer_tier})</div>
      <div><strong>Email:</strong> ${p.email}</div>
      <div><strong>Phone:</strong> ${p.phone}</div>
      <div><strong>Passport:</strong> ${p.passport_or_id} · ${p.nationality}</div>
      <div><strong>Emergency:</strong> ${p.emergency_contact}</div>
      <div><strong>Delivery:</strong> ${p.delivery_address}</div>
    `;

    document.getElementById('rs-bags').innerHTML = (p.bags && p.bags.length)
      ? p.bags.map(b => `
          <div class="p-2 rounded-lg bg-white/80 border border-blue-200 flex justify-between items-center">
            <div><strong>${b.tag_number || 'NO TAG'}</strong> · ${b.color} ${b.brand} (${b.size})</div>
            <span class="font-bold text-blue-700">${b.current_airport_code} · ${b.status}</span>
          </div>
        `).join('')
      : '<div>No bags registered.</div>';

    document.getElementById('rs-remarks').innerHTML = (p.remark_entries && p.remark_entries.length)
      ? p.remark_entries.map(r => `
          <div class="p-2 rounded-lg bg-white/80 border border-violet-200">
            <span class="font-bold text-violet-800">[${r.category}]</span> ${r.author_name}: ${r.remark_text}
          </div>
        `).join('')
      : '<div>No remarks recorded.</div>';

    const fd = p.flight_details;
    document.getElementById('rs-flight').innerHTML = fd ? `
      <div><strong>Flight:</strong> ${fd.airline} ${fd.flight_number} (${fd.status})</div>
      <div><strong>Route:</strong> ${fd.origin_code} → ${fd.transfer_code || ''} → ${fd.destination_code}</div>
      <div><strong>Aircraft:</strong> ${fd.aircraft}</div>
      <div><strong>Terminal / Gate:</strong> ${fd.terminal} / ${fd.gate} · <strong>Belt:</strong> ${fd.baggage_belt}</div>
      <div><strong>Seat / Cabin:</strong> ${p.seat_number} (${p.cabin_class}) · <strong>PNR:</strong> ${p.pnr}</div>
    ` : `<div><strong>Flight:</strong> ${p.flight_number} (${p.origin_airport} → ${p.destination_airport})</div>`;
  } catch (_) {}
}

document.addEventListener('DOMContentLoaded', () => {
  loadRightSidebar();
  const enqForm = document.getElementById('rs-enquiry-form');
  if (enqForm) {
    enqForm.addEventListener('submit', async (e) => {
      e.preventDefault();
      try {
        await apiFetch('/api/passengers/enquiry', {
          method: 'POST',
          body: JSON.stringify({
            category: document.getElementById('rs-enq-cat').value,
            remark_text: document.getElementById('rs-enq-text').value,
          }),
        });
        document.getElementById('rs-enq-text').value = '';
        showToast('Enquiry submitted & logged to remarks!');
        loadRightSidebar();
      } catch (err) {
        showToast(err.message, 'error');
      }
    });
  }
});
