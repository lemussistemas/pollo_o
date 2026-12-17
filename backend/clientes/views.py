from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.text import slugify
from rest_framework import generics, status
from rest_framework.pagination import PageNumberPagination
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import require_access, validar_no_auto_aprobacion

from .models import (
    AsignacionEquipo,
    Cliente,
    ClienteHistorial,
    DiaRuta,
    Equipo,
    EstadoSolicitudCredito,
    PuntoVenta,
    RutaCliente,
    SolicitudCredito,
    TipoHistorialCliente,
    TomaFisica,
    Zona,
    ZonaCliente,
)
from .serializers import (
    TIPOS_EQUIPO_ASIGNADO,
    ClienteHistorialSerializer,
    ClienteSerializer,
    ClienteWriteSerializer,
    EquipoSerializer,
    EquipoWriteSerializer,
    SolicitudCreditoCreateSerializer,
    SolicitudCreditoSerializer,
    aplicar_equipo_asignado_cliente,
    validar_equipo_asignado_payload,
)


class ClientePagination(PageNumberPagination):
    page_size = 25


def clientes_para(user):
    queryset = Cliente.objects.select_related(
        "punto", "vendedor", "creado_por", "actualizado_por", "credito_autorizado_por"
    ).prefetch_related("equipos")
    level = user.access_map().get("clientes.ver", "none")
    if level == "own":
        return queryset.filter(vendedor=user)
    if user.has_access("clientes.ver", "view"):
        return queryset
    return queryset.none()


def _es_gerencia(user):
    role_code = getattr(getattr(user, "role", None), "code", "")
    return bool(user.is_superuser or role_code == "gerencia")


def _ensure_zonas():
    if not Zona.objects.exists():
        for code, label in ZonaCliente.choices:
            Zona.objects.get_or_create(codigo=code, defaults={"nombre": label, "activa": True})
    return Zona.objects.all()


class ClienteOpcionesView(APIView):
    permission_classes = [IsAuthenticated, require_access("clientes.ver", "view")]

    def get(self, request):
        from django.contrib.auth import get_user_model
        from distribucion.models import Ruta

        User = get_user_model()
        _ensure_zonas()
        rutas_qs = Ruta.objects.filter(activa=True).order_by("nombre")
        rutas_payload = (
            [{"code": r.codigo, "name": r.nombre} for r in rutas_qs]
            if rutas_qs.exists()
            else [{"code": code, "name": label} for code, label in RutaCliente.choices]
        )
        payload = {
            "puntos": [
                {"id": point.id, "code": point.code, "name": point.name}
                for point in PuntoVenta.objects.filter(activo=True)
            ],
            "dias": [{"code": code, "name": label} for code, label in DiaRuta.choices],
            "zonas": [
                {"code": z.codigo, "name": z.nombre}
                for z in Zona.objects.filter(activa=True).order_by("nombre")
            ],
            "rutas": rutas_payload,
            "nuevos": clientes_para(request.user).filter(
                activo=True,
                creado_en__gte=timezone.now() - timedelta(days=7),
            ).count(),
            "solicitudes_pendientes": SolicitudCredito.objects.filter(
                estado=EstadoSolicitudCredito.PENDIENTE
            ).count()
            if request.user.has_access("clientes.credito", "operate")
            else SolicitudCredito.objects.filter(
                estado=EstadoSolicitudCredito.PENDIENTE, solicitado_por=request.user
            ).count(),
        }
        if request.user.has_access("clientes.gestionar", "own"):
            payload["modelos"] = list(
                AsignacionEquipo.objects.exclude(nombre="").values_list("nombre", flat=True).distinct().order_by("nombre")
            )
            payload["vendedores"] = [
                {"id": seller.id, "full_name": seller.get_full_name().strip() or seller.username}
                for seller in User.objects.filter(role__code="vendedor", is_active=True).order_by("first_name", "username")
            ]
            disponibles = AsignacionEquipo.objects.filter(cliente__isnull=True).filter(
                Q(cliente_final="") | Q(cliente_final__iexact="Sin cliente asignado")
            ).order_by("nombre", "sku")
            payload["equipos_disponibles"] = [
                {
                    "id": eq.id,
                    "sku": eq.sku,
                    "serie": eq.serie,
                    "nombre": eq.nombre,
                    "descripcion": eq.descripcion,
                    "tipo": eq.tipo,
                    "tipo_label": TIPOS_EQUIPO_ASIGNADO.get(eq.tipo, eq.tipo or "Otro"),
                    "toma": eq.toma,
                    "latitud": f"{eq.latitud:.6f}" if eq.latitud is not None else None,
                    "longitud": f"{eq.longitud:.6f}" if eq.longitud is not None else None,
                }
                for eq in disponibles
            ]
            payload["tipos_equipo"] = [{"code": k, "name": v} for k, v in TIPOS_EQUIPO_ASIGNADO.items()]
            payload["tomas_equipo"] = [{"code": k, "name": v} for k, v in TomaFisica.choices]
        return Response(payload)


class ClienteVerificarTelefonoView(APIView):
    permission_classes = [IsAuthenticated, require_access("clientes.ver", "view")]

    def get(self, request):
        telefono = (request.query_params.get("telefono") or "").strip()
        excluir = request.query_params.get("excluir")
        if not telefono:
            return Response({"duplicado": False, "coincidencias": []})
        qs = Cliente.objects.filter(telefono__iexact=telefono)
        if excluir and str(excluir).isdigit():
            qs = qs.exclude(pk=int(excluir))
        matches = list(qs.values("id", "codigo", "nombre", "telefono")[:5])
        return Response({"duplicado": bool(matches), "coincidencias": matches})


class ClienteAvisosView(APIView):
    permission_classes = [IsAuthenticated, require_access("clientes.ver", "view")]

    def get(self, request):
        nuevos = clientes_para(request.user).filter(
            activo=True,
            creado_en__gte=timezone.now() - timedelta(days=7),
        ).count()
        solicitudes = (
            SolicitudCredito.objects.filter(estado=EstadoSolicitudCredito.PENDIENTE).count()
            if request.user.has_access("clientes.credito", "operate")
            else 0
        )
        return Response({"nuevos": nuevos, "dias": 7, "solicitudes_credito": solicitudes})


