let pendingEvidenceUpload = null;
let evidenceTransactionId = null;
let evidenceItems = [];
let evidenceBusy = false;
let evidencePreviewUrl = null;
const evidenceUploadIds = new WeakMap();
const evidenceTypes = {jpg: 'image/jpeg', jpeg: 'image/jpeg', png: 'image/png', webp: 'image/webp', pdf: 'application/pdf'};

function selectedEvidenceFiles(inputId) {
    const files = Array.from(document.getElementById(inputId).files || []);
    if (files.length > 10) throw new Error('증빙은 거래당 최대 10개까지 선택할 수 있습니다.');
    for (const file of files) {
        const suffix = file.name.split('.').pop().toLowerCase();
        if (!evidenceTypes[suffix] || file.type && file.type !== evidenceTypes[suffix]) throw new Error('JPG·PNG·WebP·PDF 파일만 선택해 주세요.');
        if (!file.size || file.size > 10 * 1024 * 1024) throw new Error('빈 파일은 첨부할 수 없으며 파일당 최대 10MB입니다.');
    }
    return files;
}
function renderSelectedEvidence() {
    const target = document.getElementById('ledgerEvidenceSelection');
    try {
        const files = selectedEvidenceFiles('ledgerEvidenceInput');
        target.textContent = files.map(file => `${file.name} (${Math.ceil(file.size / 1024).toLocaleString('ko-KR')}KB)`).join(' · ');
    } catch (error) { target.textContent = error.message; }
}
function clearEvidencePreview() {
    const image = document.getElementById('evidenceImagePreview'); image.removeAttribute('src'); image.classList.add('hidden');
    if (evidencePreviewUrl) URL.revokeObjectURL(evidencePreviewUrl);
    evidencePreviewUrl = null;
}
function resetLedgerEvidence() {
    pendingEvidenceUpload = null; evidenceTransactionId = null; evidenceItems = [];
    document.getElementById('ledgerEvidenceInput').value = '';
    document.getElementById('existingEvidenceInput').value = '';
    document.getElementById('ledgerEvidenceSelection').replaceChildren();
    document.getElementById('ledgerEvidenceRetry').classList.add('hidden');
    document.getElementById('evidenceFileList').replaceChildren();
    document.getElementById('evidenceStatus').textContent = '';
    clearEvidencePreview();
    resetReceiptAI();
    const dialog = document.getElementById('ledgerEvidenceDialog'); if (dialog.open) dialog.close();
}
async function evidenceRequest(path, options = {}) {
    const token = memberToken;
    const response = await authFetch(`${API_BASE}${path}`, options);
    if (token !== memberToken) throw new Error('로그인 상태가 변경되었습니다. 다시 확인해 주세요.');
    if (response.status === 204) return null;
    const data = await response.json();
    if (token !== memberToken) throw new Error('로그인 상태가 변경되었습니다. 다시 확인해 주세요.');
    if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : '증빙 요청을 처리하지 못했습니다.');
    return data;
}
async function sendEvidenceFiles(transactionId, files) {
    const token = memberToken; const failed = [];
    for (const file of files) {
        if (token !== memberToken) throw new Error('로그인 상태가 변경되었습니다.');
        if (!evidenceUploadIds.has(file)) evidenceUploadIds.set(file, crypto.randomUUID());
        try {
            await evidenceRequest(`/ledger/${encodeURIComponent(transactionId)}/attachments`, {
                method: 'POST', headers: {'Content-Type': evidenceTypes[file.name.split('.').pop().toLowerCase()],
                    'X-File-Name': encodeURIComponent(file.name), 'X-Upload-ID': evidenceUploadIds.get(file)}, body: file
            });
        } catch (error) {
            if (token !== memberToken) throw error;
            failed.push({file, error: error.message});
        }
    }
    return failed;
}
function showPendingEvidence(transactionId, failed) {
    pendingEvidenceUpload = failed.length ? {transactionId, failed} : null;
    document.getElementById('ledgerEvidenceRetry').classList.toggle('hidden', !failed.length);
    document.getElementById('ledgerEvidenceRetryText').textContent = failed.length ? `장부 #${transactionId}는 저장되었습니다. 미완료 증빙 ${failed.length}개: ${failed.map(item => `${item.file.name} (${item.error})`).join(' · ')}. 파일만 재시도하세요.` : '';
}
async function uploadNewLedgerEvidence(transactionId, files) {
    showPendingEvidence(transactionId, files.map(file => ({file, error: '업로드 대기'})));
    evidenceBusy = true;
    let failed;
    try { failed = await sendEvidenceFiles(transactionId, files); }
    finally { evidenceBusy = false; }
    showPendingEvidence(transactionId, failed);
    showToast(failed.length ? '장부는 저장되었지만 일부 증빙은 미완료입니다. 파일만 재시도해 주세요.' : '장부와 증빙을 저장했습니다.', failed.length ? 'error' : 'success');
}
async function retryLedgerEvidence() {
    if (!pendingEvidenceUpload || evidenceBusy) return;
    evidenceBusy = true;
    try {
        const pending = pendingEvidenceUpload;
        await uploadNewLedgerEvidence(pending.transactionId, pending.failed.map(item => item.file));
    } catch (error) { showToast(error.message, 'error'); }
    finally { evidenceBusy = false; }
}
function dismissPendingEvidence() {
    pendingEvidenceUpload = null;
    document.getElementById('ledgerEvidenceRetry').classList.add('hidden');
    showToast('기존 거래의 증빙 관리에서 나중에 첨부할 수 있습니다.', 'info');
}
function openPendingEvidence() { if (pendingEvidenceUpload) openLedgerEvidence(pendingEvidenceUpload.transactionId); }
function addLedgerEvidenceButtons(items) {
    const cells = document.querySelectorAll('#ledgerTableBody .evidence-cell');
    items.forEach((item, index) => {
        if (!cells[index]) return;
        const button = document.createElement('button'); button.type = 'button';
        button.className = 'border rounded-lg px-2 py-1 text-xs'; button.textContent = '증빙 관리';
        button.setAttribute('aria-label', `${item.tx_date} ${item.vendor_name || '거래'} 증빙 관리`);
        button.onclick = () => openLedgerEvidence(item.id); cells[index].append(button);
    });
}
async function openLedgerEvidence(transactionId) {
    if (!memberToken) { showToast('로그인이 필요합니다.', 'info'); return; }
    if (evidenceBusy) return;
    evidenceTransactionId = String(transactionId); evidenceItems = [];
    clearEvidencePreview();
    document.getElementById('existingEvidenceInput').value = '';
    document.getElementById('ledgerEvidenceTitle').textContent = `거래 #${transactionId} 증빙 관리`;
    const dialog = document.getElementById('ledgerEvidenceDialog');
    if (!dialog.open) dialog.showModal();
    await loadEvidenceFiles();
}
function closeLedgerEvidence() { document.getElementById('ledgerEvidenceDialog').close(); clearEvidencePreview(); }
async function loadEvidenceFiles() {
    const transactionId = evidenceTransactionId;
    const target = document.getElementById('evidenceFileList'); const status = document.getElementById('evidenceStatus');
    target.replaceChildren(); status.textContent = '증빙 목록을 불러오는 중입니다…';
    try {
        const result = await evidenceRequest(`/ledger/${encodeURIComponent(transactionId)}/attachments`);
        if (transactionId !== evidenceTransactionId) return;
        evidenceItems = result.items || [];
        status.textContent = `${evidenceItems.length} / 10개 · 처리 중·삭제 중인 파일도 포함됩니다.`;
        if (!evidenceItems.length) target.textContent = '등록된 증빙이 없습니다.';
        for (const item of evidenceItems) {
            const row = document.createElement('div'); row.className = 'border rounded-lg p-3 space-y-2 text-sm';
            const label = document.createElement('p'); label.className = 'break-all';
            label.textContent = `${item.original_name} · ${Math.ceil(item.size_bytes / 1024).toLocaleString('ko-KR')}KB · ${{ready: '저장 완료', pending: '처리 미완료', deleting: '삭제 미완료'}[item.status] || item.status}`;
            const actions = document.createElement('div'); actions.className = 'flex flex-wrap gap-2';
            const action = (name, callback) => { const button = document.createElement('button'); button.type = 'button'; button.className = 'border rounded px-3 py-1 text-xs'; button.textContent = name; button.onclick = callback; actions.append(button); };
            if (item.status === 'ready') {
                if (item.content_type.startsWith('image/')) action('사진 미리보기', () => readEvidenceFile(item, true));
                action(item.content_type === 'application/pdf' ? 'PDF 다운로드' : '원본 다운로드', () => readEvidenceFile(item, false));
            }
            action(item.status === 'ready' ? '삭제' : '미완료 파일 정리', () => removeEvidenceFile(item));
            row.append(label, actions); target.append(row);
        }
    } catch (error) { status.textContent = error.message; }
}
async function addLedgerEvidence(event) {
    event.preventDefault();
    if (evidenceBusy) return;
    let files;
    try {
        files = selectedEvidenceFiles('existingEvidenceInput');
        if (files.length + evidenceItems.length > 10) throw new Error('이 거래에 남은 첨부 개수를 초과합니다. 기존 파일을 정리해 주세요.');
    } catch (error) { showToast(error.message, 'error'); return; }
    evidenceBusy = true;
    const button = event.target.querySelector('button'); button.disabled = true;
    const transactionId = evidenceTransactionId;
    document.getElementById('evidenceStatus').textContent = '선택한 증빙을 업로드하는 중입니다…';
    try {
        const failed = await sendEvidenceFiles(transactionId, files);
        if (failed.length) {
            showPendingEvidence(transactionId, failed);
            showToast('일부 증빙은 미완료입니다. 장부 등록 화면에서 실패한 파일만 재시도할 수 있습니다.', 'error');
        } else showToast('증빙을 저장했습니다.', 'success');
        document.getElementById('existingEvidenceInput').value = '';
        await loadEvidenceFiles();
    } catch (error) { showToast(error.message, 'error'); }
    finally { evidenceBusy = false; button.disabled = false; }
}
async function readEvidenceFile(item, preview) {
    if (evidenceBusy) return;
    evidenceBusy = true; const token = memberToken; const transactionId = evidenceTransactionId;
    try {
        const response = await authFetch(`${API_BASE}/ledger/attachments/${encodeURIComponent(item.id)}/content`);
        if (!response.ok) { const data = await response.json(); throw new Error(data.detail || '파일을 가져오지 못했습니다.'); }
        const blob = await response.blob();
        if (token !== memberToken || transactionId !== evidenceTransactionId) return;
        if (preview) {
            clearEvidencePreview(); evidencePreviewUrl = URL.createObjectURL(blob);
            const image = document.getElementById('evidenceImagePreview'); image.src = evidencePreviewUrl;
            image.alt = `${item.original_name} 증빙 사진`; image.classList.remove('hidden');
        } else {
            const url = URL.createObjectURL(blob); const link = document.createElement('a');
            link.href = url; link.download = item.original_name; document.body.append(link); link.click(); link.remove();
            setTimeout(() => URL.revokeObjectURL(url), 1000);
        }
    } catch (error) { showToast(error.message, 'error'); }
    finally { evidenceBusy = false; }
}
async function removeEvidenceFile(item) {
    if (evidenceBusy || !confirm(`‘${item.original_name}’ 증빙 원본을 삭제할까요? 되돌릴 수 없습니다.`)) return;
    evidenceBusy = true;
    try {
        await evidenceRequest(`/ledger/attachments/${encodeURIComponent(item.id)}`, {method: 'DELETE'});
        clearEvidencePreview(); await loadEvidenceFiles(); showToast('증빙을 삭제했습니다.', 'success');
    } catch (error) { showToast(error.message, 'error'); await loadEvidenceFiles(); }
    finally { evidenceBusy = false; }
}
document.getElementById('ledgerEvidenceDialog').addEventListener('close', () => {
    evidenceTransactionId = null; evidenceItems = []; clearEvidencePreview();
});
