const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

function setup(result, stale = false) {
    const elements = new Map();
    const element = id => {
        if (!elements.has(id)) elements.set(id, {value: id === 'txType' ? '매입' : 'old value', checked: true, disabled: false, textContent: '', reportValidity: () => true});
        return elements.get(id);
    };
    const file = {name: 'receipt.png', size: 100};
    const state = {registrations: 0, uploads: 0, notices: []};
    const sandbox = {
        document: {getElementById: element}, memberToken: 'member-session', evidenceBusy: false,
        pendingEvidenceUpload: null, evidenceUploadIds: new WeakMap(), evidenceTypes: {png: 'image/png'},
        selectedEvidenceFiles: () => [file], toggleDeductibleField() {}, switchTab() {}, loadLedgerList() {},
        showToast: text => state.notices.push(text),
        evidenceRequest: async () => { if (stale) sandbox.memberToken = 'different-session'; return result; },
        uploadNewLedgerEvidence: async () => state.uploads++,
        handleCreateLedger: async event => { assert.equal(event.fromReceiptAI, true); state.registrations++; }
    };
    vm.createContext(sandbox);
    vm.runInContext(fs.readFileSync('frontend/assets/receipt-ai.js', 'utf8'), sandbox);
    return {sandbox, state, element};
}
const fields = {tx_date: '2025-01-20', tx_type: '매입', vendor_name: '테스트 상점', total_amount: 10000,
    supply_amount: 10000, vat_amount: 0, payment_method: '카드', category: '소모품', memo: '', client_request_id: 'test-id'};

test('분명한 증빙은 입력값과 세액 0을 보존하고 자동 등록을 한 번 호출', async () => {
    const {sandbox, state, element} = setup({fields, can_auto_register: true, warnings: [], attachment_upload_id: 'upload-id', notice: '확인'});
    await vm.runInContext('analyzeLedgerEvidence(true)', sandbox);
    assert.equal(state.registrations, 1);
    assert.equal(element('vatAmount').value, 0);
    assert.equal(element('txDate').value, '2025-01-20');
    assert.equal(element('isDeductible').checked, false);
    assert.equal(element('ledgerSubmitBtn').disabled, false);
});

test('불확실한 증빙은 날짜 기본값을 지우고 자동 등록을 차단', async () => {
    const {sandbox, state, element} = setup({fields: {...fields, tx_date: null, vat_amount: null}, can_auto_register: false,
        warnings: ['날짜·세액 확인'], attachment_upload_id: 'upload-id', notice: '확인'});
    await vm.runInContext('analyzeLedgerEvidence(true)', sandbox);
    assert.equal(state.registrations, 0);
    assert.equal(element('txDate').value, '');
    assert.equal(element('vatAmount').value, '');
    assert.match(element('ledgerAIStatus').textContent, /날짜·세액 확인/);
});

test('입력란 채우기는 필수값이 있어도 장부를 저장하지 않음', async () => {
    const {sandbox, state} = setup({fields, can_auto_register: true, warnings: [], attachment_upload_id: 'upload-id', notice: '확인'});
    await vm.runInContext('analyzeLedgerEvidence(false)', sandbox);
    assert.equal(state.registrations, 0);
});

test('이미 등록한 증빙은 새 장부 없이 원본 첨부만 재시도', async () => {
    const {sandbox, state} = setup({already_registered: true, transaction: {id: 42}, attachment_upload_id: 'upload-id'});
    await vm.runInContext('analyzeLedgerEvidence(true)', sandbox);
    assert.equal(state.registrations, 0);
    assert.equal(state.uploads, 1);
});

test('분석 중 계정이 바뀌면 기존 분석값을 적용하거나 저장하지 않음', async () => {
    const {sandbox, state, element} = setup({fields, can_auto_register: true, warnings: []}, true);
    await vm.runInContext('analyzeLedgerEvidence(true)', sandbox);
    assert.equal(state.registrations, 0);
    assert.equal(element('txDate').value, 'old value');
});
