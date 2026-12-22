from typing import Optional, Literal
from datetime import date
from pydantic import BaseModel, Field


# ==============================================================================
# AI 세무 상담 요청 모델
# ==============================================================================
class TaxAskRequest(BaseModel):
    question: str = Field(..., example="직원 야근 식대도 부가세 공제가 되나요?")
    user_id: Optional[str] = Field(None, description="회원 UUID (선택)")
    top_k: int = Field(3, ge=1, le=10, description="검색할 유사 세법 조문 개수")


# ==============================================================================
# 간편 장부 등록 요청 모델
# ==============================================================================
class LedgerCreateRequest(BaseModel):
    user_id: Optional[str] = Field(None, description="회원 UUID (선택)")
    tx_date: date = Field(..., example="2026-12-22")
    tx_type: Literal["매출", "매입"] = Field(..., example="매입")
    vendor_name: Optional[str] = Field(None, example="OO식당")
    category: Optional[str] = Field("기타", example="식대")
    total_amount: int = Field(..., gt=0, example=55000, description="부가세 포함 총 결제 금액")
    payment_method: str = Field("사업용카드", example="사업용카드")
    is_deductible: bool = Field(True, description="부가세 매입세액 공제 가능 여부")
    memo: Optional[str] = Field(None, example="직원 야근 식대")