import logging
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction

from .models import Ingredient, StockMovement

logger = logging.getLogger(__name__)
_SIGN = {
    StockMovement.MovementType.COMPRA: 1,
    StockMovement.MovementType.MERMA: -1,
    StockMovement.MovementType.CADUCIDAD: -1,
    StockMovement.MovementType.VENTA: -1,
    StockMovement.MovementType.DEVOLUCION: 1,
}


@transaction.atomic
def register_movement(
    *,
    ingredient: Ingredient,
    movement_type: str,
    quantity: Decimal,
    created_by,
    reference: str = "",
    order_item=None,
) -> StockMovement:
    quantity = Decimal(quantity)
    if movement_type not in _SIGN or not quantity.is_finite() or quantity <= 0:
        raise ValidationError("El movimiento requiere un tipo válido y una cantidad positiva.")
    if quantity != quantity.quantize(Decimal("0.01")):
        raise ValidationError("La cantidad admite como máximo dos decimales.")
    # Leer el saldo dentro del bloqueo evita perder ventas simultáneas.
    locked = Ingredient.objects.select_for_update().get(pk=ingredient.pk)
    locked.stock += _SIGN[movement_type] * quantity
    locked.save(update_fields=["stock", "updated_at"])
    ingredient.stock = locked.stock
    if locked.stock < 0:
        logger.warning("Stock negativo: ingrediente %s después de %s", locked.pk, movement_type)
    return StockMovement.objects.create(
        ingredient=locked,
        movement_type=movement_type,
        quantity=quantity,
        reference=reference,
        created_by=created_by,
        order_item=order_item,
    )


@transaction.atomic
def discount_recipe_for_order(order, created_by) -> list[Ingredient]:
    from apps.orders.models import Order

    order = Order.objects.select_for_update().get(pk=order.pk)
    if order.inventory_applied:
        return []
    items = list(order.items.select_related("product").prefetch_related("product__recipe_items"))
    ingredient_ids = sorted({r.ingredient_id for i in items for r in i.product.recipe_items.all()})
    # Todos los pedidos toman ingredientes en el mismo orden para evitar interbloqueos.
    ingredients = {
        i.pk: i
        for i in Ingredient.objects.select_for_update().filter(pk__in=ingredient_ids).order_by("pk")
    }
    for item in items:
        for recipe in item.product.recipe_items.all():
            register_movement(
                ingredient=ingredients[recipe.ingredient_id],
                movement_type=StockMovement.MovementType.VENTA,
                quantity=recipe.quantity * item.quantity,
                created_by=created_by,
                reference=f"Pedido #{order.pk}",
                order_item=item,
            )
        item.inventory_tracked = True
        item.save(update_fields=["inventory_tracked"])
    order.inventory_applied = True
    order.save(update_fields=["inventory_applied"])
    return [i for i in ingredients.values() if i.status in ("CRITICO", "BAJO")]


@transaction.atomic
def reverse_recipe_for_item(item, created_by) -> None:
    """Devuelve el consumo registrado, aunque la receta haya cambiado después."""
    from apps.orders.models import OrderItem

    item = OrderItem.objects.select_for_update().get(pk=item.pk)
    if not item.inventory_tracked:
        raise ValidationError(
            "Este pedido no tiene un consumo de inventario verificable. "
            "Gerencia debe revisar sus movimientos antes de cancelarlo."
        )
    sales = list(
        item.stock_movements.filter(movement_type=StockMovement.MovementType.VENTA).order_by(
            "ingredient_id"
        )
    )
    ingredients = {
        i.pk: i
        for i in Ingredient.objects.select_for_update()
        .filter(pk__in=[s.ingredient_id for s in sales])
        .order_by("pk")
    }
    for sale in sales:
        if item.stock_movements.filter(
            ingredient_id=sale.ingredient_id, movement_type=StockMovement.MovementType.DEVOLUCION
        ).exists():
            continue
        register_movement(
            ingredient=ingredients[sale.ingredient_id],
            movement_type=StockMovement.MovementType.DEVOLUCION,
            quantity=sale.quantity,
            created_by=created_by,
            reference=f"Cancelado: pedido #{item.order_id}",
            order_item=item,
        )
