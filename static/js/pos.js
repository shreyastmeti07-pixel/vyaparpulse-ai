/* Dashboard rendering, inventory management, barcode scanner, POS cart, and GST receipts */

let barcodeStream = null;
let barcodeScanTimer = null;

async function loadDashboard() {
  if (!currentOwner) return;
  const skel = document.getElementById('dashboardSkeleton');
  if (!dashboardData) skel.classList.remove('hidden');
  try {
    const res = await fetch(`/api/dashboard/${currentOwner.id}`);
    dashboardData = await parseSafeJson(res);
    if (!res.ok) throw new Error(dashboardData.detail || 'Could not load shop data.');
    currentOwner = dashboardData.owner;
    localStorage.setItem(`vp_cache_${currentOwner.id}`, JSON.stringify(dashboardData));
    renderDashboardUI();
    await loadKhata(true);
    await loadSuppliers(true);
  } catch (err) {
    const cached = localStorage.getItem(`vp_cache_${currentOwner.id}`);
    if (cached) {
      dashboardData = JSON.parse(cached);
      renderDashboardUI();
      showToast('Offline mode: showing saved shop catalog', 'warning');
    } else {
      showToast(err.message, 'error');
    }
  } finally {
    skel.classList.add('hidden');
  }
}

function renderChart(products) {
  const ctx = document.getElementById('lstmChart').getContext('2d');
  if (lstmChartInstance) lstmChartInstance.destroy();
  const isDark = document.documentElement.classList.contains('dark');
  const textColor = isDark ? '#cbd5e1' : '#475569';
  const gridColor = isDark ? 'rgba(148,163,184,0.12)' : 'rgba(148,163,184,0.2)';
  lstmChartInstance = new Chart(ctx, {
    type: 'bar',
    data: {
      labels: products.map(p => p.name.split(' ').slice(0, 2).join(' ')),
      datasets: [
        { label: 'Current Stock', data: products.map(p => p.stock_qty), backgroundColor: '#4f46e5', borderRadius: 6 },
        { label: "Tomorrow's Expected Demand", data: products.map(p => p.predicted_tomorrow), backgroundColor: '#10b981', borderRadius: 6 }
      ]
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      plugins: { legend: { position: 'bottom', labels: { color: textColor, font: { size: 11, weight: 'bold' } } } },
      scales: { x: { ticks: { color: textColor }, grid: { display: false } }, y: { beginAtZero: true, ticks: { color: textColor }, grid: { color: gridColor } } }
    }
  });
}

function expiryBadgeHtml(p) {
  if (p.expiry_status === 'expired') return `<span class="px-2 py-0.5 rounded-full bg-rose-100 dark:bg-rose-950 text-rose-700 dark:text-rose-300 text-[10px] font-bold">Expired</span>`;
  if (p.expiry_status === 'expiring_soon') return `<span class="px-2 py-0.5 rounded-full bg-amber-100 dark:bg-amber-950 text-amber-800 dark:text-amber-300 text-[10px] font-bold">Expires in ${p.days_to_expiry}d</span>`;
  if (p.expiry_date) return `<span class="text-[11px] text-slate-500">${escapeHtml(p.expiry_date)}</span>`;
  return `<span class="text-[11px] text-slate-400">—</span>`;
}

