from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator

CENTRES = {
    "Bengaluru": (12.9716, 77.5946), "Mumbai": (19.076, 72.8777),
    "Pune": (18.5204, 73.8567), "Hyderabad": (17.385, 78.4867),
    "Chennai": (13.0827, 80.2707), "Delhi": (28.6139, 77.209),
}
ALLERGENS = {"peanut", "tree_nut", "soy", "dairy", "gluten", "egg", "shellfish"}
DESSERT_TERMS = {"dessert", "desserts", "sweet", "sweets", "sweet dish", "sweet dishes",
                 "sweet food", "something sweet", "mithai", "mitha", "meetha", "meethi",
                 "मीठा", "मीठी", "मिठाई", "मिठाइयाँ", "मिठाइयां"}
ALIASES = {"peanuts": "peanut", "groundnuts": "peanut", "groundnut": "peanut",
           "moongfali": "peanut", "tree_nuts": "tree_nut", "eggs": "egg",
           "milk": "dairy", "soya": "soy"}
Diet = Literal["veg", "jain", "eggetarian", "nonveg"]



class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Profile(Input):
    city: str
    diet: Diet
    allergens: list[str] = Field(default_factory=list)
    budget: int = Field(default=500, gt=0, le=100000, strict=True)
    address: str = Field(default="", max_length=300)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)

    @field_validator("city")
    @classmethod
    def city_name(cls, value):
        city = {"bangalore": "Bengaluru", "new delhi": "Delhi"}.get(value.lower(), value.title())
        if city not in CENTRES:
            raise ValueError("Unsupported city")
        return city

    @field_validator("allergens")
    @classmethod
    def normalize(cls, names):
        names = [n.lower().replace(" ", "_").replace("-", "_") for n in names]
        values = {ALIASES.get(n, n) for n in names}
        if values - ALLERGENS:
            raise ValueError("Unsupported allergen. Only catalogue allergens can be checked.")
        return sorted(values)

    @model_validator(mode="after")
    def coordinates(self):
        if (self.lat is None) != (self.lng is None):
            raise ValueError("Supply both latitude and longitude")
        return self


class Credentials(Input):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=254)
    password: SecretStr = Field(min_length=10, max_length=128)


class Signup(Credentials):
    profile: Profile


class Filters(Input):
    query: str = Field(default="", max_length=100)
    dish_query: str = Field(default="", max_length=100)
    restaurant_name: str = Field(default="", max_length=100)
    cuisine: str = ""
    diet: Diet | None = None
    min_rating: float = Field(0, ge=0, le=5)
    max_price: int | None = Field(None, gt=0)
    max_eta: int | None = Field(None, gt=0)
    # The actual v1 catalogue includes 430 zero-spice dishes.
    min_spice: int = Field(0, ge=0, le=5)
    max_spice: int = Field(5, ge=0, le=5)


class CartEdit(Input):
    dish_id: str = Field(pattern=r"^D[0-9]{4}$")
    quantity: int = Field(default=1, ge=1, le=50, strict=True)
    mode: Literal["add", "set", "remove"] = "add"
    replace_dish_id: str | None = Field(None, pattern=r"^D[0-9]{4}$")
    expected_revision: int | None = Field(None, ge=0)


class CartRules(Input):
    """Restrictions for this order only. The saved profile always applies too."""
    budget: int | None = Field(None, ge=1, le=100000)
    diet: Diet | None = None
    allergens: list[str] = Field(default_factory=list)
    max_eta: int | None = Field(None, ge=1, le=1440)


class Approval(Input):
    confirmation_id: str = Field(min_length=1, max_length=128)
    extra_confirmation_id: str | None = Field(default=None, max_length=128)


class Dish(BaseModel):
    id: str
    name: str
    restaurant_id: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    price: int
    prep_minutes: int
    rating: float
    eta_minutes: int


class Menu(BaseModel):
    id: str
    name: str
    cuisine: str
    city: str
    rating: float
    is_open: bool
    open_hours: str
    dishes: list[Dish]


class Results(BaseModel):
    restaurants: list[Menu]
    unavailable_in: str | None = None
    cuisine_cities: list[str] = Field(default_factory=list)


class Line(Dish):
    quantity: int


class Cart(BaseModel):
    items: list[Line]
    restaurant: str | None
    total: int
    eta_minutes: int
    budget: int
    revision: int
    rules: CartRules = Field(default_factory=CartRules)
    issue: str | None = None


class Preview(Cart):
    confirmation_id: str
    expires_at: int
    requires_extra_confirmation: bool
    address: str


class Order(Cart):
    order_id: str
    status: str
    placed_at: int
    address: str


class Challenge(BaseModel):
    extra_confirmation_id: str
    total: int
    message: str
