import uuid
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.contrib.auth import authenticate
from django.db.models import Q, Sum
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from accounts.audit import client_ip_from_request, registrar_auditoria
from accounts.authentication import LoginFailedRateThrottle, blacklist_token_jti
from accounts.views import ActiveUserTokenRefreshView
from bodega.models import Existencia, TipoUbicacion
from clientes.models import Cliente, PuntoVenta, RutaCliente, Zona, ZonaCliente
from distribucion.models import Vehiculo
from distribucion.serializers import tipo_vehiculo_label
from productos.models import Categoria, PrecioEspecialCliente, Producto
from productos.views import ensure_niveles_precio


def _assigned_vehicle(user):
    return Vehiculo.objects.filter(vendedor=user, activo=True).order_by("codigo").first()


def _mobile_profile(user):
    vehicle = _assigned_vehicle(user)
    punto = PuntoVenta.objects.filter(code="ruta_foranea").first()
    return {
        "user": {
            "id": user.id,
            "username": user.username,
            "full_name": user.get_full_name().strip() or user.username,
            "email": user.email,
            "phone": getattr(user, "phone", ""),
            "is_active": user.is_active,
        },
        "vendedor": {
            "id": user.id,
            "nombre": user.get_full_name().strip() or user.username,
        },
        "rol": {
            "code": user.role.code if user.role_id else "",
            "name": user.role.name if user.role_id else "",
        },
        "vehiculo_asignado": (
            {
                "id": vehicle.id,
                "codigo": vehicle.codigo,
                "nombre": vehicle.nombre,
                "tipo": vehicle.tipo,
                "tipo_label": tipo_vehiculo_label(vehicle.tipo),
            }
            if vehicle
            else None
        ),
        "punto_venta": (
            {"id": punto.id, "code": punto.code, "name": punto.name}
            if punto
            else None
        ),
        "permisos": user.access_map(),
        "server_time": timezone.now().isoformat(),
    }


def _require_mobile_access(user):
    if not user.is_active:
        raise PermissionDenied("La cuenta del usuario está inactiva.")
    if not (user.has_access("facturacion.ruta", "own") or user.has_access("usuarios.gestionar", "full")):
        raise PermissionDenied("Tu rol no está autorizado para operar la aplicación móvil de ruta.")


def _parse_updated_after(raw):
    if not raw:
        return None
    dt = parse_datetime(raw.strip())
    if dt is None:
        raise ValidationError({"updated_after": "Formato ISO-8601 inválido (ej. 2026-11-26T12:00:00Z)."})
    if timezone.is_naive(dt):
        dt = timezone.make_aware(dt, timezone.get_current_timezone())
    return dt


