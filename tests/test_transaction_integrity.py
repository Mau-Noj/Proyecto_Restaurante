import uuid
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier

import pytest
from django.core.exceptions import ValidationError
from django.db import close_old_connections
from django.urls import reverse

from apps.catalog.models import Category, Product
from apps.employees.models import Employee
from apps.inventory.models import Ingredient, RecipeItem, StockMovement
from apps.inventory.services import discount_recipe_for_order, register_movement
from apps.orders.models import Order, OrderItem
from apps.orders.services import cancel_order_item, submit_cart
from apps.payments.models import Bill, PaymentEvent, PaymentSplit
from apps.payments.services import (
    add_split,
    bill_lines,
    close_bill,
    open_bill_for_table,
    remove_split,
    set_discount,
    set_tip,
)
from apps.tables.models import Table


@pytest.fixture
def manager(django_user_model):
    return django_user_model.objects.create_user(
        username="integrity-manager",
        email="integrity@example.com",
        password="test-password",
        is_staff=True,
        is_superuser=True,
        must_change_password=False,
    )


@pytest.fixture
def meal():
    category = Category.objects.create(name="Integrity Kitchen", station=Category.Station.COCINA)
    product = Product.objects.create(category=category, name="Plato de prueba", price=Decimal("10"))
    ingredient = Ingredient.objects.create(name="Insumo prueba", unit="KG", stock=10, min_stock=1)
    RecipeItem.objects.create(product=product, ingredient=ingredient, quantity=Decimal("3"))
    return product, ingredient


@pytest.fixture
def table():
    return Table.objects.create(number=99)


def send(manager, product, table=None, key=None):
    return submit_cart(
        cart={str(product.pk): {"quantity": 1}},
        user=manager,
        request_key=key or uuid.uuid4(),
        table=table,
    )[0]


