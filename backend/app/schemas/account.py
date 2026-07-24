from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict


class CustomerContact(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    customer_id: int
    name: str
    email: str
    role: str
    is_primary: bool = False


class Subscription(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    customer_id: int
    arr_usd: Decimal
    renewal_date: date
    churn_risk: Literal["low", "medium", "high"]


class Product(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    category: str
    current_version: str


class CustomerProduct(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    customer_id: int
    product_id: int
    environment: Literal["production", "staging", "development"]
    sla_tier: Literal["standard", "gold", "platinum_24x7"]
    product: Product
