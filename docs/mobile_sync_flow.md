# Flujo de Sincronización Móvil — Depósito Olanchito

Este documento describe el ciclo operativo completo entre la aplicación Android de vendedores foráneos, el backend central en Django y el panel administrativo en React.

---

## 1. Arquitectura de Red Local (Desarrollo)

* **Servidor Django (Mac):** `0.0.0.0:8000` accesible en `http://10.0.0.7:8000/api/mobile/v1/`
* **Dispositivo Android (Samsung Galaxy S23 Ultra):** conectado a la misma red Wi-Fi que la Mac.
* **ALLOWED_HOSTS en desarrollo:** `localhost`, `127.0.0.1`, `10.0.0.7` (controlado mediante `DJANGO_ALLOWED_HOSTS` en variables de entorno).
* **Seguridad de producción:** Cuando `DJANGO_DEBUG=0`, Django activa automáticamente `SECURE_SSL_REDIRECT`, cookies seguras y exige definir `DJANGO_ALLOWED_HOSTS` con el dominio HTTPS oficial.

---

## 2. Flujo Operativo Paso a Paso

### Fase A — Inicio de jornada (En línea)
1. **Login:** Android autentica al vendedor en `POST /api/mobile/v1/auth/login/` y guarda `access` + `refresh` JWT y los datos de su `vehiculo_asignado`.
2. **Descarga de catálogos:**
   * Primera vez: descarga completa de `GET /api/mobile/v1/categories/`, `GET /api/mobile/v1/products/` y `GET /api/mobile/v1/customers/`.
   * Siguientes veces: sincronización incremental pasando `?updated_after=<ultimo_server_time>`.
3. **Carga del vehículo:**
   * Android consulta `GET /api/mobile/v1/inventory/vehicle/` para ver existencias reales en bodega.
   * El vendedor solicita su carga con `POST /api/mobile/v1/transfers/` (incluyendo un `mobile_uuid`).
   * Django valida atómicamente la bodega, descuenta de `bodega.Existencia` mediante `distribucion.services.agregar_linea`, crea la `Carga` (`estado="confirmada"`) y registra `MovimientoVehiculo(tipo="carga_bodega")`.
   * El vendedor verifica físicamente y confirma en `POST /api/mobile/v1/transfers/<id>/confirm/` (`estado="en_ruta"`).
   * **Regla:** Mientras esté offline, Android no puede crear nuevas transferencias de bodega.

### Fase B — Operación en ruta (Con o sin Internet)
1. El vendedor crea clientes nuevos localmente (con `mobile_uuid`, `nombre`, `telefono` obligatorio, `zona` y `ruta`).
2. El vendedor emite facturas contra su inventario local cargado en el vehículo:
   * Cada factura recibe un `uuid` v4 único y un `secuencia_local` consecutivo (`1, 2, 3...`).
   * Solo se permite pago en **efectivo** o **transferencia** (nunca crédito).
   * Se conservan precios, códigos, descripciones, categorías, unidades (`UN`) y libras (`LB`) históricos.
   * El comprobante offline se marca como `COMPROBANTE_INTERNO` (`es_documento_fiscal=false`) y **no** asigna CAI ni numeración fiscal.

### Fase C — Reconexión y Sincronización Automática
1. **Clientes pendientes:** Enviar primero los clientes offline a `POST /api/mobile/v1/customers/` usando su `mobile_uuid` para obtener su `id` y `codigo` definitivos en Django.
2. **Facturas pendientes:** Enviar el lote a `POST /api/mobile/v1/invoices/batch/`.
   * Django ordena el lote por `secuencia_local` y procesa **cada factura en su propia transacción atómica**.
   * Si el `uuid` ya existe en `Factura.mobile_uuid`, responde `already_synced` sin volver a descontar inventario.
   * Si la factura es nueva y hay stock en el vehículo (`en_camion(carga_linea)`), crea `Factura`, `FacturaLinea`, `Pago` y `MovimientoVehiculo(tipo="venta_ruta")`. **No vuelve a descontar de la bodega principal.**
   * Si la `secuencia_local` llega fuera de orden o con saltos, la factura se guarda con `estado_sincronizacion="fuera_de_orden"` para trazabilidad.
   * Si falta inventario en el vehículo, **no se descarta ni se altera silenciosamente**: se crea un registro `IncidenteSincronizacion` con el payload completo y se devuelve `status: "conflict"` + `incident_id`.
3. **Verificación en React:**
   * Las facturas sincronizadas aparecen de inmediato en `/ruta`, en los informes de `/reportes` (por categoría, vendedor, ruta y punto) y en el cuadre de `/regreso` al final del día, identificadas con etiquetas de `Origen: Android (Ruta)`, estado de sincronización, vehículo y secuencia.

---

## 3. Lista de Verificación para Pruebas con Samsung Galaxy S23 Ultra

1. Verificar que la Mac y el S23 Ultra estén en la misma red Wi-Fi y la Mac conserve IP `10.0.0.7`.
2. Iniciar Django en `0.0.0.0:8000`:
   ```bash
   cd /Users/admin/.gemini/antigravity/scratch/pollo_o/backend
   ../.venv/bin/python manage.py runserver 0.0.0.0:8000
   ```
3. Desde el navegador del S23 Ultra o Retrofit, verificar conectividad en `http://10.0.0.7:8000/api/mobile/v1/auth/login/`.
4. Asegurar que el usuario `vendedor` tenga un vehículo asignado (ej. `Camión 1`) y existencias cargadas en bodega para probar transferencias y ventas offline.


---

## Flujo actualizado v1.1 – Cierre de Ruta, Solicitudes y Encargos

1. **Solicitud de carga (Android o Web):** El vendedor consulta stock de bodega (`GET /requests/`) y envía solicitud (`POST /requests/`). **No descuenta bodega.**
2. **Revisión de Gerencia (Web):** Gerencia aprueba, ajusta cantidades/ruta o rechaza (`POST /api/distribucion/solicitudes/<id>/decidir/`). **Todavía no descuenta bodega.**
3. **Chequeo físico de salida (Bodega Web):** Bodega confirma cantidades físicas (`POST /api/distribucion/solicitudes/<id>/chequear-salida/`). Aquí ocurre el descuento atómico de bodega (FEFO), se carga el vehículo y la ruta pasa a `en_ruta`.
4. **Operación en ruta (Android):** El vendedor factura (por defecto `lleva_cai: false`, o `lleva_cai: true` si aplica) y actualiza encargos de Gerencia (`POST /tasks/<id>/status/`).
5. **Finalización de ruta (Android):** El vendedor presiona "Finalizar ruta" → `POST /api/mobile/v1/transfers/<id>/finish/` con `finish_uuid` único.
   - Si no hay red, Android encola el `finish_uuid` y lo reenvía al reconectar.
   - Django cambia la carga a `regreso_pendiente_chequeo` y la muestra en Web **"Pendiente de chequeo de carga al regresar"**.
6. **Chequeo físico de regreso (Bodega Web):** Bodega valida sobrante/dañado en `/regreso`, cierra la carga (`estado = cerrada`) y el vehículo vuelve automáticamente a estado único **Disponible**.
