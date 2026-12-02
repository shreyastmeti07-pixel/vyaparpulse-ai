/* Udhaar/Khata, Suppliers & Purchases, Expenses & Profit, Reports & GST exports, Shop Settings */

async function loadKhata(silent = false) {
  if (!currentOwner) return;
  try {
    const res = await fetch(`/api/khata/${currentOwner.id}`);
    khataData = await parseSafeJson(res);
    document.getElementById('khataTotalReceivable').textContent = `₹${khataData.total_receivable.toLocaleString('en-IN')}`;
    const sel = document.getElementById('billKhataCustomerId');
    sel.innerHTML = `<option value="">-- New / Walk-in --</option>` + khataData.customers.map(c => `<option value="${c.id}">${escapeHtml(c.name)} (Bal: ₹${c.balance})</option>`).join('');
    if (silent) return;

    document.getElementById('khataCustomersList').innerHTML = khataData.customers.map(c => {
      const msg = encodeURIComponent(`Namaste ${c.name}, a friendly reminder from ${currentOwner.business_name}: your Udhaar balance is ₹${c.balance.toFixed(2)}. Thank you!`);
      const waUrl = c.mobile ? `https://wa.me/91${c.mobile}?text=${msg}` : `https://wa.me/?text=${msg}`;
      return `
        <div class="p-4 rounded-2xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950 space-y-3 text-xs">
          <div class="flex justify-between items-start gap-2">
            <div><div class="font-extrabold text-sm">${escapeHtml(c.name)}</div><div class="text-[11px] text-slate-500">${c.mobile ? `+91 ${escapeHtml(c.mobile)}` : 'No mobile'}</div></div>
            <div class="text-right"><div class="text-[10px] text-slate-500">Balance</div><div class="text-base font-extrabold ${c.balance > 0 ? 'text-rose-600' : 'text-emerald-600'}">₹${c.balance.toFixed(2)}</div></div>
          </div>
          <div class="flex flex-wrap gap-1.5">
            <button type="button" onclick="openKhataTxModal(${c.id}, 'payment', '${escapeHtml(c.name)}')" class="touch-target flex-1 px-3 py-1.5 rounded-xl bg-emerald-600 text-white font-bold">+ Payment</button>
            <button type="button" onclick="openKhataTxModal(${c.id}, 'credit', '${escapeHtml(c.name)}')" class="touch-target flex-1 px-3 py-1.5 rounded-xl border border-slate-300 dark:border-slate-700 font-bold">+ Credit</button>
            <a href="${waUrl}" target="_blank" rel="noopener" class="touch-target px-3 py-1.5 rounded-xl bg-indigo-50 dark:bg-indigo-950 text-indigo-700 dark:text-indigo-300 font-bold flex items-center">💬 Remind</a>
          </div>
        </div>`;
    }).join('') || `<div class="col-span-full p-6 text-center text-xs text-slate-400">No credit customers added yet.</div>`;

    document.getElementById('khataTxList').innerHTML = khataData.transactions.map(t => `
      <div class="flex justify-between items-center p-3 rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800">
        <div><b>${escapeHtml(t.customer_name)}</b> <span class="text-slate-500">• ${escapeHtml(t.note || t.tx_type)} • ${escapeHtml(t.created_at)}</span></div>
        <span class="font-extrabold ${t.tx_type === 'credit' ? 'text-rose-600' : 'text-emerald-600'}">${t.tx_type === 'credit' ? '+' : '-'}₹${t.amount.toFixed(2)}</span>
      </div>
    `).join('') || `<div class="text-slate-400">No khata entries yet.</div>`;
  } catch {}
}

function openAddCustomerModal() { document.getElementById('addCustomerModal').classList.remove('hidden'); }

async function handleAddCustomer(e) {
  e.preventDefault();
  const res = await fetch('/api/khata/customers', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ owner_id: currentOwner.id, name: document.getElementById('custName').value.trim(), mobile: document.getElementById('custMobile').value.trim(), notes: document.getElementById('custNotes').value.trim() })
  });
  if (res.ok) { closeModal('addCustomerModal'); e.target.reset(); await loadKhata(); showToast('Customer added', 'success'); }
}

