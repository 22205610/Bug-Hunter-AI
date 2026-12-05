"""Shop data (in memory, read-only) and the cart cookie format."""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Review:
    author: str
    rating: int
    text: str


@dataclass(frozen=True)
class Product:
    id: int
    name: str
    price_cents: int
    summary: str
    colour: str
    specs: dict[str, str] = field(default_factory=dict)
    reviews: tuple[Review, ...] = ()
    deal_percent: int = 0

    @property
    def deal_price_cents(self) -> int:
        return self.price_cents * (100 - self.deal_percent) // 100


PRODUCTS: dict[int, Product] = {
    p.id: p
    for p in [
        Product(
            1,
            "Linen tea towel set",
            1800,
            "Three stonewashed linen towels that get softer with every wash.",
            "#c9b79c",
            {"dimensions": "50 × 70 cm", "material": "100% linen"},
            (
                Review("Amira", 5, "Lovely texture and very absorbent."),
                Review("Jonas", 4, "Great quality, colours slightly lighter than shown."),
            ),
            deal_percent=20,
        ),
        Product(
            2,
            "Walnut cutting board",
            4500,
            "Solid American walnut, finished with food-safe oil.",
            "#7b5537",
            {"dimensions": "40 × 25 × 2 cm", "material": "Walnut"},
            (Review("Lea", 5, "Beautiful grain, heavy and stable."),),
        ),
        Product(
            3,
            "Beeswax candle trio",
            2400,
            "Hand-poured beeswax candles with cotton wicks; about 20 hours each.",
            "#e3b448",
            {"dimensions": "Ø 6 × 10 cm", "material": "Beeswax, cotton"},
            (),  # no reviews yet
            deal_percent=20,
        ),
        Product(
            4,
            "Cast-iron skillet",
            5900,
            "Pre-seasoned 26 cm skillet for stove, oven and campfire.",
            "#3d3d3d",
            {"material": "Cast iron"},  # no dimensions on purpose
            (Review("Tomás", 5, "Heats evenly; perfect sear."),),
        ),
        Product(
            5,
            "Hand-thrown stoneware serving platter with reactive glaze",
            6800,
            "Each platter is unique; dishwasher safe.",
            "#5b7f8a",
            {"dimensions": "Ø 32 cm", "material": "Stoneware"},
            (Review("Nora", 4, "Gorgeous glaze, slightly smaller than expected."),),
        ),
        Product(
            6,
            "Wool throw blanket",
            8900,
            "Soft merino wool throw in a herringbone weave.",
            "#8a5a6b",
            {"dimensions": "130 × 180 cm", "material": "Merino wool"},
            (
                Review("Sam", 5, "Warm without being heavy."),
                Review("Ines", 5, "Bought a second one as a gift."),
            ),
            deal_percent=20,
        ),
    ]
}

FEATURED_IDS = (1, 2, 6)

ORDERS = (
    {
        "number": "PP-0981",
        "date": "2026-10-02",
        "items": 2,
        "total_cents": 6300,
        "status": "Delivered",
    },
    {
        "number": "PP-0994",
        "date": "2026-11-14",
        "items": 1,
        "total_cents": 8900,
        "status": "Delivered",
    },
    {
        "number": "PP-1000",
        "date": "2026-11-29",
        "items": 3,
        "total_cents": 9600,
        "status": "Shipped",
    },
)

MAX_QUANTITY = 99
CART_COOKIE = "cart"
CART_SEPARATOR = "|"


def format_money(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    return f"{sign}${abs(cents) // 100:,}.{abs(cents) % 100:02d}"


def parse_cart(raw: str) -> dict[int, int]:
    """Parse the cart cookie ``"1:2|3:1"``; malformed parts and unknown products are dropped.

    ``|`` separates items because a comma is not allowed in a cookie value (RFC 6265).
    """
    cart: dict[int, int] = {}
    for part in raw.split(CART_SEPARATOR):
        pid, _, qty = part.partition(":")
        try:
            product_id, quantity = int(pid), int(qty)
        except ValueError:
            continue
        if product_id in PRODUCTS and quantity != 0:
            cart[product_id] = quantity
    return cart


def serialize_cart(cart: dict[int, int]) -> str:
    return CART_SEPARATOR.join(f"{pid}:{qty}" for pid, qty in sorted(cart.items()) if qty != 0)


def cart_lines(cart: dict[int, int]) -> tuple[list[dict[str, object]], int]:
    lines: list[dict[str, object]] = []
    total = 0
    for pid, qty in sorted(cart.items()):
        product = PRODUCTS[pid]
        line_total = product.price_cents * qty
        total += line_total
        lines.append({"product": product, "quantity": qty, "line_total": line_total})
    return lines, total


def search(query: str) -> list[Product]:
    needle = query.strip().lower()
    return [p for p in PRODUCTS.values() if needle and needle in p.name.lower()]