class ClienteListCreateView(generics.ListCreateAPIView):
    pagination_class = ClientePagination

    def get_permissions(self):
        if self.request.method == "POST":
            permission = require_access("clientes.gestionar", "own")
        else:
            permission = require_access("clientes.ver", "view")
        return [IsAuthenticated(), permission()]

    def get_queryset(self):
        queryset = clientes_para(self.request.user)
        params = self.request.query_params
        text = (params.get("q") or "").strip()
        if text:
            queryset = queryset.filter(
                Q(nombre__icontains=text)
                | Q(rtn__icontains=text)
                | Q(telefono__icontains=text)
                | Q(codigo__icontains=text)
            )
        if params.get("punto"):
            queryset = queryset.filter(punto_id=params.get("punto"))
        if params.get("zona"):
            queryset = queryset.filter(zona=params.get("zona"))
        if params.get("ruta"):
            queryset = queryset.filter(ruta=params.get("ruta"))
        if params.get("dia"):
            queryset = queryset.filter(dia_ruta=params.get("dia"))
        if params.get("credito") == "si":
            queryset = queryset.filter(credito_habilitado=True)
        elif params.get("credito") == "no":
            queryset = queryset.filter(credito_habilitado=False)
        if params.get("nuevos") == "1":
            queryset = queryset.filter(creado_en__gte=timezone.now() - timedelta(days=7))
        return queryset.order_by("nombre")

    def get_serializer_class(self):
        if self.request.method == "POST":
            return ClienteWriteSerializer
        return ClienteSerializer

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        has_equipment = any(
            [
                (request.data.get("equipo_modelo") or "").strip(),
                (request.data.get("equipo_placa") or "").strip(),
                request.FILES.get("equipo_foto") is not None,
            ]
        )
        equipo = None
        cliente_ok = serializer.is_valid()
        equipo_ok = True
        if has_equipment:
            equipo = EquipoWriteSerializer(
                data={
                    "modelo": request.data.get("equipo_modelo", ""),
                    "placa": request.data.get("equipo_placa", ""),
                    "foto": request.FILES.get("equipo_foto"),
                    "ubicacion": request.data.get("equipo_ubicacion", ""),
                    "latitud": request.data.get("equipo_latitud") or None,
                    "longitud": request.data.get("equipo_longitud") or None,
                }
            )
            equipo_ok = equipo.is_valid()
        equipo_asignado_parsed = None
        equipo_asignado_errors = {}
        raw_equipo_asignado = request.data.get("equipo_asignado")
        if raw_equipo_asignado:
            try:
                equipo_asignado_parsed = validar_equipo_asignado_payload(raw_equipo_asignado)
            except ValidationError as exc:
                equipo_asignado_errors = exc.detail if isinstance(exc.detail, dict) else {"equipo_asignado": exc.detail}
        if not cliente_ok or not equipo_ok or equipo_asignado_errors:
            errors = {}
            if not cliente_ok:
                errors.update(serializer.errors)
            if equipo is not None and not equipo_ok:
                errors.update({f"equipo_{key}": value for key, value in equipo.errors.items()})
            if equipo_asignado_errors:
                errors.update(equipo_asignado_errors)
            raise ValidationError(errors)

        telefono = (serializer.validated_data.get("telefono") or "").strip()
        duplicados = list(
            Cliente.objects.filter(telefono__iexact=telefono).values("id", "codigo", "nombre")[:5]
        ) if telefono else []

        with transaction.atomic():
            cliente = serializer.save()
            if equipo is not None:
                equipo.save(cliente=cliente)
            if equipo_asignado_parsed is not None:
                aplicar_equipo_asignado_cliente(cliente, equipo_asignado_parsed)
        cliente = clientes_para(request.user).get(pk=cliente.pk)
        data = ClienteSerializer(cliente, context={"request": request}).data
        if duplicados:
            nombres = ", ".join(d["nombre"] for d in duplicados)
            data["advertencias"] = [f"Advertencia: ya existe otro cliente registrado con el mismo teléfono ({nombres})."]
        return Response(data, status=status.HTTP_201_CREATED)


class ClienteDetailView(generics.RetrieveUpdateAPIView):
    http_method_names = ["get", "patch", "head", "options"]

    def get_permissions(self):
        if self.request.method == "PATCH":
            permission = require_access("clientes.gestionar", "own")
        else:
            permission = require_access("clientes.ver", "view")
        return [IsAuthenticated(), permission()]

    def get_queryset(self):
        return clientes_para(self.request.user)

    def get_serializer_class(self):
        if self.request.method == "PATCH":
            return ClienteWriteSerializer
        return ClienteSerializer

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop("partial", False)
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        raw_equipo_asignado = request.data.get("equipo_asignado")
        equipo_asignado_parsed = (
            validar_equipo_asignado_payload(raw_equipo_asignado, cliente=instance)
            if raw_equipo_asignado
            else None
        )
        with transaction.atomic():
            cliente = serializer.save()
            if equipo_asignado_parsed is not None:
                aplicar_equipo_asignado_cliente(cliente, equipo_asignado_parsed)
        cliente = Cliente.objects.select_related(
            "punto", "vendedor", "creado_por", "actualizado_por", "credito_autorizado_por"
        ).prefetch_related("equipos").get(pk=cliente.pk)
        return Response(ClienteSerializer(cliente, context={"request": request}).data)


class EquipoListCreateView(generics.ListCreateAPIView):
    permission_classes = [IsAuthenticated, require_access("clientes.gestionar", "operate")]

    def get_cliente(self):
        queryset = Cliente.objects.all()
        if self.request.user.access_map().get("clientes.ver") == "own":
            queryset = queryset.filter(vendedor=self.request.user)
        return generics.get_object_or_404(queryset, pk=self.kwargs["cliente_id"])

    def get_queryset(self):
        return Equipo.objects.filter(cliente=self.get_cliente())

    def get_serializer_class(self):
        if self.request.method == "POST":
            return EquipoWriteSerializer
        return EquipoSerializer

    def perform_create(self, serializer):
        serializer.save(cliente=self.get_cliente())

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        equipo = serializer.save(cliente=self.get_cliente())
        return Response(EquipoSerializer(equipo, context={"request": request}).data, status=status.HTTP_201_CREATED)


class EquipoDetailView(generics.RetrieveUpdateAPIView):
    permission_classes = [IsAuthenticated, require_access("clientes.gestionar", "operate")]
    http_method_names = ["get", "patch", "head", "options"]

    def get_queryset(self):
        return Equipo.objects.filter(cliente_id=self.kwargs["cliente_id"])

    def get_serializer_class(self):
        if self.request.method == "PATCH":
            return EquipoWriteSerializer
        return EquipoSerializer

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop("partial", False)
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        equipo = serializer.save()
        return Response(EquipoSerializer(equipo, context={"request": request}).data)


