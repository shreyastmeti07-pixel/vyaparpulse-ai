/* Voice POS (with fuzzy review), Supplier Bill OCR (with fuzzy review), and Multilingual Assistant */

let speechRec = null;
let isRecording = false;
let parsedVoicePayload = null;
let ocrBase64Image = null;
let scannedOcrItems = [];

function openVoiceModal() {
  document.getElementById('voiceModal').classList.remove('hidden');
  document.getElementById('voicePreviewCard').classList.add('hidden');
  parsedVoicePayload = null;
}

function closeVoiceModal() {
  if (speechRec && isRecording) speechRec.stop();
  closeModal('voiceModal');
}

function toggleVoiceMic() {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) return showToast('Voice mic works in Chrome/Edge/Android. You can type your command.', 'warning');
  if (isRecording && speechRec) { speechRec.stop(); return; }
  speechRec = new SR();
  speechRec.lang = currentLang === 'hi' ? 'hi-IN' : 'en-IN';
  speechRec.interimResults = true;
  speechRec.onstart = () => { isRecording = true; document.getElementById('micBtnLabel').textContent = 'Listening...'; };
  speechRec.onresult = (ev) => { document.getElementById('voiceTranscriptInput').value = Array.from(ev.results).map(r => r[0].transcript).join(''); };
  speechRec.onend = () => { isRecording = false; document.getElementById('micBtnLabel').textContent = 'Start Speaking'; };
  speechRec.start();
}

function updateVoiceMatchedItem(idx, newPid) {
  const prod = (dashboardData?.products || []).find(p => p.id === parseInt(newPid, 10));
  if (!prod || !parsedVoicePayload?.items?.[idx]) return;
  parsedVoicePayload.items[idx].product_id = prod.id;
  parsedVoicePayload.items[idx].name = prod.name;
  parsedVoicePayload.items[idx].price = prod.price;
  parsedVoicePayload.items[idx].needs_review = false;
  renderVoicePreviewItems();
}

function renderVoicePreviewItems() {
  const isBill = parsedVoicePayload.action === 'create_bill';
  const prods = dashboardData?.products || [];
  document.getElementById('voiceParsedItemsList').innerHTML = parsedVoicePayload.items.map((it, idx) => `
    <div class="py-1.5 border-b border-slate-100 dark:border-slate-800 last:border-0 space-y-1">
      <div class="flex justify-between items-center gap-2">
        <div>
          <b>${escapeHtml(it.name)}</b>
          ${it.needs_review ? `<span class="ml-1.5 px-2 py-0.5 rounded-full bg-amber-100 text-amber-800 text-[10px] font-bold">Verify match (${it.match_confidence || 0}%)</span>` : ''}
        </div>
        <span class="font-bold text-indigo-600">${isBill ? `${it.qty} × ₹${it.price}` : `+${it.qty}`}</span>
      </div>
      ${it.needs_review ? `
        <select onchange="updateVoiceMatchedItem(${idx}, this.value)" class="w-full px-2 py-1 rounded-lg border border-amber-300 bg-amber-50 dark:bg-slate-950 text-[11px]">
          ${prods.map(p => `<option value="${p.id}" ${p.id === it.product_id ? 'selected' : ''}>${escapeHtml(p.name)}</option>`).join('')}
        </select>` : ''}
    </div>
  `).join('');
}

async function parseVoiceTranscript() {
  const transcript = document.getElementById('voiceTranscriptInput').value.trim();
  if (!transcript) return showToast('Speak or type a command first.', 'warning');
  const btn = document.getElementById('parseVoiceBtn');
  btn.disabled = true; btn.textContent = 'Understanding...';
  try {
    const res = await fetch('/api/voice/parse', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ owner_id: currentOwner.id, transcript, language: currentLang })
    });
    const data = await parseSafeJson(res);
    if (!res.ok) throw new Error(data.detail || 'Could not understand.');
    parsedVoicePayload = data;
    const isBill = data.action === 'create_bill';
    document.getElementById('voiceActionBadge').textContent = isBill ? '🧾 NEW BILL' : '📦 RESTOCK';
    document.getElementById('voiceMetaText').textContent = isBill ? `Customer: ${data.customer_name} • ${data.payment_mode}` : 'Restock Inventory';
    renderVoicePreviewItems();
    document.getElementById('voicePreviewCard').classList.remove('hidden');
  } catch (err) {
    showToast(err.message, 'error');
  } finally {
    btn.disabled = false; btn.textContent = 'Understand Command →';
  }
}

async function executeVoiceAction() {
  if (!parsedVoicePayload) return;
  if (parsedVoicePayload.action === 'create_bill') {
    const res = await fetch('/api/invoices', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        owner_id: currentOwner.id,
        customer_name: parsedVoicePayload.customer_name,
        payment_mode: parsedVoicePayload.payment_mode,
        items: parsedVoicePayload.items.map(i => ({ product_id: i.product_id, qty: i.qty }))
      })
    });
    const data = await parseSafeJson(res);
    if (!res.ok) return showToast(data.detail || 'Billing error', 'error');
    closeVoiceModal(); await loadDashboard(); openReceipt(data.invoice);
  } else {
    for (const item of parsedVoicePayload.items) {
      await fetch(`/api/products/${item.product_id}/restock`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ add_qty: item.qty }) });
    }
    closeVoiceModal(); await loadDashboard(); showToast('Stock updated!', 'success');
  }
}

