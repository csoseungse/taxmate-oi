"""부가세 신고 준비와 홈택스 직접 제출 후 사용자 접수정보 기록.

홈택스 인증정보를 수집하거나 최종 제출을 대신 실행하지 않습니다.
"""
import csv
import io
import json
import re
from datetime import date, datetime, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.db import supabase
from app.members import current_member

HOMETAX_URL = "https://www.hometax.go.kr/"
NOTICE = "장부를 집계한 신고 검토자료입니다. 홈택스 전자신고 파일이나 확정 신고서가 아닙니다. 최종 신고·납부는 홈택스에서 직접 확인하세요."
FIELDS = "id,tx_date,tx_type,vendor_name,category,supply_amount,vat_amount,total_amount,payment_method,is_deductible,memo"


def private_response(response: Response):
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(prefix="/vat", tags=["부가세 신고"], dependencies=[Depends(private_response)])


class FilingPeriod(BaseModel):
    model_config = ConfigDict(extra="forbid")
    period_start: date
    period_end: date

    @model_validator(mode="after")
    def validate_period(self):
        if self.period_end < self.period_start or (self.period_end - self.period_start).days > 365:
            raise ValueError("과세기간은 시작일 이후 366일 이내로 지정하세요.")
        if self.period_start.year < 2000 or self.period_end.year > date.today().year + 1:
            raise ValueError("지원하는 과세기간 범위를 벗어났습니다.")
        return self


class Revision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1)


class ReadyChecks(Revision):
    business_details_checked: Literal[True]
    outside_ledger_checked: Literal[True]
    tax_treatment_checked: Literal[True]
    hometax_data_checked: Literal[True]
    attachments_checked: Literal[True]
    no_activity_confirmed: bool = False


class ReceiptReport(Revision):
    receipt_number: str = Field(min_length=8, max_length=60, pattern=r"^[A-Za-z0-9-]+$")
    receipt_date: date
    business_number: str = Field(pattern=r"^[0-9]{10}$")
    period_start: date
    period_end: date
    reported_tax_amount: int = Field(ge=-999_999_999_999, le=999_999_999_999)
    receipt_checked: Literal[True]

    @model_validator(mode="after")
    def validate_receipt_date(self):
        if self.receipt_date > date.today():
            raise ValueError("접수일은 미래 날짜일 수 없습니다.")
        return self


def db_execute(query):
    try:
        return query.execute()
    except Exception as exc:
        if getattr(exc, "code", None) == "23505":
            raise HTTPException(409, "같은 과세기간의 진행 내역 또는 이미 등록된 접수번호가 있습니다. 기존 내역을 확인하세요.") from None
        raise HTTPException(503, "신고자료를 처리하지 못했습니다. DB 연결과 부가세 신고 스키마 적용을 확인하세요.") from None


def read_transactions(member_id, period):
    rows, offset = [], 0
    while True:
        query = (supabase.table("transactions").select(FIELDS).eq("user_id", member_id)
                 .gte("tx_date", period.period_start.isoformat()).lte("tx_date", period.period_end.isoformat())
                 .order("id").range(offset, offset + 499))
        batch = db_execute(query).data or []
        rows.extend(batch)
        if len(batch) < 500:
            return rows
        offset += 500


