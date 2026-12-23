"""회원 소유 거래의 증빙을 비공개 Supabase Storage에 보관합니다."""
import hashlib
import json
import re
from urllib.parse import quote, unquote
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Path, Request, Response
from starlette.concurrency import run_in_threadpool

from app.db import supabase
from app.members import current_member

router = APIRouter(tags=['장부 증빙'])
BUCKET = 'ledger-evidence'
MAX_BYTES = 10 * 1024 * 1024
MAX_FILES = 10
FORMATS = {'.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png', '.webp': 'image/webp', '.pdf': 'application/pdf'}
PUBLIC_FIELDS = 'id,transaction_id,original_name,content_type,size_bytes,status,created_at'


def execute(query):
    try:
        return query.execute()
    except Exception as exc:
        if getattr(exc, 'code', None) == '23505':
            raise HTTPException(409, '동일한 파일 업로드가 진행 중입니다. 증빙 목록을 확인하세요.') from None
        if getattr(exc, 'code', None) == 'P0001':
            raise HTTPException(409, '거래당 증빙은 처리 중인 파일을 포함해 최대 10개입니다.') from None
        raise HTTPException(503, '증빙 메타데이터 처리에 실패했습니다. 증빙 SQL 적용과 DB 연결을 확인하세요.') from None


def own_transaction(transaction_id, member):
    rows = execute(supabase.table('transactions').select('id').eq('id', transaction_id).eq('user_id', member['id'])).data or []
    if not rows:
        raise HTTPException(404, '거래를 찾을 수 없습니다.')


def public_file(row):
    return {key: row.get(key) for key in PUBLIC_FIELDS.split(',')}


async def read_upload(request):
    declared = request.headers.get('Content-Type', '').split(';')[0].lower()
    length = request.headers.get('Content-Length')
    if length and (not length.isdigit() or int(length) > MAX_BYTES):
        raise HTTPException(413, '파일당 최대 10MB까지 첨부할 수 있습니다.')
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_BYTES:
            raise HTTPException(413, '파일당 최대 10MB까지 첨부할 수 있습니다.')
        data.extend(chunk)
    data = bytes(data)
    name, _, content_type = validate_file(request.headers.get('X-File-Name'), data, declared)
    return name, data, content_type


def validate_file(name, data, declared_type):
    name = unquote(name or '').replace('\\', '/').split('/')[-1]
    name = re.sub(r'[\x00-\x1f\x7f]', '', name).strip()[:180]
    suffix = '.' + name.rsplit('.', 1)[-1].lower() if '.' in name else ''
    if not name or suffix not in FORMATS:
        raise HTTPException(415, 'JPG·PNG·WebP 사진 또는 PDF만 첨부할 수 있습니다.')
    if not data:
        raise HTTPException(422, '빈 파일은 첨부할 수 없습니다.')
    if len(data) > MAX_BYTES:
        raise HTTPException(413, '파일당 최대 10MB까지 첨부할 수 있습니다.')
    actual = None
    if data.startswith(b'\xff\xd8\xff'):
        actual = 'image/jpeg'
    elif data.startswith(b'\x89PNG\r\n\x1a\n'):
        actual = 'image/png'
    elif len(data) >= 12 and data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        actual = 'image/webp'
    elif data.startswith(b'%PDF-') and b'%%EOF' in data[-2048:]:
        actual = 'application/pdf'
    expected = FORMATS[suffix]
    if actual != expected or declared_type not in (expected, 'application/octet-stream', ''):
        raise HTTPException(415, '확장자·파일 형식·전송 형식이 일치하지 않습니다.')
    return name, suffix, expected


def own_file(file_id, member):
    rows = execute(supabase.table('ledger_attachments').select('*').eq('id', str(file_id)).eq('user_id', member['id'])).data or []
    if not rows:
        raise HTTPException(404, '증빙을 찾을 수 없습니다.')
    return rows[0]


def remove_file(row, member):
    # 정리 도중 실패하면 deleting 행을 유지해 재시도할 수 있습니다.
    execute(supabase.table('ledger_attachments').update({'status': 'deleting'}).eq('id', row['id']).eq('user_id', member['id']))
    try:
        supabase.storage.from_(BUCKET).remove([row['storage_path']])
    except Exception:
        raise HTTPException(503, '파일 삭제를 완료하지 못했습니다. 같은 증빙의 삭제를 다시 시도해 주세요.') from None
    execute(supabase.table('ledger_attachments').delete().eq('id', row['id']).eq('user_id', member['id']))