function renderDashboardUI() {
  const { kpis, products, invoices } = dashboardData;
  const hasProducts = products.length > 0;
  const hasInvoices = invoices.length > 0;

  document.getElementById('kpiRevenue').textContent = hasInvoices ? `₹${kpis.total_revenue.toLocaleString('en-IN')}` : 'No sales yet';
  document.getElementById('kpiRevenueSub').textContent = hasInvoices ? 'All bills recorded' : 'Create your first bill';
  document.getElementById('kpiInvoices').textContent = hasInvoices ? kpis.invoice_count : '—';
  document.getElementById('kpiGstTotal').textContent = hasInvoices ? `₹${kpis.total_gst_collected.toLocaleString('en-IN')} CGST+SGST` : 'CGST & SGST auto-split';
  document.getElementById('kpiInventoryVal').textContent = hasProducts ? `₹${kpis.inventory_value.toLocaleString('en-IN')}` : '—';
  document.getElementById('kpiSkuCount').textContent = hasProducts ? `${kpis.total_skus} products in shop` : 'Add your first product';
  document.getElementById('kpiWarnings').textContent = hasProducts ? kpis.stockout_warnings : '—';
  document.getElementById('kpiExpirySub').textContent = kpis.expiring_soon_count > 0 ? `${kpis.expiring_soon_count} expiring soon` : 'Needs restock soon';
  document.getElementById('kpiKhataReceivable').textContent = `₹${(kpis.khata_receivable || 0).toLocaleString('en-IN')}`;
  document.getElementById('kpiSupplierPayable').textContent = `₹${(kpis.supplier_payable || 0).toLocaleString('en-IN')}`;

  document.getElementById('emptyShopBanner').classList.toggle('hidden', hasProducts);
  document.getElementById('overviewMainGrid').classList.toggle('hidden', !hasProducts);

  const alertItems = products.filter(p => p.status !== 'Healthy' || p.expiry_status === 'expired' || p.expiry_status === 'expiring_soon');
  const restockDiv = document.getElementById('priorityRestockList');
  if (!hasProducts) {
    restockDiv.innerHTML = '';
  } else if (!alertItems.length) {
    restockDiv.innerHTML = `<div class="p-4 rounded-2xl bg-emerald-50 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-800 text-xs font-semibold text-emerald-800 dark:text-emerald-300">✓ All products are well-stocked and within expiry.</div>`;
  } else {
    restockDiv.innerHTML = alertItems.map(p => `
      <div class="p-3 rounded-xl border bg-amber-50/70 dark:bg-amber-950/30 border-amber-200 dark:border-amber-800 flex items-center justify-between gap-2">
        <div class="min-w-0">
          <div class="text-xs font-bold text-slate-900 dark:text-white truncate">${escapeHtml(p.name)}</div>
          <div class="text-[11px] text-slate-600 dark:text-slate-300 mt-0.5">
            <b>${p.stock_qty} ${escapeHtml(p.unit)}</b> left • Runs out in ~${p.days_until_stockout} days ${p.expiry_status === 'expiring_soon' ? `• Expires in ${p.days_to_expiry}d` : ''}
          </div>
        </div>
        <button type="button" onclick="quickRestock(${p.id}, 10)" class="touch-target px-3 py-1.5 rounded-xl bg-indigo-600 text-white text-xs font-bold shrink-0">+10 Stock</button>
      </div>
    `).join('');
  }

  if (hasProducts) renderChart(products);

  const emptyBillsHtml = `<div class="p-6 text-center rounded-2xl bg-slate-50 dark:bg-slate-950 border border-dashed border-slate-300 dark:border-slate-700"><p class="text-xs text-slate-500">No bills created yet.</p><button type="button" onclick="showSection('pos')" class="touch-target mt-3 px-4 py-2 rounded-xl bg-indigo-600 text-white text-xs font-bold">+ Create your first GST bill</button></div>`;
  document.getElementById('recentInvoicesBody').innerHTML = invoices.slice(0, 5).map(inv => `
    <tr>
      <td class="py-3 px-3 font-bold text-indigo-600 dark:text-indigo-400">${escapeHtml(inv.invoice_no)}</td>
      <td class="py-3 px-3">${escapeHtml(inv.customer_name)}</td>
      <td class="py-3 px-3 text-slate-600 dark:text-slate-300">${escapeHtml(inv.items_summary)}</td>
      <td class="py-3 px-3">₹${(inv.cgst + inv.sgst).toFixed(2)}</td>
      <td class="py-3 px-3 text-right font-extrabold">₹${inv.grand_total.toFixed(2)}</td>
    </tr>
  `).join('') || `<tr><td colspan="5" class="py-6 text-center text-slate-400">No bills created yet.</td></tr>`;

  document.getElementById('recentInvoicesCards').innerHTML = invoices.slice(0, 5).map(inv => `
    <div class="p-3.5 rounded-2xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950 space-y-1 text-xs">
      <div class="flex justify-between"><span class="font-bold text-indigo-600">${escapeHtml(inv.invoice_no)}</span><span class="font-extrabold">₹${inv.grand_total.toFixed(2)}</span></div>
      <div class="text-slate-600 dark:text-slate-300">${escapeHtml(inv.customer_name)} • ${escapeHtml(inv.payment_mode)}</div>
      <div class="text-[11px] text-slate-500 truncate">${escapeHtml(inv.items_summary)}</div>
    </div>
  `).join('') || emptyBillsHtml;

  document.getElementById('fullLedgerBody').innerHTML = invoices.map(inv => `
    <tr>
      <td class="py-3 px-3 font-bold text-indigo-600 dark:text-indigo-400">${escapeHtml(inv.invoice_no)}</td>
      <td class="py-3 px-3 text-slate-500">${escapeHtml(inv.created_at)}</td>
      <td class="py-3 px-3">${escapeHtml(inv.customer_name)} (${escapeHtml(inv.payment_mode)})</td>
      <td class="py-3 px-3">${escapeHtml(inv.items_summary)}</td>
      <td class="py-3 px-3">₹${inv.subtotal.toFixed(2)}</td>
      <td class="py-3 px-3">₹${(inv.cgst + inv.sgst).toFixed(2)}</td>
      <td class="py-3 px-3 font-extrabold">₹${inv.grand_total.toFixed(2)}</td>
      <td class="py-3 px-3 text-right"><button type="button" onclick='openReceipt(${JSON.stringify(inv)})' class="touch-target px-3 py-1.5 rounded-lg bg-slate-100 dark:bg-slate-800 font-bold">View</button></td>
    </tr>
  `).join('') || `<tr><td colspan="8" class="py-8 text-center text-slate-400">No bills recorded yet.</td></tr>`;

  document.getElementById('fullLedgerCards').innerHTML = invoices.map(inv => `
    <div class="p-4 rounded-2xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950 space-y-2 text-xs">
      <div class="flex justify-between"><div><div class="font-bold text-indigo-600">${escapeHtml(inv.invoice_no)}</div><div class="text-[11px] text-slate-500">${escapeHtml(inv.created_at)}</div></div><div class="text-right font-extrabold">₹${inv.grand_total.toFixed(2)}</div></div>
      <div>${escapeHtml(inv.customer_name)} • ${escapeHtml(inv.payment_mode)}</div>
      <div class="text-[11px] text-slate-500">${escapeHtml(inv.items_summary)}</div>
      <button type="button" onclick='openReceipt(${JSON.stringify(inv)})' class="touch-target w-full py-2 rounded-xl bg-indigo-600 text-white font-bold">View / Share Receipt</button>
    </div>
  `).join('') || emptyBillsHtml;

  document.getElementById('inventoryMatrixBody').innerHTML = products.map(p => {
    const confColor = p.confidence_label === 'High' ? 'text-emerald-600 dark:text-emerald-400' : (p.confidence_label === 'Medium' ? 'text-indigo-600 dark:text-indigo-400' : 'text-amber-600 dark:text-amber-400');
    return `
    <tr>
      <td class="py-3 px-3"><div class="font-bold">${escapeHtml(p.name)}</div><div class="text-[11px] text-slate-500">${escapeHtml(p.category)} ${p.hsn_code ? `• HSN ${escapeHtml(p.hsn_code)}` : ''}</div></td>
      <td class="py-3 px-3 font-semibold">₹${p.price} <span class="text-slate-400">(${p.gst_rate}%)</span></td>
      <td class="py-3 px-3 font-extrabold ${p.status !== 'Healthy' ? 'text-rose-600' : ''}">${p.stock_qty} ${escapeHtml(p.unit)}</td>
      <td class="py-3 px-3"><div>${escapeHtml(p.batch_no || '—')}</div><div>${expiryBadgeHtml(p)}</div></td>
      <td class="py-3 px-3">
        <div class="font-bold text-indigo-600 dark:text-indigo-400">${p.predicted_tomorrow} ${escapeHtml(p.unit)}</div>
        <div class="text-[10px] ${confColor} font-semibold">${escapeHtml(p.confidence_label || 'Medium')} (${p.confidence_pct}%) • ${escapeHtml(p.forecast_method || 'Trend')}</div>
      </td>
      <td class="py-3 px-3"><span class="px-2 py-0.5 rounded-full text-[11px] font-bold ${p.days_until_stockout <= 2 ? 'bg-rose-100 text-rose-700' : 'bg-emerald-100 text-emerald-700'}">~${p.days_until_stockout} days</span></td>
      <td class="py-3 px-3 text-right space-x-1">
        <button type="button" onclick="quickRestock(${p.id}, 10)" class="touch-target px-3 py-1.5 rounded-xl bg-indigo-600 text-white font-bold">+10</button>
        <button type="button" onclick="deleteProduct(${p.id})" class="owner-only ${activeRole !== 'owner' ? 'hidden' : ''} touch-target px-2.5 py-1.5 rounded-xl text-rose-600 hover:bg-rose-50 dark:hover:bg-rose-950 font-bold">✕</button>
      </td>
    </tr>`;
  }).join('') || `<tr><td colspan="7" class="py-8 text-center text-slate-400">No products added yet.</td></tr>`;

  document.getElementById('inventoryCards').innerHTML = products.map(p => `
    <div class="p-4 rounded-2xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950 space-y-2 text-xs">
      <div class="flex justify-between items-start gap-2">
        <div><div class="font-bold text-sm">${escapeHtml(p.name)}</div><div class="text-[11px] text-slate-500">₹${p.price} • ${p.gst_rate}% GST ${p.hsn_code ? `• HSN ${escapeHtml(p.hsn_code)}` : ''}</div></div>
        ${expiryBadgeHtml(p)}
      </div>
      <div class="grid grid-cols-2 gap-2 text-[11px] bg-white dark:bg-slate-900 p-2.5 rounded-xl border border-slate-200 dark:border-slate-800">
        <div>In stock: <b>${p.stock_qty} ${escapeHtml(p.unit)}</b></div>
        <div>Tomorrow: <b class="text-indigo-600">${p.predicted_tomorrow} ${escapeHtml(p.unit)}</b> <span class="text-[10px] text-slate-400">(${escapeHtml(p.confidence_label || '')})</span></div>
      </div>
      <div class="text-[10px] text-slate-500">${escapeHtml(p.forecast_method || '')}</div>
      <div class="flex justify-between items-center">
        <span class="text-[11px] font-semibold">Runs out in ~${p.days_until_stockout} days</span>
        <button type="button" onclick="quickRestock(${p.id}, 10)" class="touch-target px-3.5 py-1.5 rounded-xl bg-indigo-600 text-white font-bold">+10 Restock</button>
      </div>
    </div>
  `).join('');

  renderPosCatalog();
  renderCart();
}