def build_report(member, period, rows):
    summary = dict(sales_count=0, purchase_count=0, sales_supply=0, sales_vat=0,
                   sales_total=0, purchase_supply=0, purchase_vat=0, purchase_total=0,
                   marked_deductible_vat=0, marked_nondeductible_vat=0)
    issues = []
    for row in rows:
        if row.get("tx_type") not in ("매출", "매입"):
            issues.append("거래 구분을 확인할 수 없는 장부가 있습니다.")
            continue
        amounts = [row.get(key) for key in ("supply_amount", "vat_amount", "total_amount")]
        if any(type(value) is not int or value < 0 for value in amounts) or amounts[0] + amounts[1] != amounts[2]:
            issues.append("공급가액·세액·합계가 불일치하는 장부가 있습니다. 장부를 정정해 주세요.")
            continue
        supply, vat, total = amounts
        prefix = "sales" if row["tx_type"] == "매출" else "purchase"
        summary[prefix + "_count"] += 1
        summary[prefix + "_supply"] += supply
        summary[prefix + "_vat"] += vat
        summary[prefix + "_total"] += total
        if prefix == "purchase":
            field = "marked_deductible_vat" if row.get("is_deductible") is True else "marked_nondeductible_vat"
            summary[field] += vat
    business_number = re.sub(r"[\s-]", "", member.get("business_number") or "")
    if not re.fullmatch(r"[0-9]{10}", business_number):
        issues.append("회원정보에 사업자등록번호 10자리를 입력하고 자료를 다시 생성하세요.")
    if member.get("tax_type") == "면세사업자":
        issues.append("면세사업자는 부가세 신고 대상 여부와 겸영 여부를 별도로 확인해야 합니다.")
    summary["ledger_vat_balance"] = (summary["sales_vat"] - summary["marked_deductible_vat"]
                                      if member.get("tax_type") == "일반과세자" else None)
    warnings = [
        "등록 장부만 집계했습니다. 홈택스 매출·매입, 카드·현금영수증과 장부 외 거래를 대조하세요.",
        "기존 장부는 입력 금액을 10% 과세 거래로 나누어 저장합니다. 영세율·면세·혼합 거래와 실제 증빙 세액은 홈택스에서 재확인하세요.",
        "장부의 공제 표시가 법적 공제를 확정하지 않습니다. 불공제·가산세·각종 공제·기납부세액·환급 요건은 반영하지 않았습니다.",
    ]
    if member.get("tax_type") == "간이과세자":
        warnings.append("간이과세자는 업종별 부가가치율·공제·면제 및 연환산 요건 검토가 필요해 납부세액을 자동 계산하지 않습니다.")
    if not rows:
        warnings.append("이 기간에 등록된 장부가 없습니다. 실제 무실적을 의미하지는 않습니다.")
    if period.period_end > date.today():
        warnings.append("종료되지 않은 과세기간입니다. 제출 전 전체 기간의 자료를 다시 확인하세요.")
    return {"period_start": period.period_start.isoformat(), "period_end": period.period_end.isoformat(),
            "business": {"business_name": member["business_name"], "business_number": business_number,
                         "tax_type": member["tax_type"]},
            "summary": summary, "transactions": rows, "blocking_issues": list(dict.fromkeys(issues)),
            "warnings": warnings, "notice": NOTICE,
            "generated_at": datetime.now(timezone.utc).isoformat()}


def owned_filing(filing_id, member):
    rows = db_execute(supabase.table("vat_filings").select("*")
                      .eq("id", str(filing_id)).eq("user_id", member["id"])).data or []
    if not rows:
        raise HTTPException(404, "신고 준비 내역을 찾을 수 없습니다.")
    return rows[0]


def update_filing(filing, member, version, status, changes=None):
    if version != filing["version"]:
        raise HTTPException(409, "다른 화면에서 자료가 변경되었습니다. 새로고침 후 확인하세요.")
    now = datetime.now(timezone.utc).isoformat()
    events = (filing.get("events") or []) + [{"status": status, "at": now}]
    values = {**(changes or {}), "status": status, "version": version + 1, "updated_at": now, "events": events}
    rows = db_execute(supabase.table("vat_filings").update(values).eq("id", filing["id"])
                      .eq("user_id", member["id"]).eq("version", version).eq("status", filing["status"])).data or []
    if not rows:
        raise HTTPException(409, "자료가 변경되었습니다. 다시 불러와 주세요.")
    return rows[0]


@router.get("/connection")
def connection(member=Depends(current_member)):
    return {"mode": "hometax_manual", "automatic_submission": False, "hometax_url": HOMETAX_URL,
            "receipt_verification": "user_reported", "notice": NOTICE}


@router.post("/preview")
def preview(period: FilingPeriod, member=Depends(current_member)):
    return build_report(member, period, read_transactions(member["id"], period))


@router.post("/filings", status_code=201)
def create_filing(period: FilingPeriod, member=Depends(current_member)):
    report = preview(period, member)
    now = datetime.now(timezone.utc).isoformat()
    row = {"user_id": member["id"], **period.model_dump(mode="json"), "snapshot": report,
           "status": "draft", "version": 1, "events": [{"status": "draft", "at": now}]}
    saved = db_execute(supabase.table("vat_filings").insert(row)).data or []
    if not saved:
        raise HTTPException(503, "저장 결과를 확인하지 못했습니다. 다시 저장하기 전에 준비 내역을 새로고침해 주세요.")
    return saved[0]


@router.get("/filings")
def list_filings(limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0), member=Depends(current_member)):
    rows = db_execute(supabase.table("vat_filings").select("id,period_start,period_end,status,version,created_at,updated_at,receipt_number")
                      .eq("user_id", member["id"]).order("created_at", desc=True).range(offset, offset + limit - 1)).data or []
    return {"items": rows, "count": len(rows)}


