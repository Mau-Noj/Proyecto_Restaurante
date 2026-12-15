from django.conf import settings
from django.db import models


class Order(models.Model):
    """Pedido enviado a cocina/bar (RF-ORD-001 Básico).

    `table` queda vacío para pedidos para llevar (RF-PAG-001 Básico), que se
    cobran de inmediato en caja en vez de quedar asociados a una mesa.
    """

    table = models.ForeignKey(
        "tables.Table", null=True, blank=True, on_delete=models.PROTECT, related_name="orders"
    )
    bill = models.ForeignKey(
        "payments.Bill", null=True, blank=True, on_delete=models.PROTECT, related_name="orders"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="orders_created"
    )
    request_key = models.UUIDField(null=True, blank=True, unique=True, editable=False)
    request_fingerprint = models.CharField(max_length=64, default="", editable=False)
    inventory_applied = models.BooleanField(default=False, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        target = f"Mesa {self.table.number}" if self.table_id else "Para Llevar"
        return f"Orden {target} · {self.created_at:%H:%M}"


class OrderItem(models.Model):
    """Línea de pedido, enrutada a cocina o bar según la categoría del producto."""

    class Status(models.TextChoices):
        PENDIENTE = "PENDIENTE", "Pendiente"
        EN_PREPARACION = "EN_PREPARACION", "En preparación"
        ENTREGADO = "ENTREGADO", "Entregado"
        CANCELADO = "CANCELADO", "Cancelado"

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT)
    unit_price = models.DecimalField(max_digits=8, decimal_places=2)
    product_name = models.CharField(max_length=150)
    price_is_estimated = models.BooleanField(default=False, editable=False)
    inventory_tracked = models.BooleanField(default=False, editable=False)
    quantity = models.PositiveSmallIntegerField(default=1)
    notes = models.CharField(
        "Notas",
        max_length=200,
        blank=True,
        default="",
        help_text='Ej. "sin cebolla", "bien cocido"',
    )
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDIENTE)
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    started_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="items_started",
    )
    delivered_at = models.DateTimeField(null=True, blank=True)
    delivered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="items_delivered",
    )

    class Meta:
        ordering = ["created_at"]

    def save(self, *args, **kwargs):
        if self._state.adding:
            if self.unit_price is None:
                self.unit_price = self.product.price
            if not self.product_name:
                self.product_name = self.product.name
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.quantity} × {self.product_name}"