TIPOS = {
    "congelador": "Congelador",
    "camara": "Cámara",
    "dual": "Equipo dual",
    "vitrina": "Vitrina",
    "freidora": "Freidora",
    "otro": "Otro",
}


def _fecha(value):
    return value.isoformat() if value else None


def _money(value):
    return f"{value:.2f}" if value is not None else None


class AsignacionEquipoView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        if not user.has_access("clientes.ver") and not user.has_access("inventario.ingreso"):
            raise PermissionDenied("No tienes permiso para esta acción.")
        rows = AsignacionEquipo.objects.select_related("cliente", "cliente__punto", "cliente__vendedor").all()
        query = (request.query_params.get("q") or "").strip()
        toma = (request.query_params.get("toma") or "").strip()
        tipo = (request.query_params.get("tipo") or "").strip()
        if query:
            rows = rows.filter(
                Q(cliente_final__icontains=query)
                | Q(cliente__nombre__icontains=query)
                | Q(nombre__icontains=query)
                | Q(serie__icontains=query)
                | Q(sku__icontains=query)
                | Q(marca__icontains=query)
                | Q(modelo__icontains=query)
            )
        if toma in TomaFisica.values:
            rows = rows.filter(toma=toma)
        if tipo in TIPOS:
            rows = rows.filter(tipo=tipo)
        ubicacion = (request.query_params.get("ubicacion") or "").strip()
        if ubicacion == "sin":
            rows = rows.filter(Q(latitud=None) | Q(longitud=None))
        elif ubicacion == "con":
            rows = rows.exclude(latitud=None).exclude(longitud=None)

        clientes_por_nombre = {
            c.nombre.strip().casefold(): c
            for c in Cliente.objects.select_related("punto", "vendedor").all()
            if c.nombre
        }

        def _cliente_resumen(c):
            if c is None:
                return None
            return {
                "id": c.id,
                "codigo": c.codigo,
                "nombre": c.nombre,
                "telefono": c.telefono,
                "rtn": c.rtn,
                "zona": c.zona,
                "ruta": c.ruta,
                "direccion": c.direccion,
                "punto_nombre": c.punto.name if c.punto else "",
                "vendedor_nombre": (c.vendedor.get_full_name().strip() or c.vendedor.username) if c.vendedor else "",
                "categoria_precio": c.categoria_precio,
                "credito_habilitado": c.credito_habilitado,
                "limite_credito": f"{c.limite_credito:.2f}" if c.limite_credito is not None else None,
                "activo": c.activo,
            }

        grupos = {}
        grupos_cliente = {}
        for item in rows:
            matched_cliente = item.cliente
            if matched_cliente is None and item.cliente_final:
                matched_cliente = clientes_por_nombre.get(item.cliente_final.strip().casefold())
            key = matched_cliente.nombre if matched_cliente else (item.cliente_final or "Sin cliente asignado")
            if key not in grupos_cliente or (grupos_cliente[key] is None and matched_cliente is not None):
                grupos_cliente[key] = matched_cliente
            latitud = f"{item.latitud:.6f}" if item.latitud is not None else None
            longitud = f"{item.longitud:.6f}" if item.longitud is not None else None
            grupos.setdefault(key, []).append(
                {
                    "id": item.id,
                    "cliente_id": matched_cliente.id if matched_cliente else None,
                    "cliente_nombre": key,
                    "nombre": item.nombre,
                    "descripcion": item.descripcion,
                    "tipo": item.tipo,
                    "tipo_label": TIPOS.get(item.tipo, item.tipo),
                    "marca": item.marca,
                    "modelo": item.modelo,
                    "serie": item.serie,
                    "sku": item.sku,
                    "toma": item.toma,
                    "toma_label": item.get_toma_display(),
                    "fecha_entrega": _fecha(item.fecha_entrega),
                    "fecha_instalacion": _fecha(item.fecha_instalacion),
                    "nota_instalacion": item.nota_instalacion,
                    "fecha_venta": _fecha(item.fecha_venta),
                    "venta": _money(item.venta),
                    "municipio": item.municipio,
                    "supervisor": item.supervisor,
                    "latitud": latitud,
                    "longitud": longitud,
                    "ubicacion": f"{latitud}, {longitud}" if latitud and longitud else "Sin coordenadas",
                }
            )
        payload = [
            {
                "cliente": nombre,
                "cliente_id": grupos_cliente[nombre].id if grupos_cliente.get(nombre) else None,
                "cliente_resumen": _cliente_resumen(grupos_cliente.get(nombre)),
                "equipos": equipos,
            }
            for nombre, equipos in sorted(grupos.items(), key=lambda pair: (-len(pair[1]), pair[0].casefold()))
        ]
        todos = AsignacionEquipo.objects.all()
        primero = todos.order_by("id").first()
        sin_coordenadas = todos.filter(Q(latitud=None) | Q(longitud=None))
        por_tipo = []
        for codigo, etiqueta in TIPOS.items():
            subset = todos.filter(tipo=codigo)
            cantidad = subset.count()
            if not cantidad:
                continue
            por_tipo.append(
                {
                    "tipo": codigo,
                    "etiqueta": etiqueta,
                    "equipos": cantidad,
                    "en_mapa": subset.exclude(latitud=None).exclude(longitud=None).count(),
                    "sin_coordenadas": subset.filter(Q(latitud=None) | Q(longitud=None)).count(),
                }
            )
        return Response(
            {
                "deposito": primero.deposito if primero else "",
                "municipio": primero.municipio if primero else "",
                "supervisor": primero.supervisor if primero else "",
                "resumen": {
                    "equipos": todos.count(),
                    "confirmados": todos.filter(toma=TomaFisica.CONFIRMADO).count(),
                    "pendientes": todos.filter(toma=TomaFisica.PENDIENTE).count(),
                    "sin_toma": todos.filter(toma=TomaFisica.SIN_TOMA).count(),
                    "lugares": todos.values("cliente_final").distinct().count(),
                    "georreferenciados": todos.exclude(latitud=None).exclude(longitud=None).count(),
                    "sin_coordenadas": sin_coordenadas.count(),
                    "por_tipo": por_tipo,
                },
                "grupos": payload,
            }
        )


