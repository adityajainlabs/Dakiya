"""The demo catalogue. Prices live on the server, so the browser cannot change them."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Product:
    id: str
    name: str
    description: str
    amount: int  # paise, as Razorpay wants it


PRODUCTS = {p.id: p for p in (
    Product("warli", "Warli Village Wall Art", "Hand-painted on handmade paper, 12 x 12 in", 79900),
    Product("plate", "Blue Pottery Wall Plate", "Jaipur blue pottery, 10 in", 64900),
    Product("macrame", "Macrame Wall Hanging", "Hand-knotted cotton on a wooden rod", 49900),
)}
