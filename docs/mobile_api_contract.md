# Contrato Técnico API Móvil — Depósito Olanchito (`/api/mobile/v1/`)

Documento de referencia oficial para el desarrollo del cliente Android (Retrofit / OkHttp) conectado al backend Django de **Depósito Olanchito**.

---

## 1. Configuración de Conexión

| Entorno | Dirección Base | Protocolo | Notas |
| --- | --- | --- | --- |
| **Desarrollo Local (LAN Mac + S23 Ultra)** | `http://10.0.0.7:8000/api/mobile/v1/` | HTTP | Solo red Wi-Fi local. No usar `localhost` desde Android. |
| **Producción (Futuro)** | `https://<dominio-autorizado>/api/mobile/v1/` | HTTPS | Configurar `DJANGO_DEBUG=0`, `DJANGO_ALLOWED_HOSTS` y TLS. |

### Arranque del servidor Django en red local
```bash
python backend/manage.py runserver 0.0.0.0:8000
```

### Encabezados HTTP
* `Content-Type: application/json`
* `Accept: application/json`
* `Authorization: Bearer <access_token>` *(obligatorio en todos los endpoints excepto `auth/login/` y `auth/refresh/`)*

---

## 2. Autenticación y Perfil

### 2.1 `POST /api/mobile/v1/auth/login/`
Inicia sesión con un usuario Django activo autorizado para ruta (`vendedor` o `gerencia`).

**Request JSON:**
```json
{
  "username": "vendedor",
  "password": "Pollo2026"
}
```

**Response `200 OK`:**
```json
{
  "access": "<jwt_access_token>",
  "refresh": "<jwt_refresh_token>",
  "user": {
    "id": 4,
    "username": "vendedor",
    "full_name": "Vendedor Demo",
    "email": "",
    "phone": "",
    "is_active": true
  },
  "vendedor": { "id": 4, "nombre": "Vendedor Demo" },
  "rol": { "code": "vendedor", "name": "Vendedor" },
  "vehiculo_asignado": {
    "id": 1,
    "codigo": "camion-1",
    "nombre": "Camión 1",
    "tipo": "camion",
    "tipo_label": "Camión"
  },
  "punto_venta": { "id": 1, "code": "ruta_foranea", "name": "Ruta foránea" },
  "permisos": { "facturacion.ruta": "own", "clientes.gestionar": "own" },
  "server_time": "2026-11-26T22:50:00-06:00"
}
```
* **Errores:** `400` (faltan campos), `401` (credenciales inválidas o cuenta inactiva), `403` (rol sin permiso para app móvil).

### 2.2 `POST /api/mobile/v1/auth/refresh/`
Renueva el `access` token.
```json
{ "refresh": "<jwt_refresh_token>" }
```
**Response `200 OK`:** `{ "access": "<new_access_token>" }`

### 2.3 `POST /api/mobile/v1/auth/logout/`
Cierra sesión en el backend (`200 OK`: `{ "status": "logged_out", "server_time": "..." }`). El cliente Android debe eliminar los tokens almacenados localmente.

### 2.4 `GET /api/mobile/v1/users/me/`
Devuelve el perfil actualizado, vehículo asignado, punto de venta y permisos del usuario autenticado.

---

## 3. Catálogo de Productos y Categorías

### 3.1 `GET /api/mobile/v1/products/`
Devuelve únicamente **productos activos** (`activo=true`). Los códigos se devuelven exactamente como fueron registrados (incluidos ceros iniciales como `"0112"`).

**Query params opcionales:**
* `updated_after` (ISO-8601, ej. `2026-11-26T10:00:00-06:00`): sincronización incremental.
* `q`: búsqueda por código o descripción.
* `categoria_id`: filtrar por categoría.

**Response `200 OK`:**
```json
{
  "count": 1,
  "incremental": false,
  "server_time": "2026-11-26T22:50:00-06:00",
  "results": [
    {
      "id": 10,
      "codigo": "0112",
      "descripcion": "ALAS DE POLLO PROG",
      "categoria_id": 9,
      "categoria_nombre": "PROG CARNE",
      "categoria_confirmada": true,
      "unidad": "libra",
      "unidad_medida": "LB",
      "precio_vigente": "68.00",
      "usa_decimales": true,
      "activo": true,
      "actualizado_en": "2026-11-26T15:47:07-06:00"
    }
  ]
}
```

### 3.2 `GET /api/mobile/v1/categories/`
Devuelve categorías activas. Soporta `?updated_after=ISO8601`.