def save_file(transaction_id, member, upload_id, name, data, content_type):
    digest = hashlib.sha256(data).hexdigest()
    existing = execute(supabase.table('ledger_attachments').select('*').eq('id', str(upload_id))).data or []
    if existing:
        row = existing[0]
        if row['user_id'] != member['id'] or row['transaction_id'] != transaction_id:
            raise HTTPException(409, '새 업로드 식별자로 다시 시도해 주세요.')
        if row['content_hash'] != digest:
            raise HTTPException(409, '같은 업로드 식별자로 다른 파일을 저장할 수 없습니다.')
        if row['status'] == 'ready':
            return public_file(row)
        raise HTTPException(409, '처리 중이거나 정리가 필요한 증빙입니다. 목록에서 확인 후 삭제·재첨부하세요.')
    suffix = '.' + name.rsplit('.', 1)[-1].lower()
    row = {'id': str(upload_id), 'transaction_id': transaction_id, 'user_id': member['id'],
           'original_name': name, 'content_type': content_type, 'size_bytes': len(data),
           'content_hash': digest, 'storage_path': f"{member['id']}/{transaction_id}/{upload_id}{suffix}", 'status': 'pending'}
    execute(supabase.table('ledger_attachments').insert(row))
    try:
        supabase.storage.from_(BUCKET).upload(row['storage_path'], data, file_options={'content-type': content_type, 'upsert': 'false'})
        saved = execute(supabase.table('ledger_attachments').update({'status': 'ready'}).eq('id', row['id']).eq('user_id', member['id']).eq('status', 'pending')).data or []
        if not saved:
            raise RuntimeError('Attachment reservation changed')
        return public_file(saved[0])
    except Exception:
        try:
            remove_file(row, member)
        except Exception:
            pass  # 메타데이터를 남겨 사용자가 목록에서 정리를 재시도할 수 있습니다.
        raise HTTPException(503, '장부는 유지되지만 증빙 업로드는 완료하지 못했습니다. 증빙 목록을 확인하고 파일만 재시도하세요.') from None


@router.get('/ledger/{transaction_id}/attachments')
def list_files(transaction_id: int = Path(gt=0), member=Depends(current_member)):
    own_transaction(transaction_id, member)
    rows = execute(supabase.table('ledger_attachments').select(PUBLIC_FIELDS).eq('transaction_id', transaction_id)
                   .eq('user_id', member['id']).order('created_at')).data or []
    return Response(json.dumps({'items': [public_file(row) for row in rows], 'max_files': MAX_FILES, 'max_bytes': MAX_BYTES}, ensure_ascii=False), media_type='application/json', headers={'Cache-Control': 'no-store'})


@router.post('/ledger/{transaction_id}/attachments', status_code=201)
async def upload_file(request: Request, transaction_id: int = Path(gt=0), member=Depends(current_member)):
    await run_in_threadpool(own_transaction, transaction_id, member)
    raw_id = request.headers.get('X-Upload-ID')
    try:
        upload_id = UUID(raw_id) if raw_id else uuid4()
    except ValueError:
        raise HTTPException(422, '올바른 업로드 식별자가 필요합니다.') from None
    name, data, content_type = await read_upload(request)
    result = await run_in_threadpool(save_file, transaction_id, member, upload_id, name, data, content_type)
    return Response(json.dumps(result, ensure_ascii=False), status_code=201, media_type='application/json', headers={'Cache-Control': 'no-store'})


@router.get('/ledger/attachments/{file_id}/content')
def download_file(file_id: UUID, member=Depends(current_member)):
    row = own_file(file_id, member)
    if row['status'] != 'ready':
        raise HTTPException(409, '처리 중이거나 삭제 중인 증빙입니다.')
    try:
        content = supabase.storage.from_(BUCKET).download(row['storage_path'])
    except Exception:
        raise HTTPException(503, '증빙 파일을 가져오지 못했습니다. 잠시 후 다시 시도하세요.') from None
    return Response(content, media_type=row['content_type'], headers={
        'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff',
        'Content-Security-Policy': "default-src 'none'; sandbox",
        'Content-Disposition': f"attachment; filename*=UTF-8''{quote(row['original_name'], safe='')}",
    })


@router.delete('/ledger/attachments/{file_id}', status_code=204)
def delete_file(file_id: UUID, member=Depends(current_member)):
    row = own_file(file_id, member)
    remove_file(row, member)
    return Response(status_code=204, headers={'Cache-Control': 'no-store'})


def purge_member_files(member_id):
    """회원 탈퇴 시 DB 행만 남기고 원본 파일을 고아 상태로 두지 않습니다."""
    offset, rows = 0, []
    while True:
        batch = execute(supabase.table('ledger_attachments').select('id,storage_path').eq('user_id', member_id).order('id').range(offset, offset + 499)).data or []
        rows.extend(batch)
        if len(batch) < 500:
            break
        offset += 500
    if not rows:
        return
    execute(supabase.table('ledger_attachments').update({'status': 'deleting'}).eq('user_id', member_id))
    try:
        for start in range(0, len(rows), 100):
            supabase.storage.from_(BUCKET).remove([row['storage_path'] for row in rows[start:start + 100]])
    except Exception:
        raise HTTPException(503, '회원의 증빙 파일 정리가 완료되지 않아 탈퇴를 중단했습니다. 다시 시도해 주세요.') from None
