from typing import Optional, Literal
from datetime import date
from uuid import UUID
from pydantic import BaseModel, Field, model_validator


# ==============================================================================
# AI 세무 상담 요청 모델
# ==============================================================================
class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., min_length=1, max_length=4000)


class TaxAskRequest(BaseModel):
    question: str = Field(..., min_length=2, max_length=2000, pattern=r".*\S.*", example="직원 야근 식대도 부가세 공제가 되나요?")
    user_id: Optional[str] = Field(None, description="회원 UUID (선택)")
    top_k: int = Field(8, ge=1, le=12, description="검색할 법령 청크 수")
    case_k: int = Field(3, ge=0, le=6, description="추가 검색할 공개 상담·해석 사례 청크 수")
    as_of: Optional[date] = Field(None, description="세법 적용 기준일. 생략하면 오늘")
    history: list[ChatTurn] = Field(default_factory=list, max_length=6, description="현재 대화의 최근 6개 메시지")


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
    supply_amount: Optional[int] = Field(None, ge=0, le=2_147_483_647)
    vat_amount: Optional[int] = Field(None, ge=0, le=2_147_483_647)
    client_request_id: Optional[UUID] = Field(None, description="자동등록·재시도 중복 방지 ID")

    @model_validator(mode="after")
    def validate_explicit_amounts(self):
        if (self.supply_amount is None) != (self.vat_amount is None):
            raise ValueError("공급가액과 부가세를 함께 입력하세요.")
        if self.supply_amount is not None and self.supply_amount + self.vat_amount != self.total_amount:
            raise ValueError("공급가액과 부가세의 합계가 총액과 일치해야 합니다.")
        if self.total_amount > 2_147_483_647:
            raise ValueError("거래 금액이 지원 범위를 초과합니다.")
        return self

class MemberProfile(BaseModel):
    email: str = Field(..., min_length=3, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    business_name: str = Field(..., min_length=1, max_length=100, pattern=r".*\S.*")
    business_number: Optional[str] = Field(None, max_length=30)
    tax_type: Literal["간이과세자", "일반과세자", "면세사업자"] = "간이과세자"
    industry_category: Optional[str] = Field(None, max_length=100)


class MemberCreate(MemberProfile):
    username: str = Field(..., min_length=4, max_length=32, pattern=r"^[a-z0-9_]+$")
    password: str = Field(..., min_length=10, max_length=128, repr=False)


class MemberUpdate(MemberProfile):
    password: Optional[str] = Field(None, min_length=10, max_length=128, repr=False)


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=4, max_length=32, pattern=r"^[a-z0-9_]+$")
    password: str = Field(..., min_length=1, max_length=128, repr=False)
