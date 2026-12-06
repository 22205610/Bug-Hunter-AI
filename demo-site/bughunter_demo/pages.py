"""HTML pages. Planted behaviour is always guarded by ``is_on(request, "<ID>")``."""

import secrets
from itertools import count
from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from bughunter_demo.catalog import (
    CART_COOKIE,
    FEATURED_IDS,
    MAX_QUANTITY,
    ORDERS,
    PRODUCTS,
    Product,
    cart_lines,
    search,
    serialize_cart,
)
from bughunter_demo.web import (
    SESSION_COOKIE,
    current_cart,
    current_user,
    is_on,
    login_matches,
    planted_delay,
    render,
    valid_email,
)

router = APIRouter()
_order_numbers = count(1001)

MESSAGE_MAX = 500
CART_ERRORS = {
    "number": "Please enter a whole number for the quantity.",
    "range": f"Quantity must be between 1 and {MAX_QUANTITY} (use 0 to remove an item).",
}


def _product(product_id: int) -> Product:
    product = PRODUCTS.get(product_id)
    if product is None:
        raise HTTPException(status_code=404)
    return product


def _redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


@router.get("/", response_class=HTMLResponse)
async def home(request: Request) -> HTMLResponse:
    featured = [PRODUCTS[i] for i in FEATURED_IDS]
    return render(request, "home.html", featured=featured)


@router.get("/products", response_class=HTMLResponse)
async def products(request: Request) -> HTMLResponse:
    return render(request, "products.html", products=list(PRODUCTS.values()))


@router.get("/products/{product_id}", response_class=HTMLResponse)
async def product_detail(request: Request, product_id: int) -> HTMLResponse:
    product = _product(product_id)
    if is_on(request, "NET-2"):
        dimensions = product.specs["dimensions"]  # KeyError for the skillet -> 500
    else:
        dimensions = product.specs.get("dimensions", "See product description")
    image = f"/static/img/product-{product.id}.svg"
    if is_on(request, "VIS-2") and product.id == 2:
        image = "/static/img/product-2-large.jpg"  # file does not exist
    return render(request, "product.html", product=product, dimensions=dimensions, image=image)


@router.get("/deals", response_class=HTMLResponse)
async def deals(request: Request) -> HTMLResponse:
    await planted_delay(request, "PERF-1")
    on_sale = [p for p in PRODUCTS.values() if p.deal_percent]
    return render(request, "deals.html", products=on_sale)


@router.get("/search", response_class=HTMLResponse)
async def search_page(request: Request, q: str = "") -> HTMLResponse:
    if is_on(request, "VAL-5") and "'" in q:
        # Simulates a query built by string concatenation that breaks on a quote.
        raise RuntimeError(f'syntax error at or near "{q}": unterminated quoted string')
    return render(request, "search.html", query=q, results=search(q))


@router.get("/cart", response_class=HTMLResponse)
async def cart(request: Request, error: str = "") -> HTMLResponse:
    lines, total = cart_lines(current_cart(request))
    return render(request, "cart.html", lines=lines, total=total, error=CART_ERRORS.get(error, ""))


@router.post("/cart/add")
async def cart_add(
    request: Request, product_id: Annotated[int, Form()], quantity: Annotated[str, Form()] = "1"
) -> Response:
    _product(product_id)
    try:
        qty = int(quantity)
    except ValueError:
        return _redirect("/cart?error=number")
    if not 1 <= qty <= MAX_QUANTITY:
        return _redirect("/cart?error=range")
    items = current_cart(request)
    items[product_id] = min(items.get(product_id, 0) + qty, MAX_QUANTITY)
    response = _redirect("/cart")
    response.set_cookie(CART_COOKIE, serialize_cart(items), samesite="lax")
    return response


@router.post("/cart/update")
async def cart_update(request: Request) -> Response:
    form = await request.form()
    items = current_cart(request)
    for pid in list(items):
        raw = form.get(f"qty_{pid}")
        if not isinstance(raw, str):
            continue
        try:
            qty = int(raw)
        except ValueError:
            return _redirect("/cart?error=number")
        if qty == 0:
            del items[pid]
        elif qty > MAX_QUANTITY or (qty < 0 and not is_on(request, "VAL-2")):
            return _redirect("/cart?error=range")
        else:
            items[pid] = qty  # VAL-2: negative quantities are accepted
    response = _redirect("/cart")
    response.set_cookie(CART_COOKIE, serialize_cart(items), samesite="lax")
    return response


@router.get("/checkout", response_class=HTMLResponse)
async def checkout(request: Request) -> HTMLResponse:
    lines, total = cart_lines(current_cart(request))
    return render(request, "checkout.html", lines=lines, total=total, errors={}, form={})