@router.get("/filings/{filing_id}")
def get_filing(filing_id: UUID, member=Depends(current_member)):
    return owned_filing(filing_id, member)


@router.post("/filings/{filing_id}/refresh")
def refresh_filing(filing_id: UUID, request: Revision, member=Depends(current_member)):
    filing = owned_filing(filing_id, member)
    if filing["status"] not in ("draft", "ready"):
        raise HTTPException(409, "접수정보 등록·취소 후에는 검토자료를 갱신할 수 없습니다.")
    period = FilingPeriod(period_start=filing["period_start"], period_end=filing["period_end"])
    return update_filing(filing, member, request.version, "draft", {"snapshot": preview(period, member), "checks": {}})


@router.post("/filings/{filing_id}/ready")
def ready_filing(filing_id: UUID, request: ReadyChecks, member=Depends(current_member)):
    filing = owned_filing(filing_id, member)
    if filing["status"] != "draft":
        raise HTTPException(409, "작성 중인 자료만 확인 완료로 변경할 수 있습니다.")
    snapshot = filing["snapshot"]
    if snapshot["blocking_issues"]:
        raise HTTPException(422, "먼저 검토자료에 표시된 필수 확인 항목을 해결하고 자료를 갱신하세요.")
    if not snapshot["transactions"] and not request.no_activity_confirmed:
        raise HTTPException(422, "장부가 비어 있습니다. 실제 무실적 여부를 확인해 주세요.")
    return update_filing(filing, member, request.version, "ready", {"checks": request.model_dump(exclude={"version"})})


@router.post("/filings/{filing_id}/receipt")
def record_receipt(filing_id: UUID, request: ReceiptReport, member=Depends(current_member)):
    filing = owned_filing(filing_id, member)
    if filing["status"] != "ready":
        raise HTTPException(409, "자료 확인을 완료한 건만 홈택스 접수정보를 등록할 수 있습니다.")
    report = filing["snapshot"]
    if (request.business_number != report["business"]["business_number"]
            or request.period_start.isoformat() != filing["period_start"]
            or request.period_end.isoformat() != filing["period_end"]):
        raise HTTPException(422, "접수증의 사업자번호·과세기간이 이 자료와 일치하는지 확인하세요.")
    return update_filing(filing, member, request.version, "receipt_recorded", {
        "receipt_number": request.receipt_number, "receipt_date": request.receipt_date.isoformat(),
        "reported_tax_amount": request.reported_tax_amount, "receipt_verification": "user_reported",
    })


@router.post("/filings/{filing_id}/cancel")
def cancel_filing(filing_id: UUID, request: Revision, member=Depends(current_member)):
    filing = owned_filing(filing_id, member)
    if filing["status"] not in ("draft", "ready"):
        raise HTTPException(409, "이 앱에서는 홈택스 신고를 취소할 수 없습니다.")
    return update_filing(filing, member, request.version, "cancelled")


def csv_text(value):
    value = str(value or "")
    return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n")) else value


@router.get("/filings/{filing_id}/export")
def export_filing(filing_id: UUID, format: Literal["csv", "json"] = "csv", member=Depends(current_member)):
    filing = owned_filing(filing_id, member)
    headers = {"Cache-Control": "no-store", "Content-Disposition": f'attachment; filename="vat-review-{filing_id}.{format}"'}
    if format == "json":
        return Response(json.dumps(filing["snapshot"], ensure_ascii=False), media_type="application/json", headers=headers)
    stream = io.StringIO()
    writer = csv.writer(stream)
    writer.writerow(["신고 검토자료", NOTICE])
    writer.writerow(["과세기간", filing["period_start"], filing["period_end"]])
    writer.writerow(["생성시점", filing["snapshot"]["generated_at"]])
    writer.writerow(["거래일", "구분", "거래처", "분류", "공급가액", "장부 세액", "합계", "결제수단", "장부 공제표시", "메모"])
    for row in filing["snapshot"]["transactions"]:
        writer.writerow([csv_text(row.get("tx_date")), csv_text(row.get("tx_type")), csv_text(row.get("vendor_name")),
                         csv_text(row.get("category")), row.get("supply_amount"), row.get("vat_amount"), row.get("total_amount"),
                         csv_text(row.get("payment_method")), "표시됨" if row.get("is_deductible") else "표시 안 됨", csv_text(row.get("memo"))])
    return Response(stream.getvalue().encode("utf-8-sig"), media_type="text/csv; charset=utf-8", headers=headers)