@pytest.mark.django_db
class TestFinancialIntegrity:
    def test_price_and_name_survive_catalog_changes(self, manager, meal, table):
        product, _ = meal
        send(manager, product, table)
        product.price = Decimal("25")
        product.name = "Nombre nuevo"
        product.save()
        send(manager, product, table)
        bill = open_bill_for_table(table, manager)
        assert bill.subtotal == Decimal("35")
        lines = bill_lines(bill)
        assert {(line["name"], line["unit_price"]) for line in lines} == {
            ("Plato de prueba", Decimal("10")),
            ("Nombre nuevo", Decimal("25")),
        }

    def test_cancel_excludes_price_and_returns_original_recipe_once(self, manager, meal, table):
        product, ingredient = meal
        order = send(manager, product, table)
        bill = open_bill_for_table(table, manager)
        RecipeItem.objects.filter(product=product).update(quantity=8)
        item = order.items.get()
        cancel_order_item(item, manager)
        cancel_order_item(item, manager)
        bill.refresh_from_db()
        ingredient.refresh_from_db()
        assert bill.subtotal == 0
        assert bill_lines(bill) == []
        assert ingredient.stock == 10
        assert StockMovement.objects.filter(movement_type="DEVOLUCION").count() == 1

    def test_cannot_cancel_paid_item_or_change_inventory(self, manager, meal, table):
        product, ingredient = meal
        order = send(manager, product, table)
        bill = open_bill_for_table(table, manager)
        add_split(bill, label="", method="EFECTIVO", amount=bill.total)
        close_bill(bill, manager)
        with pytest.raises(ValidationError):
            cancel_order_item(order.items.get(), manager)
        ingredient.refresh_from_db()
        assert ingredient.stock == 7

    def test_cancellation_rolls_back_if_payments_exceed_new_total(self, manager, meal, table):
        product, ingredient = meal
        order = send(manager, product, table)
        bill = open_bill_for_table(table, manager)
        add_split(bill, label="", method="EFECTIVO", amount=5)
        with pytest.raises(ValidationError):
            cancel_order_item(order.items.get(), manager)
        ingredient.refresh_from_db()
        assert ingredient.stock == 7
        assert order.items.get().status == "PENDIENTE"
        assert not StockMovement.objects.filter(movement_type="DEVOLUCION").exists()

    def test_paid_bill_rejects_all_mutations(self, manager):
        bill = Bill.objects.create(bill_type="LLEVAR", opened_by=manager, subtotal=10, total=10)
        split = add_split(bill, label="", method="EFECTIVO", amount=10)
        close_bill(bill, manager)
        for operation in [
            lambda: set_tip(bill, 1),
            lambda: set_discount(bill, 1),
            lambda: add_split(bill, label="", method="EFECTIVO", amount=1),
            lambda: remove_split(bill, split.pk),
        ]:
            with pytest.raises(ValidationError):
                operation()
        bill.refresh_from_db()
        assert bill.total == 10
        assert bill.splits.count() == 1

    def test_repeated_close_preserves_actor_timestamp_and_table(self, manager, table):
        bill = Bill.objects.create(bill_type="MESA", table=table, opened_by=manager, total=0)
        first = close_bill(bill, manager)
        Table.objects.filter(pk=table.pk).update(status="LIBRE")
        second = close_bill(bill, manager)
        table.refresh_from_db()
        assert first.closed_at == second.closed_at
        assert table.status == "LIBRE"
        assert bill.events.filter(action="closed").count() == 1

    def test_unpaid_cannot_be_closed_directly(self, manager):
        bill = Bill.objects.create(bill_type="LLEVAR", opened_by=manager, subtotal=10, total=10)
        with pytest.raises(ValidationError):
            close_bill(bill, manager)

    def test_split_request_cannot_be_replayed_or_reused_after_removal(self, manager):
        bill = Bill.objects.create(bill_type="LLEVAR", opened_by=manager, subtotal=10, total=10)
        key = uuid.uuid4()
        first = add_split(bill, label="Uno", method="EFECTIVO", amount=4, request_key=key)
        second = add_split(bill, label="Uno", method="EFECTIVO", amount=4, request_key=key)
        assert first.pk == second.pk
        assert bill.paid_amount == 4
        remove_split(bill, first.pk, manager)
        with pytest.raises(ValidationError):
            add_split(bill, label="Uno", method="EFECTIVO", amount=4, request_key=key)

    @pytest.mark.parametrize(
        "amount", [Decimal("-1"), Decimal("0"), Decimal("11"), Decimal("1.001")]
    )
    def test_invalid_payments_rejected(self, manager, amount):
        bill = Bill.objects.create(bill_type="LLEVAR", opened_by=manager, subtotal=10, total=10)
        with pytest.raises(ValidationError):
            add_split(bill, label="", method="EFECTIVO", amount=amount)

    def test_report_only_counts_paid_non_cancelled_snapshot_prices(
        self, client, manager, meal, table
    ):
        product, _ = meal
        send(manager, product, table)
        bill = open_bill_for_table(table, manager)
        add_split(bill, label="", method="EFECTIVO", amount=10)
        close_bill(bill, manager)
        product.price = 100
        product.save()
        send(manager, product)  # unpaid takeout must not inflate sales
        client.force_login(manager)
        response = client.get(reverse("payments:report_top_products"))
        assert response.status_code == 200
        assert response.context["product_rows"][0]["total_revenue"] == 10
        assert response.context["product_rows"][0]["total_quantity"] == 1


@pytest.mark.django_db
class TestOrderIntegrity:
    def test_repeated_submit_and_stock_discount_are_idempotent(self, manager, meal, table):
        product, ingredient = meal
        key = uuid.uuid4()
        first = send(manager, product, table, key)
        second = send(manager, product, table, key)
        discount_recipe_for_order(first, manager)
        ingredient.refresh_from_db()
        assert first.pk == second.pk
        assert ingredient.stock == 7
        assert first.items.count() == 1
        assert StockMovement.objects.count() == 1

    def test_partial_stock_failure_rolls_back_entire_order(self, monkeypatch, manager, meal, table):
        product, ingredient = meal
        other = Ingredient.objects.create(name="Otro", unit="KG", stock=10)
        RecipeItem.objects.create(product=product, ingredient=other, quantity=1)
        real_register = register_movement

        def fail_second(**kwargs):
            if kwargs["ingredient"].pk == other.pk:
                raise RuntimeError("failure")
            return real_register(**kwargs)

        monkeypatch.setattr("apps.inventory.services.register_movement", fail_second)
        with pytest.raises(RuntimeError):
            send(manager, product, table)
        ingredient.refresh_from_db()
        assert ingredient.stock == 10
        assert not Order.objects.exists()
        assert not StockMovement.objects.exists()

    def test_notification_failure_does_not_lose_committed_order(
        self,
        manager,
        meal,
        table,
        monkeypatch,
        django_capture_on_commit_callbacks,
    ):
        def fail(order):
            raise RuntimeError("Redis offline")

        monkeypatch.setattr("apps.orders.services.notify_order_stations", fail)
        with django_capture_on_commit_callbacks(execute=True):
            order = send(manager, meal[0], table)
        assert Order.objects.filter(pk=order.pk).exists()
        meal[1].refresh_from_db()
        assert meal[1].stock == 7

    def test_stale_ingredient_object_uses_current_balance(self, manager, meal):
        _, ingredient = meal
        stale = Ingredient.objects.get(pk=ingredient.pk)
        for obj in [ingredient, stale]:
            register_movement(ingredient=obj, movement_type="VENTA", quantity=3, created_by=manager)
        ingredient.refresh_from_db()
        assert ingredient.stock == 4

    def test_other_station_cannot_modify_item(self, client, manager, meal, django_user_model):
        user = django_user_model.objects.create_user(
            username="bar-test", email="bar@example.com", must_change_password=False
        )
        Employee.objects.create(user=user, position="BARTENDER", hire_date="2026-01-01")
        order = send(manager, meal[0])
        client.force_login(user)
        for name in ["start_preparing", "mark_delivered", "cancel_item"]:
            assert (
                client.post(reverse("kds:" + name, args=[order.items.get().pk])).status_code == 403
            )
        assert order.items.get().status == "PENDIENTE"