@router.post("/checkout", response_class=HTMLResponse)
async def place_order(
    request: Request,
    name: Annotated[str, Form()] = "",
    email: Annotated[str, Form()] = "",
    address: Annotated[str, Form()] = "",
) -> HTMLResponse:
    lines, total = cart_lines(current_cart(request))
    errors: dict[str, str] = {}
    if not lines:
        errors["cart"] = "Your cart is empty."
    if not name.strip():
        errors["name"] = "Please enter your name."
    if not valid_email(email):
        errors["email"] = "Please enter a valid email address."
    if not address.strip():
        errors["address"] = "Please enter a delivery address."
    if errors:
        form = {"name": name, "email": email, "address": address}
        return render(request, "checkout.html", lines=lines, total=total, errors=errors, form=form)
    response = render(
        request, "order_confirmed.html", number=f"PP-{next(_order_numbers)}", total=total
    )
    response.delete_cookie(CART_COOKIE)
    return response


@router.get("/account/orders", response_class=HTMLResponse)
async def orders(request: Request) -> HTMLResponse:
    await planted_delay(request, "PERF-2")
    return render(request, "orders.html", orders=ORDERS)


@router.get("/about", response_class=HTMLResponse)
async def about(request: Request) -> HTMLResponse:
    return render(request, "about.html")


@router.get("/assets/store-map.js")
async def store_map(request: Request) -> Response:
    await planted_delay(request, "PERF-3")  # a render-blocking script delays the load event
    script = (
        "document.getElementById('store-map').textContent = "
        "'Visit us at 12 Market Lane, open Monday to Saturday, 9:00 to 18:00.';\n"
    )
    return Response(script, media_type="text/javascript")


@router.get("/shipping", response_class=HTMLResponse)
async def shipping(request: Request) -> HTMLResponse:
    return render(request, "shipping.html")


@router.get("/contact", response_class=HTMLResponse)
async def contact(request: Request) -> HTMLResponse:
    return render(request, "contact.html", errors={}, form={})


@router.post("/contact", response_class=HTMLResponse)
async def contact_send(
    request: Request,
    name: Annotated[str, Form()] = "",
    email: Annotated[str, Form()] = "",
    message: Annotated[str, Form()] = "",
) -> HTMLResponse:
    errors: dict[str, str] = {}
    if not name.strip():
        errors["name"] = "Please enter your name."
    if not valid_email(email):
        errors["email"] = "Please enter a valid email address."
    if not message.strip():
        errors["message"] = "Please enter a message."
    elif len(message) > MESSAGE_MAX:
        if is_on(request, "VAL-3"):
            # The message goes into a fixed-size column without a length check.
            raise ValueError(f"value too long for type character varying({MESSAGE_MAX})")
        errors["message"] = f"Your message must be {MESSAGE_MAX} characters or fewer."
    if errors:
        form = {"name": name, "email": email, "message": message}
        return render(request, "contact.html", errors=errors, form=form)
    return render(request, "contact_sent.html", name=name.strip())


@router.get("/signup", response_class=HTMLResponse)
async def signup(request: Request) -> HTMLResponse:
    return render(request, "signup.html", errors={}, form={})


@router.post("/signup", response_class=HTMLResponse)
async def signup_submit(
    request: Request,
    name: Annotated[str, Form()] = "",
    email: Annotated[str, Form()] = "",
    password: Annotated[str, Form()] = "",
    confirm: Annotated[str, Form()] = "",
) -> HTMLResponse:
    errors: dict[str, str] = {}
    if not name.strip():
        errors["name"] = "Please enter your name."
    if not email.strip():
        errors["email"] = "Please enter your email address."
    elif not valid_email(email) and not is_on(request, "VAL-1"):
        errors["email"] = "Please enter a valid email address."
    if len(password) < 8:
        errors["password"] = "Your password must be at least 8 characters."  # noqa: S105
    elif password != confirm and not is_on(request, "VAL-4"):
        errors["confirm"] = "The passwords do not match."
    if errors:
        return render(request, "signup.html", errors=errors, form={"name": name, "email": email})
    return render(request, "welcome.html", name=name.strip(), email=email.strip())


@router.get("/login", response_class=HTMLResponse)
async def login(request: Request) -> Response:
    if current_user(request):
        return _redirect("/account")
    return render(request, "login.html", error=None, username="")


@router.post("/login", response_class=HTMLResponse)
async def login_submit(
    request: Request,
    username: Annotated[str, Form()] = "",
    password: Annotated[str, Form()] = "",
) -> Response:
    if not login_matches(request, username, password):
        # The e-mail is shown again, as real sites do; the password never is.
        return render(
            request, "login.html", error="Wrong email or password.", username=username.strip()
        )
    token = secrets.token_urlsafe(24)
    request.app.state.sessions[token] = username.strip()
    response = _redirect("/account")
    response.set_cookie(SESSION_COOKIE, token, httponly=True, samesite="lax")
    return response


@router.get("/account", response_class=HTMLResponse)
async def account(request: Request) -> Response:
    user = current_user(request)
    if user is None:
        return _redirect("/login")
    return render(request, "account.html", user=user)


@router.post("/logout")
async def logout(request: Request) -> Response:
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        request.app.state.sessions.pop(token, None)
    response = _redirect("/")
    response.delete_cookie(SESSION_COOKIE)
    return response


@router.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}