async function deleteProduct(id) {
  if (!confirm('Delete this product?')) return;
  try {
    const res = await fetch(`/api/products/${id}`, { method: 'DELETE', headers: roleHeaders() });
    if (!res.ok) throw new Error('Delete failed');
    await loadDashboard();
    showToast('Product deleted', 'success');
  } catch (err) {
    showToast(err.message, 'error');
  }
}

async function openBarcodeModal() {
  document.getElementById('barcodeModal').classList.remove('hidden');
  const status = document.getElementById('barcodeCamStatus');
  const video = document.getElementById('barcodeVideo');
  try {
    if (navigator.mediaDevices?.getUserMedia) {
      barcodeStream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' } });
      video.srcObject = barcodeStream;
      if ('BarcodeDetector' in window) {
        status.textContent = 'Point camera at barcode...';
        const detector = new BarcodeDetector({ formats: ['ean_13', 'ean_8', 'upc_a', 'code_128', 'qr_code'] });
        barcodeScanTimer = setInterval(async () => {
          try {
            const codes = await detector.detect(video);
            if (codes.length) {
              const val = codes[0].rawValue;
              closeBarcodeModal();
              addProductByBarcode(val);
            }
          } catch {}
        }, 400);
      } else {
        status.textContent = 'Auto-scan unsupported in this browser — type barcode below.';
      }
    } else {
      status.textContent = 'Camera unavailable — enter barcode manually below.';
    }
  } catch {
    status.textContent = 'Camera permission denied — enter barcode manually below.';
  }
}