class MobileLoginView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [LoginFailedRateThrottle]
    throttle_scope = "login"

    def post(self, request):
        username = (request.data.get("username") or "").strip()
        password = request.data.get("password") or ""
        ip = client_ip_from_request(request)
        if not username or not password:
            LoginFailedRateThrottle.record_failed_attempt(request, self)
            registrar_auditoria(
                usuario=None,
                modulo="AUTH",
                accion="LOGIN_FALLIDO",
                detalle=f"Intento de login móvil incompleto para '{username or '-'}' desde IP {ip or 'desconocida'}.",
                referencia=(username or "-")[:120],
                origen="ANDROID",
            )
            return Response(
                {"detail": "Usuario o contraseña incorrectos."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        user = authenticate(request=request, username=username, password=password)
        if user is None:
            LoginFailedRateThrottle.record_failed_attempt(request, self)
            registrar_auditoria(
                usuario=None,
                modulo="AUTH",
                accion="LOGIN_FALLIDO",
                detalle=f"Intento de login móvil fallido para '{username}' desde IP {ip or 'desconocida'}.",
                referencia=username[:120],
                origen="ANDROID",
            )
            return Response(
                {"detail": "Usuario o contraseña incorrectos."},
                status=status.HTTP_401_UNAUTHORIZED,
            )
        try:
            _require_mobile_access(user)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)

        refresh = RefreshToken.for_user(user)
        registrar_auditoria(
            usuario=user,
            modulo="AUTH",
            accion="LOGIN",
            detalle=f"Inicio de sesión móvil ({user.username}) desde IP {ip or 'desconocida'}.",
            referencia=user.username,
            origen="ANDROID",
        )
        return Response(
            {
                "access": str(refresh.access_token),
                "refresh": str(refresh),
                **_mobile_profile(user),
            }
        )


class MobileRefreshView(ActiveUserTokenRefreshView):
    pass


class MobileLogoutView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        if request.auth is not None:
            blacklist_token_jti(request.auth.get("jti"), request.auth.get("exp"))
        raw_refresh = request.data.get("refresh") if isinstance(request.data, dict) else None
        if raw_refresh:
            try:
                tok = RefreshToken(raw_refresh)
                blacklist_token_jti(tok.get("jti"), tok.get("exp"))
            except TokenError:
                pass
        registrar_auditoria(
            usuario=request.user,
            modulo="AUTH",
            accion="LOGOUT",
            detalle=f"Cierre de sesión móvil ({request.user.username}).",
            referencia=request.user.username,
            origen="ANDROID",
        )
        return Response({"status": "logged_out", "server_time": timezone.now().isoformat()})


class MobileMeView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        _require_mobile_access(request.user)
        return Response(_mobile_profile(request.user))


class MobileAssignedVehicleView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        _require_mobile_access(request.user)
        vehicle = _assigned_vehicle(request.user)
        if vehicle is None:
            return Response(
                {"detail": "No tienes un vehículo activo asignado.", "vehiculo": None},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(
            {
                "vehiculo": {
                    "id": vehicle.id,
                    "codigo": vehicle.codigo,
                    "nombre": vehicle.nombre,
                    "tipo": vehicle.tipo,
                    "tipo_label": tipo_vehiculo_label(vehicle.tipo),
                    "vendedor_id": request.user.id,
                    "vendedor_nombre": request.user.get_full_name().strip() or request.user.username,
                },
                "server_time": timezone.now().isoformat(),
            }
        )


def _bodega_ubicacion_q():
    return Q(ubicacion__isnull=True) | Q(
        ubicacion__tipo__in=[TipoUbicacion.BODEGA_PRINCIPAL, TipoUbicacion.CUARTO_FRIO]
    )


def _bodega_stock_map(product_ids):
    if not product_ids:
        return {}
    rows = (
        Existencia.objects.filter(
            producto_id__in=product_ids,
            cantidad__gt=0,
        )
        .filter(_bodega_ubicacion_q())
        .values("producto_id")
        .annotate(total=Sum("cantidad"))
    )
    return {row["producto_id"]: row["total"] or Decimal("0.000") for row in rows}


def _serialize_mobile_product(p, niveles, stock_map):
    base = p.precio_base or Decimal("0.00")
    piso = p.calcular_precio_piso(niveles)
    precios_niveles = p.calcular_niveles_protegidos(niveles)
    precios_categoria = {str(item["nivel"]): item["precio"] for item in precios_niveles}
    desc_max_pct = (
        (((base - piso) / base) * Decimal("100.00")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if base > 0 and piso < base
        else Decimal("0.00")
    )

    stock_dec = stock_map.get(p.id, Decimal("0.000"))
    return {
        "id": p.id,
        "codigo": p.codigo,
        "sku": p.codigo,
        "codigo_barra": p.codigo_barra,
        "descripcion": p.nombre,
        "nombre": p.nombre,
        "categoria_id": p.categoria_id,
        "categoria_nombre": p.categoria.nombre if p.categoria_id else "",
        "categoria_confirmada": p.categoria_confirmada,
        "unidad": p.unidad,
        "unidad_medida": p.unidad_codigo,
        "precio_vigente": f"{base:.2f}",
        "precio_base": f"{base:.2f}",
        "precio_minimo": f"{piso:.2f}",
        "precio_minimo_configurado": f"{p.precio_minimo:.2f}" if p.precio_minimo is not None else None,
        "descuento_maximo_porcentaje": f"{desc_max_pct:.2f}",
        "precios_categoria": precios_categoria,
        "precios_niveles": precios_niveles,
        "existencia_bodega": float(round(stock_dec, 3)),
        "usa_decimales": p.usa_decimales,
        "activo": bool(p.activo),
        "is_active": bool(p.activo),
        "actualizado_en": p.actualizado_en.isoformat(),
    }


def _vendedor_favoritos_y_listas(user):
    from clientes.models import ClienteFavoritoVendedor, ListaZonaVendedor

    favoritos_ids = list(
        ClienteFavoritoVendedor.objects.filter(vendedor=user).values_list("cliente_id", flat=True)
    )
    listas = (
        ListaZonaVendedor.objects.filter(vendedor=user)
        .select_related("zona")
        .prefetch_related("clientes")
    )
    listas_zona = [
        {
            "id": lst.id,
            "nombre": lst.nombre,
            "zona_id": lst.zona_id,
            "zona_codigo": lst.zona.codigo if lst.zona_id else "",
            "zona_nombre": lst.zona.nombre if lst.zona_id else "",
            "clientes_ids": list(lst.clientes.values_list("id", flat=True)),
        }
        for lst in listas
    ]
    return {
        "favoritos_ids": favoritos_ids,
        "listas_zona": listas_zona,
    }


def _mobile_products_response(request, only_in_stock: bool):
    _require_mobile_access(request.user)
    updated_after = _parse_updated_after(request.query_params.get("updated_after"))
    bodega_product_ids = (
        Existencia.objects.filter(cantidad__gt=0)
        .filter(_bodega_ubicacion_q())
        .values_list("producto_id", flat=True)
        .distinct()
    )
    if only_in_stock:
        qs = Producto.objects.filter(id__in=bodega_product_ids)
    else:
        qs = Producto.objects.filter(Q(activo=True) | Q(id__in=bodega_product_ids))
    qs = qs.select_related("categoria").order_by("nombre")
    if updated_after is not None:
        qs = qs.filter(actualizado_en__gt=updated_after)
    q = (request.query_params.get("q") or "").strip()
    if q:
        qs = qs.filter(
            Q(nombre__icontains=q)
            | Q(codigo__icontains=q)
            | Q(codigo_barra__icontains=q)
            | Q(codigos_barra__codigo__icontains=q)
        ).distinct()
    categoria_id = (request.query_params.get("categoria_id") or "").strip()
    if categoria_id.isdigit():
        qs = qs.filter(categoria_id=int(categoria_id))

    productos = list(qs)
    niveles = ensure_niveles_precio()
    stock_map = _bodega_stock_map([p.id for p in productos])
    items = [_serialize_mobile_product(p, niveles, stock_map) for p in productos]

    especiales_qs = (
        PrecioEspecialCliente.objects.filter(activo=True)
        .select_related("cliente", "producto")
        .order_by("cliente_id", "producto_id")
    )
    precios_especiales = []
    precios_especiales_por_cliente = {}
    for esp in especiales_qs:
        price_str = f"{esp.precio_especial:.2f}"
        precios_especiales.append(
            {
                "id": esp.id,
                "cliente_id": esp.cliente_id,
                "producto_id": esp.producto_id,
                "precio_especial": price_str,
                "autorizado_bajo_minimo": esp.autorizado_bajo_minimo,
                "actualizado_en": esp.actualizado_en.isoformat(),
            }
        )
        c_key = str(esp.cliente_id)
        if c_key not in precios_especiales_por_cliente:
            precios_especiales_por_cliente[c_key] = {}
        precios_especiales_por_cliente[c_key][str(esp.producto_id)] = price_str

    return Response(
        {
            "count": len(items),
            "incremental": updated_after is not None,
            "server_time": timezone.now().isoformat(),
            "results": items,
            "precios_especiales": precios_especiales,
            "precios_especiales_por_cliente": precios_especiales_por_cliente,
            **(_vendedor_favoritos_y_listas(request.user)),
        }
    )


class MobileProductListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        # Por regla de negocio: el catálogo móvil principal devuelve solo productos con existencia en Bodega.
        return _mobile_products_response(request, only_in_stock=True)


class MobileGeneralProductListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        # Catálogo general completo (incluye productos con existencia 0 en Bodega) para búsqueda y solicitudes.
        return _mobile_products_response(request, only_in_stock=False)


class MobileCategoryListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        _require_mobile_access(request.user)
        updated_after = _parse_updated_after(request.query_params.get("updated_after"))
        qs = Categoria.objects.filter(activa=True).order_by("nombre")
        if updated_after is not None:
            qs = qs.filter(actualizado_en__gt=updated_after)
        items = [
            {
                "id": c.id,
                "nombre": c.nombre,
                "activa": c.activa,
                "pendiente_revision": c.pendiente_revision,
                "actualizado_en": c.actualizado_en.isoformat(),
            }
            for c in qs
        ]
        return Response(
            {
                "count": len(items),
                "incremental": updated_after is not None,
                "server_time": timezone.now().isoformat(),
                "results": items,
            }
        )


def _zona_name_map():
    mapping = dict(ZonaCliente.choices)
    for z in Zona.objects.all().only("codigo", "nombre"):
        mapping[z.codigo] = z.nombre
    return mapping


def _ruta_name_map():
    from distribucion.models import Ruta

    mapping = dict(RutaCliente.choices)
    for r in Ruta.objects.all().only("codigo", "nombre"):
        mapping[r.codigo] = r.nombre
    return mapping


def _serialize_mobile_customer(c, zona_map=None, ruta_map=None, priority_metrics=None):
    zona_map = zona_map if zona_map is not None else _zona_name_map()
    ruta_map = ruta_map if ruta_map is not None else _ruta_name_map()
    zona_nombre = zona_map.get(c.zona, c.zona) if c.zona else ""
    ruta_nombre = ruta_map.get(c.ruta, c.ruta) if c.ruta else ""
    data = {
        "id": c.id,
        "codigo": c.codigo,
        "mobile_uuid": str(c.mobile_uuid) if c.mobile_uuid else None,
        "nombre": c.nombre,
        "telefono": c.telefono,
        "zona": zona_nombre,
        "zona_codigo": c.zona,
        "zona_label": zona_nombre,
        "ruta": ruta_nombre,
        "ruta_codigo": c.ruta,
        "ruta_label": ruta_nombre,
        "direccion": c.direccion,
        "punto_id": c.punto_id,
        "punto_code": c.punto.code,
        "punto_nombre": c.punto.name,
        "vendedor_id": c.vendedor_id,
        "latitud": str(c.latitud) if c.latitud is not None else None,
        "longitud": str(c.longitud) if c.longitud is not None else None,
        "categoria_precio": c.categoria_precio or 1,
        "activo": c.activo,
        "creado_en": c.creado_en.isoformat(),
        "actualizado_en": c.actualizado_en.isoformat(),
    }
    if priority_metrics:
        data.update(priority_metrics)
    return data


def _parse_mobile_coords(data):
    raw_lat = data.get("latitud")
    raw_lon = data.get("longitud")
    if raw_lat in ("", None) and raw_lon in ("", None):
        return None, None
    if (raw_lat in ("", None)) ^ (raw_lon in ("", None)):
        raise ValidationError({"ubicacion": "Indica latitud y longitud juntas."})
    try:
        lat = Decimal(str(raw_lat)).quantize(Decimal("0.000001"))
        lon = Decimal(str(raw_lon)).quantize(Decimal("0.000001"))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValidationError({"ubicacion": "Coordenadas GPS inválidas."}) from exc
    if not (Decimal("-90") <= lat <= Decimal("90")):
        raise ValidationError({"latitud": "La latitud debe estar entre -90 y 90."})
    if not (Decimal("-180") <= lon <= Decimal("180")):
        raise ValidationError({"longitud": "La longitud debe estar entre -180 y 180."})
    return lat, lon


class MobileCustomerListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from distribucion.ruta_analytics import (
            normalizar_dias_ventana,
            obtener_configuracion_vendedor,
            obtener_zonas_activas,
            priorizar_clientes_zona,
        )

        _require_mobile_access(request.user)
        updated_after = _parse_updated_after(request.query_params.get("updated_after"))
        qs = Cliente.objects.select_related("punto").filter(activo=True)
        if updated_after is not None:
            qs = qs.filter(actualizado_en__gt=updated_after)
        q = (request.query_params.get("q") or "").strip()
        if q:
            qs = qs.filter(Q(nombre__icontains=q) | Q(telefono__icontains=q) | Q(codigo__icontains=q))

        cfg = obtener_configuracion_vendedor(request.user)
        zona_configurada = cfg.zona_codigo if cfg else ""
        zona = (request.query_params.get("zona") or "").strip()
        if not zona and request.query_params.get("usar_zona_configurada") in ("1", "true", "si"):
            zona = zona_configurada
        if zona:
            qs = qs.filter(zona=zona)
        ruta = (request.query_params.get("ruta") or "").strip()
        if ruta:
            qs = qs.filter(ruta=ruta)

        raw_dias = request.query_params.get("dias_ventana")
        dias_ventana = normalizar_dias_ventana(raw_dias if raw_dias is not None else (cfg.dias_ventana if cfg else 45))

        zona_map = _zona_name_map()
        ruta_map = _ruta_name_map()
        priorizados = priorizar_clientes_zona(qs, dias_ventana=dias_ventana)
        items = [
            _serialize_mobile_customer(c, zona_map=zona_map, ruta_map=ruta_map, priority_metrics=metrics)
            for c, metrics in priorizados
        ]
        return Response(
            {
                "count": len(items),
                "incremental": updated_after is not None,
                "zona_configurada": zona_configurada,
                "zona_filtrada": zona,
                "dias_ventana": dias_ventana,
                "zonas": obtener_zonas_activas(),
                "rutas": [{"code": code, "name": label} for code, label in RutaCliente.choices],
                "server_time": timezone.now().isoformat(),
                "results": items,
                **(_vendedor_favoritos_y_listas(request.user)),
            }
        )

    def post(self, request):
        _require_mobile_access(request.user)
        if not request.user.has_access("clientes.gestionar", "own"):
            raise PermissionDenied("No tienes permiso para registrar clientes.")

        raw_uuid = request.data.get("mobile_uuid")
        parsed_uuid = None
        if raw_uuid:
            try:
                parsed_uuid = uuid.UUID(str(raw_uuid))
            except (ValueError, TypeError) as exc:
                raise ValidationError({"mobile_uuid": "UUID inválido."}) from exc
            existing = Cliente.objects.select_related("punto").filter(mobile_uuid=parsed_uuid).first()
            if existing is not None:
                if request.user.access_map().get("clientes.ver") == "own" and existing.vendedor_id != request.user.id:
                    raise PermissionDenied("Ese UUID pertenece a otro vendedor.")
                return Response(
                    {
                        "status": "already_synced",
                        "cliente": _serialize_mobile_customer(existing),
                    },
                    status=status.HTTP_200_OK,
                )

        nombre = (request.data.get("nombre") or "").strip()
        telefono = (request.data.get("telefono") or "").strip()
        zona = (request.data.get("zona") or "").strip()
        ruta = (request.data.get("ruta") or "").strip()
        direccion = (request.data.get("direccion") or "").strip()

        errors = {}
        if not nombre:
            errors["nombre"] = "El nombre del cliente es obligatorio."
        if not telefono:
            errors["telefono"] = "El número de teléfono es obligatorio."
        if zona not in ZonaCliente.values:
            errors["zona"] = "Zona inválida. Usa '24_de_mayo' o 'tierra_blanca'."
        if ruta not in RutaCliente.values:
            errors["ruta"] = "Ruta inválida. Usa 'olanchito' o 'valle_arriba'."
        if errors:
            raise ValidationError(errors)

        # Reject obvious duplicate: exact same phone + same name (case-insensitive)
        exact_dup = Cliente.objects.filter(telefono__iexact=telefono, nombre__iexact=nombre).first()
        if exact_dup is not None:
            return Response(
                {
                    "detail": "Ya existe un cliente registrado con el mismo nombre y teléfono.",
                    "duplicado": _serialize_mobile_customer(exact_dup),
                },
                status=status.HTTP_409_CONFLICT,
            )

        same_phone = list(Cliente.objects.filter(telefono__iexact=telefono).values("id", "codigo", "nombre")[:5])
        latitud, longitud = _parse_mobile_coords(request.data)
        punto = PuntoVenta.objects.filter(code="ruta_foranea").first() or PuntoVenta.objects.first()
        cliente = Cliente.objects.create(
            mobile_uuid=parsed_uuid,
            nombre=nombre,
            telefono=telefono,
            zona=zona,
            ruta=ruta,
            direccion=direccion,
            latitud=latitud,
            longitud=longitud,
            punto=punto,
            vendedor=request.user,
            creado_por=request.user,
            actualizado_por=request.user,
        )
        cliente = Cliente.objects.select_related("punto").get(pk=cliente.pk)
        payload = {
            "status": "created",
            "cliente": _serialize_mobile_customer(cliente),
        }
        if same_phone:
            payload["advertencias"] = [
                f"Existe otro cliente con el mismo teléfono ({', '.join(d['nombre'] for d in same_phone)})."
            ]
        return Response(payload, status=status.HTTP_201_CREATED)


class MobileCustomerDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def patch(self, request, pk):
        _require_mobile_access(request.user)
        if not request.user.has_access("clientes.gestionar", "own"):
            raise PermissionDenied("No tienes permiso para editar clientes.")
        cliente = Cliente.objects.select_related("punto").filter(pk=pk, activo=True).first()
        if cliente is None:
            return Response({"detail": "Cliente no encontrado."}, status=status.HTTP_404_NOT_FOUND)
        if request.user.access_map().get("clientes.gestionar") == "own" and cliente.vendedor_id != request.user.id:
            raise PermissionDenied("Solo puedes editar tus clientes asignados.")

        update_fields = ["actualizado_por", "actualizado_en"]
        for field in ("nombre", "telefono", "direccion"):
            if field in request.data:
                val = (request.data.get(field) or "").strip()
                if field in ("nombre", "telefono") and not val:
                    raise ValidationError({field: f"El campo {field} es obligatorio."})
                setattr(cliente, field, val)
                update_fields.append(field)

        if "zona" in request.data:
            zona = (request.data.get("zona") or "").strip()
            if zona not in ZonaCliente.values:
                raise ValidationError({"zona": "Zona inválida."})
            cliente.zona = zona
            update_fields.append("zona")

        if "ruta" in request.data:
            ruta = (request.data.get("ruta") or "").strip()
            if ruta not in RutaCliente.values:
                raise ValidationError({"ruta": "Ruta inválida."})
            cliente.ruta = ruta
            update_fields.append("ruta")

        if "latitud" in request.data or "longitud" in request.data:
            lat, lon = _parse_mobile_coords(request.data)
            cliente.latitud = lat
            cliente.longitud = lon
            update_fields.extend(["latitud", "longitud"])

        cliente.actualizado_por = request.user
        cliente.save(update_fields=list(dict.fromkeys(update_fields)))
        return Response({"status": "updated", "cliente": _serialize_mobile_customer(cliente)})


class MobileRouteConfigView(APIView):
    permission_classes = [IsAuthenticated]

    def _serialize(self, user):
        from distribucion.models import ConfiguracionRutaVendedor, Ruta
        from distribucion.ruta_analytics import normalizar_dias_ventana, obtener_zonas_activas

        cfg = ConfiguracionRutaVendedor.objects.filter(vendedor=user).first()
        return {
            "vendedor_id": user.id,
            "zona_codigo": cfg.zona_codigo if cfg else "",
            "ruta_codigo": cfg.ruta_codigo if cfg else "",
            "dias_ventana": normalizar_dias_ventana(cfg.dias_ventana if cfg else 45),
            "actualizado_en": cfg.actualizado_en.isoformat() if cfg else None,
            "zonas": obtener_zonas_activas(),
            "rutas": [{"code": r.codigo, "name": r.nombre} for r in Ruta.objects.filter(activa=True).order_by("nombre")],
            "server_time": timezone.now().isoformat(),
            **(_vendedor_favoritos_y_listas(user)),
        }

    def get(self, request):
        _require_mobile_access(request.user)
        return Response(self._serialize(request.user))

    def put(self, request):
        return self._save(request)

    def patch(self, request):
        return self._save(request)

    def _save(self, request):
        from distribucion.models import ConfiguracionRutaVendedor
        from distribucion.ruta_analytics import normalizar_dias_ventana, obtener_zonas_activas

        _require_mobile_access(request.user)
        zona_codigo = (request.data.get("zona_codigo") or "").strip()
        ruta_codigo = (request.data.get("ruta_codigo") or "").strip()
        dias_ventana = normalizar_dias_ventana(request.data.get("dias_ventana"), default=45)

        zonas_validas = {z["code"] for z in obtener_zonas_activas()}
        if zona_codigo and zona_codigo not in zonas_validas:
            raise ValidationError({"zona_codigo": "Zona no válida o inactiva."})

        cfg, _ = ConfiguracionRutaVendedor.objects.get_or_create(vendedor=request.user)
        cfg.zona_codigo = zona_codigo
        cfg.ruta_codigo = ruta_codigo
        cfg.dias_ventana = dias_ventana
        cfg.save()
        return Response(self._serialize(request.user))