function openKhataTxModal(cid, type, cname) {
  document.getElementById('khataTxCustomerId').value = cid;
  document.getElementById('khataTxType').value = type;
  document.getElementById('khataTxTitle').textContent = `${type === 'payment' ? 'Record Payment' : 'Add Credit'} — ${cname}`;
  document.getElementById('khataTxModal').classList.remove('hidden');
}

async function handleKhataTxSubmit(e) {
  e.preventDefault();
  const res = await fetch('/api/khata/transactions', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ owner_id: currentOwner.id, customer_id: parseInt(document.getElementById('khataTxCustomerId').value, 10), tx_type: document.getElementById('khataTxType').value, amount: parseFloat(document.getElementById('khataTxAmount').value), note: document.getElementById('khataTxNote').value.trim() })
  });
  if (res.ok) { closeModal('khataTxModal'); e.target.reset(); await loadKhata(); await loadDashboard(); showToast('Khata updated', 'success'); }
}

async function loadSuppliers(silent = false) {
  if (!currentOwner) return;
  try {
    const res = await fetch(`/api/suppliers/${currentOwner.id}`);
    suppliersData = await parseSafeJson(res);
    document.getElementById('supTotalPayable').textContent = `₹${suppliersData.total_payable.toLocaleString('en-IN')}`;
    const supOpts = `<option value="">-- Direct / Other --</option>` + suppliersData.suppliers.map(s => `<option value="${s.id}">${escapeHtml(s.name)}</option>`).join('');
    document.getElementById('ocrSupplierSelect').innerHTML = supOpts;
    document.getElementById('purSupplierId').innerHTML = supOpts;
    if (silent) return;

    document.getElementById('suppliersGrid').innerHTML = suppliersData.suppliers.map(s => `
      <div class="p-4 rounded-2xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950 space-y-1.5 text-xs">
        <div class="flex justify-between"><span class="font-extrabold text-sm">${escapeHtml(s.name)}</span><span class="font-bold text-amber-600">Due: ₹${s.payable_balance.toFixed(2)}</span></div>
        <div class="text-slate-500">${escapeHtml(s.category)} ${s.mobile ? `• +91 ${escapeHtml(s.mobile)}` : ''}</div>
        ${s.gstin ? `<div class="text-[11px] font-mono text-slate-400">GSTIN: ${escapeHtml(s.gstin)}</div>` : ''}
      </div>
    `).join('') || `<div class="col-span-full text-center text-xs text-slate-400 py-6">No suppliers added yet.</div>`;

    document.getElementById('purchasesList').innerHTML = suppliersData.purchases.map(p => `
      <div class="p-3 rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 flex flex-wrap justify-between items-center gap-2">
        <div><b>${escapeHtml(p.supplier_name)}</b> • Bill ${escapeHtml(p.bill_no)} (${escapeHtml(p.created_at)})<div class="text-[11px] text-slate-500">${escapeHtml(p.items_summary)}</div></div>
        <div class="flex items-center gap-2">
          <div class="text-right"><div>Total: <b>₹${p.total_amount.toFixed(2)}</b></div><div class="text-[11px] ${p.balance > 0 ? 'text-amber-600 font-bold' : 'text-emerald-600'}">${p.balance > 0 ? `Due: ₹${p.balance.toFixed(2)}` : 'Paid ✓'}</div></div>
          ${p.balance > 0 ? `<button type="button" onclick="payPurchaseBalance(${p.id}, ${p.balance})" class="touch-target px-3 py-1.5 rounded-xl bg-indigo-600 text-white font-bold">Mark Paid</button>` : ''}
        </div>
      </div>
    `).join('') || `<div class="text-slate-400">No purchase entries yet.</div>`;
  } catch {}
}

function openAddSupplierModal() { document.getElementById('addSupplierModal').classList.remove('hidden'); }
function openAddPurchaseModal() { document.getElementById('addPurchaseModal').classList.remove('hidden'); }