@pytest.mark.django_db
@pytest.mark.parametrize(
    "position,can_pay,can_discount",
    [
        ("MESERO", True, False),
        ("CAJERO", True, False),
        ("GERENTE", True, True),
        ("COCINERO", False, False),
        ("BODEGUERO", False, False),
    ],
)
def test_payment_permissions(client, django_user_model, manager, position, can_pay, can_discount):
    user = django_user_model.objects.create_user(
        username="role-user", email="role@example.com", must_change_password=False
    )
    Employee.objects.create(user=user, position=position, hire_date="2026-01-01")
    bill = Bill.objects.create(bill_type="LLEVAR", opened_by=manager, subtotal=10, total=10)
    client.force_login(user)
    response = client.post(reverse("payments:set_bill_discount", args=[bill.pk]), {"preset": "10"})
    assert response.status_code == (302 if can_discount else 403)
    response = client.post(
        reverse("payments:add_bill_split", args=[bill.pk]),
        {
            "label": "",
            "method": "EFECTIVO",
            "amount": "1",
            "request_key": str(uuid.uuid4()),
        },
    )
    assert response.status_code == (302 if can_pay else 403)
    assert bill.splits.count() == int(can_pay)


def run_parallel(function):
    barrier = Barrier(2)

    def worker():
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            return function()
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(worker) for _ in range(2)]
        return [f.result(timeout=20) for f in futures]


@pytest.mark.django_db(transaction=True)
def test_concurrent_stock_updates(manager, meal):
    ingredient_id = meal[1].pk

    def update():
        return register_movement(
            ingredient=Ingredient.objects.get(pk=ingredient_id),
            movement_type="VENTA",
            quantity=3,
            created_by=manager,
        ).pk

    assert len(set(run_parallel(update))) == 2
    meal[1].refresh_from_db()
    assert meal[1].stock == 4


@pytest.mark.django_db(transaction=True)
def test_concurrent_payment_replay(manager):
    bill = Bill.objects.create(bill_type="LLEVAR", opened_by=manager, subtotal=10, total=10)
    key = uuid.uuid4()

    def pay():
        return add_split(
            bill, label="", method="EFECTIVO", amount=4, request_key=key, actor=manager
        ).pk

    assert len(set(run_parallel(pay))) == 1
    assert PaymentSplit.objects.count() == 1
    assert PaymentEvent.objects.filter(action="payment_added").count() == 1


@pytest.mark.django_db(transaction=True)
def test_concurrent_bill_opening(manager, meal, table):
    order = Order.objects.create(table=table, created_by=manager)
    OrderItem.objects.create(order=order, product=meal[0])
    assert len(set(run_parallel(lambda: open_bill_for_table(table, manager).pk))) == 1
    assert Bill.objects.filter(table=table, status="ABIERTA").count() == 1


@pytest.mark.django_db(transaction=True)
def test_concurrent_order_replay(manager, meal, table):
    key = uuid.uuid4()
    assert len(set(run_parallel(lambda: send(manager, meal[0], table, key).pk))) == 1
    assert Order.objects.count() == 1
    meal[1].refresh_from_db()
    assert meal[1].stock == 7
