# Demo de AWS — dada de baja

**Estado actual:** entorno destruido mediante `terraform destroy` el 21 de
septiembre de 2026, por solicitud del propietario. Terraform confirmó tres
recursos destruidos. AWS confirmó la instancia terminada y la eliminación del
volumen raíz, la IP elástica y el security group. El estado de Terraform quedó
sin recursos administrados.

La aplicación y las credenciales de esa base demo ya no están operativas. Las
direcciones e instrucciones siguientes quedan como registro del despliegue
anterior; la IP fue liberada y no debe usarse para acceder al proyecto.

Recuperación realizada el 21 de septiembre de 2026 con el código local del proyecto.
La instancia anterior ya no existía. Se creó una base nueva con datos demo,
según lo autorizado; no se recuperaron datos históricos.

- URL: http://34.227.43.238:8000/accounts/login/admin/
- Usuario: `admin`. Contraseña temporal en el archivo local `infra/demo/.env.access`.
- El primer acceso exige cambiar la contraseña.
- Instancia: `i-0107c43aa82a5e338`, región `us-east-1`, tipo `t3.small`.
- Directorio del servidor: `/home/ubuntu/app`.
- Servicios: Nginx, Django/Daphne, PostgreSQL 16 y Redis 7.
- Nginx publica el puerto 8000; PostgreSQL y Redis solo están en la red Docker.
- El acceso actual usa HTTP. No se configuraron dominio ni TLS para esta demo.

## Acceso y operación

Desde la raíz del proyecto, usando la copia privada local de la llave:

```bash
ssh -i infra/demo/zennin_demo_ec2.pem ubuntu@34.227.43.238
```

En el servidor:

```bash
cd /home/ubuntu/app
docker compose -p restaurante -f infra/demo/compose.yml ps
docker compose -p restaurante -f infra/demo/compose.yml logs --tail=100 web
docker compose -p restaurante -f infra/demo/compose.yml up -d
```

Los servicios tienen `restart: unless-stopped`. La base, los archivos subidos y
los estáticos usan volúmenes persistentes. Para detener la demo sin borrar datos,
se puede detener la instancia desde la consola EC2. Al iniciarla, Docker vuelve
a levantar los servicios que estaban activos. No usar `down -v`: elimina los volúmenes.

Para desplegar cambios, transferir el código actualizado al directorio del servidor
y ejecutar allí:

```bash
docker compose -p restaurante -f infra/demo/compose.yml build web
docker compose -p restaurante -f infra/demo/compose.yml run --rm web python manage.py migrate --noinput
docker compose -p restaurante -f infra/demo/compose.yml run --rm web python manage.py collectstatic --noinput
docker compose -p restaurante -f infra/demo/compose.yml up -d
```

La imagen inicial incluye una copia del código local, incluidos cambios sin commit;
el directorio remoto no es un clon Git. Las credenciales de ejecución están en
`infra/demo/.env` y no se incluyen en la imagen.

## Estado de Terraform

El estado vigente está en `infra/terraform/environments/demo/terraform.tfstate`.
La guía y el estado de `infra-handoff` corresponden a recursos anteriores:
no deben sobrescribir este estado actualizado.

Se reutilizaron la IP elástica y el security group. El plan aplicado creó una
instancia y reasoció la IP, sin destruir recursos. Las herramientas de esta sesión
se instalaron temporalmente en `/tmp/restaurante-infra-tools/bin`.

Los archivos `.env`, `.env.access`, la llave PEM y el estado de Terraform están
excluidos de Git. No publicar ni compartir su contenido.

## Verificación

- `manage.py check`: sin problemas.
- `makemigrations --check --dry-run`: sin cambios pendientes.
- Login y CSS públicos: HTTP 200; `/healthz/`: estado OK.
- Login real del administrador: correcto, con cambio inicial obligatorio.
- Conexiones WebSocket autenticadas de cocina y bar: HTTP 101.
- PostgreSQL y Redis: contenedores saludables.
- Suite: 121 aprobadas, 4 fallidas. Se ejecutó en un contenedor temporal y una
  base de pruebas separada. Log remoto: `/tmp/restaurante-tests.log`.

Fallos de la suite sobre las plantillas actuales:

- `test_only_oldest_pending_item_is_highlighted`: espera `border-emerald-400/60`.
- `test_libre_table_only_offers_adding_products`: espera `Agregar productos`.
- Dos casos de `test_login_page_has_tour_buttons_and_anchors`: esperan `Ver Premium`.

No se modificaron esas plantillas ni las pruebas durante el despliegue.
