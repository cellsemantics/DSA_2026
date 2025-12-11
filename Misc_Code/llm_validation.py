"""
Pydantic Validation Models for LLM Forecasts

Strict validation to prevent calculation errors and ensure data integrity.
"""
from pydantic import BaseModel, Field, field_validator, model_validator
from typing import List, Optional, Set
import re

class ForecastItem(BaseModel):
    """
    Strict validation model for a single product forecast from LLM.
    LLM only provides demand forecasting - all other calculations are done deterministically.
    """
    item_code: str = Field(..., min_length=1, description="Item code - must match input data exactly")
    item_description: str = Field(..., min_length=1, description="Item description")
    forecasted_demand: int = Field(..., ge=0, description="Forecasted demand quantity (must be non-negative integer)")
    reasoning: str = Field(..., min_length=50, description="Detailed reasoning (minimum 50 characters)")
    
    @field_validator('item_code')
    @classmethod
    def validate_item_code(cls, v: str) -> str:
        """Ensure item_code is not empty and properly formatted."""
        v = str(v).strip()
        if not v:
            raise ValueError("item_code cannot be empty")
        return v
    
    @field_validator('forecasted_demand')
    @classmethod
    def validate_forecasted_demand(cls, v) -> int:
        """Ensure forecasted_demand is a valid non-negative integer."""
        try:
            qty = int(float(str(v)))  # Handle "10.0" -> 10
            if qty < 0:
                raise ValueError("forecasted_demand must be non-negative")
            return qty
        except (ValueError, TypeError):
            raise ValueError(f"forecasted_demand must be a valid integer, got: {v}")
    
    @field_validator('reasoning')
    @classmethod
    def validate_reasoning(cls, v: str) -> str:
        """Ensure reasoning is detailed and not empty."""
        v = str(v).strip()
        if len(v) < 50:
            raise ValueError(f"reasoning must be at least 50 characters, got {len(v)}")
        return v

class ForecastBatch(BaseModel):
    """
    Validation model for a batch of forecasts.
    Ensures all items are valid and prevents hallucination.
    """
    items: List[ForecastItem] = Field(..., min_length=1, description="List of forecast items")
    allowed_item_codes: Set[str] = Field(..., description="Set of valid item codes from input data")
    
    @model_validator(mode='after')
    def validate_no_hallucination(self):
        """Ensure all item_codes exist in input data (prevent hallucination)."""
        invalid_codes = []
        for item in self.items:
            if item.item_code not in self.allowed_item_codes:
                invalid_codes.append(item.item_code)
        
        if invalid_codes:
            raise ValueError(
                f"Hallucinated item codes detected (not in input data): {invalid_codes[:5]}. "
                f"Only {len(self.allowed_item_codes)} item codes are valid."
            )
        
        return self
    
    @model_validator(mode='after')
    def validate_unique_item_codes(self):
        """Ensure no duplicate item codes in batch."""
        item_codes = [item.item_code for item in self.items]
        duplicates = [code for code in set(item_codes) if item_codes.count(code) > 1]
        
        if duplicates:
            raise ValueError(f"Duplicate item codes in batch: {duplicates}")
        
        return self

