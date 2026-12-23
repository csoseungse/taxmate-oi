"""관리자 검토 확정과 서류 수수료 주문. PG 승인 없이 paid를 설정하는 API는 없습니다."""
from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal

from app.db import supabase
from app.members import current_member, admin_member
from app import vat

admin_router = APIRouter(prefix='/admin', tags=['관리자'], dependencies=[Depends(vat.private_response)])
payment_router = APIRouter(prefix='/vat', tags=['서류 수수료'], dependencies=[Depends(vat.private_response)])
FEE_ID = 'vat_document_download'
FEE_POLICY_VERSION = 2
FEE_TIERS = (
    {'label': '확정 부가세 100만 원 이하', 'upper_tax_amount': 1_000_000, 'fee_amount': 5_000},
    {'label': '확정 부가세 100만 원 초과 ~ 200만 원 이하', 'upper_tax_amount': 2_000_000, 'fee_amount': 10_000},
    {'label': '확정 부가세 200만 원 초과', 'upper_tax_amount': None, 'fee_amount': 30_000},
)
ORDER_FIELDS = 'id,order_number,user_id,filing_id,document_revision,amount,currency,fee_settings_version,status,created_at'


class FeeUpdate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    version: int = Field(ge=1)
    fee_amount: int = Field(strict=True, ge=1, le=10_000_000)


class FinalizeTax(BaseModel):
    model_config = ConfigDict(extra='forbid')
    version: int = Field(ge=1)
    final_tax_amount: int = Field(strict=True, ge=-999_999_999_999, le=999_999_999_999)
    confirmation_note: str = Field(min_length=1, max_length=2000, pattern=r'.*\S.*')
    review_completed: Literal[True]


class RevisionRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    version: int = Field(ge=1)
    note: str = Field(min_length=1, max_length=2000, pattern=r'.*\S.*')


def execute(query):
    try:
        return query.execute()
    except Exception:
        raise HTTPException(503, '관리자·수수료 데이터를 처리하지 못했습니다. DB 연결과 관리자·결제 SQL 적용을 확인하세요.') from None


def fee_settings():
    rows = execute(supabase.table('service_fee_settings').select('*').eq('id', FEE_ID)).data or []
    if not rows:
        raise HTTPException(503, '서류 수수료 설정을 찾을 수 없습니다. 관리자·결제 SQL을 적용해 주세요.')
    return rows[0]


def document_fee(final_tax_amount):
    """확정 납부세액으로 계산하며, 무납부·환급은 첫 구간을 적용합니다."""
    if type(final_tax_amount) is not int:
        raise HTTPException(409, '확정 부가세액을 확인할 수 없습니다. 신고 자료를 다시 검토해 주세요.')
    for tier in FEE_TIERS:
        if tier['upper_tax_amount'] is None or final_tax_amount <= tier['upper_tax_amount']:
            return tier['fee_amount']


def review_filing(filing_id):
    rows = execute(supabase.table('vat_filings').select('*').eq('id', str(filing_id))).data or []
    if not rows or rows[0]['status'] not in ('ready', 'receipt_recorded'):
        raise HTTPException(404, '회원이 자료 확인을 완료한 신고 건만 검토할 수 있습니다.')
    return rows[0]


def revision(filing):
    return filing.get('document_revision', 1)


def confirmed(filing):
    return (filing['status'] in ('ready', 'receipt_recorded')
            and filing.get('final_tax_amount') is not None
            and bool(filing.get('confirmed_at')) and bool(filing.get('confirmed_by')))


def current_order(filing):
    rows = execute(supabase.table('document_payment_orders').select('*').eq('filing_id', filing['id'])
                   .eq('user_id', filing['user_id']).eq('document_revision', revision(filing))).data or []
    return rows[0] if rows else None


def verified_paid(order):
    return bool(order and order['status'] == 'paid' and order.get('provider')
                and order.get('provider_payment_id') and order.get('payment_verified_at')
                and order.get('currency') == 'KRW' and type(order.get('amount')) is int and order['amount'] > 0)


def prevent_paid_revision_change(filing):
    if verified_paid(current_order(filing)):
        raise HTTPException(409, '결제가 확인된 문서는 바로 변경·취소할 수 없습니다. 결제 취소·환불 절차를 먼저 처리해야 합니다.')


def require_paid_download(filing):
    if not confirmed(filing):
        raise HTTPException(409, '신고 자료 검토와 세액 확정 후 회원이 수수료를 결제해야 다운로드할 수 있습니다.')
    if not verified_paid(current_order(filing)):
        raise HTTPException(402, '서류 수수료 결제가 필요합니다. 다운로드 버튼에서 결제 안내를 확인하세요.')


