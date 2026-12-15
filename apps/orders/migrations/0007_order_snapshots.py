from django.db import migrations, models


def snapshot_existing(apps, schema_editor):
    Order = apps.get_model("orders", "Order")
    OrderItem = apps.get_model("orders", "OrderItem")
    alias = schema_editor.connection.alias
    Order.objects.using(alias).update(inventory_applied=True)
    for item in OrderItem.objects.using(alias).select_related("product").iterator():
        item.unit_price = item.product.price
        item.product_name = item.product.name
        item.price_is_estimated = True
        item.save(using=alias, update_fields=["unit_price", "product_name", "price_is_estimated"])


class Migration(migrations.Migration):
    dependencies = [("orders", "0006_alter_orderitem_status")]
    operations = [
        migrations.AddField(
            "order",
            "request_key",
            models.UUIDField(null=True, blank=True, unique=True, editable=False),
        ),
        migrations.AddField(
            "order",
            "request_fingerprint",
            models.CharField(max_length=64, default="", editable=False),
        ),
        migrations.AddField(
            "order", "inventory_applied", models.BooleanField(default=False, editable=False)
        ),
        migrations.AddField(
            "orderitem",
            "unit_price",
            models.DecimalField(max_digits=8, decimal_places=2, null=True),
        ),
        migrations.AddField(
            "orderitem",
            "product_name",
            models.CharField(max_length=150, default=""),
            preserve_default=False,
        ),
        migrations.AddField(
            "orderitem", "price_is_estimated", models.BooleanField(default=False, editable=False)
        ),
        migrations.AddField(
            "orderitem", "inventory_tracked", models.BooleanField(default=False, editable=False)
        ),
        migrations.RunPython(snapshot_existing, migrations.RunPython.noop),
        migrations.AlterField(
            "orderitem", "unit_price", models.DecimalField(max_digits=8, decimal_places=2)
        ),
    ]
