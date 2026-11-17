from pydantic import BaseModel, Field, ConfigDict
from typing import Literal

class RegisterIn(BaseModel):
    email: str
    password: str = Field(min_length=8)
    role: Literal["buyer", "category_manager", "finance_manager"] = "buyer"

class LoginIn(BaseModel):
    email: str
    password: str

class NegotiationCreate(BaseModel):
    supplier_name: str
    product_name: str
    category: str = "General"
    quantity: int = Field(gt=0)
    quoted_unit_price: float = Field(gt=0)
    target_unit_price: float = Field(gt=0)
    walkaway_unit_price: float = Field(gt=0)
    currency: str = "INR"
    supplier_personality: Literal["aggressive", "flexible", "premium", "strategic"] = "flexible"

class MessageIn(BaseModel):
    message: str = Field(min_length=1, max_length=3000)

class NegotiationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    supplier_name: str
    product_name: str
    category: str
    quantity: int
    quoted_unit_price: float
    currency: str
    status: str