function openOcrModal() { document.getElementById('ocrModal').classList.remove('hidden'); document.getElementById('ocrResultsBox').classList.add('hidden'); }

function handleOcrFileSelect(e) {
  const f = e.target.files[0]; if (!f) return;
  const r = new FileReader();
  r.onload = (ev) => {
    ocrBase64Image = ev.target.result;
    const img = document.getElementById('ocrImagePreview');
    img.src = ocrBase64Image;
    img.classList.remove('hidden');
    document.getElementById('runOcrBtn').disabled = false;
  };
  r.readAsDataURL(f);
}

function updateOcrItemMatch(idx, newPid) {
  if (!scannedOcrItems[idx]) return;
  scannedOcrItems[idx].product_id = newPid ? parseInt(newPid, 10) : null;
  scannedOcrItems[idx].needs_review = false;
  renderOcrItems();
}

function renderOcrItems() {
  const prods = dashboardData?.products || [];
  document.getElementById('ocrItemsTable').innerHTML = scannedOcrItems.map((it, idx) => `
    <div class="p-3 rounded-xl bg-slate-50 dark:bg-slate-950 border ${it.needs_review ? 'border-amber-300 dark:border-amber-700' : 'border-slate-200 dark:border-slate-800'} space-y-2">
      <div class="flex justify-between items-center">
        <div>
          <b>${escapeHtml(it.name)}</b>
          ${it.needs_review ? `<span class="ml-1.5 px-2 py-0.5 rounded-full bg-amber-100 text-amber-800 text-[10px] font-bold">Please verify</span>` : ''}
          <div class="text-[11px] text-slate-500">₹${it.price} • ${it.gst_rate}% GST • ${it.product_id ? 'Matched in shop' : 'New product'}</div>
        </div>
        <span class="font-bold text-emerald-600">+${it.qty}</span>
      </div>
      ${it.needs_review ? `
        <select onchange="updateOcrItemMatch(${idx}, this.value)" class="w-full px-2.5 py-1.5 rounded-lg border border-amber-300 bg-white dark:bg-slate-900 text-[11px]">
          <option value="">+ Create as New Product (${escapeHtml(it.name)})</option>
          ${prods.map(p => `<option value="${p.id}" ${p.id === it.product_id ? 'selected' : ''}>Match: ${escapeHtml(p.name)}</option>`).join('')}
        </select>` : ''}
    </div>
  `).join('');
}

async function scanInvoiceWithAI() {
  const btn = document.getElementById('runOcrBtn'); btn.disabled = true; btn.textContent = 'Reading bill...';
  try {
    const res = await fetch('/api/ocr/scan-invoice', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ owner_id: currentOwner.id, image_base64: ocrBase64Image }) });
    const data = await parseSafeJson(res);
    if (!res.ok) throw new Error(data.detail || 'Scan failed');
    scannedOcrItems = data.items;
    renderOcrItems();
    document.getElementById('ocrResultsBox').classList.remove('hidden');
  } catch (err) {
    showToast(err.message, 'error');
  } finally {
    btn.disabled = false; btn.textContent = 'Read Items from Bill →';
  }
}

async function applyOcrItemsToInventory() {
  const sid = document.getElementById('ocrSupplierSelect').value;
  const paidVal = document.getElementById('ocrPaidAmountInput').value;
  const res = await fetch('/api/ocr/apply-inventory', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      owner_id: currentOwner.id, items: scannedOcrItems,
      supplier_id: sid ? parseInt(sid, 10) : null,
      bill_no: document.getElementById('ocrBillNoInput').value.trim(),
      paid_amount: paidVal !== '' ? parseFloat(paidVal) : null
    })
  });
  if (res.ok) { closeModal('ocrModal'); await loadDashboard(); showToast('Stock & supplier purchase updated!', 'success'); }
}

function openAICopilotModal() { document.getElementById('aiCopilotModal').classList.remove('hidden'); }
function sendQuickPrompt(t) { document.getElementById('aiPromptInput').value = t; handleAIChat(new Event('submit')); }

async function handleAIChat(e) {
  e.preventDefault();
  const inp = document.getElementById('aiPromptInput'); const msg = inp.value.trim(); if (!msg) return;
  const hist = document.getElementById('aiChatHistory');
  hist.innerHTML += `<div class="p-3 rounded-xl bg-indigo-600 text-white ml-8 font-medium">${escapeHtml(msg)}</div>`;
  inp.value = '';
  const res = await fetch('/api/ai/chat', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ owner_id: currentOwner.id, message: msg, language: currentLang }) });
  const data = await parseSafeJson(res);
  hist.innerHTML += `<div class="p-3 rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 mr-4">${escapeHtml(data.reply || '').replace(/\n/g, '<br>')}</div>`;
  hist.scrollTop = hist.scrollHeight;
}