function closeBarcodeModal() {
  if (barcodeScanTimer) { clearInterval(barcodeScanTimer); barcodeScanTimer = null; }
  if (barcodeStream) { barcodeStream.getTracks().forEach(t => t.stop()); barcodeStream = null; }
  closeModal('barcodeModal');
}

function handleManualBarcodeSubmit(e) {
  e.preventDefault();
  const code = document.getElementById('manualBarcodeInput').value.trim();
  if (!code) return;
  document.getElementById('manualBarcodeInput').value = '';
  closeBarcodeModal();
  addProductByBarcode(code);
}

function addProductByBarcode(code) {
  const match = (dashboardData?.products || []).find(p => p.barcode === code || String(p.id) === code);
  if (!match) return showToast(`No product found for barcode ${code}`, 'warning');
  addToCart(match.id);
  showToast(`Added ${match.name}`, 'success');
}

function handlePosSearchKey(e) {
  if (e.key === 'Enter') {
    const val = e.target.value.trim();
    const exact = (dashboardData?.products || []).find(p => p.barcode === val);
    if (exact) {
      e.preventDefault();
      addToCart(exact.id);
      e.target.value = '';
      renderPosCatalog();
      showToast(`Added ${exact.name}`, 'success');
    }
  }
}

function toggleKhataPicker() {
  const isUdhaar = document.getElementById('billPaymentMode').value === 'Udhaar';
  document.getElementById('posKhataCustomerWrap').classList.toggle('hidden', !isUdhaar);
}

