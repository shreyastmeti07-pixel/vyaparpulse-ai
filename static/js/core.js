/* Global state, theme, i18n, role switching, toasts, health wake-up, and offline sync */

let currentOwner = null;
let dashboardData = null;
let khataData = null;
let suppliersData = null;
let posCart = [];
let lstmChartInstance = null;
let activeRole = 'owner';
let activeReceipt = null;
let currentLang = localStorage.getItem('vp_lang') || 'en';
let translations = {};
let deferredInstallPrompt = null;

if ('serviceWorker' in navigator) {
  navigator.serviceWorker.register('/sw.js').catch(() => {});
}

(async function initServerHealth() {
  const overlay = document.getElementById('serverWakeOverlay');
  let showed = false;
  const slowTimer = setTimeout(() => {
    if (navigator.onLine) {
      showed = true;
      overlay?.classList.remove('hidden');
    }
  }, 1600);

  const ping = async () => {
    try {
      const res = await fetch('/api/health', { cache: 'no-store' });
      return res.ok;
    } catch {
      return false;
    }
  };

  let ok = await ping();
  clearTimeout(slowTimer);
  while (!ok && navigator.onLine) {
    if (!showed) {
      showed = true;
      overlay?.classList.remove('hidden');
    }
    await new Promise(r => setTimeout(r, 2500));
    ok = await ping();
  }
  overlay?.classList.add('hidden');
  setInterval(() => { if (navigator.onLine) ping(); }, 9 * 60 * 1000);
})();

window.addEventListener('beforeinstallprompt', (e) => {
  e.preventDefault();
  deferredInstallPrompt = e;
  document.getElementById('installPwaBtn')?.classList.remove('hidden');
});

async function triggerPwaInstall() {
  if (!deferredInstallPrompt) return;
  deferredInstallPrompt.prompt();
  await deferredInstallPrompt.userChoice;
  deferredInstallPrompt = null;
  document.getElementById('installPwaBtn')?.classList.add('hidden');
}

function updateThemeIcons() {
  const isDark = document.documentElement.classList.contains('dark');
  document.querySelectorAll('.theme-icon').forEach(el => { el.textContent = isDark ? '☀️' : '🌙'; });
}
updateThemeIcons();

function toggleTheme() {
  const isDark = document.documentElement.classList.toggle('dark');
  localStorage.setItem('vp_theme', isDark ? 'dark' : 'light');
  updateThemeIcons();
  if (dashboardData && typeof renderChart === 'function') renderChart(dashboardData.products);
}

async function setLanguage(lang) {
  currentLang = lang;
  localStorage.setItem('vp_lang', lang);
  const authSel = document.getElementById('authLangSelect');
  const appSel = document.getElementById('appLangSelect');
  if (authSel) authSel.value = lang;
  if (appSel) appSel.value = lang;
  try {
    const res = await fetch(`/static/i18n/${lang}.json`);
    if (res.ok) translations = await res.json();
  } catch {}
  document.querySelectorAll('[data-i18n]').forEach(el => {
    const key = el.getAttribute('data-i18n');
    if (translations[key]) el.textContent = translations[key];
  });
}
setLanguage(currentLang);

function roleHeaders(extra = {}) {
  return { 'X-Shop-Role': activeRole, ...extra };
}

function applyRoleUI() {
  const isOwner = activeRole === 'owner';
  document.querySelectorAll('.owner-only').forEach(el => el.classList.toggle('hidden', !isOwner));
  document.getElementById('desktopRoleBadge').textContent = isOwner ? '👤 Role: Owner (Switch)' : '🔒 Role: Cashier (Unlock)';
  document.getElementById('mobileRoleBtn').textContent = isOwner ? '👤 Owner' : '🔒 Cashier';
  document.getElementById('roleSwitchToCashier').classList.toggle('hidden', !isOwner);
  document.getElementById('roleSwitchToOwner').classList.toggle('hidden', isOwner);
  if (!isOwner && ['profit', 'reports'].includes(window._currentSec)) showSection('pos');
}

function openRoleModal() {
  applyRoleUI();
  document.getElementById('roleModal').classList.remove('hidden');
}

function switchToCashier() {
  activeRole = 'cashier';
  applyRoleUI();
  closeModal('roleModal');
  showToast('Switched to Cashier mode', 'info');
}