async function handleAddSupplier(e) {
  e.preventDefault();
  const res = await fetch('/api/suppliers', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ owner_id: currentOwner.id, name: document.getElementById('supName').value.trim(), mobile: document.getElementById('supMobile').value.trim(), gstin: document.getElementById('supGstin').value.trim(), category: document.getElementById('supCat').value.trim() })
  });
  if (res.ok) { closeModal('addSupplierModal'); e.target.reset(); await loadSuppliers(); showToast('Supplier added', 'success'); }
}

async function handleAddPurchase(e) {
  e.preventDefault();
  const sid = document.getElementById('purSupplierId').value;
  const res = await fetch('/api/purchases', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ owner_id: currentOwner.id, supplier_id: sid ? parseInt(sid, 10) : null, bill_no: document.getElementById('purBillNo').value.trim(), total_amount: parseFloat(document.getElementById('purTotal').value), paid_amount: parseFloat(document.getElementById('purPaid').value || 0), items_summary: document.getElementById('purSummary').value.trim() })
  });
  if (res.ok) { closeModal('addPurchaseModal'); e.target.reset(); await loadSuppliers(); await loadDashboard(); showToast('Purchase recorded', 'success'); }
}

async function payPurchaseBalance(pid, bal) {
  const res = await fetch(`/api/purchases/${pid}/pay`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ amount: bal }) });
  if (res.ok) { await loadSuppliers(); await loadDashboard(); showToast('Supplier bill marked paid', 'success'); }
}

async function loadExpenses(period = 'monthly') {
  if (!currentOwner || activeRole !== 'owner') return;
  ['daily', 'weekly', 'monthly'].forEach(p => {
    document.getElementById(`period-${p}`).className = p === period ? 'px-3 py-1.5 rounded-lg bg-white dark:bg-slate-900 shadow-sm' : 'px-3 py-1.5 rounded-lg text-slate-500';
  });
  const res = await fetch(`/api/expenses/${currentOwner.id}?period=${period}`, { headers: roleHeaders() });
  if (!res.ok) return;
  const data = await parseSafeJson(res);
  document.getElementById('profRevenue').textContent = `₹${data.summary.revenue.toLocaleString('en-IN')}`;
  document.getElementById('profCogs').textContent = `₹${data.summary.cogs.toLocaleString('en-IN')}`;
  document.getElementById('profExpenses').textContent = `₹${data.summary.expenses.toLocaleString('en-IN')}`;
  document.getElementById('profNet').textContent = `₹${data.summary.net_profit.toLocaleString('en-IN')}`;
  document.getElementById('expensesList').innerHTML = data.expenses.map(e => `
    <div class="p-3 rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 flex justify-between items-center">
      <div><b>${escapeHtml(e.title)}</b> <span class="text-slate-500">• ${escapeHtml(e.category)} • ${escapeHtml(e.expense_date)}</span></div>
      <div class="flex items-center gap-2"><span class="font-bold text-rose-600">₹${e.amount.toFixed(2)}</span><button type="button" onclick="deleteExpense(${e.id})" class="text-rose-500 font-bold px-2">✕</button></div>
    </div>
  `).join('') || `<div class="text-slate-400">No expenses recorded in this period.</div>`;
}

function openAddExpenseModal() { document.getElementById('addExpenseModal').classList.remove('hidden'); }

async function handleAddExpense(e) {
  e.preventDefault();
  const res = await fetch('/api/expenses', {
    method: 'POST', headers: roleHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({ owner_id: currentOwner.id, title: document.getElementById('expTitle').value.trim(), category: document.getElementById('expCategory').value, amount: parseFloat(document.getElementById('expAmount').value), payment_mode: document.getElementById('expMode').value, expense_date: document.getElementById('expDate').value })
  });
  if (res.ok) { closeModal('addExpenseModal'); e.target.reset(); await loadExpenses('monthly'); showToast('Expense saved', 'success'); }
}

async function deleteExpense(id) {
  const res = await fetch(`/api/expenses/${id}`, { method: 'DELETE', headers: roleHeaders() });
  if (res.ok) { await loadExpenses('monthly'); showToast('Expense deleted', 'info'); }
}

