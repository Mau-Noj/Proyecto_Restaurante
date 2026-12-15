from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("inventory", "0002_alter_stockmovement_movement_type"),
        ("orders", "0007_order_snapshots"),
    ]
    operations = [
        migrations.AddField(
            "stockmovement",
            "order_item",
            models.ForeignKey(
                to="orders.orderitem",
                null=True,
                blank=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="stock_movements",
            ),
        ),
        migrations.AddConstraint(
            "stockmovement",
            models.UniqueConstraint(
                fields=["order_item", "ingredient", "movement_type"],
                name="unique_item_stock_movement",
            ),
        ),
        migrations.AddConstraint(
            "stockmovement",
            models.CheckConstraint(
                condition=models.Q(quantity__gt=0), name="stock_quantity_positive"
            ),
        ),
    ]