def public_order(order):
    return {key: order.get(key) for key in ORDER_FIELDS.split(',')}


@admin_router.get('/settings/document-fee')
def get_fee(member=Depends(admin_member)):
    return {'id': FEE_ID, 'version': FEE_POLICY_VERSION, 'pricing_mode': 'vat_tiers',
            'fee_amount': None, 'fee_tiers': FEE_TIERS, 'currency': 'KRW',
            'refund_policy': '확정 세액이 0원이거나 환급(음수)이면 5,000원을 적용합니다.',
            'pg_connected': False}


@admin_router.put('/settings/document-fee')
def set_fee(request: FeeUpdate, member=Depends(admin_member)):
    raise HTTPException(409, '확정 부가세액에 따른 구간별 요금을 적용 중입니다. 단일 수수료 설정은 사용하지 않습니다.')


@admin_router.get('/vat/filings')
def review_list(limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0), member=Depends(admin_member)):
    rows = execute(supabase.table('vat_filings').select('id,user_id,period_start,period_end,status,version,snapshot,document_revision,final_tax_amount,confirmed_at,confirmed_by,confirmation_note,created_at')
                   .in_('status', ['ready', 'receipt_recorded']).order('created_at', desc=True).range(offset, offset + limit - 1)).data or []
    # 목록에 거래 전체를 중복 전송하지 않습니다. 상세 화면에서 별도로 조회합니다.
    items = [{key: value for key, value in row.items() if key != 'snapshot'} |
             {'business': row['snapshot']['business']} for row in rows]
    return {'items': items}


@admin_router.get('/vat/filings/{filing_id}')
def review_detail(filing_id: UUID, member=Depends(admin_member)):
    return review_filing(filing_id)


@admin_router.post('/vat/filings/{filing_id}/finalize')
def finalize(filing_id: UUID, request: FinalizeTax, member=Depends(admin_member)):
    filing = review_filing(filing_id)
    if not request.review_completed or filing['snapshot'].get('blocking_issues'):
        raise HTTPException(422, '필수 확인 항목을 해결하고 검토 완료를 체크해 주세요.')
    if request.version != filing['version']:
        raise HTTPException(409, '검토 중 자료가 변경되었습니다. 최신 자료를 다시 확인하세요.')
    prevent_paid_revision_change(filing)
    now = datetime.now(timezone.utc).isoformat()
    events = (filing.get('events') or []) + [{'status': filing['status'], 'kind': 'tax_confirmed', 'at': now, 'actor': member['id']}]
    rows = execute(supabase.table('vat_filings').update({
        'final_tax_amount': request.final_tax_amount, 'confirmed_at': now, 'confirmed_by': member['id'],
        'confirmation_note': request.confirmation_note.strip(), 'document_revision': revision(filing) + 1,
        'version': request.version + 1, 'updated_at': now, 'events': events,
    }).eq('id', str(filing_id)).eq('version', request.version).eq('status', filing['status'])).data or []
    if not rows:
        raise HTTPException(409, '다른 화면에서 자료가 변경되었습니다. 다시 불러와 주세요.')
    return rows[0]


@admin_router.get('/payments')
def payment_list(limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0), member=Depends(admin_member)):
    rows = execute(supabase.table('document_payment_orders').select(ORDER_FIELDS).order('created_at', desc=True).range(offset, offset + limit - 1)).data or []
    return {'items': [public_order(row) for row in rows], 'pg_connected': False}


@admin_router.post('/vat/filings/{filing_id}/request-revision')
def request_revision(filing_id: UUID, request: RevisionRequest, member=Depends(admin_member)):
    filing = review_filing(filing_id)
    if filing['status'] != 'ready':
        raise HTTPException(409, '접수정보 등록 후에는 보완 요청으로 작성 상태를 되돌릴 수 없습니다.')
    if request.version != filing['version']:
        raise HTTPException(409, '자료가 변경되었습니다. 최신 자료를 다시 확인하세요.')
    prevent_paid_revision_change(filing)
    now = datetime.now(timezone.utc).isoformat()
    events = (filing.get('events') or []) + [{'status': 'draft', 'kind': 'revision_requested',
                                            'at': now, 'actor': member['id'], 'note': request.note.strip()}]
    rows = execute(supabase.table('vat_filings').update({
        'status': 'draft', 'checks': {}, 'version': request.version + 1,
        'document_revision': revision(filing) + 1, 'final_tax_amount': None,
        'confirmed_at': None, 'confirmed_by': None, 'confirmation_note': None,
        'updated_at': now, 'events': events,
    }).eq('id', str(filing_id)).eq('version', request.version).eq('status', filing['status'])).data or []
    if not rows:
        raise HTTPException(409, '다른 화면에서 자료가 변경되었습니다. 다시 불러와 주세요.')
    return rows[0]


