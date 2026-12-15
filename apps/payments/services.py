from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.orders.models import Order, OrderItem
from apps.tables.models import Table

from .models import Bill, PaymentEvent, PaymentSplit


def _orders_subtotal(orders) -> Decimal:
    return sum(
        (
            item.unit_price * item.quantity
            for order in orders.prefetch_related("items")
            for item in order.items.all()
            if item.status != OrderItem.Status.CANCELADO
        ),
        Decimal("0"),
    )


def bill_lines(bill: Bill) -> list[dict]:
    lines = {}
    for order in bill.orders.prefetch_related("items__product"):
        for item in order.items.all():
            if item.status == OrderItem.Status.CANCELADO:
                continue
            key = (item.product_id, item.product_name, item.unit_price)
            entry = lines.setdefault(
                key,
                {
                    "product": item.product,
                    "name": item.product_name,
                    "unit_price": item.unit_price,
                    "quantity": 0,
                    "subtotal": Decimal("0"),
                },
            )
            entry["quantity"] += item.quantity
            entry["subtotal"] += item.unit_price * item.quantity
    return list(lines.values())


def lock_bill(bill):
    # Orden global de bloqueos: mesa, cuenta, pedido, artículo, ingredientes.
    if bill.table_id:
        Table.objects.select_for_update().get(pk=bill.table_id)
    return Bill.objects.select_for_update().get(pk=bill.pk)


def require_open(bill):
    if bill.status != Bill.Status.ABIERTA:
        raise ValidationError("La cuenta ya está pagada y no admite modificaciones.")


def _money(value):
    value = Decimal(value)
    if not value.is_finite() or value < 0 or value > Decimal("99999999.99"):
        raise ValidationError("El monto debe ser válido y no negativo.")
    if value != value.quantize(Decimal("0.01")):
        raise ValidationError("El monto admite como máximo dos decimales.")
    return value


def _save_total(bill):
    total = bill.subtotal + bill.tip - bill.discount
    _money(total)
    if total < bill.paid_amount:
        raise ValidationError("El total no puede ser menor que los pagos registrados.")
    bill.total = total
    bill.save(update_fields=["subtotal", "tip", "discount", "total"])


def record_event(bill, action, actor=None, request_key=None, **details):
    PaymentEvent.objects.create(
        bill=bill, action=action, actor=actor, request_key=request_key, details=details
    )


def refresh_open_bill(bill):
    """El llamador debe mantener bloqueada la cuenta dentro de su transacción."""
    require_open(bill)
    bill.subtotal = _orders_subtotal(bill.orders.all())
    _save_total(bill)
    return bill


@transaction.atomic
def open_bill_for_table(table: Table, opened_by) -> Bill:
    table = Table.objects.select_for_update().get(pk=table.pk)
    bill = Bill.objects.select_for_update().filter(table=table, status=Bill.Status.ABIERTA).first()
    orders = Order.objects.filter(table=table, bill__isnull=True)
    if bill is None:
        if not orders.exists():
            raise ValidationError("No hay pedidos pendientes de cobro en esta mesa.")
        bill = Bill.objects.create(table=table, bill_type=Bill.BillType.MESA, opened_by=opened_by)
        record_event(bill, "opened", opened_by)
    orders.update(bill=bill)
    refresh_open_bill(bill)
    table.status = Table.Status.CUENTA_PEDIDA
    table.save(update_fields=["status"])
    return bill


@transaction.atomic
def cancel_table_collection(table):
    table = Table.objects.select_for_update().get(pk=table.pk)
    if table.status == Table.Status.CUENTA_PEDIDA:
        table.status = Table.Status.OCUPADA
        table.save(update_fields=["status"])


@transaction.atomic
def open_bill_for_takeout(order: Order, opened_by) -> Bill:
    order = Order.objects.select_for_update().get(pk=order.pk)
    if order.bill_id:
        return order.bill
    bill = Bill.objects.create(bill_type=Bill.BillType.LLEVAR, opened_by=opened_by)
    order.bill = bill
    order.save(update_fields=["bill"])
    refresh_open_bill(bill)
    record_event(bill, "opened", opened_by)
    return bill


@transaction.atomic
def set_tip(bill: Bill, tip: Decimal, actor=None) -> Bill:
    bill = lock_bill(bill)
    require_open(bill)
    previous = str(bill.tip)
    bill.tip = _money(tip)
    _save_total(bill)
    record_event(bill, "tip", actor, previous=previous, amount=str(bill.tip))
    return bill


@transaction.atomic
def set_discount(bill: Bill, discount: Decimal, actor=None) -> Bill:
    bill = lock_bill(bill)
    require_open(bill)
    previous = str(bill.discount)
    bill.discount = _money(discount)
    _save_total(bill)
    record_event(bill, "discount", actor, previous=previous, amount=str(bill.discount))
    return bill


@transaction.atomic
def add_split(
    bill: Bill, *, label: str, method: str, amount: Decimal, request_key=None, actor=None
) -> PaymentSplit:
    bill = lock_bill(bill)
    amount = _money(amount)
    if request_key:
        existing = PaymentSplit.objects.filter(request_key=request_key).first()
        if existing:
            if (existing.bill_id, existing.label, existing.method, existing.amount) != (
                bill.pk,
                label,
                method,
                amount,
            ):
                raise ValidationError("Este envío ya se utilizó para otro pago. Recarga la cuenta.")
            return existing
        if PaymentEvent.objects.filter(request_key=request_key).exists():
            raise ValidationError("Este envío corresponde a un pago retirado. Recarga la cuenta.")
    require_open(bill)
    if amount <= 0 or amount > bill.balance_due:
        raise ValidationError("El pago debe ser mayor que cero y no superar el saldo pendiente.")
    if method not in PaymentSplit.Method.values:
        raise ValidationError("Método de pago no válido.")
    kwargs = {"request_key": request_key} if request_key else {}
    try:
        with transaction.atomic():
            split = PaymentSplit.objects.create(
                bill=bill, label=label, method=method, amount=amount, **kwargs
            )
    except IntegrityError as exc:
        raise ValidationError("Este envío ya fue utilizado. Recarga la cuenta.") from exc
    record_event(
        bill,
        "payment_added",
        actor,
        request_key=request_key,
        payment_id=split.pk,
        amount=str(amount),
        method=method,
    )
    return split


@transaction.atomic
def remove_split(bill, split_id, actor=None):
    bill = lock_bill(bill)
    require_open(bill)
    split = bill.splits.filter(pk=split_id).first()
    if split:
        record_event(bill, "payment_removed", actor, payment_id=split.pk, amount=str(split.amount))
        split.delete()


@transaction.atomic
def close_bill(bill: Bill, closed_by) -> Bill:
    bill = lock_bill(bill)
    if bill.status == Bill.Status.PAGADA:
        return bill
    if bill.balance_due != 0:
        raise ValidationError("Los pagos deben cubrir exactamente el total de la cuenta.")
    bill.status = Bill.Status.PAGADA
    bill.closed_by = closed_by
    bill.closed_at = timezone.now()
    bill.save(update_fields=["status", "closed_by", "closed_at"])
    if bill.table_id:
        Table.objects.filter(pk=bill.table_id).update(status=Table.Status.LIMPIEZA)
    record_event(bill, "closed", closed_by, total=str(bill.total))
    return bill
