from decimal import Decimal, ROUND_HALF_UP

from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from rest_framework import generics, status
from rest_framework.pagination import PageNumberPagination
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.audit import registrar_auditoria
from accounts.permissions import IsGerenciaOnly, require_access
from clientes.models import Cliente
from config.file_validation import SPREADSHEET_EXTENSIONS, validate_uploaded_file
from libros.accounting import registrar_trazabilidad

from .catalog_import import analizar_catalogo, importar_catalogo
from .models import (
    Categoria,
    NivelPrecio,
    PrecioCliente,
    PrecioEspecialCliente,
    Producto,
    ProductoCodigoBarra,
    ReglaCodigoPesoVariable,
    UnidadMedida,
)
from .serializers import (
    CategoriaSerializer,
    CategoriaWriteSerializer,
    PrecioEspecialClienteSerializer,
    PrecioWriteSerializer,
    ProductoCodigoBarraSerializer,
    ProductoCodigoBarraWriteSerializer,
    ProductoSerializer,
    ProductoWriteSerializer,
    ReglaCodigoPesoVariableSerializer,
    ReglaCodigoPesoVariableWriteSerializer,
)

NIVELES_PRECIO_DEFAULT = [
    (1, "Categoría 1 — Precio base", "0.00", "Precio de lista sin descuento (provisional)"),
    (2, "Categoría 2", "3.00", "3% de descuento sobre precio base (provisional)"),
    (3, "Categoría 3", "6.00", "6% de descuento sobre precio base (provisional)"),
    (4, "Categoría 4", "12.00", "12% de descuento sobre precio base (provisional)"),
    (5, "Categoría 5", "18.00", "18% de descuento sobre precio base (provisional)"),
]


def ensure_niveles_precio():
    if NivelPrecio.objects.count() < 5:
        for nivel, nombre, desc, notas in NIVELES_PRECIO_DEFAULT:
            NivelPrecio.objects.get_or_create(
                nivel=nivel,
                defaults={"nombre": nombre, "descuento_porcentaje": desc, "notas": notas},
            )
    return list(NivelPrecio.objects.all().order_by("nivel"))


def _serialize_nivel(n):
    return {
        "id": n.id,
        "nivel": n.nivel,
        "nombre": n.nombre,
        "descuento_porcentaje": f"{n.descuento_porcentaje:.2f}",
        "notas": n.notas,
        "actualizado_en": n.actualizado_en.isoformat(),
    }


class ProductoPagination(PageNumberPagination):
    page_size = 25


def productos_queryset():
    return Producto.objects.select_related(
        "categoria", "categoria_sugerida", "bodega_asignada"
    ).prefetch_related("precios__cliente", "codigos_barra", "reglas_peso_variable")


def _evaluar_alerta_precio_bajo_minimo(product, usuario, *, origen_pantalla="edición de producto", precio_evaluado=None):
    piso_gan = product.precio_minimo_ganancia_efectivo
    if piso_gan <= 0:
        return None
    objetivo = precio_evaluado if precio_evaluado is not None else product.precio_base
    if objetivo is not None and objetivo > 0 and objetivo < piso_gan:
        ref = product.codigo or f"PROD-{product.id}"
        detalle = (
            f"Precio por debajo del mínimo de ganancia en {origen_pantalla} para {product.nombre}: "
            f"L {objetivo:.2f} < mínimo de ganancia L {piso_gan:.2f}."
        )
        registrar_auditoria(
            usuario=usuario,
            modulo="PRODUCTOS",
            accion="ALERTA_PRECIO_BAJO_MINIMO",
            detalle=detalle,
            referencia=ref,
            monto=objetivo,
            origen="WEB",
        )
        return {
            "mensaje": detalle,
            "precio": f"{objetivo:.2f}",
            "precio_minimo_ganancia": f"{piso_gan:.2f}",
        }
    return None


def categorias_queryset():
    return Categoria.objects.annotate(
        confirmados_count=Count("productos", filter=Q(productos__categoria_confirmada=True), distinct=True),
        sugeridos_count=Count(
            "productos_sugeridos",
            filter=Q(productos_sugeridos__categoria_confirmada=False),
            distinct=True,
        ),
    ).order_by("nombre")


class ProductoOpcionesView(APIView):
    permission_classes = [IsAuthenticated, require_access("productos.ver")]

    def get(self, request):
        from bodega.services import asegurar_tres_bodegas

        bodegas = asegurar_tres_bodegas()
        payload = {
            "unidades": [
                {"code": code, "sigla": "LB" if code == UnidadMedida.LIBRA else "UN", "name": label}
                for code, label in UnidadMedida.choices
            ],
            "bodegas": [
                {"id": u.id, "codigo": u.codigo, "nombre": u.nombre, "tipo": u.tipo}
                for u in bodegas
            ],
            "categorias": CategoriaSerializer(categorias_queryset(), many=True).data,
            "niveles_precio": [_serialize_nivel(n) for n in ensure_niveles_precio()],
            "resumen": {
                "total": Producto.objects.count(),
                "confirmados": Producto.objects.filter(categoria_confirmada=True, categoria__isnull=False).count(),
                "pendientes_categoria": Producto.objects.filter(categoria_confirmada=False).count(),
                "en_revision": Producto.objects.filter(requiere_revision=True).count(),
                "sin_codigo": Producto.objects.filter(codigo="").count(),
                "sin_costo": Producto.objects.filter(activo=True, costo_ultimo__lte=0, costo_promedio__lte=0).count(),
            },
        }
        if request.user.has_access("productos.precios", "operate"):
            payload["clientes"] = [
                {"id": client.id, "nombre": client.nombre, "codigo": client.codigo}
                for client in Cliente.objects.filter(activo=True).order_by("nombre")
            ]
        return Response(payload)


