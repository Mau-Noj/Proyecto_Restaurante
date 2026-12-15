import uuid
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def prepare_existing(apps, schema_editor):
    alias = schema_editor.connection.alias
    Bill = apps.get_model("payments", "Bill")
    Split = apps.get_model("payments", "PaymentSplit")
    duplicates = (
        Bill.objects.using(alias)
        .filter(status="ABIERTA", table__isnull=False)
        .values("table_id")
        .annotate(n=models.Count("id"))
        .filter(n__gt=1)
    )
    if duplicates.exists():
        raise RuntimeError(
            "Hay mesas con varias cuentas abiertas. Conciliarlas antes de aplicar esta migración."
        )
    for split in Split.objects.using(alias).all().iterator():
        split.request_key = uuid.uuid4()
        split.save(using=alias, update_fields=["request_key"])


class Migration(migrations.Migration):
    dependencies = [
        ("payments", "0002_bill_discount"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.AddField(
            "paymentsplit", "request_key", models.UUIDField(null=True, editable=False)
        ),
        migrations.RunPython(prepare_existing, migrations.RunPython.noop),
        migrations.AlterField(
            "paymentsplit",
            "request_key",
            models.UUIDField(default=uuid.uuid4, unique=True, editable=False),
        ),
        migrations.AddConstraint(
            "bill",
            models.UniqueConstraint(
                fields=["table"],
                condition=models.Q(status="ABIERTA"),
                name="one_open_bill_per_table",
            ),
        ),
        migrations.CreateModel(
            name="PaymentEvent",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("request_key", models.UUIDField(null=True, unique=True, editable=False)),
                ("action", models.CharField(max_length=30)),
                ("details", models.JSONField(default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "actor",
                    models.ForeignKey(
                        to=settings.AUTH_USER_MODEL,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                    ),
                ),
                (
                    "bill",
                    models.ForeignKey(
                        to="payments.bill",
                        related_name="events",
                        on_delete=django.db.models.deletion.PROTECT,
                    ),
                ),
            ],
            options={"ordering": ["created_at", "pk"]},
        ),
    ]
