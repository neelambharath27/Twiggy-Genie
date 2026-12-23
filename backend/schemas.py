"""Typed public tool result schemas. Extra metadata is preserved."""
from pydantic import BaseModel, ConfigDict
class Output(BaseModel):
    model_config=ConfigDict(extra='allow')
class Dish(Output):
    id:str
    restaurant_id:str
    name:str
    veg_type:str
    jain_friendly:bool
    spice_level:int
    allergens:list[str]
    price:int
    prep_minutes:int
    rating:float
    eta_minutes:int
    restaurant_name:str
class Restaurant(Output):
    id:str
    name:str
    city:str
    cuisine:str
    lat:float
    lng:float
    rating:float
    open_hours:str
    is_open:bool
    price_band:int
class SearchResult(Output):
    restaurants:list[Restaurant]
    dishes:list[Dish]
class MenuResult(Output):
    restaurant:Restaurant
    dishes:list[Dish]
class CartItem(Dish):
    dish_id:str
    quantity:int
    line_total:int
class CartResult(Output):
    items:list[CartItem]
    total:int
    budget:int
    eta_minutes:int
    currency:str
class PreviewResult(CartResult):
    confirmation_id:str
    expires_at:float
    high_value_confirmation_required:bool
    address:str
    requires_confirmation:bool
class OrderResult(CartResult):
    order_id:str
    status:str
    placed_at:float
    address:str