class CategoriaListCreateView(generics.ListCreateAPIView):
    def get_permissions(self):
        if self.request.method == "POST":
            permission = require_access("productos.gestionar", "operate")
        else:
            permission = require_access("productos.ver")
        return [IsAuthenticated(), permission()]

    def get_queryset(self):
        qs = categorias_queryset()
        if self.request.query_params.get("activas") == "1":
            qs = qs.filter(activa=True)
        return qs

    def get_serializer_class(self):
        if self.request.method == "POST":
            return CategoriaWriteSerializer
        return CategoriaSerializer

    def create(self, request, *args, **kwargs):
        write = CategoriaWriteSerializer(data=request.data)
        write.is_valid(raise_exception=True)
        cat = write.save()
        cat = categorias_queryset().get(pk=cat.pk)
        return Response(CategoriaSerializer(cat).data, status=status.HTTP_201_CREATED)


class CategoriaDetailView(generics.RetrieveUpdateAPIView):
    http_method_names = ["get", "patch", "head", "options"]

    def get_permissions(self):
        if self.request.method == "GET":
            permission = require_access("productos.ver")
        else:
            permission = require_access("productos.gestionar", "operate")
        return [IsAuthenticated(), permission()]

    def get_queryset(self):
        return categorias_queryset()

    def get_serializer_class(self):
        if self.request.method == "GET":
            return CategoriaSerializer
        return CategoriaWriteSerializer

    def update(self, request, *args, **kwargs):
        cat = self.get_object()
        write = CategoriaWriteSerializer(cat, data=request.data, partial=True)
        write.is_valid(raise_exception=True)
        write.save()
        cat = categorias_queryset().get(pk=cat.pk)
        return Response(CategoriaSerializer(cat).data)