function syncKhataCustomerFields() {
  const cid = parseInt(document.getElementById('billKhataCustomerId').value, 10);
  const cust = (khataData?.customers || []).find(c => c.id === cid);
  if (cust) {
    document.getElementById('billCustomerName').value = cust.name;
    document.getElementById('billCustomerMobile').value = cust.mobile || '';
  }
}

function renderPosCatalog() {
  if (!dashboardData) return;
  const q = (document.getElementById('posSearch').value || '').toLowerCase();
  const filtered = dashboardData.products.filter(p => p.name.toLowerCase().includes(q) || p.category.toLowerCase().includes(q) || (p.barcode || '').includes(q));
  const grid = document.getElementById('posProductGrid');
  if (!dashboardData.products.length) {
    grid.innerHTML = `<div class="sm:col-span-2 p-8 text-center rounded-2xl border border-dashed"><p class="text-xs text-slate-500">Add products before billing.</p><button type="button" onclick="openAddProductModal()" class="touch-target mt-3 px-4 py-2 rounded-xl bg-indigo-600 text-white text-xs font-bold">+ Add your first product</button></div>`;
    return;
  }
  grid.innerHTML = filtered.map(p => `
    <button type="button" onclick="addToCart(${p.id})" ${p.stock_qty <= 0 ? 'disabled' : ''}
      class="touch-target text-left p-4 rounded-2xl border border-slate-200 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-950 hover:border-indigo-500 transition disabled:opacity-40">
      <div class="flex justify-between items-start gap-2"><div class="font-bold text-xs">${escapeHtml(p.name)}</div><span class="px-2 py-0.5 rounded-md bg-slate-200/70 dark:bg-slate-800 text-[10px] font-bold">${p.gst_rate}% GST</span></div>
      <div class="mt-2 flex justify-between text-xs"><span class="font-extrabold text-indigo-600">₹${p.price}</span><span class="text-[11px] text-slate-500">${p.stock_qty} ${escapeHtml(p.unit)} left</span></div>
    </button>
  `).join('') || `<div class="sm:col-span-2 p-6 text-center text-xs text-slate-400">No items match "${escapeHtml(q)}".</div>`;
}

function addToCart(pid) {
  const prod = dashboardData.products.find(p => p.id === pid); if (!prod) return;
  const ex = posCart.find(c => c.product_id === pid);
  if (ex) { if (ex.qty >= prod.stock_qty) return showToast('Max stock reached', 'warning'); ex.qty += 1; }
  else posCart.push({ product_id: prod.id, name: prod.name, price: prod.price, gst_rate: prod.gst_rate, qty: 1 });
  renderCart();
}

function updateCartQty(pid, d) {
  const i = posCart.findIndex(c => c.product_id === pid); if (i === -1) return;
  posCart[i].qty += d;
  if (posCart[i].qty <= 0) posCart.splice(i, 1);
  renderCart();
}

