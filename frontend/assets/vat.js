let activeVatFiling = null;
let vatOffset = 0;
let vatLastCount = 0;
let vatWorking = false;
const vatStatuses = {draft: '검토자료 작성 중', ready: '자료 확인 완료 · 홈택스 직접 제출 대기', receipt_recorded: '접수정보 등록 · 사용자 확인', cancelled: '앱 준비 내역 취소'};

function vatLocalDate() {
    return new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
}
function initVatPeriod() {
    if (!document.getElementById('vatStart').value) setVatPeriod();
}
function setVatPeriod() {
    const preset = document.getElementById('vatPreset').value;
    if (preset === 'custom') return;
    const now = new Date(); const year = now.getFullYear();
    const lastYear = preset === 'previous_year' || now.getMonth() < 6;
    const selectedYear = lastYear ? year - 1 : year;
    document.getElementById('vatStart').value = `${selectedYear}-${preset === 'previous_year' || !lastYear ? '01-01' : '07-01'}`;
    document.getElementById('vatEnd').value = `${selectedYear}-${preset === 'previous_year' || lastYear ? '12-31' : '06-30'}`;
}
function resetVat() {
    document.getElementById('vatPaymentDialog')?.remove();
    activeVatFiling = null; vatOffset = 0; vatLastCount = 0;
    document.getElementById('vatReport').textContent = '로그인 후 기간을 선택해 장부를 조회하세요.';
    document.getElementById('vatWorkflow').classList.add('hidden');
    document.getElementById('vatFilingList').textContent = '로그인 후 조회할 수 있습니다.';
    document.getElementById('vatPagination').classList.add('hidden');
    document.getElementById('vatChecks').reset();
    document.getElementById('vatReceiptForm').reset();
}
function vatRequireLogin() {
    if (memberToken) return true;
    showToast('회원관리에서 먼저 로그인해 주세요.', 'info'); switchTab('members'); return false;
}
async function vatRequest(path, method = 'GET', payload) {
    const token = memberToken;
    const response = await authFetch(`${API_BASE}/vat${path}`, {
        method, headers: {'Content-Type': 'application/json'},
        ...(payload ? {body: JSON.stringify(payload)} : {})
    });
    if (token !== memberToken) throw new Error('로그인 상태가 변경되었습니다. 다시 확인해 주세요.');
    const data = await response.json();
    if (token !== memberToken) throw new Error('로그인 상태가 변경되었습니다. 다시 확인해 주세요.');
    if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : '날짜와 필수 확인 항목 등 입력값을 확인해 주세요.');
    return data;
}
async function vatAction(task) {
    if (vatWorking || !vatRequireLogin()) return;
    vatWorking = true;
    const buttons = [...document.querySelectorAll('#tab-vat button')];
    const disabled = buttons.map(button => button.disabled);
    buttons.forEach(button => button.disabled = true);
    try { await task(); }
    catch (error) { showToast(error.message, 'error'); }
    finally {
        buttons.forEach((button, index) => button.disabled = disabled[index]);
        updateVatPagination(); vatWorking = false;
    }
}
function vatPeriodPayload() {
    const form = document.getElementById('vatPeriodForm');
    if (!form.reportValidity()) throw new Error('과세기간을 입력해 주세요.');
    return {period_start: document.getElementById('vatStart').value, period_end: document.getElementById('vatEnd').value};
}
function renderVatReport(report, targetId = 'vatReport') {
    const target = document.getElementById(targetId); target.replaceChildren();
    const heading = document.createElement('h3'); heading.className = 'font-bold text-base';
    heading.textContent = `${report.business.business_name} · ${report.period_start} ~ ${report.period_end}`;
    const profile = document.createElement('p'); profile.className = 'text-xs text-slate-500 mt-1';
    profile.textContent = `${report.business.tax_type} · 사업자번호 ${report.business.business_number || '미등록'} · 생성 ${new Date(report.generated_at).toLocaleString('ko-KR')}`;
    target.append(heading, profile);
    const grid = document.createElement('div'); grid.className = 'grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 my-4';
    const summary = report.summary;
    for (const [label, amount] of [['장부 매출 합계', summary.sales_total], ['장부 매입 합계', summary.purchase_total], ['장부 매출세액', summary.sales_vat], ['장부에 공제 표시된 매입세액', summary.marked_deductible_vat]]) {
        const card = document.createElement('div'); card.className = 'border rounded-xl p-3';
        const name = document.createElement('p'); name.className = 'text-xs text-slate-500'; name.textContent = label;
        const value = document.createElement('p'); value.className = 'font-bold text-lg mt-1'; value.textContent = formatWon(amount);
        card.append(name, value); grid.append(card);
    }
    target.append(grid);
    const detail = document.createElement('p'); detail.className = 'text-sm mb-3';
    detail.textContent = `매출 ${summary.sales_count}건 / 매입 ${summary.purchase_count}건 · ` + (summary.ledger_vat_balance === null ? '해당 과세유형의 납부세액 자동 계산은 제공하지 않습니다.' : `장부 세액 차액 ${formatWon(summary.ledger_vat_balance)} (확정 납부·환급세액 아님)`);
    target.append(detail);
    for (const message of report.blocking_issues || []) {
        const p = document.createElement('p'); p.className = 'text-sm text-rose-700 mb-2'; p.textContent = `필수 확인: ${message}`; target.append(p);
    }
    for (const message of [...(report.warnings || []), report.notice]) {
        const p = document.createElement('p'); p.className = 'text-xs text-amber-900 mb-2'; p.textContent = message; target.append(p);
    }
}
function renderVatFiling(filing) {
    activeVatFiling = filing;
    renderVatReport(filing.snapshot);
    document.getElementById('vatWorkflow').classList.remove('hidden');
    document.getElementById('vatFilingState').textContent = `${vatStatuses[filing.status] || filing.status} · 버전 ${filing.version} · ${filing.period_start} ~ ${filing.period_end}`;
    document.getElementById('vatFilingState').textContent += filing.confirmed_at
        ? ` · 검토 확정액 ${formatWon(filing.final_tax_amount)} · 회원 수수료 결제 후 다운로드`
        : ' · 신고 자료 검토·세액 확정 대기';
    const revisionRequest = [...(filing.events || [])].reverse().find(event => event.kind === 'revision_requested');
    if (revisionRequest && filing.status === 'draft') document.getElementById('vatFilingState').textContent += ` · 관리자 보완 요청: ${revisionRequest.note}`;
    const draft = filing.status === 'draft'; const ready = filing.status === 'ready';
    document.getElementById('vatChecks').classList.toggle('hidden', !draft);
    document.getElementById('vatHometaxStep').classList.toggle('hidden', !ready);
    document.getElementById('vatReceiptForm').classList.toggle('hidden', !ready);
    document.getElementById('vatRefresh').classList.toggle('hidden', !draft && !ready);
    document.getElementById('vatCancel').classList.toggle('hidden', !draft && !ready);
    document.getElementById('vatChecks').reset();
    const receiptForm = document.getElementById('vatReceiptForm'); receiptForm.reset();
    receiptForm.elements.receipt_date.max = vatLocalDate();
    const receiptSummary = document.getElementById('vatReceiptSummary');
    receiptSummary.classList.toggle('hidden', filing.status !== 'receipt_recorded');
    receiptSummary.textContent = filing.status === 'receipt_recorded' ? `사용자 등록 접수번호: ${filing.receipt_number} · 접수일 ${filing.receipt_date} · 입력 납부(환급)세액 ${formatWon(filing.reported_tax_amount)}. 국세청 접수 여부·납부 완료를 자동 검증한 결과가 아닙니다.` : '';
}
async function previewVat(event) {
    event.preventDefault();
    await vatAction(async () => {
        const report = await vatRequest('/preview', 'POST', vatPeriodPayload());
        activeVatFiling = null; renderVatReport(report);
        document.getElementById('vatWorkflow').classList.add('hidden');
    });
}
async function saveVatDraft() {
    await vatAction(async () => {
        const filing = await vatRequest('/filings', 'POST', vatPeriodPayload());
        renderVatFiling(filing); vatOffset = 0; await loadVatFilings();
        showToast('신고 검토자료를 저장했습니다.', 'success');
    });
}
async function openVatFiling(id) {
    await vatAction(async () => renderVatFiling(await vatRequest(`/filings/${encodeURIComponent(id)}`)));
}
async function changeVat(action, extra = {}) {
    await vatAction(async () => {
        if (!activeVatFiling) return;
        const filing = await vatRequest(`/filings/${encodeURIComponent(activeVatFiling.id)}/${action}`, 'POST', {version: activeVatFiling.version, ...extra});
        renderVatFiling(filing); await loadVatFilings();
        showToast('신고 준비 내역을 변경했습니다.', 'success');
    });
}
async function confirmVatReady(event) {
    event.preventDefault();
    const payload = {};
    for (const input of event.target.querySelectorAll('input[type="checkbox"]')) payload[input.name] = input.checked;
    await changeVat('ready', payload);
}
async function recordVatReceipt(event) {
    event.preventDefault();
    const payload = Object.fromEntries(new FormData(event.target));
    payload.reported_tax_amount = Number(payload.reported_tax_amount); payload.receipt_checked = event.target.elements.receipt_checked.checked;
    await changeVat('receipt', payload);
}
async function cancelVatDraft() {
    if (!activeVatFiling || !confirm('이 앱의 준비 내역만 취소합니다. 홈택스에 이미 제출한 신고는 취소되지 않습니다. 계속할까요?')) return;
    await changeVat('cancel');
}
async function downloadVat(format) {
    await vatAction(async () => {
        if (!activeVatFiling) return;
        const checkout = await vatRequest(`/filings/${encodeURIComponent(activeVatFiling.id)}/checkout`, 'POST');
        if (!checkout.can_download) {
            showVatPayment(checkout);
            return;
        }
        const token = memberToken;
        const response = await authFetch(`${API_BASE}/vat/filings/${encodeURIComponent(activeVatFiling.id)}/export?format=${format}`);
        if (token !== memberToken) return;
        if (!response.ok) {
            const data = await response.json(); throw new Error(data.detail || '다운로드에 실패했습니다.');
        }
        const blob = await response.blob();
        if (token !== memberToken) return;
        const url = URL.createObjectURL(blob); const link = document.createElement('a');
        link.href = url; link.download = `vat-review-${activeVatFiling.period_start}-${activeVatFiling.period_end}.${format}`;
        document.body.append(link); link.click(); link.remove(); setTimeout(() => URL.revokeObjectURL(url), 1000);
    });
}
function showVatPayment(checkout) {
    document.getElementById('vatPaymentDialog')?.remove();
    const dialog = document.createElement('dialog'); dialog.id = 'vatPaymentDialog';
    dialog.className = 'rounded-xl p-6 max-w-md w-full';
    dialog.setAttribute('aria-labelledby', 'vatPaymentTitle');
    const title = document.createElement('h3'); title.id = 'vatPaymentTitle';
    title.className = 'font-bold text-lg'; title.textContent = '회원 서류 다운로드 수수료 결제';
    const details = document.createElement('p'); details.className = 'my-4 text-sm whitespace-pre-line break-all';
    details.textContent = `신고 검토 확정액: ${formatWon(checkout.final_tax_amount)}\n회원 결제 금액: ${formatWon(checkout.order.amount)}\n주문번호: ${checkout.order.order_number}\n문서 버전: ${checkout.order.document_revision}\nPG 미연결 · 결제 대기`;
    const notice = document.createElement('p'); notice.className = 'text-sm mb-4';
    notice.textContent = `${checkout.fee_notice || ''} 회원이 수수료를 결제한 뒤 다운로드할 수 있습니다. 현재 PG 연결 전이므로 실제 결제와 다운로드는 진행되지 않습니다.`;
    const pay = document.createElement('button'); pay.type = 'button'; pay.disabled = true;
    pay.className = 'border rounded p-2 mr-3'; pay.textContent = 'PG 연결 후 회원 결제 가능';
    const close = document.createElement('button'); close.type = 'button';
    close.className = 'border rounded p-2'; close.textContent = '닫기'; close.onclick = () => dialog.close();
    dialog.append(title, details, notice, pay, close); document.body.append(dialog); dialog.showModal();
}
async function loadVatFilings() {
    const target = document.getElementById('vatFilingList');
    if (!memberToken) { target.textContent = '로그인 후 조회할 수 있습니다.'; return; }
    const offset = vatOffset;
    target.textContent = '신고 준비 내역을 불러오는 중입니다…';
    try {
        const data = await vatRequest(`/filings?limit=20&offset=${offset}`);
        if (offset !== vatOffset) return;
        target.replaceChildren();
        const items = data.items || [];
        if (!items.length) target.textContent = '저장된 신고 준비 내역이 없습니다.';
        for (const filing of items) {
            const row = document.createElement('div'); row.className = 'border rounded-lg p-3 flex flex-wrap gap-3 justify-between items-center text-sm';
            const label = document.createElement('span'); label.className = 'break-words';
            label.textContent = `${filing.period_start} ~ ${filing.period_end} · ${vatStatuses[filing.status] || filing.status}`;
            const button = document.createElement('button'); button.type = 'button'; button.className = 'border rounded px-3 py-1'; button.textContent = '내역 보기';
            button.onclick = () => openVatFiling(filing.id); row.append(label, button); target.append(row);
        }
        const pager = document.getElementById('vatPagination'); pager.classList.remove('hidden');
        vatLastCount = items.length; updateVatPagination();
    } catch (error) { target.textContent = error.message; }
}
function updateVatPagination() {
    const pager = document.getElementById('vatPagination');
    pager.children[0].disabled = vatOffset === 0;
    pager.children[1].disabled = vatLastCount < 20;
}
function vatPage(direction) { vatOffset = Math.max(0, vatOffset + direction * 20); loadVatFilings(); }
