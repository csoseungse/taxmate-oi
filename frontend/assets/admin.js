let adminEpoch = 0;
let adminSelected = null;
let adminTransactionCount = 0;
let adminBusy = false;
const adminOffsets = {filings: 0, payments: 0};

function syncAdminAccess() {
    const allowed = !!activeMember?.is_admin;
    document.getElementById('adminNav').classList.toggle('hidden', !allowed);
    document.getElementById('adminShortcut').classList.toggle('hidden', !allowed);
    const target = document.getElementById(allowed ? 'adminMemberTools' : 'tab-members');
    for (const id of ['memberForm', 'memberList', 'memberPagination']) target.append(document.getElementById(id));
    if (!allowed) {
        adminEpoch++; adminSelected = null;
        adminOffsets.filings = 0; adminOffsets.payments = 0;
        for (const id of ['adminFilingList', 'adminPaymentList', 'adminReport', 'adminTransactions', 'adminDownloadHistory', 'adminFileStatus', 'adminFeeStatus', 'adminFeeTiers']) document.getElementById(id).replaceChildren();
        for (const id of ['adminFinalizeForm', 'adminRevisionForm']) document.getElementById(id).reset();
        document.getElementById('adminReview').classList.add('hidden');
        if (!document.getElementById('tab-admin').classList.contains('hidden')) switchTab('members');
    }
}
async function adminRequest(path, method = 'GET', payload) {
    if (!activeMember?.is_admin) throw new Error('관리자 권한이 필요합니다.');
    const token = memberToken, base = API_BASE, epoch = adminEpoch;
    const response = await authFetch(`${base}/admin${path}`, {method, headers: {'Content-Type': 'application/json'}, ...(payload ? {body: JSON.stringify(payload)} : {})});
    const data = await response.json();
    if (token !== memberToken || base !== API_BASE || epoch !== adminEpoch || !activeMember?.is_admin) throw new Error('로그인 또는 서버 설정이 변경되었습니다. 다시 조회해 주세요.');
    if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : '입력값을 확인해 주세요.');
    return data;
}
async function adminAction(task) {
    if (adminBusy || !activeMember?.is_admin) return;
    adminBusy = true;
    const buttons = [...document.querySelectorAll('#tab-admin form button')];
    const disabled = buttons.map(button => button.disabled); buttons.forEach(button => button.disabled = true);
    try { await task(); } catch (error) { showToast(error.message, 'error'); }
    finally { buttons.forEach((button, i) => button.disabled = disabled[i]); adminBusy = false; }
}
async function loadAdmin() {
    if (!activeMember?.is_admin || adminBusy) return;
    await Promise.allSettled([loadAdminFee(), loadAdminList('filings'), loadAdminList('payments'), loadMembers()]);
}
async function loadAdminFee() {
    const target = document.getElementById('adminFeeStatus'); target.textContent = '수수료 조회 중…';
    document.getElementById('adminFeeTiers').replaceChildren();
    try {
        const data = await adminRequest('/settings/document-fee');
        for (const tier of data.fee_tiers) {
            const row = document.createElement('tr');
            const label = document.createElement('td'); label.className = 'border p-2'; label.textContent = tier.label;
            const amount = document.createElement('td'); amount.className = 'border p-2 whitespace-nowrap'; amount.textContent = formatWon(tier.fee_amount);
            row.append(label, amount); document.getElementById('adminFeeTiers').append(row);
        }
        target.textContent = `확정 부가세액 기준 구간별 요금 · ${data.refund_policy} · PG 미연결`;
    } catch (error) { if (activeMember?.is_admin) target.textContent = error.message; }
}
function adminLine(text) {
    const row = document.createElement('div'); row.className = 'border rounded-lg p-3 text-sm break-words'; row.textContent = text; return row;
}
async function loadAdminList(kind) {
    const filings = kind === 'filings', offset = adminOffsets[kind];
    const target = document.getElementById(filings ? 'adminFilingList' : 'adminPaymentList');
    const prefix = filings ? 'adminFilings' : 'adminPayments';
    target.textContent = '불러오는 중…';
    document.getElementById(prefix + 'Prev').disabled = true; document.getElementById(prefix + 'Next').disabled = true;
    try {
        const data = await adminRequest(`${filings ? '/vat/filings' : '/payments'}?limit=20&offset=${offset}`);
        if (offset !== adminOffsets[kind]) return;
        target.replaceChildren();
        if (!data.items.length) target.textContent = filings ? '검토할 신고 자료가 없습니다.' : '결제 내역이 없습니다.';
        const status = {pending: '결제 대기', paid: '결제 완료', cancelled: '취소', refunded: '환불'};
        for (const item of data.items) {
            const row = adminLine(filings
                ? `${item.business.business_name} · ${item.period_start} ~ ${item.period_end} · ${item.confirmed_at ? '세액 확정 ' + formatWon(item.final_tax_amount) : '검토 대기'}`
                : `${item.order_number} · 회원 ${item.user_id} · ${formatWon(item.amount)} · ${status[item.status] || item.status} · 문서 버전 ${item.document_revision}`);
            if (filings) {
                const button = document.createElement('button'); button.type = 'button'; button.className = 'border rounded px-3 py-1 ml-2'; button.textContent = '신고·증빙 검토';
                button.onclick = () => openAdminFiling(item.id); row.append(button);
            }
            target.append(row);
        }
        document.getElementById(prefix + 'Prev').disabled = offset === 0;
        document.getElementById(prefix + 'Next').disabled = data.items.length < 20;
    } catch (error) { if (activeMember?.is_admin) target.textContent = error.message; }
}
function adminPage(kind, direction) {
    if (adminBusy) return;
    adminOffsets[kind] = Math.max(0, adminOffsets[kind] + direction * 20); loadAdminList(kind);
}
async function openAdminFiling(id) {
    await adminAction(async () => {
        renderAdminFiling(await adminRequest(`/vat/filings/${encodeURIComponent(id)}`));
        await loadAdminDownloads();
    });
}
function renderAdminFiling(filing) {
    adminSelected = filing; adminTransactionCount = 0;
    document.getElementById('adminReview').classList.remove('hidden');
    renderVatReport(filing.snapshot, 'adminReport');
    document.getElementById('adminTransactions').replaceChildren(); moreAdminTransactions();
    const form = document.getElementById('adminFinalizeForm'); form.reset();
    form.elements.final_tax_amount.value = filing.final_tax_amount ?? '';
    form.elements.confirmation_note.value = filing.confirmation_note || '';
    document.getElementById('adminRevisionForm').reset();
    document.getElementById('adminFileStatus').textContent = `문서 버전 ${filing.document_revision || 1} · ${filing.confirmed_at ? '검토 확정 · 회원 결제 후 검토자료 다운로드 가능' : '세액 확정 대기'} · 홈택스 전자신고 파일: 공식 규격 원문 확인 전으로 생성 미지원`;
}
function moreAdminTransactions() {
    if (!adminSelected) return;
    const id = adminSelected.id, rows = adminSelected.snapshot.transactions;
    for (const tx of rows.slice(adminTransactionCount, adminTransactionCount + 30)) {
        const row = adminLine(`${tx.tx_date} · ${tx.tx_type} · ${tx.vendor_name || ''} · 공급가액 ${formatWon(tx.supply_amount)} / 세액 ${formatWon(tx.vat_amount)} / 합계 ${formatWon(tx.total_amount)} · ${tx.memo || ''}`);
        const button = document.createElement('button'); button.type = 'button'; button.className = 'border rounded p-1 ml-2'; button.textContent = '증빙 확인';
        const files = document.createElement('div'); files.setAttribute('aria-live', 'polite');
        button.onclick = () => adminAction(async () => {
            files.textContent = '증빙 조회 중…';
            try {
                const data = await adminRequest(`/vat/filings/${id}/transactions/${tx.id}/attachments`);
                files.replaceChildren(); if (!data.items.length) files.textContent = '등록된 증빙이 없습니다.';
                for (const file of data.items) {
                    const download = document.createElement('button'); download.type = 'button'; download.className = 'block border rounded p-1 mt-2';
                    download.textContent = file.file_name || file.original_name || '증빙 다운로드';
                    download.onclick = () => downloadAdminEvidence(id, file); files.append(download);
                }
            } catch (error) { files.textContent = error.message; throw error; }
        }); row.append(button, files); document.getElementById('adminTransactions').append(row);
    }
    adminTransactionCount = Math.min(rows.length, adminTransactionCount + 30);
    document.getElementById('adminMoreTransactions').classList.toggle('hidden', adminTransactionCount >= rows.length);
    if (!rows.length) document.getElementById('adminTransactions').textContent = '장부 거래가 없습니다. 무실적 여부를 별도로 확인해 주세요.';
}
async function downloadAdminEvidence(id, file) {
    await adminAction(async () => {
        const token = memberToken, epoch = adminEpoch, base = API_BASE;
        const response = await authFetch(`${base}/admin/vat/filings/${id}/attachments/${file.id}/content`);
        if (!response.ok) { const data = await response.json(); throw new Error(data.detail || '증빙 다운로드 실패'); }
        const blob = await response.blob();
        if (token !== memberToken || epoch !== adminEpoch || base !== API_BASE || !activeMember?.is_admin) return;
        const url = URL.createObjectURL(blob), link = document.createElement('a');
        link.href = url; link.download = file.file_name || file.original_name || 'evidence'; document.body.append(link); link.click(); link.remove(); setTimeout(() => URL.revokeObjectURL(url), 1000);
    });
}
async function finalizeAdminTax(event) {
    event.preventDefault(); if (!event.target.reportValidity() || !adminSelected) return;
    const form = event.target;
    await adminAction(async () => {
        const filing = await adminRequest(`/vat/filings/${adminSelected.id}/finalize`, 'POST', {version: adminSelected.version, final_tax_amount: Number(form.elements.final_tax_amount.value), confirmation_note: form.elements.confirmation_note.value, review_completed: form.elements.review_completed.checked});
        renderAdminFiling(filing); await loadAdminList('filings'); await loadAdminDownloads(); showToast('세액을 확정했습니다. 회원이 수수료 결제를 진행할 수 있습니다.', 'success');
    });
}
async function requestAdminRevision(event) {
    event.preventDefault(); if (!event.target.reportValidity() || !adminSelected) return;
    const note = event.target.elements.note.value;
    await adminAction(async () => {
        await adminRequest(`/vat/filings/${adminSelected.id}/request-revision`, 'POST', {version: adminSelected.version, note});
        adminSelected = null; document.getElementById('adminReview').classList.add('hidden');
        await loadAdminList('filings'); showToast('보완 요청을 저장했습니다. 회원 신고 내역에 표시됩니다.', 'success');
    });
}
async function loadAdminDownloads() {
    const target = document.getElementById('adminDownloadHistory'), id = adminSelected?.id;
    if (!id) return; target.textContent = '다운로드 이력 조회 중…';
    try {
        const data = await adminRequest(`/vat/filings/${id}/downloads`);
        if (adminSelected?.id !== id) return;
        target.replaceChildren(); if (!data.items.length) target.textContent = '검토자료 다운로드 응답 이력이 없습니다.';
        for (const item of data.items) target.append(adminLine(`${item.created_at} · ${item.format.toUpperCase()} · 문서 버전 ${item.document_revision}`));
        if (data.items.length) target.append(adminLine('최근 100건까지 표시합니다. 이력은 서버의 파일 응답 기록이며 회원 기기에 저장 완료되었음을 보장하지 않습니다.'));
    } catch (error) { if (activeMember?.is_admin) target.textContent = error.message; }
}