class SolicitudCreditoListCreateView(APIView):
    def get_permissions(self):
        if self.request.method == "POST":
            permission = require_access("clientes.gestionar", "own")
        else:
            permission = require_access("clientes.ver", "view")
        return [IsAuthenticated(), permission()]

    def get(self, request):
        qs = SolicitudCredito.objects.select_related(
            "cliente__punto", "solicitado_por", "resuelto_por"
        )
        if not request.user.has_access("clientes.credito", "operate"):
            if request.user.access_map().get("clientes.ver") == "own":
                qs = qs.filter(Q(solicitado_por=request.user) | Q(cliente__vendedor=request.user))
        estado = (request.query_params.get("estado") or "").strip()
        if estado in EstadoSolicitudCredito.values:
            qs = qs.filter(estado=estado)
        return Response(SolicitudCreditoSerializer(qs, many=True).data)

    def post(self, request):
        serializer = SolicitudCreditoCreateSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        solicitud = serializer.save(solicitado_por=request.user)
        solicitud = SolicitudCredito.objects.select_related(
            "cliente__punto", "solicitado_por", "resuelto_por"
        ).get(pk=solicitud.pk)
        return Response(SolicitudCreditoSerializer(solicitud).data, status=status.HTTP_201_CREATED)


class SolicitudCreditoResolverView(APIView):
    permission_classes = [IsAuthenticated, require_access("clientes.credito", "operate")]

    def post(self, request, pk):
        from decimal import Decimal, InvalidOperation

        solicitud = generics.get_object_or_404(
            SolicitudCredito.objects.select_related("cliente__punto"), pk=pk
        )
        if solicitud.estado != EstadoSolicitudCredito.PENDIENTE:
            raise ValidationError({"detail": "Esta solicitud ya fue resuelta."})
        decision = (request.data.get("decision") or "").strip().lower()
        if decision == "aprobar":
            decision = EstadoSolicitudCredito.APROBADA
        elif decision == "rechazar":
            decision = EstadoSolicitudCredito.RECHAZADA
        if decision not in (EstadoSolicitudCredito.APROBADA, EstadoSolicitudCredito.RECHAZADA):
            raise ValidationError({"decision": "La decisión debe ser aprobada o rechazada."})
        comentario = (request.data.get("comentario_gerencia") or "").strip()
        validar_no_auto_aprobacion(
            solicitud.solicitado_por_id,
            request.user,
            entidad="solicitud de crédito",
            emergencia_flag=request.data.get("modo_emergencia"),
            motivo_emergencia=comentario,
        )

        with transaction.atomic():
            if decision == EstadoSolicitudCredito.APROBADA:
                if solicitud.cliente.punto.code == "ruta_foranea":
                    raise ValidationError(
                        {"detail": "Ruta foránea solo permite ventas de contado; no se puede aprobar crédito."}
                    )
                raw_monto = request.data.get("monto_aprobado", solicitud.monto_solicitado)
                try:
                    monto = Decimal(str(raw_monto))
                except (InvalidOperation, TypeError):
                    raise ValidationError({"monto_aprobado": "Indica un monto aprobado válido."})
                if monto <= 0:
                    raise ValidationError({"monto_aprobado": "El límite aprobado debe ser mayor que cero."})
                cliente = solicitud.cliente
                cliente.credito_habilitado = True
                cliente.limite_credito = monto
                cliente.credito_autorizado_por = request.user
                cliente.credito_autorizado_en = timezone.now()
                cliente.actualizado_por = request.user
                cliente.save(
                    update_fields=[
                        "credito_habilitado",
                        "limite_credito",
                        "credito_autorizado_por",
                        "credito_autorizado_en",
                        "actualizado_por",
                        "actualizado_en",
                    ]
                )
            solicitud.estado = decision
            solicitud.resuelto_por = request.user
            solicitud.resuelto_en = timezone.now()
            solicitud.comentario_gerencia = comentario
            solicitud.save(update_fields=["estado", "resuelto_por", "resuelto_en", "comentario_gerencia"])

        solicitud = SolicitudCredito.objects.select_related(
            "cliente__punto", "solicitado_por", "resuelto_por"
        ).get(pk=solicitud.pk)
        return Response(SolicitudCreditoSerializer(solicitud).data)


class ClientePreciosView(APIView):
    permission_classes = [IsAuthenticated, require_access("clientes.ver", "view")]

    def get(self, request, cliente_id):
        from decimal import Decimal
        from django.db.models import Q, Sum
        from bodega.models import Existencia, TipoUbicacion
        from productos.models import PrecioCliente, PrecioEspecialCliente, Producto
        from productos.serializers import PrecioEspecialClienteSerializer
        from productos.views import _serialize_nivel, ensure_niveles_precio

        cliente = get_object_or_404(clientes_para(request.user), pk=cliente_id)
        niveles = ensure_niveles_precio()
        precios = (
            PrecioCliente.objects.filter(cliente=cliente)
            .select_related("producto")
            .order_by("producto__nombre")
        )
        precios_especiales = (
            PrecioEspecialCliente.objects.filter(cliente=cliente)
            .select_related("cliente", "producto", "actualizado_por")
            .order_by("producto__nombre")
        )
        stock_rows = (
            Existencia.objects.filter(cantidad__gt=0)
            .filter(
                Q(ubicacion__isnull=True)
                | Q(ubicacion__tipo__in=[TipoUbicacion.BODEGA_PRINCIPAL, TipoUbicacion.CUARTO_FRIO])
            )
            .values("producto_id")
            .annotate(total=Sum("cantidad"))
        )
        stock_map = {row["producto_id"]: row["total"] or Decimal("0.000") for row in stock_rows}
        productos = list(Producto.objects.filter(activo=True).order_by("nombre"))
        productos.sort(key=lambda prod: (0 if stock_map.get(prod.id, Decimal("0")) > 0 else 1, (prod.nombre or "").lower()))
        return Response(
            {
                "cliente_id": cliente.id,
                "niveles_precio": [_serialize_nivel(n) for n in niveles],
                "precios": [
                    {
                        "id": p.id,
                        "producto_id": p.producto_id,
                        "producto_codigo": p.producto.codigo or "",
                        "producto_nombre": p.producto.nombre,
                        "precio_base": f"{(p.producto.precio_base if p.producto.precio_base is not None else Decimal('0.00')):.2f}",
                        "precio_minimo": f"{p.producto.precio_piso:.2f}",
                        "precio": f"{(p.precio if p.precio is not None else Decimal('0.00')):.2f}",
                    }
                    for p in precios
                ],
                "precios_especiales": PrecioEspecialClienteSerializer(precios_especiales, many=True).data,
                "productos": [
                    {
                        "id": prod.id,
                        "codigo": prod.codigo or "",
                        "nombre": prod.nombre,
                        "precio_base": f"{(prod.precio_base if prod.precio_base is not None else Decimal('0.00')):.2f}",
                        "precio_minimo": f"{prod.precio_piso:.2f}",
                        "descuento_maximo_porcentaje": f"{prod.descuento_maximo_porcentaje:.2f}",
                        "existencia_bodega": float(round(stock_map.get(prod.id, Decimal("0.000")), 3)),
                    }
                    for prod in productos
                ],
            }
        )


