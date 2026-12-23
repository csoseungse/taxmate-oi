let memberToken = sessionStorage.getItem('taxmate_token') || '';
let activeMember = null;
let memberOffset = 0;
let listedMembers = [];
async function authFetch(url, options = {}) {
    const headers = new Headers(options.headers || {});
    if (memberToken) headers.set('Authorization', `Bearer ${memberToken}`);
    const response = await fetch(url, {...options, headers});
    if (response.status === 401) clearMember();
    return response;
}
async function memberRequest(path, method = 'GET', payload) {
    const token = memberToken, base = API_BASE;
    const res = await authFetch(`${base}${path}`, {
        method, headers: {'Content-Type': 'application/json'},
        ...(payload ? {body: JSON.stringify(payload)} : {})
    });
    if (token !== memberToken || base !== API_BASE) throw new Error('로그인 또는 서버 설정이 변경되었습니다. 다시 시도해 주세요.');
    if (res.status === 204) return null;
    const data = await res.json();
    if (token !== memberToken || base !== API_BASE) throw new Error('로그인 또는 서버 설정이 변경되었습니다. 다시 시도해 주세요.');
    if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : '입력값 또는 서버 설정을 확인해 주세요.');
    return data;
}
function clearMember() {
    memberToken = ''; activeMember = null;
    syncAdminAccess();
    chatHistory = [];
    resetVat();
    resetLedgerEvidence();
    document.getElementById('knowledgeStatus').textContent = '로그인 후 자료 현황을 확인할 수 있습니다.';
    sessionStorage.removeItem('taxmate_token');
    document.getElementById('memberStatus').textContent = '로그인하면 내 정보와 장부를 관리할 수 있습니다.';
    document.getElementById('loginForm').classList.remove('hidden');
    document.getElementById('logoutButton').classList.add('hidden');
    document.getElementById('memberList').replaceChildren();
    document.getElementById('memberPagination').classList.add('hidden');
    document.getElementById('ledgerTableBody').replaceChildren();
    document.getElementById('chatMessages').replaceChildren();
    ['estTotalSales', 'estTotalPurchase', 'estDeductibleVat', 'estVatToPay'].forEach(id => document.getElementById(id).textContent = '0원');
    resetMemberForm();
}
async function restoreMember() {
    if (!memberToken) { resetMemberForm(); return; }
    try {
        activeMember = await memberRequest('/auth/me');
        syncAdminAccess();
        document.getElementById('memberStatus').textContent = `${activeMember.username} · ${activeMember.business_name} (${activeMember.is_admin ? '관리자' : '회원'})`;
        document.getElementById('loginForm').classList.add('hidden');
        document.getElementById('logoutButton').classList.remove('hidden');
        editMember(activeMember);
        await loadMembers();
    } catch (err) { clearMember(); showToast(err.message, 'error'); }
}
async function memberLogin(event) {
    event.preventDefault();
    const form = event.target;
    const button = form.querySelector('button'); button.disabled = true;
    try {
        const result = await memberRequest('/auth/login', 'POST', Object.fromEntries(new FormData(form)));
        memberToken = result.access_token;
        sessionStorage.setItem('taxmate_token', memberToken);
        form.reset(); memberOffset = 0;
        await restoreMember();
        showToast('로그인되었습니다.', 'success');
    } catch (err) { showToast(err.message, 'error'); }
    finally { button.disabled = false; }
}
async function memberLogout() {
    try { await memberRequest('/auth/logout', 'POST'); clearMember(); }
    catch (err) { showToast(err.message, 'error'); }
}
function resetMemberForm() {
    const form = document.getElementById('memberForm'); form.reset();
    form.elements.id.value = ''; form.elements.username.disabled = false;
    form.elements.password.required = true;
    document.getElementById('memberFormTitle').textContent = activeMember?.is_admin ? '회원 등록' : '회원가입';
    document.getElementById('deleteMemberButton').classList.add('hidden');
}
function editMember(member) {
    resetMemberForm();
    const form = document.getElementById('memberForm');
    ['id', 'username', 'email', 'business_name', 'business_number', 'tax_type', 'industry_category'].forEach(key => form.elements[key].value = member[key] || '');
    form.elements.username.disabled = true; form.elements.password.required = false;
    document.getElementById('memberFormTitle').textContent = '회원 정보 수정';
    document.getElementById('deleteMemberButton').classList.toggle('hidden', member.is_admin);
}
async function saveMember(event) {
    event.preventDefault();
    const form = event.target; const button = form.querySelector('button'); button.disabled = true;
    const payload = Object.fromEntries(new FormData(form)); const id = payload.id; delete payload.id;
    if (!payload.password) delete payload.password;
    try {
        const path = id ? `/members/${encodeURIComponent(id)}` : (activeMember?.is_admin ? '/members' : '/auth/register');
        await memberRequest(path, id ? 'PUT' : 'POST', payload);
        if (id === activeMember?.id && payload.password) { clearMember(); }
        else if (activeMember) { await restoreMember(); }
        else resetMemberForm();
        showToast('저장되었습니다. 가입·비밀번호 변경 후 로그인해 주세요.', 'success');
    } catch (err) { showToast(err.message, 'error'); }
    finally { button.disabled = false; form.elements.password.value = ''; }
}
async function removeMember() {
    const id = document.getElementById('memberForm').elements.id.value;
    if (!id || !confirm('회원과 해당 회원의 모든 장부·상담 기록·증빙 파일을 삭제할까요? 되돌릴 수 없습니다.')) return;
    const button = document.getElementById('deleteMemberButton'); button.disabled = true;
    try {
        await memberRequest(`/members/${encodeURIComponent(id)}`, 'DELETE');
        if (id === activeMember?.id) clearMember();
        else { resetMemberForm(); await loadMembers(); }
        showToast('삭제되었습니다.', 'success');
    } catch (err) { showToast(err.message, 'error'); }
    finally { button.disabled = false; }
}
async function loadMembers() {
    const list = document.getElementById('memberList');
    if (!activeMember) { list.textContent = '로그인하거나 회원가입해 주세요.'; return; }
    list.textContent = '회원 정보를 불러오는 중입니다…';
    try {
        listedMembers = activeMember.is_admin ? (await memberRequest(`/members?limit=20&offset=${memberOffset}`)).items : [activeMember];
        list.replaceChildren();
        if (!listedMembers.length) list.textContent = '등록된 회원이 없습니다.';
        listedMembers.forEach(member => {
            const row = document.createElement('div'); row.className = 'bg-white border rounded-xl p-4 flex flex-wrap gap-3 items-center justify-between';
            const label = document.createElement('span'); label.className = 'break-all';
            label.textContent = `${member.username || '(기존 회원)'} · ${member.business_name} · ${member.email}`;
            const button = document.createElement('button'); button.className = 'border rounded px-4 py-2'; button.textContent = '조회 / 수정';
            button.onclick = () => editMember(member); row.append(label, button); list.append(row);
        });
        const pagination = document.getElementById('memberPagination');
        pagination.classList.toggle('hidden', !activeMember.is_admin);
        pagination.children[0].disabled = memberOffset === 0;
        pagination.children[1].disabled = listedMembers.length < 20;
    } catch (err) { list.textContent = err.message; }
}
function memberPage(direction) { memberOffset = Math.max(0, memberOffset + direction * 20); loadMembers(); }
