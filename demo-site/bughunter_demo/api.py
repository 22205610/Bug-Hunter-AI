"""JSON endpoints used by the pages' scripts."""

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from bughunter_demo.catalog import PRODUCTS
from bughunter_demo.web import is_on, valid_email

router = APIRouter(prefix="/api")


class NewsletterRequest(BaseModel):
    email: str = ""


@router.get("/products/{product_id}/reviews")
async def reviews(request: Request, product_id: int) -> dict[str, object]:
    product = PRODUCTS.get(product_id)
    if product is None:
        raise HTTPException(status_code=404)
    ratings = [r.rating for r in product.reviews]
    if is_on(request, "NET-3"):
        average = sum(ratings) / len(ratings)  # ZeroDivisionError when there are no reviews
    else:
        average = sum(ratings) / len(ratings) if ratings else 0
    return {
        "average": round(average, 1),
        "reviews": [
            {"author": r.author, "rating": r.rating, "text": r.text} for r in product.reviews
        ],
    }


@router.post("/newsletter")
async def newsletter(body: NewsletterRequest) -> dict[str, object]:
    # Always 200, so a mistyped address is a message, not a failed request.
    if not valid_email(body.email):
        return {"ok": False, "message": "Please enter a valid email address."}
    return {"ok": True, "message": "Thanks! Please check your inbox to confirm."}


@router.get("/coupons/check")
async def check_coupon(code: str = "") -> dict[str, object]:
    # The same in both modes; CON-3 is in the cart page's script.
    return {"valid": False, "message": f"The coupon code “{code.strip()}” is not valid."}