def _punto_tiene_historial(punto: PuntoVenta) -> bool:
    return bool(
        punto.clientes.exists()
        or punto.facturas.exists()
        or punto.turnos_caja.exists()
        or punto.rangos_fiscales.exists()
        or punto.despachos.exists()
    )


def _serializar_punto(p: PuntoVenta) -> dict:
    return {
        "id": p.id,
        "code": p.code,
        "name": p.name,
        "sort_order": p.sort_order,
        "activo": p.activo,
        "tiene_historial": _punto_tiene_historial(p),
    }


class PuntoVentaListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not _es_gerencia(request.user):
            raise PermissionDenied("Solo Gerencia puede administrar puntos de venta.")
        qs = PuntoVenta.objects.all().order_by("sort_order", "name")
        return Response({"puntos": [_serializar_punto(p) for p in qs]})

    def post(self, request):
        if not _es_gerencia(request.user):
            raise PermissionDenied("Solo Gerencia puede crear puntos de venta.")
        name = (request.data.get("name") or "").strip()[:80]
        if len(name) < 2:
            raise ValidationError({"name": "El nombre del punto de venta es obligatorio."})
        existente = PuntoVenta.objects.filter(name__iexact=name).first()
        if existente:
            if existente.activo:
                raise ValidationError({"name": f"Ya existe un punto de venta activo llamado '{existente.name}'."})
            existente.activo = True
            existente.save(update_fields=["activo"])
            return Response({"punto": _serializar_punto(existente)}, status=status.HTTP_201_CREATED)

        raw_code = (request.data.get("code") or "").strip()
        base_slug = slugify(raw_code or name).replace("-", "_")[:28] or "punto"
        code = base_slug
        idx = 2
        while PuntoVenta.objects.filter(code=code).exists():
            code = f"{base_slug[:25]}_{idx}"
            idx += 1

        max_order = PuntoVenta.objects.order_by("-sort_order").values_list("sort_order", flat=True).first() or 0
        sort_order = int(request.data.get("sort_order") or (max_order + 1))
        p = PuntoVenta.objects.create(code=code, name=name, sort_order=sort_order, activo=True)
        return Response({"punto": _serializar_punto(p)}, status=status.HTTP_201_CREATED)


class PuntoVentaDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def patch(self, request, pk):
        if not _es_gerencia(request.user):
            raise PermissionDenied("Solo Gerencia puede editar puntos de venta.")
        p = get_object_or_404(PuntoVenta, pk=pk)
        if "name" in request.data:
            name = (request.data.get("name") or "").strip()[:80]
            if len(name) < 2:
                raise ValidationError({"name": "El nombre no puede estar vacío."})
            if PuntoVenta.objects.filter(name__iexact=name).exclude(pk=p.pk).exists():
                raise ValidationError({"name": f"Ya existe otro punto de venta llamado '{name}'."})
            p.name = name
        if "sort_order" in request.data:
            p.sort_order = max(int(request.data.get("sort_order") or 0), 0)
        if "activo" in request.data:
            p.activo = bool(request.data.get("activo"))
        p.save()
        return Response({"punto": _serializar_punto(p)})

    def delete(self, request, pk):
        if not _es_gerencia(request.user):
            raise PermissionDenied("Solo Gerencia puede desactivar o eliminar puntos de venta.")
        p = get_object_or_404(PuntoVenta, pk=pk)
        if _punto_tiene_historial(p):
            p.activo = False
            p.save(update_fields=["activo"])
            return Response(
                {
                    "action": "deactivated",
                    "detail": f"El punto '{p.name}' tiene facturas, turnos de caja o clientes asociados y fue desactivado (borrado lógico).",
                    "punto": _serializar_punto(p),
                }
            )
        nombre = p.name
        p.delete()
        return Response({"action": "deleted", "detail": f"Punto de venta '{nombre}' eliminado definitivamente."})


def _serializar_zona(z: Zona) -> dict:
    return {
        "id": z.id,
        "codigo": z.codigo,
        "nombre": z.nombre,
        "activa": z.activa,
        "tiene_historial": Cliente.objects.filter(zona=z.codigo).exists(),
    }


class ZonaListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not _es_gerencia(request.user):
            raise PermissionDenied("Solo Gerencia puede administrar zonas.")
        _ensure_zonas()
        qs = Zona.objects.all().order_by("nombre")
        return Response({"zonas": [_serializar_zona(z) for z in qs]})

    def post(self, request):
        if not _es_gerencia(request.user):
            raise PermissionDenied("Solo Gerencia puede crear zonas.")
        _ensure_zonas()
        nombre = (request.data.get("nombre") or "").strip()[:80]
        if len(nombre) < 2:
            raise ValidationError({"nombre": "El nombre de la zona es obligatorio."})
        existente = Zona.objects.filter(nombre__iexact=nombre).first()
        if existente:
            if existente.activa:
                raise ValidationError({"nombre": f"Ya existe una zona activa llamada '{existente.nombre}'."})
            existente.activa = True
            existente.save(update_fields=["activa"])
            return Response({"zona": _serializar_zona(existente)}, status=status.HTTP_201_CREATED)

        base_slug = slugify(nombre).replace("-", "_")[:28] or "zona"
        codigo = base_slug
        idx = 2
        while Zona.objects.filter(codigo=codigo).exists():
            codigo = f"{base_slug[:25]}_{idx}"
            idx += 1

        z = Zona.objects.create(codigo=codigo, nombre=nombre, activa=True)
        return Response({"zona": _serializar_zona(z)}, status=status.HTTP_201_CREATED)


class ZonaDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def patch(self, request, pk):
        if not _es_gerencia(request.user):
            raise PermissionDenied("Solo Gerencia puede editar zonas.")
        z = get_object_or_404(Zona, pk=pk)
        if "nombre" in request.data:
            nombre = (request.data.get("nombre") or "").strip()[:80]
            if len(nombre) < 2:
                raise ValidationError({"nombre": "El nombre no puede estar vacío."})
            if Zona.objects.filter(nombre__iexact=nombre).exclude(pk=z.pk).exists():
                raise ValidationError({"nombre": f"Ya existe otra zona llamada '{nombre}'."})
            z.nombre = nombre
        if "activa" in request.data:
            z.activa = bool(request.data.get("activa"))
        z.save()
        return Response({"zona": _serializar_zona(z)})

    def delete(self, request, pk):
        if not _es_gerencia(request.user):
            raise PermissionDenied("Solo Gerencia puede desactivar o eliminar zonas.")
        z = get_object_or_404(Zona, pk=pk)
        if Cliente.objects.filter(zona=z.codigo).exists():
            z.activa = False
            z.save(update_fields=["activa"])
            return Response(
                {
                    "action": "deactivated",
                    "detail": f"La zona '{z.nombre}' tiene clientes asociados y fue desactivada.",
                    "zona": _serializar_zona(z),
                }
            )
        nombre = z.nombre
        z.delete()
        return Response({"action": "deleted", "detail": f"Zona '{nombre}' eliminada."})


def _zona_labels_map():
    labels = dict(ZonaCliente.choices)
    for z in Zona.objects.all():
        labels[z.codigo] = z.nombre
    return labels


def _ruta_labels_map():
    from distribucion.models import Ruta

    labels = dict(RutaCliente.choices)
    for r in Ruta.objects.all():
        labels[r.codigo] = r.nombre
    return labels


def _vendedor_nombre(user):
    if user is None:
        return ""
    return user.get_full_name().strip() or user.username


class ClienteMapaView(APIView):
    permission_classes = [IsAuthenticated, require_access("clientes.ver", "view")]

    def get(self, request):
        from decimal import Decimal
        from django.db.models import Count, Max, Sum
        from django.db.models.functions import Coalesce
        from facturacion.models import EstadoFactura, Factura

        qs = clientes_para(request.user).filter(activo=True)

        zona = (request.query_params.get("zona") or "").strip()
        if zona:
            qs = qs.filter(zona=zona)

        vendedor_id = (request.query_params.get("vendedor_id") or "").strip()
        if vendedor_id:
            if vendedor_id == "sin_vendedor":
                qs = qs.filter(vendedor__isnull=True)
            else:
                qs = qs.filter(vendedor_id=vendedor_id)

        categoria = (request.query_params.get("categoria") or "").strip()
        if categoria:
            try:
                qs = qs.filter(categoria_precio=int(categoria))
            except (TypeError, ValueError):
                pass

        q = (request.query_params.get("q") or "").strip()
        if q:
            qs = qs.filter(Q(nombre__icontains=q) | Q(codigo__icontains=q) | Q(telefono__icontains=q))

        clientes = list(qs.order_by("nombre"))
        total_clientes = len(clientes)
        con_gps = [c for c in clientes if c.latitud is not None and c.longitud is not None]
        cliente_ids = [c.id for c in con_gps]

        ventas_map = {}
        if cliente_ids:
            rows = (
                Factura.objects.filter(cliente_id__in=cliente_ids, estado=EstadoFactura.VIGENTE)
                .values("cliente_id")
                .annotate(
                    ultima_compra=Max("fecha"),
                    volumen_vendido=Coalesce(Sum("total_documento"), Decimal("0.00")),
                    cantidad_compras=Count("id"),
                )
            )
            for row in rows:
                ventas_map[row["cliente_id"]] = row

        zona_labels = _zona_labels_map()
        ruta_labels = _ruta_labels_map()
        markers = []
        for c in con_gps:
            v = ventas_map.get(c.id)
            markers.append(
                {
                    "id": c.id,
                    "codigo": c.codigo,
                    "nombre": c.nombre,
                    "telefono": c.telefono,
                    "direccion": c.direccion,
                    "zona": c.zona,
                    "zona_label": zona_labels.get(c.zona, c.zona),
                    "ruta": c.ruta,
                    "ruta_label": ruta_labels.get(c.ruta, c.ruta),
                    "vendedor_id": c.vendedor_id,
                    "vendedor_nombre": _vendedor_nombre(c.vendedor),
                    "categoria_precio": c.categoria_precio or 1,
                    "categoria_label": f"Cat {c.categoria_precio or 1}",
                    "latitud": float(c.latitud),
                    "longitud": float(c.longitud),
                    "ultima_compra": v["ultima_compra"].isoformat() if v and v["ultima_compra"] else None,
                    "volumen_vendido": f"{(v['volumen_vendido'] if v else Decimal('0.00')):.2f}",
                    "cantidad_compras": v["cantidad_compras"] if v else 0,
                }
            )

        return Response(
            {
                "total_clientes": total_clientes,
                "con_gps": len(markers),
                "sin_gps": total_clientes - len(markers),
                "results": markers,
            }
        )


class ClienteHistorialListView(APIView):
    permission_classes = [IsAuthenticated, require_access("clientes.ver", "view")]

    def get(self, request, cliente_id):
        cliente = get_object_or_404(clientes_para(request.user), pk=cliente_id)
        rows = ClienteHistorial.objects.filter(cliente=cliente).select_related("creado_por")[:50]
        return Response(
            {
                "cliente_id": cliente.id,
                "results": ClienteHistorialSerializer(rows, many=True).data,
            }
        )


