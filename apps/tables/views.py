from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from apps.catalog.models import Category, Product
from apps.orders.services import cart_key, reset_cart_key, submit_cart

from .models import Table


def _table_cart(request, number: int) -> dict:
    """Carrito por mesa, guardado en la sesion del navegador:
    {product_id: {"quantity": cantidad, "notes": "sin cebolla"}}.

    El carrito se convierte en un pedido confirmado al enviarlo.
    """
    cart_key(request, f"table-{number}")
    cart = request.session.setdefault("cart", {})
    return cart.setdefault(str(number), {})


def _cart_quantity(table_cart: dict, product_id) -> int:
    return table_cart.get(str(product_id), {}).get("quantity", 0)


def _stock_status(product) -> str | None:
    """Peor estado de stock entre los ingredientes de la receta del producto,
    para avisarle al mesero antes de que lo pida (None si no lleva receta)."""
    statuses = {recipe_item.ingredient.status for recipe_item in product.recipe_items.all()}
    if "CRITICO" in statuses:
        return "CRITICO"
    if "BAJO" in statuses:
        return "BAJO"
    return None


@login_required(login_url="accounts:login_empleado")
def table_select(request):
    tables = Table.objects.order_by("number")
    return render(request, "tables/select.html", {"tables": tables})


@login_required(login_url="accounts:login_empleado")
def table_detail(request, number):
    table = get_object_or_404(Table, number=number)
    categories = Category.objects.order_by("order", "name")
    cart_count = sum(entry.get("quantity", 0) for entry in _table_cart(request, number).values())
    open_bill = table.bills.filter(status="ABIERTA").first()
    return render(
        request,
        "tables/detail.html",
        {
            "table": table,
            "categories": categories,
            "cart_count": cart_count,
            "open_bill": open_bill,
        },
    )


@login_required(login_url="accounts:login_empleado")
@transaction.atomic
def mark_table_clean(request, number):
    table = get_object_or_404(Table.objects.select_for_update(), number=number)
    if request.method == "POST" and table.status == Table.Status.LIMPIEZA:
        table.status = Table.Status.LIBRE
        table.save(update_fields=["status"])
        messages.success(request, f"Mesa {table.number} lista para nuevos clientes.")
    return redirect(reverse("tables:select"))


@login_required(login_url="accounts:login_empleado")
def category_products(request, number, category_id):
    table = get_object_or_404(Table, number=number)
    category = get_object_or_404(Category, pk=category_id)
    categories = Category.objects.order_by("order", "name")
    table_cart = _table_cart(request, number)
    products = [
        {
            "product": product,
            "quantity": table_cart.get(str(product.pk), {}).get("quantity", 0),
            "notes": table_cart.get(str(product.pk), {}).get("notes", ""),
            "stock_status": _stock_status(product),
        }
        for product in category.products.prefetch_related("recipe_items__ingredient")
    ]
    return render(
        request,
        "tables/category_products.html",
        {"table": table, "category": category, "categories": categories, "products": products},
    )


@login_required(login_url="accounts:login_empleado")
def cart_increment(request, number, category_id, product_id):
    if request.method == "POST":
        get_object_or_404(Table, number=number)
        product = get_object_or_404(Product, pk=product_id)
        table_cart = _table_cart(request, number)
        entry = table_cart.setdefault(str(product.pk), {"quantity": 0, "notes": ""})
        entry["quantity"] += 1
        request.session.modified = True
    return redirect(reverse("tables:category_products", args=[number, category_id]))


@login_required(login_url="accounts:login_empleado")
def cart_decrement(request, number, category_id, product_id):
    if request.method == "POST":
        get_object_or_404(Table, number=number)
        product = get_object_or_404(Product, pk=product_id)
        table_cart = _table_cart(request, number)
        key = str(product.pk)
        entry = table_cart.get(key)
        if entry and entry.get("quantity", 0) > 0:
            entry["quantity"] -= 1
        if not entry or entry.get("quantity", 0) <= 0:
            table_cart.pop(key, None)
        request.session.modified = True
    return redirect(reverse("tables:category_products", args=[number, category_id]))


@login_required(login_url="accounts:login_empleado")
def cart_set_notes(request, number, category_id, product_id):
    if request.method == "POST":
        get_object_or_404(Table, number=number)
        product = get_object_or_404(Product, pk=product_id)
        table_cart = _table_cart(request, number)
        entry = table_cart.get(str(product.pk))
        if entry:
            entry["notes"] = request.POST.get("notes", "").strip()[:200]
            request.session.modified = True
    return redirect(reverse("tables:category_products", args=[number, category_id]))


@login_required(login_url="accounts:login_empleado")
def preorder(request, number):
    table = get_object_or_404(Table, number=number)
    categories = Category.objects.order_by("order", "name")
    table_cart = _table_cart(request, number)
    products = Product.objects.filter(pk__in=[int(pid) for pid in table_cart]).select_related(
        "category"
    )

    lines = []
    total = Decimal("0")
    for product in products:
        entry = table_cart.get(str(product.pk), {})
        quantity = entry.get("quantity", 0)
        if quantity <= 0:
            continue
        subtotal = product.price * quantity
        total += subtotal
        lines.append(
            {
                "product": product,
                "quantity": quantity,
                "subtotal": subtotal,
                "notes": entry.get("notes", ""),
            }
        )

    return render(
        request,
        "tables/preorder.html",
        {
            "table": table,
            "categories": categories,
            "lines": lines,
            "total": total,
            "request_key": cart_key(request, f"table-{number}"),
        },
    )


@login_required(login_url="accounts:login_empleado")
def submit_order(request, number):
    table = get_object_or_404(Table, number=number)
    table_cart = _table_cart(request, number)

    if request.method == "POST" and table_cart:
        try:
            _, low_stock = submit_cart(
                cart=table_cart,
                user=request.user,
                table=table,
                request_key=request.POST.get("request_key") or cart_key(request, f"table-{number}"),
            )
        except ValidationError as exc:
            for error in exc.messages:
                messages.error(request, error)
            return redirect(reverse("tables:preorder", args=[number]))
        request.session["cart"][str(number)] = {}
        reset_cart_key(request, f"table-{number}")
        request.session.modified = True
        messages.success(request, "Pedido enviado a cocina/bar.")
        for ingredient in low_stock:
            if ingredient.stock < 0:
                messages.warning(
                    request,
                    f"'{ingredient.name}' quedó con stock negativo "
                    f"({ingredient.stock} {ingredient.get_unit_display()}). Revisa el inventario.",
                )
            else:
                messages.warning(
                    request,
                    f"Stock bajo de '{ingredient.name}': {ingredient.stock} "
                    f"{ingredient.get_unit_display()} (mínimo {ingredient.min_stock}).",
                )
        return redirect(reverse("tables:detail", args=[number]))

    return redirect(reverse("tables:preorder", args=[number]))
