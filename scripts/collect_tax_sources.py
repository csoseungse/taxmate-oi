"""공식 법령 전문과 국세청 해석례 색인 수집. 유료 API/DB 쓰기는 하지 않습니다."""
import argparse
import json
import os
import re
import sys
import time
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, quote
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.knowledge import KnowledgeDocument, official_url


class SourceError(RuntimeError):
    pass


def compact(text):
    return re.sub(r"\s+", "", text).replace("·", "ㆍ")


def fetch_xml(endpoint, params, oc):
    url = 'https://www.law.go.kr/DRF/' + endpoint + '?' + urlencode({'OC': oc, 'type': 'XML', **params})
    for attempt in range(3):
        try:
            request = Request(url, headers={'User-Agent': 'TaxMate-source-collector/2.0'})
            with urlopen(request, timeout=40) as response:
                official_url(response.url)
                body = response.read(20_000_001)
            if len(body) > 20_000_000:
                raise SourceError('원문이 수집 크기 제한을 초과했습니다.')
            root = ET.fromstring(body)
            if root.tag.lower() in ('html', 'error'):
                raise SourceError('정상 API 응답이 아닙니다. OC 승인·IP 등록·서비스 권한을 확인하세요.')
            if endpoint == 'lawService.do' and root.tag != '법령' and root.find('.//법령') is None:
                raise SourceError('정상 법령 응답이 아닙니다. 서비스 권한을 확인하세요.')
            return root
        except HTTPError as exc:
            if exc.code not in (429, 500, 502, 503, 504):
                raise SourceError(f'공식 원문 HTTP {exc.code}. 인증·서비스 설정을 확인하세요.') from None
        except URLError:
            pass
        except ET.ParseError:
            raise SourceError('공식 API XML을 읽지 못했습니다. OC 승인 및 등록 IP를 확인하세요.') from None
        time.sleep(attempt + 1)
    raise SourceError('공식 API 연결이 반복 실패했습니다. 잠시 후 재시도하세요.')


def text(node, tag, default=''):
    return node.findtext(tag, default=default).strip()


def iso_date(value):
    digits = re.sub(r'[^0-9]', '', value or '')
    if len(digits) != 8:
        raise SourceError('원문의 날짜를 확인할 수 없습니다.')
    return date(int(digits[:4]), int(digits[4:6]), int(digits[6:]))


def all_text(node, tags):
    return '\n'.join((child.text or '').strip() for child in node.iter()
                     if child.tag in tags and (child.text or '').strip())


def parse_law(root, source_id, expected_name, today=None):
    today = today or date.today()
    if root.tag != '법령':
        root = root.find('.//법령')
    if root is None:
        raise SourceError('법령 본문이 없습니다.')
    name = text(root, '기본정보/법령명_한글')
    if compact(name) != compact(expected_name):
        raise SourceError('요청한 법령명과 응답 법령명이 다릅니다.')
    effective = iso_date(text(root, '기본정보/시행일자'))
    if effective > today:
        raise SourceError('시행 예정 법령을 현행 자료로 수집할 수 없습니다.')
    sections, skipped = [], []
    for article in root.findall('.//조문단위'):
        if text(article, '조문여부') == '전문':
            continue
        raw_date = text(article, '조문시행일자')
        if raw_date and iso_date(raw_date) > today:
            skipped.append('시행예정 조문: ' + text(article, '조문번호'))
            continue
        body = all_text(article, {'조문내용', '항내용', '호내용', '목내용'})
        if body:
            sections.append(f"{name} {text(article, '조문제목')}\n[조문 시행일: {raw_date or effective.isoformat()}]\n{body}")
    for supplement in root.findall('.//부칙단위'):
        body = all_text(supplement, {'부칙내용'})
        if body:
            sections.append(f"{name} 부칙 (공포일 {text(supplement, '부칙공포일자')})\n{body}")
    # 첨부 PDF/HWP는 제목만 임베딩하지 않습니다. 실제 텍스트가 없으면 보고서에 누락을 기록합니다.
    for annex in root.findall('.//별표단위'):
        body = all_text(annex, {'별표내용'})
        title = text(annex, '별표제목') or text(annex, '별표제목문자열')
        if body:
            sections.append(f'{name} 별표 {title}\n{body}')
        else:
            skipped.append('첨부파일 별도 추출 필요: ' + title)
    if not sections:
        raise SourceError('법령 조문을 추출하지 못했습니다.')
    source_type = 'rule' if name.endswith('시행규칙') else 'decree' if name.endswith('시행령') else 'law'
    # 시행일을 고정한 공개 원문 링크. OC 인증값은 저장하지 않습니다.
    source_url = f'https://www.law.go.kr/법령/{quote(name, safe="")}/{effective.strftime("%Y%m%d")}'
    doc = KnowledgeDocument(document_key=f'law:{source_id}', category=expected_name.replace(' 시행령', '').replace(' 시행규칙', ''),
        source_type=source_type, source_name='법제처 국가법령정보센터', source_url=source_url,
        law_ref=name, title=name, content='\n\n'.join(sections), effective_from=effective,
        retrieved_on=today, verified=True)
    return doc, skipped