```json
{
  "count": 12,
  "incremental": false,
  "server_time": "2026-11-26T22:50:00-06:00",
  "results": [
    {
      "id": 1,
      "nombre": "AVICOLA",
      "activa": true,
      "pendiente_revision": false,
      "actualizado_en": "2026-11-26T15:47:05-06:00"
    }
  ]
}
```

---

## 4. Clientes

### 4.1 `GET /api/mobile/v1/customers/`
Lista los clientes activos ordenados automáticamente por **prioridad de compra** (mayor monto/volumen en los últimos 30–60 días primero). Soporta `?updated_after=`, `?q=`, `?zona=`, `?ruta=`, `?usar_zona_configurada=1`, `?dias_ventana=45` (entre `30` y `60`).
Incluye `zona_configurada`, `zona_filtrada`, `dias_ventana`, catálogos dinámicos `zonas` y `rutas`, y por cada cliente los campos de priorización:
* `ranking_zona`: posición por volumen/monto en la zona (`1, 2, ...` o `null` si no tiene compras en la ventana).
* `es_top_cliente`: `true` para los clientes prioritarios del cuartil superior de la zona.
* `etiqueta_prioridad`: `"Top cliente"`, `"Frecuente"`, `"Activo"` o `""`.
* `monto_promedio`: ticket promedio en la ventana (`"1250.00"`).
* `monto_ultimos_dias`: monto total comprado en la ventana (`"5000.00"`).
* `volumen_ultimos_dias`: cantidad total comprada en la ventana (`"80.000"`).
* `compras_ultimos_dias`: número de compras vigentes en la ventana.

### 4.1.b `GET / PUT / PATCH /api/mobile/v1/route/config/`
Permite consultar y guardar la configuración de ruta por **Zona** del vendedor autenticado.

**Request JSON (`PUT`/`PATCH`):**
```json
{
  "zona_codigo": "24_de_mayo",
  "ruta_codigo": "olanchito",
  "dias_ventana": 45
}
```

**Response `200 OK`:**
```json
{
  "vendedor_id": 4,
  "zona_codigo": "24_de_mayo",
  "ruta_codigo": "olanchito",
  "dias_ventana": 45,
  "actualizado_en": "2026-12-15T23:50:00-06:00",
  "zonas": [{ "code": "24_de_mayo", "name": "24 de Mayo" }],
  "rutas": [{ "code": "olanchito", "name": "Olanchito" }],
  "server_time": "2026-12-15T23:50:00-06:00"
}
```

### 4.2 `POST /api/mobile/v1/customers/`
Registra un cliente nuevo (o sincroniza uno creado offline usando `mobile_uuid` de forma idempotente).

**Request JSON:**
```json
{
  "mobile_uuid": "a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d",
  "nombre": "Pulpería San José",
  "telefono": "99887766",
  "zona": "24_de_mayo",
  "ruta": "olanchito",
  "direccion": "Frente a la escuela"
}
```

**Response `201 Created` (o `200 OK` con `status: "already_synced"` si el `mobile_uuid` ya existía):**
```json
{
  "status": "created",
  "cliente": {
    "id": 15,
    "codigo": "CL-00015",
    "mobile_uuid": "a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d",
    "nombre": "Pulpería San José",
    "telefono": "99887766",
    "zona": "24_de_mayo",
    "zona_label": "24 de Mayo",
    "ruta": "olanchito",
    "ruta_label": "Olanchito",
    "direccion": "Frente a la escuela",
    "punto_id": 1,
    "punto_code": "ruta_foranea",
    "punto_nombre": "Ruta foránea",
    "vendedor_id": 4,
    "activo": true,
    "creado_en": "2026-11-26T22:51:00-06:00",
    "actualizado_en": "2026-11-26T22:51:00-06:00"
  }
}
```
* **Reglas:** `telefono`, `zona` y `ruta` son obligatorios. Si ya existe otro cliente con el mismo nombre y teléfono exactos devuelve `409 Conflict`. Si comparte teléfono con otro nombre devuelve `advertencias`.

---

## 5. Vehículo, Inventario y Transferencias de Carga

### 5.1 `GET /api/mobile/v1/vehicles/assigned/`
Devuelve el vehículo activo asignado al vendedor autenticado (`404` si no tiene vehículo asignado).

### 5.2 `GET /api/mobile/v1/inventory/vehicle/?fecha=YYYY-MM-DD`
Devuelve la carga activa del vehículo (`carga`, con `cantidad_cargada`, `vendido`, `disponible` por cada `carga_linea_id`) y las existencias disponibles en bodega (`bodega_disponible`) para solicitar carga.