function renderCart() {
  const list = document.getElementById('cartItemsList');
  if (!posCart.length) {
    list.innerHTML = `<div class="text-xs text-slate-400 text-center py-6">Tap any item on the left to start billing.</div>`;
    ['cartSubtotal', 'cartCgst', 'cartSgst', 'cartGrandTotal'].forEach(id => document.getElementById(id).textContent = '₹0.00');
    return;
  }
  let sub = 0, gst = 0;
  list.innerHTML = posCart.map(it => {
    const b = it.price * it.qty; sub += b; gst += b * (it.gst_rate / 100);
    return `<div class="flex justify-between items-center text-xs bg-slate-50 dark:bg-slate-950 p-2.5 rounded-xl border border-slate-200 dark:border-slate-800"><div><b>${escapeHtml(it.name)}</b><div class="text-[11px] text-slate-500">₹${it.price} × ${it.qty}</div></div><div class="flex items-center gap-1.5"><button type="button" onclick="updateCartQty(${it.product_id},-1)" class="w-8 h-8 rounded-lg border font-bold">−</button><span class="w-5 text-center font-bold">${it.qty}</span><button type="button" onclick="updateCartQty(${it.product_id},1)" class="w-8 h-8 rounded-lg border font-bold">+</button></div></div>`;
  }).join('');
  document.getElementById('cartSubtotal').textContent = `₹${sub.toFixed(2)}`;
  document.getElementById('cartCgst').textContent = `₹${(gst / 2).toFixed(2)}`;
  document.getElementById('cartSgst').textContent = `₹${(gst / 2).toFixed(2)}`;
  document.getElementById('cartGrandTotal').textContent = `₹${(sub + gst).toFixed(2)}`;
}