async function loadReports() {
  if (!currentOwner || activeRole !== 'owner') return;
  const dt = document.getElementById('reportDateInput').value;
  const res = await fetch(`/api/reports/${currentOwner.id}?report_date=${encodeURIComponent(dt)}`, { headers: roleHeaders() });
  if (!res.ok) return;
  const r = await parseSafeJson(res);
  const dc = r.daily_closing;
  document.getElementById('dailyClosingGrid').innerHTML = [
    ['Bills', dc.bill_count], ['Total Sales', `₹${dc.total_sales}`], ['Cash', `₹${dc.cash_sales}`],
    ['UPI', `₹${dc.upi_sales}`], ['Udhaar', `₹${dc.udhaar_sales}`], ['Cash in Drawer', `₹${dc.net_cash_in_drawer}`]
  ].map(([k, v]) => `<div class="p-3 rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800"><div class="text-[11px] text-slate-500">${k}</div><div class="text-sm font-extrabold mt-0.5">${v}</div></div>`).join('');

  document.getElementById('topSellingList').innerHTML = r.top_selling.map(i => `<div class="flex justify-between"><span>${escapeHtml(i.name)}</span><b>${i.units_sold} sold (₹${i.revenue})</b></div>`).join('') || 'No sales yet';
  document.getElementById('slowMovingList').innerHTML = r.slow_moving.map(i => `<div class="flex justify-between"><span>${escapeHtml(i.name)}</span><span class="text-slate-500">${i.units_sold} sold • ${i.stock_qty} left</span></div>`).join('') || 'No items';

  document.getElementById('gstr1TableBody').innerHTML = r.gstr1_summary.map(g => `
    <tr><td class="py-2.5 px-3 font-mono">${escapeHtml(g.hsn_code)}</td><td class="py-2.5 px-3">${g.gst_rate}%</td><td class="py-2.5 px-3">₹${g.taxable_value.toFixed(2)}</td><td class="py-2.5 px-3">₹${g.cgst.toFixed(2)}</td><td class="py-2.5 px-3">₹${g.sgst.toFixed(2)}</td><td class="py-2.5 px-3 text-right font-bold">₹${g.invoice_value.toFixed(2)}</td></tr>
  `).join('') || `<tr><td colspan="6" class="py-4 text-center text-slate-400">No GST invoices yet.</td></tr>`;
  document.getElementById('gstr1Cards').innerHTML = r.gstr1_summary.map(g => `<div class="p-3 rounded-xl border border-slate-200 dark:border-slate-800 flex justify-between"><span>HSN ${escapeHtml(g.hsn_code)} (${g.gst_rate}%)</span><b>₹${g.invoice_value.toFixed(2)}</b></div>`).join('');
}

function downloadGstCsv() { window.open(`/api/reports/${currentOwner.id}/gst-csv`, '_blank'); }
function downloadGstPdf() { window.open(`/api/reports/${currentOwner.id}/gst-pdf`, '_blank'); }

function openSettingsModal() {
  document.getElementById('setBizName').value = currentOwner.business_name || '';
  document.getElementById('setGstin').value = currentOwner.gstin || '';
  document.getElementById('setAddress').value = currentOwner.address || '';
  document.getElementById('settingsModal').classList.remove('hidden');
}

async function handleSaveSettings(e) {
  e.preventDefault();
  const res = await fetch(`/api/owners/${currentOwner.id}/settings`, {
    method: 'POST', headers: roleHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({
      business_name: document.getElementById('setBizName').value.trim(),
      gstin: document.getElementById('setGstin').value.trim(),
      address: document.getElementById('setAddress').value.trim(),
      owner_pin: document.getElementById('setOwnerPin').value.trim() || null,
      cashier_pin: document.getElementById('setCashierPin').value.trim() || null
    })
  });
  const data = await parseSafeJson(res);
  if (res.ok) {
    currentOwner = data.owner;
    document.getElementById('sidebarShopName').textContent = currentOwner.business_name;
    document.getElementById('mobileShopName').textContent = currentOwner.business_name;
    closeModal('settingsModal');
    showToast('Shop settings saved', 'success');
  } else {
    showToast(data.detail || 'Could not save settings', 'error');
  }
}