### 5.3 `POST /api/mobile/v1/transfers/`
Solicita y ejecuta una transferencia atómica desde **Bodega Principal** hacia el vehículo asignado al vendedor. Requiere conexión en línea.

**Request JSON:**
```json
{
  "mobile_uuid": "11111111-2222-4333-8444-555555555555",
  "fecha": "2026-11-26",
  "nota": "Carga matutina ruta Olanchito",
  "items": [
    { "producto_id": 10, "cantidad": "40.000" },
    { "producto_id": 25, "cantidad": "15.000" }
  ]
}
```

**Response `201 Created`:**
```json
{
  "status": "confirmed",
  "transfer": {
    "transfer_id": 8,
    "mobile_uuid": "11111111-2222-4333-8444-555555555555",
    "bodega_origen": "Bodega Principal",
    "vehiculo": { "id": 1, "codigo": "camion-1", "nombre": "Camión 1" },
    "vendedor": { "id": 4, "nombre": "Vendedor Demo" },
    "fecha": "2026-11-26",
    "estado": "confirmada",
    "origen": "android",
    "confirmada_en": null,
    "lineas": [
      {
        "carga_linea_id": 21,
        "producto_id": 10,
        "codigo": "0112",
        "descripcion": "ALAS DE POLLO PROG",
        "categoria_nombre": "PROG CARNE",
        "unidad": "libra",
        "unidad_medida": "LB",
        "cantidad_cargada": "40.000",
        "vendido": "0.000",
        "disponible": "40.000",
        "precio_vigente": "68.00"
      }
    ]
  }
}
```
* **Validación:** Nunca permite asignar cantidades mayores a la existencia real de bodega (`400 Bad Request`).

### 5.4 `POST /api/mobile/v1/transfers/<transfer_id>/confirm/`
El vendedor confirma la recepción física de la carga e inicia la ruta (`estado` pasa a `"en_ruta"`).

---

## 6. Facturación Móvil y Sincronización por Lotes

### 6.1 `POST /api/mobile/v1/invoices/` (Factura individual)
### 6.2 `POST /api/mobile/v1/invoices/batch/` (Lote de facturas pendientes)

**Reglas obligatorias:**
* `uuid`: UUID v4 generado en Android. Garantiza idempotencia estricta (nunca duplica ni descuenta inventario dos veces).
* `forma_pago`: estrictamente `"efectivo"` o `"transferencia"`. **No se permiten ventas al crédito** para vendedores foráneos (`reason: "credito_no_permitido"`).
* Descuenta inventario únicamente del **vehículo** (nunca vuelve a descontar de bodega).
* Conserva todos los campos históricos de cada línea (`codigo_producto`, `descripcion`, `categoria`, `unidad_medida`, `unidades`, `libras`, `precio_unitario`, `descuento`, `importe`).
* Marca `es_documento_fiscal: false` para comprobantes generados offline (no asigna CAI ni numeración fiscal no autorizada).

**Request JSON (`POST /api/mobile/v1/invoices/`):**
```json
{
  "uuid": "f47ac10b-58cc-4372-a567-0e02b2c3d479",
  "vehiculo_id": 1,
  "transfer_id": 8,
  "cliente_id": 15,
  "emitida_local_en": "2026-11-26T10:15:30-06:00",
  "secuencia_local": 1,
  "dispositivo_id": "S23-ULTRA-01",
  "tipo_documento": "COMPROBANTE_INTERNO",
  "forma_pago": "efectivo",
  "referencia_pago": "",
  "lineas": [
    {
      "carga_linea_id": 21,
      "producto_id": 10,
      "codigo_producto": "0112",
      "descripcion": "ALAS DE POLLO PROG",
      "categoria": "PROG CARNE",
      "unidad_medida": "LB",
      "unidades": "0.000",
      "libras": "5.500",
      "cantidad": "5.500",
      "precio_unitario": "68.00",
      "descuento": "0.00",
      "importe": "374.00"
    }
  ]
}
```

**Request JSON (`POST /api/mobile/v1/invoices/batch/`):**
```json
{
  "invoices": [
    { "uuid": "...", "secuencia_local": 1, "...": "..." },
    { "uuid": "...", "secuencia_local": 2, "...": "..." }
  ]
}
```

