import hashlib
import json
import uuid

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.catalog.models import Product
from apps.inventory.services import discount_recipe_for_order, reverse_recipe_for_item
from apps.kds.notify import notify_order_stations, notify_station
from apps.payments.models import Bill
from apps.payments.services import record_event, refresh_open_bill, require_open
from apps.tables.models import Table

from .models import Order, OrderItem


def cart_key(request, scope):
    keys = request.session.setdefault("order_keys", {})
    if scope not in keys:
        keys[scope] = str(uuid.uuid4())
        request.session.modified = True
    return keys[scope]


def reset_cart_key(request, scope):
    request.session.setdefault("order_keys", {})[scope] = str(uuid.uuid4())
    request.session.modified = True


@transaction.atomic
def submit_cart(*, cart, user, request_key, table=None):
    """Pedido e inventario se confirman juntos; el mismo envío devuelve el mismo pedido."""
    try:
        request_key = uuid.UUID(str(request_key))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValidationError("Recarga el carrito antes de enviar el pedido.") from exc
    if table:
        table = Table.objects.select_for_update().get(pk=table.pk)
    # Serializa envíos del mismo usuario (incluye pedidos para llevar).
    get_user_model().objects.select_for_update().get(pk=user.pk)
    fingerprint = hashlib.sha256(json.dumps(cart, sort_keys=True).encode()).hexdigest()
    existing = Order.objects.filter(request_key=request_key).first()
    if existing:
        if existing.created_by_id != user.pk or existing.table_id != (table.pk if table else None):
            raise PermissionDenied
        if existing.request_fingerprint != fingerprint:
            raise ValidationError("El carrito cambió. Recarga la página antes de enviar.")
        return existing, []
    if not cart:
        raise ValidationError("El carrito está vacío.")
    if table and table.status in (Table.Status.CUENTA_PEDIDA, Table.Status.LIMPIEZA):
        raise ValidationError("La mesa está en cobro o limpieza. Revisa su estado antes de enviar.")
    bill = (
        Bill.objects.select_for_update().filter(table=table, status=Bill.Status.ABIERTA).first()
        if table
        else None
    )
    product_ids = [int(pid) for pid in cart]
    products = {p.pk: p for p in Product.objects.filter(pk__in=product_ids)}
    if len(products) != len(product_ids):
        raise ValidationError("Un producto del carrito ya no existe. Revisa tu pedido.")
    order = Order.objects.create(
        table=table,
        bill=bill,
        created_by=user,
        request_key=request_key,
        request_fingerprint=fingerprint,
    )
    for pid, entry in cart.items():
        quantity = entry["quantity"]
        if (
            not isinstance(quantity, int)
            or isinstance(quantity, bool)
            or not 1 <= quantity <= 32767
        ):
            raise ValidationError("Cantidad de producto no válida.")
        product = products[int(pid)]
        OrderItem.objects.create(
            order=order,
            product=product,
            quantity=quantity,
            unit_price=product.price,
            product_name=product.name,
            notes=entry.get("notes", "")[:200],
        )
    low_stock = discount_recipe_for_order(order, user)
    if bill:
        refresh_open_bill(bill)
    if table:
        table.status = Table.Status.OCUPADA
        table.save(update_fields=["status"])
    transaction.on_commit(lambda: notify_order_stations(order), robust=True)
    return order, low_stock


@transaction.atomic
def cancel_order_item(item, user):
    order = Order.objects.get(pk=item.order_id)
    if order.table_id:
        Table.objects.select_for_update().get(pk=order.table_id)
        order.refresh_from_db()  # La cuenta pudo abrirse mientras esperábamos la mesa.
    bill = Bill.objects.select_for_update().get(pk=order.bill_id) if order.bill_id else None
    Order.objects.select_for_update().get(pk=order.pk)
    item = OrderItem.objects.select_for_update().get(pk=item.pk)
    if item.status == OrderItem.Status.CANCELADO:
        return item
    if bill:
        require_open(bill)
    if item.status != OrderItem.Status.PENDIENTE:
        raise ValidationError("Solo se pueden cancelar productos que no han empezado a prepararse.")
    reverse_recipe_for_item(item, user)
    item.status = OrderItem.Status.CANCELADO
    item.save(update_fields=["status"])
    if bill:
        refresh_open_bill(bill)
        record_event(bill, "item_cancelled", user, item_id=item.pk)
    station = item.product.category.station.lower()
    transaction.on_commit(lambda: notify_station(station), robust=True)
    return item