def search_laws(name, oc):
    page = 1
    found = []
    while True:
        root = fetch_xml('lawSearch.do', {'target': 'eflaw', 'query': name, 'nw': '3', 'display': 100, 'page': page}, oc)
        total = root.findtext('totalCnt')
        if total is None:
            raise SourceError('법령 목록 응답에 totalCnt가 없습니다. 인증·서비스 권한을 확인하세요.')
        rows = root.findall('law')
        found.extend(rows)
        if page * 100 >= int(total):
            return found
        if not rows:
            raise SourceError('법령 목록 페이지가 비어 있어 전체 수집을 확인하지 못했습니다.')
        page += 1
        time.sleep(0.25)


def collect_laws(names, oc):
    docs, report, seen = [], [], set()
    for base in names:
        wanted = {compact(base + suffix) for suffix in ('', ' 시행령', ' 시행규칙')}
        matches = [row for row in search_laws(base, oc) if compact(text(row, '법령명한글')) in wanted]
        if not any(compact(text(row, '법령명한글')) == compact(base) for row in matches):
            raise SourceError(f'{base}: 현행 법률을 찾지 못했습니다. 수집 결과를 저장하지 않습니다.')
        for row in matches:
            source_id = text(row, '법령ID')
            if source_id in seen:
                continue
            if not source_id.isdigit():
                raise SourceError('법령ID가 올바르지 않습니다.')
            seen.add(source_id)
            name = text(row, '법령명한글')
            body = fetch_xml('lawService.do', {'target': 'eflaw', 'ID': source_id}, oc)
            doc, skipped = parse_law(body, source_id, name)
            docs.append(doc.model_dump(mode='json'))
            report.append({'law': name, 'characters': len(doc.content), 'needs_review': skipped})
            print(f'수집: {name} ({len(doc.content):,}자, 별도 확인 {len(skipped)}건)')
            time.sleep(0.25)
        missing = [base + suffix for suffix in (' 시행령', ' 시행규칙')
                   if compact(base + suffix) not in {compact(text(row, '법령명한글')) for row in matches}]
        if missing:
            report.append({'law': base, 'not_returned': missing, 'note': '해당 하위법령의 존재 및 별도 명칭 여부 확인 필요'})
    return docs, report


def collect_case_index(queries, oc):
    results, seen = [], set()
    for query in queries:
        page = 1
        while True:
            root = fetch_xml('lawSearch.do', {'target': 'ntsCgmExpc', 'query': query, 'display': 100, 'page': page}, oc)
            total = root.findtext('totalCnt')
            if total is None:
                raise SourceError('해석례 목록 응답이 올바르지 않습니다. 별도 서비스 승인을 확인하세요.')
            rows = [node for node in root if node.find('안건명') is not None]
            for row in rows:
                link = text(row, '법령해석상세링크')
                if link.startswith('http://'):
                    link = 'https://' + link[7:]
                if not link:
                    continue
                official_url(link)
                if link in seen:
                    continue
                seen.add(link)
                results.append({'title': text(row, '안건명'), 'source_url': link,
                    'case_number': text(row, '안건번호'), 'published_on': text(row, '해석일자'),
                    'status': 'index_only_requires_full_text', 'query': query})
            if page * 100 >= int(total):
                break
            if not rows:
                raise SourceError('해석례 목록을 파싱하지 못했습니다. 빈 자료로 저장하지 않습니다.')
            page += 1
            time.sleep(0.25)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plan', action='store_true', help='API 호출 없이 수집 대상 표시')
    parser.add_argument('--law', action='append', help='특정 법률명만 수집 (복수 지정 가능)')
    parser.add_argument('--case-query', action='append', help='국세청 해석례 색인 수집. 본문은 별도 검토·입력')
    parser.add_argument('--output', type=Path, default=ROOT / 'data' / 'collected_laws.jsonl')
    args = parser.parse_args()
    manifest = json.loads((ROOT / 'data/tax_sources.json').read_text(encoding='utf-8-sig'))
    names = args.law or manifest['laws']
    if args.plan:
        print(f'법률 {len(names)}종 및 각 시행령·시행규칙 (현행 API 응답 기준)')
        print('\n'.join(names))
        return 0
    from dotenv import load_dotenv
    load_dotenv(ROOT / '.env')
    oc = os.environ.get('LAW_API_OC')
    if not oc:
        parser.error('LAW_API_OC가 필요합니다. docs/rag-data.md의 발급·설정 방법을 확인하세요.')
    try:
        if args.case_query:
            if args.output.name == 'collected_laws.jsonl':
                args.output = args.output.with_name('case_index.jsonl')
            docs = collect_case_index(args.case_query, oc)
            report = [{'note': '색인은 상담 근거가 아닙니다. 공개 원문 본문을 확보·검토한 뒤 별도 적재하세요.', 'count': len(docs)}]
        else:
            docs, report = collect_laws(names, oc)
    except SourceError as exc:
        print(f'수집 중단: {exc}', file=sys.stderr)
        return 1
    except ValueError:
        print('수집 중단: 원문의 날짜·출처·본문 형식 검증에 실패했습니다. 결과를 저장하지 않습니다.', file=sys.stderr)
        return 1
    args.output.parent.mkdir(parents=True, exist_ok=True)
    staging = args.output.with_suffix(args.output.suffix + '.partial')
    staging.write_text(''.join(json.dumps(doc, ensure_ascii=False) + '\n' for doc in docs), encoding='utf-8')
    staging.replace(args.output)
    args.output.with_suffix('.report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'수집 결과 {len(docs)}건 저장. DB 적재/임베딩 호출은 하지 않았습니다.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