**Response `200 OK` del lote (resultados independientes por UUID):**
```json
{
  "server_time": "2026-11-26T22:55:00-06:00",
  "summary": { "synced": 1, "already_synced": 1, "conflict": 0, "rejected": 0 },
  "results": [
    {
      "uuid": "f47ac10b-58cc-4372-a567-0e02b2c3d479",
      "status": "synced",
      "factura_id": 42,
      "codigo": "FAC-00042",
      "estado_sincronizacion": "sincronizada",
      "es_documento_fiscal": false,
      "recibido_en": "2026-11-26T22:55:00-06:00",
      "message": "Factura sincronizada correctamente.",
      "reason": null
    }
  ]
}
```

### Estados de sincronización por UUID

| `status` | HTTP (individual) | Significado | Acción recomendada en Android |
| --- | --- | --- | --- |
| `synced` | `201` | Factura registrada y descontada del vehículo. | Marcar como sincronizada con `factura_id` y `codigo`. |
| `already_synced` | `200` | UUID ya existía en Django (reintento seguro). | Marcar como sincronizada sin reenviar. |
| `conflict` | `409` | Conflicto de inventario o carga no activa. Se registró un `IncidenteSincronizacion` (`incident_id`). | Mostrar alerta de revisión y no descartar localmente. |
| `rejected` | `400` | Error de validación o regla de negocio (ej. `credito_no_permitido`, `vehiculo_no_autorizado`). | Mostrar motivo (`reason` / `message`) al vendedor. |

---

## 7. Estado de Sincronización

### `GET /api/mobile/v1/sync/status/`
Devuelve el estado de la carga del día, total de facturas sincronizadas, `ultima_secuencia_hoy` y lista de `conflictos_pendientes`.


---

## Actualización v1.1 – Flujo de Finalización de Ruta, Solicitudes, Encargos y CAI

### 1. Finalización de ruta (Idempotente)
`POST /api/mobile/v1/transfers/<carga_id>/finish/`

Cuando el vendedor presiona **"Finalizar ruta"** en Android, la app envía:
```json
{
  "finish_uuid": "9c3a2b10-5f44-4a9b-8f12-1e2d3c4b5a6f",
  "observaciones": "Regreso sin novedades",
  "inventario_restante": [{"producto_id": 12, "cantidad": "3.000"}],
  "danados": [],
  "perdidas": [],
  "emitida_local_en": "2026-11-27T17:30:00-06:00"
}
```
- **Efecto en backend:** Transiciona la carga a `regreso_pendiente_chequeo`, guarda `regreso_declarado_por`, `regreso_declarado_en` y `declaracion_regreso`, y registra auditoría en `HistorialTransicion`.
- **Idempotencia:** Reenviar el mismo `finish_uuid` devuelve `200 OK` con `already_processed: true` sin duplicar registros ni errores.
- **Regla clave:** El camión **NO** pasa a `Disponible` automáticamente; aparece inmediatamente en la pantalla web **"Pendiente de chequeo de carga al regresar"** hasta que Bodega confirme físicamente el retorno.

### 2. Solicitudes de carga de productos
- `GET /api/mobile/v1/requests/`: lista las solicitudes del vendedor + `bodega_disponible` (consulta de stock sin descontar).
- `POST /api/mobile/v1/requests/`: crea una `SolicitudCarga` (`pendiente_aprobacion`) sin descontar inventario de bodega.
  - Soporta `mobile_uuid` para idempotencia, `ruta_solicitada` (`olanchito` | `valle_arriba`), `modalidad_jornada` (`ruta_comercial` | `encargo_gerencia` | `mixta`), `fecha_solicitada`, `observaciones`, `items: [{producto_id, cantidad}]`.
  - Flujo posterior en web: Gerencia aprueba/modifica/rechaza → Bodega realiza chequeo físico de salida y descuenta stock → camión pasa a `en_ruta`.

### 3. Encargos de Gerencia
- `GET /api/mobile/v1/tasks/`: lista los encargos asignados al vendedor autenticado.
- `POST /api/mobile/v1/tasks/<encargo_id>/status/`: actualiza el estado del encargo (`recibido`, `en_ejecucion`, `completado`, `no_completado`) con campo opcional `resultado`.

### 4. Selector `lleva_cai` en facturación móvil
En `POST /api/mobile/v1/invoices/` y `POST /api/mobile/v1/invoices/batch/`:
- Campo booleano opcional `lleva_cai` (**por defecto `false`**).
- `lleva_cai: false` → se emite como **Comprobante interno** (`es_documento_fiscal: false`, `tipo_fiscal: "COMPROBANTE_INTERNO"`), sin consumir correlativo CAI.
- `lleva_cai: true` → valida estrictamente el rango CAI activo y vigente de Depósito Olanchito para el punto; si no existe, está vencido o agotado, rechaza con `reason: "cai_no_disponible"`.