class GerenciaClientesPanelView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from decimal import Decimal
        from django.contrib.auth import get_user_model
        from django.db.models import Count, Max, Sum
        from django.db.models.functions import Coalesce
        from facturacion.models import EstadoFactura, Factura, FacturaLinea
        from productos.models import PrecioEspecialCliente

        if not _es_gerencia(request.user) and not request.user.has_access("clientes.ver", "view"):
            raise PermissionDenied("No tienes permiso para ver el panel de clientes.")

        hoy = timezone.localdate()
        try:
            mes = int(request.query_params.get("mes") or hoy.month)
        except (TypeError, ValueError):
            mes = hoy.month
        if not 1 <= mes <= 12:
            raise ValidationError({"mes": "El mes debe estar entre 1 y 12."})

        try:
            anio = int(request.query_params.get("anio") or hoy.year)
        except (TypeError, ValueError):
            anio = hoy.year
        if not 2020 <= anio <= 2100:
            raise ValidationError({"anio": "Año inválido."})

        qs = Cliente.objects.select_related("vendedor", "punto").filter(activo=True)

        zona = (request.query_params.get("zona") or "").strip()
        if zona:
            qs = qs.filter(zona=zona)

        vendedor_id = (request.query_params.get("vendedor_id") or "").strip()
        if vendedor_id:
            if vendedor_id == "sin_vendedor":
                qs = qs.filter(vendedor__isnull=True)
            else:
                qs = qs.filter(vendedor_id=vendedor_id)

        categoria = (request.query_params.get("categoria") or "").strip()
        if categoria:
            try:
                qs = qs.filter(categoria_precio=int(categoria))
            except (TypeError, ValueError):
                raise ValidationError({"categoria": "Categoría inválida."})

        clientes = list(qs.order_by("nombre"))
        cliente_ids = [c.id for c in clientes]

        facturas_mes_map = {}
        descuentos_linea_map = {}
        ultima_compra_map = {}
        especiales_count_map = {}

        if cliente_ids:
            for row in (
                Factura.objects.filter(
                    cliente_id__in=cliente_ids,
                    estado=EstadoFactura.VIGENTE,
                    fecha__year=anio,
                    fecha__month=mes,
                )
                .values("cliente_id")
                .annotate(
                    monto=Coalesce(Sum("total_documento"), Decimal("0.00")),
                    descuento_hdr=Coalesce(Sum("descuento"), Decimal("0.00")),
                    frecuencia=Count("id"),
                )
            ):
                facturas_mes_map[row["cliente_id"]] = row

            for row in (
                FacturaLinea.objects.filter(
                    factura__cliente_id__in=cliente_ids,
                    factura__estado=EstadoFactura.VIGENTE,
                    factura__fecha__year=anio,
                    factura__fecha__month=mes,
                )
                .values("factura__cliente_id")
                .annotate(
                    desc_total=Coalesce(Sum("descuento_total"), Decimal("0.00")),
                    desc=Coalesce(Sum("descuento"), Decimal("0.00")),
                )
            ):
                d_val = row["desc_total"] if row["desc_total"] > 0 else row["desc"]
                descuentos_linea_map[row["factura__cliente_id"]] = d_val

            ultima_compra_map = dict(
                Factura.objects.filter(cliente_id__in=cliente_ids, estado=EstadoFactura.VIGENTE)
                .values("cliente_id")
                .annotate(ultima=Max("fecha"))
                .values_list("cliente_id", "ultima")
            )

            especiales_count_map = dict(
                PrecioEspecialCliente.objects.filter(cliente_id__in=cliente_ids, activo=True)
                .values("cliente_id")
                .annotate(cnt=Count("id"))
                .values_list("cliente_id", "cnt")
            )

        zona_labels = _zona_labels_map()
        activos_count = 0
        monto_total_mes = Decimal("0.00")
        descuentos_total_mes = Decimal("0.00")
        total_compras_mes = 0
        rows_out = []

        for c in clientes:
            fm = facturas_mes_map.get(c.id)
            frecuencia = fm["frecuencia"] if fm else 0
            activo_mes = frecuencia > 0
            if activo_mes:
                activos_count += 1
            monto = fm["monto"] if fm else Decimal("0.00")
            desc_linea = descuentos_linea_map.get(c.id, Decimal("0.00"))
            desc_hdr = fm["descuento_hdr"] if fm else Decimal("0.00")
            descuento = desc_linea if desc_linea > 0 else desc_hdr

            monto_total_mes += monto
            descuentos_total_mes += descuento
            total_compras_mes += frecuencia

            ultima = ultima_compra_map.get(c.id)
            rows_out.append(
                {
                    "id": c.id,
                    "codigo": c.codigo,
                    "nombre": c.nombre,
                    "telefono": c.telefono,
                    "zona": c.zona,
                    "zona_label": zona_labels.get(c.zona, c.zona),
                    "vendedor_id": c.vendedor_id,
                    "vendedor_nombre": _vendedor_nombre(c.vendedor),
                    "categoria_precio": c.categoria_precio or 1,
                    "categoria_label": f"Cat {c.categoria_precio or 1}",
                    "activo_en_mes": activo_mes,
                    "monto_comprado": f"{monto:.2f}",
                    "frecuencia_compra": frecuencia,
                    "descuentos_otorgados": f"{descuento:.2f}",
                    "ultima_compra": ultima.isoformat() if ultima else None,
                    "precios_especiales_activos": especiales_count_map.get(c.id, 0),
                    "tiene_gps": c.latitud is not None and c.longitud is not None,
                }
            )

        # Ordenar: primero activos por monto descendente, luego inactivos alfabético
        rows_out.sort(key=lambda r: (0 if r["activo_en_mes"] else 1, -float(r["monto_comprado"]), r["nombre"].lower()))

        total_clientes = len(clientes)
        inactivos_count = total_clientes - activos_count
        frecuencia_promedio = round(total_compras_mes / activos_count, 2) if activos_count > 0 else 0.0

        User = get_user_model()
        vendedores_opt = [
            {"id": u.id, "full_name": _vendedor_nombre(u)}
            for u in User.objects.filter(role__code="vendedor", is_active=True).order_by("first_name", "username")
        ]
        zonas_opt = [{"code": k, "name": v} for k, v in sorted(zona_labels.items(), key=lambda kv: kv[1])]

        inactividad_reciente = [
            {
                "id": h.id,
                "cliente_id": h.cliente_id,
                "cliente_codigo": h.cliente.codigo,
                "cliente_nombre": h.cliente.nombre,
                "motivo": h.motivo,
                "detalle": h.detalle,
                "categoria_anterior": h.categoria_anterior,
                "categoria_nueva": h.categoria_nueva,
                "descuentos_desactivados": h.descuentos_desactivados,
                "creado_en": h.creado_en.isoformat(),
            }
            for h in ClienteHistorial.objects.filter(tipo=TipoHistorialCliente.INACTIVIDAD)
            .select_related("cliente")
            .order_by("-creado_en")[:15]
        ]

        return Response(
            {
                "filtros": {
                    "mes": mes,
                    "anio": anio,
                    "zona": zona,
                    "vendedor_id": vendedor_id,
                    "categoria": categoria,
                },
                "kpis": {
                    "total_clientes": total_clientes,
                    "clientes_activos_mes": activos_count,
                    "clientes_inactivos_mes": inactivos_count,
                    "monto_total_mes": f"{monto_total_mes:.2f}",
                    "descuentos_otorgados_mes": f"{descuentos_total_mes:.2f}",
                    "total_compras_mes": total_compras_mes,
                    "frecuencia_promedio": frecuencia_promedio,
                },
                "clientes": rows_out,
                "inactividad_reciente": inactividad_reciente,
                "opciones": {
                    "zonas": zonas_opt,
                    "vendedores": vendedores_opt,
                    "categorias": [{"value": i, "label": f"Cat {i}"} for i in range(1, 6)],
                },
            }
        )


