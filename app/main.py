import hashlib
import json
from typing import Optional, Literal
from fastapi import FastAPI, HTTPException, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pathlib import Path

from app.members import router as members_router, current_member
from app.db import supabase
from app.models import TaxAskRequest, LedgerCreateRequest
from app.rag import ask_tax_rag, KnowledgeUnavailable
from app.vat import router as vat_router
from app.evidence import router as evidence_router
from app.receipt_ai import router as receipt_ai_router
from app.admin_billing import admin_router, payment_router

# ==============================================================================
# 1. FastAPI 앱 생성 및 CORS 설정
# ==============================================================================
app = FastAPI(
    title="TaxMate AI API Server",
    description="소상공인 AI 세무 상담(RAG) 및 간편 장부·예상 세액 계산 API",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(members_router)
app.include_router(vat_router)
app.include_router(evidence_router)
app.include_router(receipt_ai_router)
app.include_router(admin_router)
app.include_router(payment_router)

FRONTEND_INDEX = Path(__file__).resolve().parent.parent / "frontend" / "index.html"
app.mount("/assets", StaticFiles(directory=FRONTEND_INDEX.parent / "assets"), name="assets")


# ==============================================================================
# 2. API 엔드포인트 구현
# ==============================================================================
@app.get("/", include_in_schema=False)
def serve_frontend():
    return FileResponse(FRONTEND_INDEX)


@app.get("/health", tags=["시스템"])
def health_check():
    """서버 정상 작동 여부를 확인합니다."""
    return {"status": "OK", "service": "TaxMate AI API"}


@app.post("/tax/ask", tags=["AI 세무 상담"])
def ask_tax_ai(req: TaxAskRequest, member=Depends(current_member)):
    """app/rag.py의 RAG 파이프라인을 호출하여 근거 기반 AI 세무 상담 답변을 반환합니다."""
    try:
        return ask_tax_rag(
            question=req.question,
            user_id=member["id"],
            top_k=req.top_k,
            case_k=req.case_k,
            as_of=req.as_of,
            history=req.history,
        )
    except KnowledgeUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    except Exception:
        raise HTTPException(status_code=502, detail="AI 상담 처리에 실패했습니다. 잠시 후 다시 시도해 주세요.") from None


@app.get("/tax/knowledge/status", tags=["AI 세무 상담"])
def knowledge_status(member=Depends(current_member)):
    """실제 적재된 공개 자료 현황. DB/AI 정상 동작 전체를 보장하지 않습니다."""
    try:
        groups = supabase.rpc("tax_knowledge_status", {}).execute().data or []
        return {"groups": groups, "note": "적재 현황이며 전체 세법·사례의 완전성이나 최신성을 보장하지 않습니다."}
    except Exception:
        raise HTTPException(503, "자료 현황을 조회하지 못했습니다. RAG 스키마 적용 및 DB 연결을 확인해 주세요.") from None


@app.post("/ledger/create", tags=["간편 장부"])
def create_ledger(item: LedgerCreateRequest, member=Depends(current_member)):
    """매출 또는 매입 내역을 간편 장부(transactions)에 등록합니다."""
    try:
        supply_amount = item.supply_amount if item.supply_amount is not None else round(item.total_amount / 1.1)
        vat_amount = item.total_amount - supply_amount

        row = {
            "tx_date": item.tx_date.isoformat(),
            "tx_type": item.tx_type,
            "vendor_name": item.vendor_name,
            "category": item.category,
            "supply_amount": supply_amount,
            "vat_amount": vat_amount,
            "total_amount": item.total_amount,
            "payment_method": item.payment_method,
            "is_deductible": item.is_deductible if item.tx_type == "매입" else False,
            "memo": item.memo,
        }
        row["user_id"] = member["id"]

        if item.client_request_id:
            row["client_request_id"] = str(item.client_request_id)
            row["request_hash"] = hashlib.sha256(json.dumps(row, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
            prior = supabase.table("transactions").select("*").eq("user_id", member["id"]).eq("client_request_id", str(item.client_request_id)).execute().data or []
            if prior:
                if prior[0].get("request_hash") != row["request_hash"]:
                    raise HTTPException(409, "같은 증빙으로 이미 등록된 거래입니다. 기존 거래 내역을 확인하세요.")
                return {"message": "이미 등록된 장부입니다.", "data": prior[0]}
        try:
            res = supabase.table("transactions").insert(row).execute()
        except Exception as exc:
            if item.client_request_id and getattr(exc, "code", None) == "23505":
                raise HTTPException(409, "등록 중이거나 이미 등록된 증빙입니다. 목록을 확인한 뒤 다시 시도하세요.") from None
            raise
        return {"message": "장부 등록 완료", "data": res.data[0] if res.data else row}
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=503, detail="장부 등록에 실패했습니다. DB 연결·스키마 설정을 확인하세요.") from None


@app.get("/ledger/list", tags=["간편 장부"])
def list_ledger(user_id: Optional[str] = None, limit: int = 50, member=Depends(current_member)):
    """등록된 매출·매입 장부 목록을 최신순으로 조회합니다."""
    try:
        query = supabase.table("transactions").select("*").order("tx_date", desc=True).limit(limit)
        query = query.eq("user_id", member["id"])
        res = query.execute()
        return {"count": len(res.data or []), "items": res.data or []}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"장부 조회 실패: {e}")


@app.get("/tax/estimate", tags=["예상 세액 계산"])
def estimate_vat(
    tax_type: Literal["간이과세자", "일반과세자"] = "일반과세자",
    user_id: Optional[str] = None,
    member=Depends(current_member),
):
    """저장된 매출·매입 장부 데이터를 바탕으로 예상 부가가치세를 계산합니다."""
    try:
        query = supabase.table("transactions").select("*")
        query = query.eq("user_id", member["id"])
        rows = query.execute().data or []

        total_sales = sum(r["total_amount"] for r in rows if r["tx_type"] == "매출")
        sales_vat = sum(r["vat_amount"] for r in rows if r["tx_type"] == "매출")
        total_purchase = sum(r["total_amount"] for r in rows if r["tx_type"] == "매입")
        deductible_vat = sum(
            r["vat_amount"] for r in rows if r["tx_type"] == "매입" and r.get("is_deductible")
        )

        if tax_type == "간이과세자":
            if total_sales < 104_000_000:
                estimated_vat = 0
                note = "매출액 1억 400만 원 미만 간이과세자로 납부면제 대상입니다. (단, 1월 확정신고는 필수!)"
            else:
                estimated_vat = max(0, round(total_sales * 0.03) - round(total_purchase * 0.005))
                note = "간이과세자 업종별 부가가치율(예시 30%) 기준 단순 추정치입니다."
        else:
            estimated_vat = max(0, sales_vat - deductible_vat)
            note = "일반과세자 기준(매출세액 - 공제 가능 매입세액) 단순 추정치입니다."

        return {
            "tax_type": tax_type,
            "total_sales": total_sales,
            "sales_vat": sales_vat,
            "total_purchase": total_purchase,
            "deductible_purchase_vat": deductible_vat,
            "estimated_vat_to_pay": estimated_vat,
            "note": note,
            "disclaimer": "본 계산 결과는 참고용이며 실제 납부세액은 홈택스 신고 기준을 따릅니다.",
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"예상 세액 계산 실패: {e}")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
