from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework import generics, status
from rest_framework.pagination import PageNumberPagination
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import require_access

from .models import (
    AsignacionEquipo,
    Cliente,
    DiaRuta,
    Equipo,
    EstadoSolicitudCredito,
    PuntoVenta,
    RutaCliente,
    SolicitudCredito,
    TomaFisica,
    ZonaCliente,
)
from .serializers import (
    ClienteSerializer,
    ClienteWriteSerializer,
    EquipoSerializer,
    EquipoWriteSerializer,
    SolicitudCreditoCreateSerializer,
    SolicitudCreditoSerializer,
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


class ClienteOpcionesView(APIView):
    permission_classes = [IsAuthenticated, require_access("clientes.ver", "view")]

    def get(self, request):
        from django.contrib.auth import get_user_model

        User = get_user_model()
        payload = {
            "puntos": [
                {"id": point.id, "code": point.code, "name": point.name}
                for point in PuntoVenta.objects.all()
            ],
            "dias": [{"code": code, "name": label} for code, label in DiaRuta.choices],
            "zonas": [{"code": code, "name": label} for code, label in ZonaCliente.choices],
            "rutas": [{"code": code, "name": label} for code, label in RutaCliente.choices],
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
        if not cliente_ok or not equipo_ok:
            errors = {}
            if not cliente_ok:
                errors.update(serializer.errors)
            if equipo is not None and not equipo_ok:
                errors.update({f"equipo_{key}": value for key, value in equipo.errors.items()})
            raise ValidationError(errors)

        telefono = (serializer.validated_data.get("telefono") or "").strip()
        duplicados = list(
            Cliente.objects.filter(telefono__iexact=telefono).values("id", "codigo", "nombre")[:5]
        ) if telefono else []

        with transaction.atomic():
            cliente = serializer.save()
            if equipo is not None:
                equipo.save(cliente=cliente)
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
        cliente = serializer.save()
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
        rows = AsignacionEquipo.objects.all()
        query = (request.query_params.get("q") or "").strip()
        toma = (request.query_params.get("toma") or "").strip()
        tipo = (request.query_params.get("tipo") or "").strip()
        if query:
            rows = rows.filter(
                Q(cliente_final__icontains=query)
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
        grupos = {}
        for item in rows:
            key = item.cliente_final or "Sin cliente asignado"
            latitud = f"{item.latitud:.6f}" if item.latitud is not None else None
            longitud = f"{item.longitud:.6f}" if item.longitud is not None else None
            grupos.setdefault(key, []).append(
                {
                    "id": item.id,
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
            {"cliente": nombre, "equipos": equipos}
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
        if decision not in (EstadoSolicitudCredito.APROBADA, EstadoSolicitudCredito.RECHAZADA):
            raise ValidationError({"decision": "La decisión debe ser aprobada o rechazada."})
        comentario = (request.data.get("comentario_gerencia") or "").strip()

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