class ProductoConfirmarCategoriaView(APIView):
    permission_classes = [IsAuthenticated, require_access("productos.gestionar", "operate")]

    def post(self, request, pk):
        producto = get_object_or_404(Producto, pk=pk)
        categoria_id = request.data.get("categoria_id")
        if categoria_id:
            categoria = get_object_or_404(Categoria, pk=categoria_id)
        elif producto.categoria_sugerida_id:
            categoria = producto.categoria_sugerida
        else:
            return Response(
                {"detail": "Selecciona una categoría para confirmar."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        producto.categoria = categoria
        producto.categoria_confirmada = True
        producto.save(update_fields=["categoria", "categoria_confirmada", "actualizado_en"])
        producto = productos_queryset().get(pk=producto.pk)
        return Response(ProductoSerializer(producto, context={"request": request}).data)


class ProductoImportarVistaPreviaView(APIView):
    permission_classes = [IsAuthenticated, require_access("productos.gestionar", "operate")]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        archivo = request.FILES.get("archivo")
        if archivo is None:
            return Response({"detail": "Adjunta un archivo Excel (.xlsx) o CSV."}, status=status.HTTP_400_BAD_REQUEST)
        validate_uploaded_file(
            archivo,
            allowed_extensions=SPREADSHEET_EXTENSIONS,
            field_name="archivo",
        )
        resultado = analizar_catalogo(archivo, filename=archivo.name)
        if resultado.get("error"):
            return Response({"detail": resultado["error"]}, status=status.HTTP_400_BAD_REQUEST)
        return Response(resultado)


class ProductoImportarConfirmarView(APIView):
    permission_classes = [IsAuthenticated, require_access("productos.gestionar", "operate")]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        archivo = request.FILES.get("archivo")
        if archivo is None:
            return Response({"detail": "Adjunta un archivo Excel (.xlsx) o CSV."}, status=status.HTTP_400_BAD_REQUEST)
        validate_uploaded_file(
            archivo,
            allowed_extensions=SPREADSHEET_EXTENSIONS,
            field_name="archivo",
        )
        resultado = importar_catalogo(archivo, filename=archivo.name)
        if resultado.get("error"):
            return Response({"detail": resultado["error"]}, status=status.HTTP_400_BAD_REQUEST)
        return Response(resultado, status=status.HTTP_200_OK)


class ProductoListCreateView(generics.ListCreateAPIView):
    pagination_class = ProductoPagination

    def get_permissions(self):
        if self.request.method == "POST":
            permission = require_access("productos.gestionar", "operate")
        else:
            permission = require_access("productos.ver")
        return [IsAuthenticated(), permission()]

    def get_queryset(self):
        queryset = productos_queryset()
        params = self.request.query_params
        query = params.get("q", "").strip()
        if query:
            queryset = queryset.filter(
                Q(nombre__icontains=query)
                | Q(codigo__icontains=query)
                | Q(codigo_barra__icontains=query)
                | Q(codigos_barra__codigo__icontains=query)
                | Q(categoria__nombre__icontains=query)
                | Q(categoria_sugerida__nombre__icontains=query)
            ).distinct()
        if params.get("unidad"):
            queryset = queryset.filter(unidad=params["unidad"])
        if params.get("categoria"):
            queryset = queryset.filter(
                Q(categoria_id=params["categoria"]) | Q(categoria_sugerida_id=params["categoria"], categoria__isnull=True)
            )
        if params.get("confirmada") == "1":
            queryset = queryset.filter(categoria_confirmada=True)
        elif params.get("confirmada") == "0":
            queryset = queryset.filter(categoria_confirmada=False)
        if params.get("revision") == "1":
            queryset = queryset.filter(requiere_revision=True)
        if params.get("sin_codigo") == "1":
            queryset = queryset.filter(codigo="")
        if params.get("activos") == "1":
            queryset = queryset.filter(activo=True)
        return queryset

    def get_serializer_class(self):
        if self.request.method == "POST":
            return ProductoWriteSerializer
        return ProductoSerializer

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        ctx["niveles_precio"] = ensure_niveles_precio()
        return ctx

    def create(self, request, *args, **kwargs):
        write = ProductoWriteSerializer(data=request.data)
        write.is_valid(raise_exception=True)
        product = write.save()
        product = productos_queryset().get(pk=product.pk)
        alerta = _evaluar_alerta_precio_bajo_minimo(product, request.user, origen_pantalla="creación de producto")
        data = ProductoSerializer(product, context={"request": request, "niveles_precio": ensure_niveles_precio()}).data
        if alerta:
            data["alerta_precio_bajo_minimo"] = alerta
        return Response(data, status=status.HTTP_201_CREATED)


class ProductoDetailView(generics.RetrieveUpdateAPIView):
    def get_permissions(self):
        if self.request.method == "GET":
            permission = require_access("productos.ver")
        else:
            permission = require_access("productos.gestionar", "operate")
        return [IsAuthenticated(), permission()]

    def get_queryset(self):
        return productos_queryset()

    def get_serializer_class(self):
        if self.request.method == "GET":
            return ProductoSerializer
        return ProductoWriteSerializer

    def update(self, request, *args, **kwargs):
        from rest_framework.exceptions import PermissionDenied

        campos_financieros = {
            "precio_base",
            "precio_minimo",
            "precio_minimo_ganancia",
            "margen_minimo_porcentaje",
            "costo_ultimo",
            "costo_promedio",
            "tipo_impuesto",
        }
        if any(c in request.data for c in campos_financieros):
            if not (
                request.user.has_access("usuarios.gestionar", "full")
                or request.user.has_access("contabilidad.libros", "full")
            ):
                raise PermissionDenied("Solo Gerencia o Contabilidad pueden modificar precios, costos o impuestos de productos.")
        product = self.get_object()
        precio_anterior = product.precio_base
        precio_min_anterior = product.precio_minimo
        costo_anterior = product.costo_referencia
        margen_anterior = product.margen_minimo_porcentaje
        impuesto_anterior = product.tipo_impuesto
        stock_min_anterior = product.stock_minimo
        minima_anterior = product.minima
        write = ProductoWriteSerializer(product, data=request.data, partial=True)
        write.is_valid(raise_exception=True)
        write.save()
        product = productos_queryset().get(pk=product.pk)
        if product.stock_minimo != stock_min_anterior or product.minima != minima_anterior:
            from bodega.models import Existencia, TipoUbicacion
            from bodega.services import ubicacion_default, verificar_stock_minimo

            ubicaciones_ids = set(
                Existencia.objects.filter(
                    producto=product,
                    ubicacion__tipo__in=[
                        TipoUbicacion.BODEGA_PRINCIPAL,
                        TipoUbicacion.CUARTO_FRIO,
                        TipoUbicacion.BODEGA_SECA,
                    ],
                ).values_list("ubicacion_id", flat=True)
            )
            if product.bodega_asignada_id:
                ubicaciones_ids.add(product.bodega_asignada_id)
            if not ubicaciones_ids:
                ubicaciones_ids.add(ubicacion_default().id)
            from bodega.models import Ubicacion

            for ub in Ubicacion.objects.filter(id__in=ubicaciones_ids):
                verificar_stock_minimo(
                    product,
                    ub,
                    origen="producto_edit",
                    referencia=product.codigo or f"PROD-{product.id}",
                    usuario=request.user,
                )
        ref = product.codigo or f"PROD-{product.id}"
        if product.precio_base != precio_anterior:
            registrar_trazabilidad(
                usuario=request.user,
                modulo="productos",
                accion="edicion_precio",
                referencia=ref,
                detalle=f"Precio base de {product.nombre} modificado de L {precio_anterior:.2f} a L {product.precio_base:.2f}.",
                datos_anteriores={"precio_base": f"{precio_anterior:.2f}"},
                datos_nuevos={"precio_base": f"{product.precio_base:.2f}"},
            )
        if product.costo_referencia != costo_anterior:
            registrar_trazabilidad(
                usuario=request.user,
                modulo="productos",
                accion="edicion_costo",
                referencia=ref,
                detalle=f"Costo de referencia de {product.nombre} modificado de L {costo_anterior:.2f} a L {product.costo_referencia:.2f}.",
                datos_anteriores={"costo_referencia": f"{costo_anterior:.2f}"},
                datos_nuevos={"costo_referencia": f"{product.costo_referencia:.2f}"},
            )
        if product.margen_minimo_porcentaje != margen_anterior:
            registrar_trazabilidad(
                usuario=request.user,
                modulo="productos",
                accion="edicion_margen_minimo",
                referencia=ref,
                detalle=f"Margen mínimo protegido de {product.nombre} modificado de {margen_anterior:.2f}% a {product.margen_minimo_porcentaje:.2f}%.",
                datos_anteriores={"margen_minimo_porcentaje": f"{margen_anterior:.2f}"},
                datos_nuevos={"margen_minimo_porcentaje": f"{product.margen_minimo_porcentaje:.2f}"},
            )
        if product.precio_minimo != precio_min_anterior:
            ant_str = f"L {precio_min_anterior:.2f}" if precio_min_anterior is not None else "Sin configurar"
            new_str = f"L {product.precio_minimo:.2f}" if product.precio_minimo is not None else "Sin configurar"
            registrar_trazabilidad(
                usuario=request.user,
                modulo="productos",
                accion="edicion_precio_minimo",
                referencia=ref,
                detalle=f"Precio mínimo de {product.nombre} modificado de {ant_str} a {new_str}.",
                datos_anteriores={"precio_minimo": f"{precio_min_anterior:.2f}" if precio_min_anterior is not None else None},
                datos_nuevos={"precio_minimo": f"{product.precio_minimo:.2f}" if product.precio_minimo is not None else None},
            )
        if product.tipo_impuesto != impuesto_anterior:
            registrar_trazabilidad(
                usuario=request.user,
                modulo="contabilidad",
                accion="regla_fiscal_producto",
                referencia=ref,
                detalle=f"Regla fiscal ISV de {product.nombre} modificada de '{impuesto_anterior}' a '{product.tipo_impuesto}'.",
                datos_anteriores={"tipo_impuesto": impuesto_anterior},
                datos_nuevos={"tipo_impuesto": product.tipo_impuesto, "tasa_impuesto": f"{product.tasa_impuesto:.2f}%"},
            )
        alerta = _evaluar_alerta_precio_bajo_minimo(product, request.user, origen_pantalla="edición de producto")
        if alerta is None and product.precio_minimo is not None and product.precio_minimo > 0:
            alerta = _evaluar_alerta_precio_bajo_minimo(
                product,
                request.user,
                origen_pantalla="edición de producto (precio mínimo)",
                precio_evaluado=product.precio_minimo,
            )
        data = ProductoSerializer(product, context={"request": request, "niveles_precio": ensure_niveles_precio()}).data
        if alerta:
            data["alerta_precio_bajo_minimo"] = alerta
        return Response(data)


class PrecioListCreateView(APIView):
    permission_classes = [IsAuthenticated, require_access("productos.precios", "full")]

    def post(self, request, producto_id):
        product = get_object_or_404(Producto, pk=producto_id)
        write = PrecioWriteSerializer(data=request.data)
        write.is_valid(raise_exception=True)
        cliente = write.validated_data["cliente"]
        nuevo_precio = write.validated_data["precio"]
        piso_costo = product.piso_rentabilidad
        autorizar = bool(request.data.get("autorizar_bajo_minimo", False))
        if piso_costo > 0 and nuevo_precio < piso_costo and not autorizar:
            from rest_framework.exceptions import ValidationError

            raise ValidationError(
                {
                    "precio": (
                        f"El precio (L {nuevo_precio:.2f}) está por debajo del piso protegido por costo "
                        f"(L {piso_costo:.2f}, costo L {product.costo_referencia:.2f} + {product.margen_minimo_porcentaje:.2f}% margen mínimo)."
                    )
                }
            )
        previo = PrecioCliente.objects.filter(producto=product, cliente=cliente).first()
        precio_anterior = f"{previo.precio:.2f}" if previo is not None else None
        PrecioCliente.objects.update_or_create(
            producto=product,
            cliente=cliente,
            defaults={"precio": nuevo_precio},
        )
        registrar_trazabilidad(
            usuario=request.user,
            modulo="productos",
            accion="precio_cliente_editado",
            referencia=product.codigo or f"PROD-{product.id}",
            detalle=(
                f"Precio especial de {product.nombre} para {cliente.nombre}: "
                f"{('L ' + precio_anterior) if precio_anterior is not None else 'Sin precio especial'} → L {nuevo_precio:.2f}."
            ),
            datos_anteriores={"cliente": cliente.nombre, "precio": precio_anterior},
            datos_nuevos={"cliente": cliente.nombre, "precio": f"{nuevo_precio:.2f}"},
        )
        registrar_auditoria(
            usuario=request.user,
            modulo="PRODUCTOS",
            accion="PRECIO_EDITADO",
            detalle=f"Precio especial de {product.nombre} para {cliente.nombre}: L {nuevo_precio:.2f}.",
            referencia=product.codigo or f"PROD-{product.id}",
            monto=nuevo_precio,
            origen="WEB",
        )
        product = productos_queryset().get(pk=product.pk)
        return Response(ProductoSerializer(product, context={"request": request}).data, status=status.HTTP_200_OK)


class PrecioDetailView(APIView):
    permission_classes = [IsAuthenticated, require_access("productos.precios", "full")]

    def delete(self, request, producto_id, pk):
        price = get_object_or_404(PrecioCliente.objects.select_related("producto", "cliente"), pk=pk, producto_id=producto_id)
        cliente_nombre = price.cliente.nombre
        precio_anterior = price.precio
        prod_nombre = price.producto.nombre
        prod_ref = price.producto.codigo or f"PROD-{price.producto_id}"
        price.delete()
        registrar_trazabilidad(
            usuario=request.user,
            modulo="productos",
            accion="precio_cliente_eliminado",
            referencia=prod_ref,
            detalle=f"Precio especial de {prod_nombre} para {cliente_nombre} (L {precio_anterior:.2f}) eliminado.",
            datos_anteriores={"cliente": cliente_nombre, "precio": f"{precio_anterior:.2f}"},
            datos_nuevos={"cliente": cliente_nombre, "precio": None},
        )
        registrar_auditoria(
            usuario=request.user,
            modulo="PRODUCTOS",
            accion="PRECIO_ELIMINADO",
            detalle=f"Precio especial de {prod_nombre} para {cliente_nombre} eliminado.",
            referencia=prod_ref,
            monto=precio_anterior,
            origen="WEB",
        )
        product = productos_queryset().get(pk=producto_id)
        alerta = _evaluar_alerta_precio_bajo_minimo(product, request.user, origen_pantalla="edición de producto")
        if alerta is None and product.precio_minimo is not None and product.precio_minimo > 0:
            alerta = _evaluar_alerta_precio_bajo_minimo(
                product,
                request.user,
                origen_pantalla="edición de producto (precio mínimo)",
                precio_evaluado=product.precio_minimo,
            )
        data = ProductoSerializer(product, context={"request": request, "niveles_precio": ensure_niveles_precio()}).data
        if alerta:
            data["alerta_precio_bajo_minimo"] = alerta
        return Response(data)


class NivelPrecioListView(APIView):
    permission_classes = [IsAuthenticated, require_access("productos.ver")]

    def get(self, request):
        return Response(
            {
                "puede_editar": request.user.has_access("usuarios.gestionar", "full"),
                "niveles": [_serialize_nivel(n) for n in ensure_niveles_precio()],
            }
        )


class NivelPrecioDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def patch(self, request, pk):
        from decimal import Decimal, InvalidOperation
        from rest_framework.exceptions import PermissionDenied, ValidationError

        if not request.user.has_access("usuarios.gestionar", "full"):
            raise PermissionDenied("Solo Gerencia puede modificar las categorías de precio.")
        nivel = get_object_or_404(NivelPrecio, pk=pk)
        antes = {
            "nombre": nivel.nombre,
            "descuento_porcentaje": f"{nivel.descuento_porcentaje:.2f}",
            "notas": nivel.notas,
        }
        if "nombre" in request.data:
            nombre = (request.data.get("nombre") or "").strip()
            if not nombre:
                raise ValidationError({"nombre": "El nombre es obligatorio."})
            nivel.nombre = nombre[:80]
        if "descuento_porcentaje" in request.data:
            try:
                pct = Decimal(str(request.data.get("descuento_porcentaje")))
            except (InvalidOperation, TypeError) as exc:
                raise ValidationError({"descuento_porcentaje": "Porcentaje inválido."}) from exc
            if pct < 0 or pct > 90:
                raise ValidationError({"descuento_porcentaje": "El descuento debe estar entre 0% y 90%."})
            nivel.descuento_porcentaje = pct
        if "notas" in request.data:
            nivel.notas = (request.data.get("notas") or "").strip()[:160]
        nivel.save()
        despues = {
            "nombre": nivel.nombre,
            "descuento_porcentaje": f"{nivel.descuento_porcentaje:.2f}",
            "notas": nivel.notas,
        }
        if despues != antes:
            registrar_trazabilidad(
                usuario=request.user,
                modulo="productos",
                accion="nivel_precio_editado",
                referencia=f"NIVEL-{nivel.nivel}",
                detalle=(
                    f"Categoría de precio Nivel {nivel.nivel} modificada: "
                    f"{antes['nombre']} (-{antes['descuento_porcentaje']}%) → "
                    f"{despues['nombre']} (-{despues['descuento_porcentaje']}%)."
                ),
                datos_anteriores=antes,
                datos_nuevos=despues,
            )
        return Response(_serialize_nivel(nivel))


def _validar_precio_especial(producto, raw_precio, autorizar_bajo_minimo=False, motivo=""):
    from decimal import Decimal, InvalidOperation
    from rest_framework.exceptions import ValidationError

    try:
        precio = Decimal(str(raw_precio)).quantize(Decimal("0.01"))
    except (InvalidOperation, TypeError) as exc:
        raise ValidationError({"precio_especial": "Indica un precio especial válido."}) from exc
    if precio <= Decimal("0.00"):
        raise ValidationError({"precio_especial": "El precio especial debe ser mayor que cero."})

    piso = producto.precio_piso
    bajo_minimo = piso > 0 and precio < piso
    if bajo_minimo and not autorizar_bajo_minimo:
        raise ValidationError(
            {
                "precio_especial": (
                    f"El precio especial (L {precio:.2f}) es menor al precio mínimo del producto "
                    f"(L {piso:.2f}). Gerencia debe autorizar explícitamente este precio bajo mínimo."
                ),
                "requiere_autorizacion_bajo_minimo": True,
                "precio_minimo": f"{piso:.2f}",
            }
        )
    motivo_limpio = (motivo or "").strip()[:255]
    return precio, bool(bajo_minimo and autorizar_bajo_minimo), motivo_limpio


class PrecioEspecialClienteListCreateView(APIView):
    def get_permissions(self):
        if self.request.method == "POST":
            return [IsAuthenticated(), IsGerenciaOnly()]
        return [IsAuthenticated()]

    def get(self, request):
        if not (
            request.user.has_access("productos.ver")
            or request.user.has_access("clientes.ver")
            or IsGerenciaOnly().has_permission(request, self)
        ):
            from rest_framework.exceptions import PermissionDenied

            raise PermissionDenied("No tienes permiso para consultar precios especiales.")

        qs = PrecioEspecialCliente.objects.select_related("cliente", "producto", "actualizado_por").order_by(
            "cliente__nombre", "producto__nombre"
        )
        params = request.query_params
        cliente_id = (params.get("cliente") or params.get("cliente_id") or "").strip()
        if cliente_id.isdigit():
            qs = qs.filter(cliente_id=int(cliente_id))
        producto_id = (params.get("producto") or params.get("producto_id") or "").strip()
        if producto_id.isdigit():
            qs = qs.filter(producto_id=int(producto_id))
        activos = (params.get("activos") or "").strip()
        if activos == "1":
            qs = qs.filter(activo=True)
        elif activos == "0":
            qs = qs.filter(activo=False)
        q = (params.get("q") or "").strip()
        if q:
            qs = qs.filter(
                Q(cliente__nombre__icontains=q)
                | Q(cliente__codigo__icontains=q)
                | Q(producto__nombre__icontains=q)
                | Q(producto__codigo__icontains=q)
            )
        return Response(
            {
                "count": qs.count(),
                "results": PrecioEspecialClienteSerializer(qs, many=True).data,
            }
        )

    def post(self, request):
        from rest_framework.exceptions import ValidationError

        cliente_id = request.data.get("cliente_id") or request.data.get("cliente")
        producto_id = request.data.get("producto_id") or request.data.get("producto")
        if not cliente_id or not producto_id:
            raise ValidationError({"detail": "Debes indicar cliente_id y producto_id."})
        cliente = get_object_or_404(Cliente, pk=cliente_id)
        producto = get_object_or_404(Producto, pk=producto_id)
        autorizar = bool(request.data.get("autorizar_bajo_minimo", False))
        motivo = request.data.get("motivo_autorizacion") or ""
        activo = bool(request.data.get("activo", True))

        precio, bajo_min_autorizado, motivo_limpio = _validar_precio_especial(
            producto,
            request.data.get("precio_especial"),
            autorizar_bajo_minimo=autorizar,
            motivo=motivo,
        )

        previo = PrecioEspecialCliente.objects.filter(cliente=cliente, producto=producto).first()
        precio_anterior = f"{previo.precio_especial:.2f}" if previo else None

        obj, created = PrecioEspecialCliente.objects.update_or_create(
            cliente=cliente,
            producto=producto,
            defaults={
                "precio_especial": precio,
                "activo": activo,
                "autorizado_bajo_minimo": bajo_min_autorizado,
                "motivo_autorizacion": motivo_limpio if bajo_min_autorizado else "",
                "actualizado_por": request.user,
            },
        )
        ref = f"{cliente.codigo or cliente.id}-{producto.codigo or producto.id}"
        extra_auth = (
            f" [AUTORIZADO BAJO MÍNIMO L {producto.precio_piso:.2f}: {motivo_limpio or 'Sin motivo'}]"
            if bajo_min_autorizado
            else ""
        )
        detalle = (
            f"Precio especial de {producto.nombre} para {cliente.nombre}: "
            f"{('L ' + precio_anterior) if precio_anterior is not None else 'Nuevo'} → L {precio:.2f} "
            f"({'Activo' if activo else 'Inactivo'}).{extra_auth}"
        )
        registrar_trazabilidad(
            usuario=request.user,
            modulo="productos",
            accion="precio_especial_cliente_creado" if created else "precio_especial_cliente_editado",
            referencia=ref,
            detalle=detalle,
            datos_anteriores={"precio_especial": precio_anterior, "activo": previo.activo if previo else None},
            datos_nuevos={
                "precio_especial": f"{precio:.2f}",
                "activo": activo,
                "autorizado_bajo_minimo": bajo_min_autorizado,
                "motivo_autorizacion": motivo_limpio,
            },
        )
        registrar_auditoria(
            usuario=request.user,
            modulo="PRODUCTOS",
            accion="PRECIO_ESPECIAL_BAJO_MINIMO" if bajo_min_autorizado else "PRECIO_ESPECIAL_EDITADO",
            detalle=detalle,
            referencia=ref,
            monto=precio,
            origen="WEB",
        )
        alerta_ganancia = _evaluar_alerta_precio_bajo_minimo(
            producto,
            request.user,
            origen_pantalla=f"precio especial ({cliente.nombre})",
            precio_evaluado=precio,
        )
        obj = PrecioEspecialCliente.objects.select_related("cliente", "producto", "actualizado_por").get(pk=obj.pk)
        data = PrecioEspecialClienteSerializer(obj).data
        if alerta_ganancia:
            data["alerta_precio_bajo_minimo"] = alerta_ganancia
        return Response(
            data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class PrecioEspecialClienteDetailView(APIView):
    permission_classes = [IsAuthenticated, IsGerenciaOnly]

    def patch(self, request, pk):
        obj = get_object_or_404(
            PrecioEspecialCliente.objects.select_related("cliente", "producto", "actualizado_por"),
            pk=pk,
        )
        antes = {
            "precio_especial": f"{obj.precio_especial:.2f}",
            "activo": obj.activo,
            "autorizado_bajo_minimo": obj.autorizado_bajo_minimo,
        }
        if "precio_especial" in request.data:
            autorizar = bool(request.data.get("autorizar_bajo_minimo", obj.autorizado_bajo_minimo))
            motivo = request.data.get("motivo_autorizacion", obj.motivo_autorizacion)
            precio, bajo_min_auth, motivo_limpio = _validar_precio_especial(
                obj.producto,
                request.data.get("precio_especial"),
                autorizar_bajo_minimo=autorizar,
                motivo=motivo,
            )
            obj.precio_especial = precio
            obj.autorizado_bajo_minimo = bajo_min_auth
            obj.motivo_autorizacion = motivo_limpio if bajo_min_auth else ""
        if "activo" in request.data:
            obj.activo = bool(request.data.get("activo"))
        obj.actualizado_por = request.user
        obj.save()

        ref = f"{obj.cliente.codigo or obj.cliente_id}-{obj.producto.codigo or obj.producto_id}"
        registrar_trazabilidad(
            usuario=request.user,
            modulo="productos",
            accion="precio_especial_cliente_editado",
            referencia=ref,
            detalle=(
                f"Precio especial de {obj.producto.nombre} para {obj.cliente.nombre} actualizado a "
                f"L {obj.precio_especial:.2f} ({'Activo' if obj.activo else 'Inactivo'})."
            ),
            datos_anteriores=antes,
            datos_nuevos={
                "precio_especial": f"{obj.precio_especial:.2f}",
                "activo": obj.activo,
                "autorizado_bajo_minimo": obj.autorizado_bajo_minimo,
                "motivo_autorizacion": obj.motivo_autorizacion,
            },
        )
        registrar_auditoria(
            usuario=request.user,
            modulo="PRODUCTOS",
            accion="PRECIO_ESPECIAL_EDITADO",
            detalle=f"Precio especial de {obj.producto.nombre} para {obj.cliente.nombre}: L {obj.precio_especial:.2f} ({'Activo' if obj.activo else 'Inactivo'}).",
            referencia=ref,
            monto=obj.precio_especial,
            origen="WEB",
        )
        alerta_ganancia = _evaluar_alerta_precio_bajo_minimo(
            obj.producto,
            request.user,
            origen_pantalla=f"precio especial ({obj.cliente.nombre})",
            precio_evaluado=obj.precio_especial,
        )
        data = PrecioEspecialClienteSerializer(obj).data
        if alerta_ganancia:
            data["alerta_precio_bajo_minimo"] = alerta_ganancia
        return Response(data)

    def delete(self, request, pk):
        obj = get_object_or_404(PrecioEspecialCliente.objects.select_related("cliente", "producto"), pk=pk)
        ref = f"{obj.cliente.codigo or obj.cliente_id}-{obj.producto.codigo or obj.producto_id}"
        detalle = f"Precio especial de {obj.producto.nombre} para {obj.cliente.nombre} (L {obj.precio_especial:.2f}) eliminado."
        monto = obj.precio_especial
        obj.delete()
        registrar_trazabilidad(
            usuario=request.user,
            modulo="productos",
            accion="precio_especial_cliente_eliminado",
            referencia=ref,
            detalle=detalle,
            datos_anteriores={"precio_especial": f"{monto:.2f}"},
            datos_nuevos={"eliminado": True},
        )
        registrar_auditoria(
            usuario=request.user,
            modulo="PRODUCTOS",
            accion="PRECIO_ESPECIAL_ELIMINADO",
            detalle=detalle,
            referencia=ref,
            monto=monto,
            origen="WEB",
        )
        return Response(status=status.HTTP_204_NO_CONTENT)


class ResolverCodigoView(APIView):
    permission_classes = [IsAuthenticated, require_access("productos.ver")]

    def get(self, request):
        codigo = (request.query_params.get("codigo") or "").strip()
        if not codigo:
            return Response({"encontrado": False, "codigo": ""})

        ctx = {"request": request, "niveles_precio": ensure_niveles_precio()}

        cb = (
            ProductoCodigoBarra.objects.select_related(
                "producto__categoria",
                "producto__categoria_sugerida",
                "producto__bodega_asignada",
            )
            .prefetch_related(
                "producto__precios__cliente",
                "producto__codigos_barra",
                "producto__reglas_peso_variable",
            )
            .filter(codigo__iexact=codigo, activo=True, producto__activo=True)
            .first()
        )
        if cb is not None:
            return Response(
                {
                    "encontrado": True,
                    "tipo_match": "exacto",
                    "codigo": cb.codigo,
                    "producto": ProductoSerializer(cb.producto, context=ctx).data,
                    "tipo_empaque": cb.tipo_empaque,
                    "factor_conversion": f"{cb.factor_conversion:.3f}",
                    "peso_detectado": None,
                }
            )

        prod = productos_queryset().filter(activo=True, codigo_barra__iexact=codigo).first()
        if prod is None:
            prod = productos_queryset().filter(activo=True, codigo__iexact=codigo).first()
        if prod is not None:
            return Response(
                {
                    "encontrado": True,
                    "tipo_match": "exacto",
                    "codigo": codigo,
                    "producto": ProductoSerializer(prod, context=ctx).data,
                    "tipo_empaque": "unidad",
                    "factor_conversion": "1.000",
                    "peso_detectado": None,
                }
            )

        reglas = list(
            ReglaCodigoPesoVariable.objects.filter(activo=True, producto__activo=True)
            .select_related(
                "producto__categoria",
                "producto__categoria_sugerida",
                "producto__bodega_asignada",
            )
            .prefetch_related(
                "producto__precios__cliente",
                "producto__codigos_barra",
                "producto__reglas_peso_variable",
            )
        )
        reglas.sort(key=lambda r: (-len(r.prefijo), r.id))
        for regla in reglas:
            if not codigo.startswith(regla.prefijo):
                continue
            if regla.longitud_total is not None and len(codigo) != regla.longitud_total:
                continue
            fin = regla.peso_inicio + regla.peso_longitud
            if len(codigo) < fin:
                continue
            raw_peso = codigo[regla.peso_inicio : fin]
            if not raw_peso.isdigit():
                continue
            divisor = Decimal(10) ** regla.peso_decimales
            peso = (Decimal(raw_peso) / divisor).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
            return Response(
                {
                    "encontrado": True,
                    "tipo_match": "peso_variable",
                    "codigo": codigo,
                    "producto": ProductoSerializer(regla.producto, context=ctx).data,
                    "tipo_empaque": "caja",
                    "factor_conversion": "1.000",
                    "peso_detectado": f"{peso:.3f}",
                    "regla_nombre": regla.nombre,
                }
            )

        return Response({"encontrado": False, "codigo": codigo})


class ProductoCodigoBarraListCreateView(APIView):
    def get_permissions(self):
        if self.request.method == "GET":
            permission = require_access("productos.ver")
        else:
            permission = require_access("productos.gestionar", "operate")
        return [IsAuthenticated(), permission()]

    def get(self, request, producto_id):
        producto = get_object_or_404(Producto, pk=producto_id)
        items = producto.codigos_barra.all()
        return Response(ProductoCodigoBarraSerializer(items, many=True).data)

    def post(self, request, producto_id):
        producto = get_object_or_404(Producto, pk=producto_id)
        serializer = ProductoCodigoBarraWriteSerializer(
            data=request.data,
            context={"producto_id": producto.id},
        )
        serializer.is_valid(raise_exception=True)
        obj = serializer.save(producto=producto)
        return Response(ProductoCodigoBarraSerializer(obj).data, status=status.HTTP_201_CREATED)


class ProductoCodigoBarraDetailView(APIView):
    permission_classes = [IsAuthenticated, require_access("productos.gestionar", "operate")]

    def patch(self, request, producto_id, pk):
        obj = get_object_or_404(ProductoCodigoBarra, pk=pk, producto_id=producto_id)
        serializer = ProductoCodigoBarraWriteSerializer(
            obj,
            data=request.data,
            partial=True,
            context={"producto_id": producto_id},
        )
        serializer.is_valid(raise_exception=True)
        obj = serializer.save()
        return Response(ProductoCodigoBarraSerializer(obj).data)

    def delete(self, request, producto_id, pk):
        obj = get_object_or_404(ProductoCodigoBarra, pk=pk, producto_id=producto_id)
        obj.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class ReglaCodigoPesoVariableListCreateView(APIView):
    def get_permissions(self):
        if self.request.method == "GET":
            permission = require_access("productos.ver")
        else:
            permission = require_access("productos.gestionar", "operate")
        return [IsAuthenticated(), permission()]

    def get(self, request, producto_id):
        producto = get_object_or_404(Producto, pk=producto_id)
        items = producto.reglas_peso_variable.all()
        return Response(ReglaCodigoPesoVariableSerializer(items, many=True).data)

    def post(self, request, producto_id):
        producto = get_object_or_404(Producto, pk=producto_id)
        serializer = ReglaCodigoPesoVariableWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        obj = serializer.save(producto=producto)
        return Response(ReglaCodigoPesoVariableSerializer(obj).data, status=status.HTTP_201_CREATED)


class ReglaCodigoPesoVariableDetailView(APIView):
    permission_classes = [IsAuthenticated, require_access("productos.gestionar", "operate")]

    def patch(self, request, producto_id, pk):
        obj = get_object_or_404(ReglaCodigoPesoVariable, pk=pk, producto_id=producto_id)
        serializer = ReglaCodigoPesoVariableWriteSerializer(obj, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        obj = serializer.save()
        return Response(ReglaCodigoPesoVariableSerializer(obj).data)

    def delete(self, request, producto_id, pk):
        obj = get_object_or_404(ReglaCodigoPesoVariable, pk=pk, producto_id=producto_id)
        obj.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