class GerenciaClientesRankingView(APIView):
    def get(self, request):
        from accounts.permissions import IsGerenciaOnly
        from .ranking import calcular_ranking_clientes

        if not IsGerenciaOnly().has_permission(request, self):
            raise PermissionDenied("Solo Gerencia o Administración pueden acceder al ranking de clientes.")
        return Response(calcular_ranking_clientes(request.query_params))


class VendedorFavoritoListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from .models import ClienteFavoritoVendedor
        from .serializers import ClienteFavoritoVendedorSerializer

        qs = ClienteFavoritoVendedor.objects.filter(vendedor=request.user).select_related("cliente")
        return Response(ClienteFavoritoVendedorSerializer(qs, many=True).data)

    def post(self, request):
        from .models import ClienteFavoritoVendedor
        from .serializers import ClienteFavoritoVendedorSerializer

        cliente_id = request.data.get("cliente") or request.data.get("cliente_id")
        if not cliente_id:
            raise ValidationError({"cliente": "Debe indicar el cliente."})
        cliente = get_object_or_404(Cliente, pk=cliente_id)
        fav, created = ClienteFavoritoVendedor.objects.get_or_create(
            vendedor=request.user,
            cliente=cliente,
        )
        serializer = ClienteFavoritoVendedorSerializer(fav)
        return Response(serializer.data, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


class VendedorFavoritoDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def delete(self, request, pk):
        from .models import ClienteFavoritoVendedor

        fav = ClienteFavoritoVendedor.objects.filter(vendedor=request.user, pk=pk).first()
        if fav is None:
            fav = ClienteFavoritoVendedor.objects.filter(vendedor=request.user, cliente_id=pk).first()
        if fav is None:
            raise Http404("Favorito no encontrado.")
        fav.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class VendedorListaZonaListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from .models import ListaZonaVendedor
        from .serializers import ListaZonaVendedorSerializer

        qs = ListaZonaVendedor.objects.filter(vendedor=request.user).select_related("zona").prefetch_related("clientes")
        zona_param = (request.query_params.get("zona") or "").strip()
        if zona_param:
            if zona_param.isdigit():
                qs = qs.filter(zona_id=int(zona_param))
            else:
                qs = qs.filter(zona__codigo=zona_param)
        return Response(ListaZonaVendedorSerializer(qs, many=True).data)

    def post(self, request):
        from .models import ListaZonaVendedor
        from .serializers import ListaZonaVendedorSerializer

        data = request.data.copy()
        if "clientes_ids" in data and "clientes" not in data:
            data["clientes"] = data["clientes_ids"]
        serializer = ListaZonaVendedorSerializer(data=data)
        serializer.is_valid(raise_exception=True)
        obj = serializer.save(vendedor=request.user)
        return Response(ListaZonaVendedorSerializer(obj).data, status=status.HTTP_201_CREATED)


class VendedorListaZonaDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def _get_object(self, request, pk):
        from .models import ListaZonaVendedor

        return get_object_or_404(
            ListaZonaVendedor.objects.select_related("zona").prefetch_related("clientes"),
            pk=pk,
            vendedor=request.user,
        )

    def get(self, request, pk):
        from .serializers import ListaZonaVendedorSerializer

        return Response(ListaZonaVendedorSerializer(self._get_object(request, pk)).data)

    def patch(self, request, pk):
        from .serializers import ListaZonaVendedorSerializer

        obj = self._get_object(request, pk)
        data = request.data.copy()
        if "clientes_ids" in data and "clientes" not in data:
            data["clientes"] = data["clientes_ids"]
        serializer = ListaZonaVendedorSerializer(obj, data=data, partial=True)
        serializer.is_valid(raise_exception=True)
        obj = serializer.save()
        return Response(ListaZonaVendedorSerializer(obj).data)

    def put(self, request, pk):
        return self.patch(request, pk)

    def delete(self, request, pk):
        obj = self._get_object(request, pk)
        obj.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class ClientePerfilView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        user = request.user
        if not user.has_access("clientes.ver") and not user.has_access("inventario.ingreso"):
            raise PermissionDenied("No tienes permiso para ver perfiles de clientes.")
        qs = Cliente.objects.select_related(
            "punto", "vendedor", "creado_por", "actualizado_por", "credito_autorizado_por"
        ).prefetch_related("equipos", "equipos_asignados")
        if user.access_map().get("clientes.ver") == "own" and not user.has_access("inventario.ingreso"):
            qs = qs.filter(vendedor=user)
        cliente = get_object_or_404(qs, pk=pk)

        from facturacion.models import Factura
        from facturacion.services import saldos_de

        saldo_pendiente = saldos_de(cliente)
        facturas_qs = (
            Factura.objects.filter(cliente=cliente)
            .prefetch_related("lineas", "pagos", "notas")
            .order_by("-fecha", "-id")[:10]
        )
        facturas_recientes = [
            {
                "id": f.id,
                "numero": f.numero or f"FAC-{f.id}",
                "fecha": f.fecha.isoformat() if f.fecha else None,
                "total": f"{f.total():.2f}",
                "saldo": f"{f.saldo():.2f}",
                "estado": f.estado,
                "estado_label": f.get_estado_display(),
                "condicion": f.condicion,
                "condicion_label": f.get_condicion_display(),
            }
            for f in facturas_qs
        ]
        historial = ClienteHistorialSerializer(
            ClienteHistorial.objects.filter(cliente=cliente).select_related("creado_por")[:15],
            many=True,
        ).data

        data = ClienteSerializer(cliente, context={"request": request}).data
        data["saldo_pendiente"] = f"{saldo_pendiente:.2f}"
        data["facturas_recientes"] = facturas_recientes
        data["historial"] = historial
        return Response(data)
