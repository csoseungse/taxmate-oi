const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');

function setup() {
    const elements = new Map();
    const element = id => {
        if (!elements.has(id)) {
            const classes = new Set(id === 'tab-admin' ? [] : ['hidden']);
            elements.set(id, {id, children: [], resetCount: 0,
                classList: {toggle(name, value) { value ? classes.add(name) : classes.delete(name); }, add: name => classes.add(name), contains: name => classes.has(name)},
                append(node) { this.children.push(node.id); }, replaceChildren() { this.children = []; this.textContent = ''; }, reset() { this.resetCount++; }});
        }
        return elements.get(id);
    };
    const state = {requests: 0, tab: ''};
    const sandbox = {activeMember: {id: 'admin', is_admin: true}, memberToken: 'session', API_BASE: 'http://test',
        document: {getElementById: element}, switchTab: name => state.tab = name,
        authFetch: async () => { state.requests++; return {ok: true, json: async () => ({items: []})}; }};
    vm.createContext(sandbox); vm.runInContext(fs.readFileSync('frontend/assets/admin.js', 'utf8'), sandbox);
    return {sandbox, state, element};
}

test('회원은 관리자 요청을 보내지 못함', async () => {
    const {sandbox, state} = setup(); sandbox.activeMember.is_admin = false;
    await assert.rejects(sandbox.adminRequest('/payments'), /관리자 권한/);
    assert.equal(state.requests, 0);
});
test('응답 대기 중 계정 변경 시 관리자 데이터를 반환하지 않음', async () => {
    const {sandbox} = setup();
    sandbox.authFetch = async () => ({ok: true, json: async () => { sandbox.memberToken = 'new-user'; return {private: 'data'}; }});
    await assert.rejects(sandbox.adminRequest('/payments'), /변경/);
});
test('응답 대기 중 API 서버 변경 시 관리자 데이터를 반환하지 않음', async () => {
    const {sandbox} = setup();
    sandbox.authFetch = async () => ({ok: true, json: async () => { sandbox.API_BASE = 'http://other'; return {}; }});
    await assert.rejects(sandbox.adminRequest('/payments'), /변경/);
});
test('관리자에게 회원 관리 도구를 모으고 로그아웃 시 내용과 권한 메뉴를 초기화', () => {
    const {sandbox, state, element} = setup();
    sandbox.syncAdminAccess();
    assert.equal(element('adminNav').classList.contains('hidden'), false);
    assert.deepEqual(element('adminMemberTools').children, ['memberForm', 'memberList', 'memberPagination']);
    element('adminReport').textContent = 'private'; sandbox.activeMember = null; sandbox.syncAdminAccess();
    assert.equal(element('adminNav').classList.contains('hidden'), true);
    assert.equal(element('adminReport').textContent, '');
    assert.equal(element('adminFinalizeForm').resetCount, 1);
    assert.equal(state.tab, 'members');
});