class BudgetAllocationItem(BaseModel):
    """
    Validation model for budget allocation calculations.
    Ensures all calculations are correct.
    """
    item_code: str = Field(..., min_length=1)
    recommended_qty: int = Field(..., ge=0)
    avg_cost_price_aed: float = Field(..., ge=0, description="Average cost price (must be non-negative)")
    adjusted_qty: int = Field(..., ge=0)
    qty_to_order: int = Field(..., ge=0)
    budget_allocation: float = Field(..., ge=0, description="Budget allocated (must be non-negative)")
    budget_per_sku: float = Field(..., ge=0, description="Budget per SKU (recommended_qty * avg_cost)")
    budget_fraction: float = Field(..., ge=0, le=1, description="Fraction of total budget (0-1)")
    
    @model_validator(mode='after')
    def validate_budget_calculations(self):
        """Validate that budget calculations are mathematically correct."""
        # Budget per SKU should be recommended_qty * avg_cost_price_aed
        expected_budget_per_sku = self.recommended_qty * self.avg_cost_price_aed
        if abs(self.budget_per_sku - expected_budget_per_sku) > 0.01:  # Allow small floating point differences
            raise ValueError(
                f"Budget per SKU calculation error for {self.item_code}: "
                f"Expected {expected_budget_per_sku:.2f}, got {self.budget_per_sku:.2f}. "
                f"Formula: recommended_qty ({self.recommended_qty}) * avg_cost_price_aed ({self.avg_cost_price_aed})"
            )
        
        # Budget allocation should be qty_to_order * avg_cost_price_aed
        expected_budget_allocation = self.qty_to_order * self.avg_cost_price_aed
        if abs(self.budget_allocation - expected_budget_allocation) > 0.01:
            raise ValueError(
                f"Budget allocation calculation error for {self.item_code}: "
                f"Expected {expected_budget_allocation:.2f}, got {self.budget_allocation:.2f}. "
                f"Formula: qty_to_order ({self.qty_to_order}) * avg_cost_price_aed ({self.avg_cost_price_aed})"
            )
        
        return self

def validate_forecast_item(item_dict: dict, allowed_item_codes: Set[str]) -> ForecastItem:
    """
    Validate a single forecast item with strict Pydantic validation.
    
    Args:
        item_dict: Dictionary with forecast data
        allowed_item_codes: Set of valid item codes from input
    
    Returns:
        Validated ForecastItem
    
    Raises:
        ValueError: If validation fails
    """
    # Check item_code exists in allowed set
    item_code = str(item_dict.get('item_code', '')).strip()
    if item_code not in allowed_item_codes:
        raise ValueError(
            f"Item code '{item_code}' not found in input data. "
            f"This is a hallucination - LLM generated a non-existent item code."
        )
    
    # Create and validate ForecastItem
    try:
        forecast_item = ForecastItem(**item_dict)
        return forecast_item
    except Exception as e:
        raise ValueError(f"Validation failed for item_code '{item_code}': {str(e)}")

def validate_forecast_batch(items: List[dict], allowed_item_codes: Set[str]) -> List[ForecastItem]:
    """
    Validate a batch of forecast items.
    
    Args:
        items: List of dictionaries with forecast data
        allowed_item_codes: Set of valid item codes from input
    
    Returns:
        List of validated ForecastItem objects
    
    Raises:
        ValueError: If validation fails
    """
    validated_items = []
    errors = []
    
    for idx, item_dict in enumerate(items):
        try:
            validated_item = validate_forecast_item(item_dict, allowed_item_codes)
            validated_items.append(validated_item)
        except ValueError as e:
            errors.append(f"Row {idx + 1}: {str(e)}")
    
    if errors:
        raise ValueError(f"Validation errors:\n" + "\n".join(errors[:10]))
    
    # Validate batch-level constraints
    try:
        batch = ForecastBatch(items=validated_items, allowed_item_codes=allowed_item_codes)
        return batch.items
    except Exception as e:
        raise ValueError(f"Batch validation failed: {str(e)}")

def validate_budget_allocation(item_dict: dict) -> BudgetAllocationItem:
    """
    Validate budget allocation calculations for a single item.
    
    Args:
        item_dict: Dictionary with budget allocation data
    
    Returns:
        Validated BudgetAllocationItem
    
    Raises:
        ValueError: If calculations are incorrect
    """
    try:
        allocation_item = BudgetAllocationItem(**item_dict)
        return allocation_item
    except Exception as e:
        item_code = item_dict.get('item_code', 'UNKNOWN')
        raise ValueError(f"Budget allocation validation failed for {item_code}: {str(e)}")