@admin_router.get('/vat/filings/{filing_id}/downloads')
def download_history(filing_id: UUID, member=Depends(admin_member)):
    # 보완 요청으로 작성 중인 신고도 이전 다운로드 기록은 조회할 수 있습니다.
    rows = execute(supabase.table('vat_filings').select('id').eq('id', str(filing_id))).data or []
    if not rows:
        raise HTTPException(404, '신고 내역을 찾을 수 없습니다.')
    rows = execute(supabase.table('document_download_events')
                   .select('id,filing_id,user_id,document_revision,format,created_at')
                   .eq('filing_id', str(filing_id)).order('created_at', desc=True).range(0, 99)).data or []
    return {'items': rows}


def record_download(filing, format):
    rows = execute(supabase.table('document_download_events').insert({
        'filing_id': filing['id'], 'user_id': filing['user_id'],
        'document_revision': revision(filing), 'format': format,
    })).data or []
    if not rows:
        raise HTTPException(503, '다운로드 이력을 저장하지 못했습니다. 잠시 후 다시 시도하세요.')


@payment_router.post('/filings/{filing_id}/checkout')
def checkout(filing_id: UUID, member=Depends(current_member)):
    filing = vat.owned_filing(filing_id, member)
    if not confirmed(filing):
        raise HTTPException(409, '신고 자료 검토와 세액 확정 후 회원이 수수료 결제를 진행할 수 있습니다.')
    order = current_order(filing)
    reused_order = order is not None
    if not order:
        amount = document_fee(filing['final_tax_amount'])
        order_id = uuid4()
        order = {'id': str(order_id), 'order_number': 'VAT-' + order_id.hex[:20].upper(),
                 'user_id': member['id'], 'filing_id': filing['id'], 'document_revision': revision(filing),
                 'amount': amount, 'currency': 'KRW', 'fee_settings_version': FEE_POLICY_VERSION, 'status': 'pending'}
        try:
            saved = supabase.table('document_payment_orders').insert(order).execute().data or []
            if not saved:
                raise RuntimeError('No inserted order')
            order = saved[0]
        except Exception as exc:
            if getattr(exc, 'code', None) == '23505':
                order = current_order(filing)
                reused_order = True
                if not order:
                    raise HTTPException(409, '다른 화면에서 결제 안내를 준비 중입니다. 다시 시도하세요.') from None
            else:
                raise HTTPException(503, '결제 대기 주문을 만들지 못했습니다. 잠시 후 다시 시도하세요.') from None
    return {'order': public_order(order), 'final_tax_amount': filing['final_tax_amount'],
            'fee_notice': ('기존 주문의 수수료 금액을 유지합니다.' if reused_order else
                           '확정 부가세액 100만 원 이하 5,000원, 200만 원 이하 10,000원, 200만 원 초과 30,000원입니다. 0원·환급은 5,000원입니다.'),
            'pg_connected': False, 'can_download': verified_paid(order),
            'message': 'PG 미연결 상태입니다. 현재는 결제 대기 주문만 생성되며 실제 청구·승인·다운로드는 진행되지 않습니다.'}


@admin_router.get('/vat/filings/{filing_id}/transactions/{transaction_id}/attachments')
def review_files(filing_id: UUID, transaction_id: int, member=Depends(admin_member)):
    from app.evidence import PUBLIC_FIELDS, public_file
    filing = review_filing(filing_id)
    ids = {str(row['id']) for row in filing['snapshot']['transactions']}
    if str(transaction_id) not in ids:
        raise HTTPException(404, '해당 신고 스냅샷의 거래가 아닙니다.')
    rows = execute(supabase.table('ledger_attachments').select(PUBLIC_FIELDS)
                   .eq('user_id', filing['user_id']).eq('transaction_id', transaction_id).order('created_at')).data or []
    return {'items': [public_file(row) for row in rows]}


@admin_router.get('/vat/filings/{filing_id}/attachments/{file_id}/content')
def review_file_content(filing_id: UUID, file_id: UUID, member=Depends(admin_member)):
    from app import evidence
    filing = review_filing(filing_id)
    rows = execute(supabase.table('ledger_attachments').select('transaction_id').eq('id', str(file_id)).eq('user_id', filing['user_id'])).data or []
    ids = {str(row['id']) for row in filing['snapshot']['transactions']}
    if not rows or str(rows[0]['transaction_id']) not in ids:
        raise HTTPException(404, '해당 신고 스냅샷의 증빙이 아닙니다.')
    return evidence.download_file(file_id, {'id': filing['user_id']})