async function verifyOwnerPinAndUnlock(e) {
  e.preventDefault();
  const pin = document.getElementById('ownerUnlockPin').value.trim();
  try {
    const res = await fetch('/api/auth/verify-pin', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ owner_id: currentOwner.id, pin, target_role: 'owner' })
    });
    const data = await parseSafeJson(res);
    if (!res.ok) throw new Error(data.detail || 'Incorrect PIN');
    activeRole = 'owner';
    document.getElementById('ownerUnlockPin').value = '';
    applyRoleUI();
    closeModal('roleModal');
    showToast('Owner mode unlocked', 'success');
  } catch (err) {
    showToast(err.message, 'error');
  }
}

function showToast(message, type = 'info') {
  const container = document.getElementById('toastContainer');
  const colors = {
    success: 'bg-emerald-600 text-white',
    error: 'bg-rose-600 text-white',
    warning: 'bg-amber-500 text-slate-950',
    info: 'bg-slate-900 dark:bg-slate-800 text-white border border-slate-700'
  };
  const toast = document.createElement('div');
  toast.className = `pointer-events-auto px-4 py-3 rounded-2xl text-xs font-bold shadow-lg flex items-center justify-between gap-3 ${colors[type] || colors.info}`;
  toast.innerHTML = `<span>${escapeHtml(message)}</span><button type="button" class="opacity-80 font-bold" onclick="this.parentElement.remove()">✕</button>`;
  container.appendChild(toast);
  setTimeout(() => toast.remove(), 4500);
}

function escapeHtml(str) {
  return String(str ?? '').replace(/[&<>"']/g, m => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[m]));
}

function closeModal(id) { document.getElementById(id).classList.add('hidden'); }
function openHowItWorksModal() { document.getElementById('howItWorksModal').classList.remove('hidden'); }
function openMobileMenu() { document.getElementById('mobileMenuDrawer').classList.remove('hidden'); }
function closeMobileMenu() { document.getElementById('mobileMenuDrawer').classList.add('hidden'); }

document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') {
    ['voiceModal', 'barcodeModal', 'ocrModal', 'addProductModal', 'addCustomerModal', 'khataTxModal', 'addSupplierModal', 'addPurchaseModal', 'addExpenseModal', 'roleModal', 'settingsModal', 'aiCopilotModal', 'receiptModal', 'howItWorksModal', 'mobileMenuDrawer'].forEach(id => {
      const el = document.getElementById(id);
      if (el && !el.classList.contains('hidden')) {
        if (id === 'voiceModal' && typeof closeVoiceModal === 'function') closeVoiceModal();
        else if (id === 'barcodeModal' && typeof closeBarcodeModal === 'function') closeBarcodeModal();
        else el.classList.add('hidden');
      }
    });
  }
});

async function parseSafeJson(res) {
  const text = await res.text();
  try { return JSON.parse(text); } catch { throw new Error(text || `Server error (${res.status})`); }
}

function getOfflineQueue() {
  try { return JSON.parse(localStorage.getItem('vp_offline_bills') || '[]'); } catch { return []; }
}

function saveOfflineQueue(q) {
  localStorage.setItem('vp_offline_bills', JSON.stringify(q));
  updateOfflineBanner();
}

function updateOfflineBanner() {
  const online = navigator.onLine;
  const badge = document.getElementById('netStatusBadge');
  if (badge) {
    badge.textContent = online ? '● Online' : '● Offline Mode';
    badge.className = online ? 'text-[11px] text-emerald-600 dark:text-emerald-400 font-semibold mt-0.5' : 'text-[11px] text-amber-500 font-semibold mt-0.5';
  }
  const q = getOfflineQueue();
  const banner = document.getElementById('offlineSyncBanner');
  if (q.length > 0 && currentOwner) {
    banner.classList.remove('hidden');
    document.getElementById('offlineSyncText').textContent = `${q.length} offline bill(s) waiting to sync${online ? ' — ready now!' : ' (waiting for internet)'}.`;
  } else {
    banner?.classList.add('hidden');
  }
}
window.addEventListener('online', () => { updateOfflineBanner(); syncOfflineBills(); });
window.addEventListener('offline', updateOfflineBanner);

async function syncOfflineBills() {
  if (!navigator.onLine || !currentOwner) return;
  const q = getOfflineQueue();
  if (!q.length) return;
  const remaining = [];
  let synced = 0;
  for (const bill of q) {
    try {
      const res = await fetch('/api/invoices', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(bill.payload)
      });
      if (res.ok) synced++;
      else remaining.push(bill);
    } catch {
      remaining.push(bill);
    }
  }
  saveOfflineQueue(remaining);
  if (synced > 0) {
    showToast(`Synced ${synced} offline bill(s)!`, 'success');
    await loadDashboard();
  }
}
