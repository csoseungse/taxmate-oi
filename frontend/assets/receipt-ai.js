let ledgerAiState = null;
let receiptAiBusy = false;
let receiptAiVersion = 0;
function resetReceiptAI() {
    ledgerAiState = null; receiptAiVersion += 1;
    document.getElementById('ledgerAIStatus').textContent = '';
}
function applyReceiptFields(fields) {
    const mapping = {tx_date: 'txDate', tx_type: 'txType', vendor_name: 'vendorName', total_amount: 'totalAmount',
        supply_amount: 'supplyAmount', vat_amount: 'vatAmount', payment_method: 'paymentMethod', category: 'category', memo: 'memo'};
    for (const [key, id] of Object.entries(mapping)) document.getElementById(id).value = fields[key] ?? '';
    document.getElementById('isDeductible').checked = false;
    toggleDeductibleField(); ledgerAiState = {client_request_id: fields.client_request_id};
}
async function analyzeLedgerEvidence(autoRegister) {
    if (receiptAiBusy || evidenceBusy) return;
    if (!memberToken) { showToast('회원관리에서 먼저 로그인해 주세요.', 'info'); switchTab('members'); return; }
    if (pendingEvidenceUpload) { showToast('이전 거래의 미완료 증빙을 먼저 처리해 주세요.', 'info'); return; }
    let files;
    try {
        files = selectedEvidenceFiles('ledgerEvidenceInput');
        if (files.length !== 1) throw new Error('AI 분석은 한 거래를 담은 파일 1개를 선택해 주세요. 여러 거래가 담긴 PDF는 나눠 주세요.');
        if (files[0].size > 5 * 1024 * 1024) throw new Error('AI 분석은 최대 5MB입니다. 원본 첨부는 10MB까지 가능합니다.');
    } catch (error) { showToast(error.message, 'error'); return; }
    receiptAiBusy = true;
    const version = ++receiptAiVersion; const token = memberToken; const file = files[0];
    const fillButton = document.getElementById('receiptFillBtn'); const autoButton = document.getElementById('receiptAutoBtn');
    const ledgerButton = document.getElementById('ledgerSubmitBtn');
    ledgerButton.disabled = true;
    fillButton.disabled = true; autoButton.disabled = true;
    const status = document.getElementById('ledgerAIStatus'); status.textContent = 'AI가 선택한 증빙에서 거래일·상호·금액·세액을 읽는 중입니다…';
    try {
        const result = await evidenceRequest(`/ledger/analyze-evidence?consent=true&tx_type=${encodeURIComponent(document.getElementById('txType').value)}`, {
            method: 'POST', body: file,
            headers: {'Content-Type': evidenceTypes[file.name.split('.').pop().toLowerCase()], 'X-File-Name': encodeURIComponent(file.name)}
        });
        if (version !== receiptAiVersion || token !== memberToken) return;
        evidenceUploadIds.set(file, result.attachment_upload_id);
        if (result.already_registered) {
            status.textContent = `이 증빙은 거래 #${result.transaction.id}로 이미 등록되었습니다. 새 장부를 만들지 않았습니다.`;
            if (autoRegister) await uploadNewLedgerEvidence(result.transaction.id, [file]);
            loadLedgerList(); return;
        }
        applyReceiptFields(result.fields);
        status.textContent = ['인식한 내용을 입력란에 반영했습니다. 선택한 매출/매입 구분과 증빙을 확인하세요.',
            ...(result.warnings || []), result.notice].join('\n');
        if (autoRegister && result.can_auto_register) {
            if (document.getElementById('ledgerForm').reportValidity()) {
                await handleCreateLedger({fromReceiptAI: true, preventDefault() {}});
            }
        } else if (autoRegister) {
            showToast('확인할 항목이 있어 자동 등록하지 않았습니다. 입력란과 인식 안내를 확인해 주세요.', 'info');
        }
    } catch (error) {
        if (token === memberToken && version === receiptAiVersion) status.textContent = error.message;
        showToast(error.message, 'error');
    } finally { receiptAiBusy = false; fillButton.disabled = false; autoButton.disabled = false; ledgerButton.disabled = false; }
}
