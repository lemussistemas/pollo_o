from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from rest_framework import generics, status
from rest_framework.pagination import PageNumberPagination
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.audit import registrar_auditoria
from accounts.permissions import require_access
from clientes.models import Cliente
from libros.accounting import registrar_trazabilidad

from .catalog_import import analizar_catalogo, importar_catalogo
from .models import Categoria, NivelPrecio, PrecioCliente, Producto, UnidadMedida
from .serializers import (
    CategoriaSerializer,
    CategoriaWriteSerializer,
    PrecioWriteSerializer,
    ProductoSerializer,
    ProductoWriteSerializer,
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
    return Producto.objects.select_related("categoria", "categoria_sugerida").prefetch_related("precios__cliente")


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
        payload = {
            "unidades": [
                {"code": code, "sigla": "LB" if code == UnidadMedida.LIBRA else "UN", "name": label}
                for code, label in UnidadMedida.choices
            ],
            "categorias": CategoriaSerializer(categorias_queryset(), many=True).data,
            "niveles_precio": [_serialize_nivel(n) for n in ensure_niveles_precio()],
            "resumen": {
                "total": Producto.objects.count(),
                "confirmados": Producto.objects.filter(categoria_confirmada=True, categoria__isnull=False).count(),
                "pendientes_categoria": Producto.objects.filter(categoria_confirmada=False).count(),
                "en_revision": Producto.objects.filter(requiere_revision=True).count(),
                "sin_codigo": Producto.objects.filter(codigo="").count(),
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
                | Q(categoria__nombre__icontains=query)
                | Q(categoria_sugerida__nombre__icontains=query)
            )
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

    def create(self, request, *args, **kwargs):
        write = ProductoWriteSerializer(data=request.data)
        write.is_valid(raise_exception=True)
        product = write.save()
        product = productos_queryset().get(pk=product.pk)
        return Response(ProductoSerializer(product, context={"request": request}).data, status=status.HTTP_201_CREATED)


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

        campos_financieros = {"precio_base", "costo_ultimo", "costo_promedio", "tipo_impuesto"}
        if any(c in request.data for c in campos_financieros):
            if not (
                request.user.has_access("usuarios.gestionar", "full")
                or request.user.has_access("contabilidad.libros", "full")
            ):
                raise PermissionDenied("Solo Gerencia o Contabilidad pueden modificar precios, costos o impuestos de productos.")
        product = self.get_object()
        precio_anterior = product.precio_base
        impuesto_anterior = product.tipo_impuesto
        write = ProductoWriteSerializer(product, data=request.data, partial=True)
        write.is_valid(raise_exception=True)
        write.save()
        product = productos_queryset().get(pk=product.pk)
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
        return Response(ProductoSerializer(product, context={"request": request}).data)


class PrecioListCreateView(APIView):
    permission_classes = [IsAuthenticated, require_access("productos.precios", "full")]

    def post(self, request, producto_id):
        product = get_object_or_404(Producto, pk=producto_id)
        write = PrecioWriteSerializer(data=request.data)
        write.is_valid(raise_exception=True)
        cliente = write.validated_data["cliente"]
        nuevo_precio = write.validated_data["precio"]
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
        return Response(ProductoSerializer(product, context={"request": request}).data)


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