async function submitGstInvoice() {
  if (!posCart.length) return showToast('Add items first.', 'warning');
  const cidVal = document.getElementById('billKhataCustomerId').value;
  const payload = {
    owner_id: currentOwner.id,
    customer_id: cidVal ? parseInt(cidVal, 10) : null,
    customer_name: document.getElementById('billCustomerName').value.trim() || 'Walk-in Customer',
    customer_mobile: document.getElementById('billCustomerMobile').value.trim(),
    payment_mode: document.getElementById('billPaymentMode').value,
    items: posCart.map(c => ({ product_id: c.product_id, qty: c.qty }))
  };

  const saveOfflineBill = () => {
    const q = getOfflineQueue();
    let sub = 0, gst = 0;
    const summary = posCart.map(it => {
      const b = it.price * it.qty; sub += b; gst += b * (it.gst_rate / 100);
      const prod = dashboardData.products.find(p => p.id === it.product_id);
      if (prod) prod.stock_qty = Math.max(0, prod.stock_qty - it.qty);
      return `${it.name} × ${it.qty}`;
    }).join(', ');
    const offlineInv = {
      id: null, invoice_no: `OFFLINE-${Date.now().toString().slice(-5)}`,
      customer_name: payload.customer_name, customer_mobile: payload.customer_mobile,
      payment_mode: payload.payment_mode, subtotal: sub, cgst: gst / 2, sgst: gst / 2,
      grand_total: sub + gst, items_summary: summary, created_at: new Date().toLocaleString()
    };
    q.push({ payload, created_at: Date.now() });
    saveOfflineQueue(q);
    posCart = [];
    renderDashboardUI();
    openReceipt(offlineInv);
    showToast('Saved offline — will sync when online!', 'warning');
  };

  if (!navigator.onLine) return saveOfflineBill();

  try {
    const res = await fetch('/api/invoices', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
    const data = await parseSafeJson(res);
    if (!res.ok) throw new Error(data.detail || 'Billing error');
    posCart = [];
    document.getElementById('billCustomerName').value = '';
    document.getElementById('billCustomerMobile').value = '';
    await loadDashboard();
    openReceipt(data.invoice);
    showToast(`Bill ${data.invoice.invoice_no} saved!`, 'success');
  } catch (err) {
    if (!navigator.onLine || err.name === 'TypeError') saveOfflineBill();
    else showToast(err.message, 'error');
  }
}

function openReceipt(inv) {
  activeReceipt = inv;
  document.getElementById('recShopName').textContent = currentOwner.business_name;
  const gstEl = document.getElementById('recShopGstin');
  if (currentOwner.gstin) { gstEl.textContent = `GSTIN: ${currentOwner.gstin}`; gstEl.classList.remove('hidden'); }
  else gstEl.classList.add('hidden');
  const addrEl = document.getElementById('recShopAddr');
  if (currentOwner.address) { addrEl.textContent = currentOwner.address; addrEl.classList.remove('hidden'); }
  else addrEl.classList.add('hidden');
  document.getElementById('recInvoiceNo').textContent = inv.invoice_no;
  document.getElementById('recDate').textContent = inv.created_at;
  document.getElementById('recCustomer').textContent = `Customer: ${inv.customer_name}`;
  document.getElementById('recMode').textContent = `Mode: ${inv.payment_mode}`;
  if (inv.items && inv.items.length) {
    document.getElementById('recItems').innerHTML = inv.items.map(it => `<div class="flex justify-between"><span>${escapeHtml(it.name)} × ${it.qty} ${it.hsn_code ? `<small class="text-slate-400">[HSN ${escapeHtml(it.hsn_code)}]</small>` : ''}</span><span>₹${(it.taxable + it.gst).toFixed(2)}</span></div>`).join('');
  } else {
    document.getElementById('recItems').textContent = inv.items_summary;
  }
  document.getElementById('recSubtotal').textContent = `₹${inv.subtotal.toFixed(2)}`;
  document.getElementById('recCgst').textContent = `₹${inv.cgst.toFixed(2)}`;
  document.getElementById('recSgst').textContent = `₹${inv.sgst.toFixed(2)}`;
  document.getElementById('recTotal').textContent = `₹${inv.grand_total.toFixed(2)}`;
  document.getElementById('receiptModal').classList.remove('hidden');
}

function shareReceiptWhatsApp() {
  if (!activeReceipt) return;
  const gstLine = currentOwner.gstin ? `\nGSTIN: ${currentOwner.gstin}` : '';
  const text = `*${currentOwner.business_name}*${gstLine}\nBill: ${activeReceipt.invoice_no} (${activeReceipt.created_at})\nCustomer: ${activeReceipt.customer_name}\nItems: ${activeReceipt.items_summary}\nSubtotal: ₹${activeReceipt.subtotal.toFixed(2)}\nCGST+SGST: ₹${(activeReceipt.cgst + activeReceipt.sgst).toFixed(2)}\n*Grand Total: ₹${activeReceipt.grand_total.toFixed(2)}*\nMode: ${activeReceipt.payment_mode}\nThank you!`;
  const mob = (activeReceipt.customer_mobile || '').replace(/\D/g, '');
  const url = mob.length === 10 ? `https://wa.me/91${mob}?text=${encodeURIComponent(text)}` : `https://wa.me/?text=${encodeURIComponent(text)}`;
  window.open(url, '_blank');
}

function downloadReceiptPdf() {
  if (!activeReceipt || !activeReceipt.id) return window.print();
  window.open(`/api/invoices/${activeReceipt.id}/pdf`, '_blank');
}

async function quickRestock(pid, addQty) {
  await fetch(`/api/products/${pid}/restock`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ add_qty: addQty }) });
  await loadDashboard();
  showToast(`Added +${addQty} stock`, 'success');
}

function openAddProductModal() { document.getElementById('addProductModal').classList.remove('hidden'); }

async function handleAddProduct(e) {
  e.preventDefault();
  const price = parseFloat(document.getElementById('newProdPrice').value);
  const costVal = document.getElementById('newProdCost').value;
  const res = await fetch('/api/products', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      owner_id: currentOwner.id, name: document.getElementById('newProdName').value.trim(),
      category: document.getElementById('newProdCategory').value.trim(), unit: document.getElementById('newProdUnit').value.trim(),
      price, cost_price: costVal ? parseFloat(costVal) : 0,
      gst_rate: parseFloat(document.getElementById('newProdGst').value),
      hsn_code: document.getElementById('newProdHsn').value.trim(),
      barcode: document.getElementById('newProdBarcode').value.trim(),
      batch_no: document.getElementById('newProdBatch').value.trim(),
      expiry_date: document.getElementById('newProdExpiry').value,
      stock_qty: parseInt(document.getElementById('newProdStock').value, 10), reorder_level: 10
    })
  });
  const data = await parseSafeJson(res);
  if (res.ok) { closeModal('addProductModal'); e.target.reset(); await loadDashboard(); showToast('Product added!', 'success'); }
  else showToast(data.detail || 'Could not add product', 'error');
}
