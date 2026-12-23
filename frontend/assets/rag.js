// 출처는 텍스트 노드로 구성하고 공식 HTTPS 주소만 링크로 표시합니다.
function renderTaxReferences(references) {
    const container = document.createElement('div');
    container.className = 'mt-3 pt-3 border-t border-slate-200 space-y-2 text-xs';
    for (const ref of references || []) {
        const card = document.createElement('div');
        card.className = 'rounded-lg border border-slate-200 bg-white p-3 break-words';
        const title = document.createElement('strong');
        title.textContent = `[${ref.citation_id || ''}] ${ref.source_label || '참고자료'} · ${ref.title || ref.law_ref || ''}`;
        const detail = document.createElement('p');
        detail.className = 'mt-1 text-slate-500';
        detail.textContent = [ref.law_ref, ref.source_name,
            ref.effective_from ? `시행 ${ref.effective_from}` : '',
            ref.effective_to ? `종료 ${ref.effective_to}` : '',
            ref.published_on ? `회신·게시 ${ref.published_on}` : '',
            ref.retrieved_on ? `확인 ${ref.retrieved_on}` : ''].filter(Boolean).join(' · ');
        card.append(title, detail);
        try {
            const url = new URL(ref.source_url);
            const official = ['law.go.kr', 'nts.go.kr', 'hometax.go.kr', 'scourt.go.kr', 'tt.go.kr']
                .some(domain => url.hostname === domain || url.hostname.endsWith('.' + domain));
            if (url.protocol === 'https:' && !url.username && !url.password && official) {
                const link = document.createElement('a');
                link.href = url.href; link.target = '_blank'; link.rel = 'noopener noreferrer';
                link.className = 'inline-block mt-2 underline text-blue-700';
                link.textContent = '공식 원문 확인'; card.append(link);
            }
        } catch (_) { /* 원문 주소가 없으면 링크를 표시하지 않습니다. */ }
        container.append(card);
    }
    return container;
}

function renderTaxRetrieval(data) {
    const info = document.createElement('div');
    info.className = 'mt-3 text-xs text-slate-500 space-y-1';
    const summary = document.createElement('p');
    summary.textContent = `기준일 ${data.as_of || '-'} · 참고 법령 ${data.retrieval?.law_chunks || 0}개 / 공개 사례·안내 ${data.retrieval?.case_chunks || 0}개`;
    info.append(summary);
    for (const warning of data.warnings || []) {
        const message = document.createElement('p');
        message.className = 'text-amber-800'; message.textContent = warning;
        info.append(message);
    }
    return info;
}

async function loadTaxKnowledgeStatus() {
    const target = document.getElementById('knowledgeStatus');
    target.textContent = '자료 현황을 확인하는 중입니다…';
    try {
        const response = await authFetch(`${API_BASE}/tax/knowledge/status`);
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || '자료 현황 조회 실패');
        const labels = {law: '법률', decree: '시행령', rule: '시행규칙', consultation: '상담사례', interpretation: '해석례', precedent: '판례', guide: '안내'};
        const groups = data.groups || [];
        target.textContent = groups.length ? groups.map(group => `${labels[group.source_type] || group.source_type} ${group.documents}문서 (확인 ${group.last_retrieved || '-'})`).join(' · ') : '검증된 자료가 아직 적재되지 않았습니다.';
    } catch (error) { target.textContent = error.message; }
}
