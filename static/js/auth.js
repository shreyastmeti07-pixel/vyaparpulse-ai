/* Authentication, 2Factor OTP registration, demo login, and workspace entry */

function showAuthAlert(msg, isError = true) {
  const box = document.getElementById('authAlert');
  box.textContent = msg;
  box.className = `mb-5 p-3.5 rounded-xl text-xs font-semibold ${isError ? 'bg-rose-50 dark:bg-rose-950/50 text-rose-700 dark:text-rose-300 border border-rose-200' : 'bg-emerald-50 dark:bg-emerald-950/50 text-emerald-700 dark:text-emerald-300 border border-emerald-200'}`;
  box.classList.remove('hidden');
}

function switchAuthTab(tab) {
  document.getElementById('authAlert').classList.add('hidden');
  document.getElementById('loginView').classList.toggle('hidden', tab !== 'login');
  document.getElementById('registerView').classList.toggle('hidden', tab === 'login');
}

async function sendRealOTP() {
  const mobile = document.getElementById('regMobile').value.trim();
  if (mobile.length !== 10 || !/^\d+$/.test(mobile)) return showAuthAlert('Enter a valid 10-digit mobile number.');
  const btn = document.getElementById('sendOtpBtn');
  btn.disabled = true; btn.textContent = 'Sending...';
  try {
    const res = await fetch('/api/auth/send-otp', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ mobile }) });
    const data = await parseSafeJson(res);
    if (!res.ok) throw new Error(data.detail || 'Could not send OTP.');
    document.getElementById('otpBox').classList.remove('hidden');
    document.getElementById('otpStatusText').textContent = data.message;
    showAuthAlert(data.message, false);
  } catch (err) {
    showAuthAlert(err.message);
  } finally {
    btn.disabled = false; btn.textContent = 'Resend OTP';
  }
}

async function handleRegister(e) {
  e.preventDefault();
  try {
    const res = await fetch('/api/auth/register', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        owner_name: document.getElementById('regOwnerName').value.trim(),
        business_name: document.getElementById('regBusinessName').value.trim(),
        business_type: document.getElementById('regBusinessType').value,
        mobile: document.getElementById('regMobile').value.trim(),
        password: document.getElementById('regPassword').value,
        otp: document.getElementById('regOtpInput').value.trim()
      })
    });
    const data = await parseSafeJson(res);
    if (!res.ok) throw new Error(data.detail || 'Registration failed.');
    showToast('Shop account created!', 'success');
    enterWorkspace(data.owner);
  } catch (err) {
    showAuthAlert(err.message);
  }
}

async function handleLogin(e) {
  e.preventDefault();
  const btn = document.getElementById('loginSubmitBtn');
  btn.disabled = true; btn.textContent = 'Signing in...';
  try {
    const res = await fetch('/api/auth/login', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ mobile: document.getElementById('loginMobile').value.trim(), password: document.getElementById('loginPassword').value })
    });
    const data = await parseSafeJson(res);
    if (!res.ok) throw new Error(data.detail || 'Invalid credentials.');
    enterWorkspace(data.owner);
  } catch (err) {
    showAuthAlert(err.message);
  } finally {
    btn.disabled = false; btn.textContent = 'Sign In →';
  }
}

async function quickDemoLogin(businessType) {
  try {
    const res = await fetch('/api/auth/demo-login', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ business_type: businessType })
    });
    const data = await parseSafeJson(res);
    if (!res.ok) throw new Error(data.detail || 'Could not load demo.');
    showToast(`Loaded ${businessType} demo`, 'success');
    enterWorkspace(data.owner);
  } catch (err) {
    showAuthAlert(err.message);
  }
}

function enterWorkspace(owner) {
  currentOwner = owner;
  activeRole = 'owner';
  document.getElementById('authScreen').classList.add('hidden');
  document.getElementById('appShell').classList.remove('hidden');
  document.getElementById('sidebarShopName').textContent = owner.business_name;
  document.getElementById('sidebarOwnerMeta').textContent = `${owner.owner_name} • +91-${owner.mobile}`;
  document.getElementById('mobileShopName').textContent = owner.business_name;
  document.getElementById('mobileShopBadge').textContent = owner.business_type;
  document.getElementById('drawerOwnerMeta').textContent = `${owner.owner_name} • +91-${owner.mobile}`;
  document.getElementById('businessTypeBadge').textContent = owner.business_type;
  document.getElementById('reportDateInput').value = new Date().toISOString().slice(0, 10);
  document.getElementById('expDate').value = new Date().toISOString().slice(0, 10);
  applyRoleUI();
  updateOfflineBanner();
  showSection('dashboard');
  loadDashboard();
  syncOfflineBills();
}

function logout() {
  currentOwner = null; dashboardData = null; posCart = [];
  document.getElementById('appShell').classList.add('hidden');
  document.getElementById('authScreen').classList.remove('hidden');
}

function showSection(sec) {
  window._currentSec = sec;
  const sections = ['dashboard', 'pos', 'inventory', 'khata', 'suppliers', 'profit', 'reports', 'ledger'];
  sections.forEach(s => {
    document.getElementById(`sec-${s}`)?.classList.toggle('hidden', s !== sec);
    const navBtn = document.getElementById(`nav-${s}`);
    if (navBtn) {
      navBtn.setAttribute('aria-current', s === sec ? 'page' : 'false');
      const ownerCls = navBtn.classList.contains('owner-only') ? 'owner-only ' : '';
      const hiddenCls = (navBtn.classList.contains('owner-only') && activeRole !== 'owner') ? 'hidden ' : '';
      navBtn.className = s === sec
        ? `${ownerCls}${hiddenCls}touch-target w-full flex items-center gap-3 px-3.5 py-2.5 rounded-xl text-xs font-bold bg-indigo-600 text-white transition`
        : `${ownerCls}${hiddenCls}touch-target w-full flex items-center gap-3 px-3.5 py-2.5 rounded-xl text-xs font-bold text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 transition`;
    }
    const mnavBtn = document.getElementById(`mnav-${s}`);
    if (mnavBtn) {
      mnavBtn.className = s === sec
        ? 'touch-target flex flex-col items-center justify-center rounded-xl py-1 text-[10px] font-bold text-indigo-600 dark:text-indigo-400 bg-indigo-50 dark:bg-indigo-950/60'
        : 'touch-target flex flex-col items-center justify-center rounded-xl py-1 text-[10px] font-bold text-slate-500 dark:text-slate-400';
    }
  });
  const titles = {
    dashboard: 'Home Overview', pos: 'Create Bill (POS)', inventory: 'Stock & Forecast',
    khata: 'Udhaar / Khata', suppliers: 'Suppliers & Purchases', profit: 'Expenses & Profit',
    reports: 'Reports & GST', ledger: 'Bills History'
  };
  document.getElementById('pageTitle').textContent = titles[sec] || 'VyaparPlus Pro';
  if (sec === 'khata') loadKhata();
  if (sec === 'suppliers') loadSuppliers();
  if (sec === 'profit') loadExpenses('monthly');
  if (sec === 'reports') loadReports();
}
