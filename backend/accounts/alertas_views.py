from django.db.models import Case, Count, IntegerField, Q, When
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .alertas_service import evaluar_alertas_sistema
from .audit import registrar_auditoria
from .models import AlertaSistema, CategoriaAlerta, RoleCode, SeveridadAlerta


def _puede_ver_alertas_abastecimiento(user) -> bool:
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    role_code = getattr(getattr(user, "role", None), "code", "")
    if role_code in (RoleCode.ADMIN, RoleCode.GERENCIA, RoleCode.INVENTARIO, RoleCode.CHEQUEO):
        return True
    return user.has_access("inventario.ingreso")


def _filtrar_alertas_por_usuario(qs, user):
    if _puede_ver_alertas_abastecimiento(user):
        return qs
    return qs.exclude(clave_unica__startswith="stock_min:")


def _resumen_alertas(user=None) -> dict:
    activas = _filtrar_alertas_por_usuario(AlertaSistema.objects.filter(resuelta=False), user)
    agg = activas.aggregate(
        total_activas=Count("id"),
        no_leidas=Count("id", filter=Q(leida=False)),
        criticas=Count("id", filter=Q(severidad=SeveridadAlerta.CRITICA)),
        advertencias=Count("id", filter=Q(severidad=SeveridadAlerta.ADVERTENCIA)),
        info=Count("id", filter=Q(severidad=SeveridadAlerta.INFO)),
    )
    por_cat = {
        row["categoria"]: row["total"]
        for row in activas.values("categoria").annotate(total=Count("id"))
    }
    return {
        "total_activas": agg["total_activas"] or 0,
        "no_leidas": agg["no_leidas"] or 0,
        "criticas": agg["criticas"] or 0,
        "advertencias": agg["advertencias"] or 0,
        "info": agg["info"] or 0,
        "por_categoria": por_cat,
    }


def _serializar_alerta(alerta: AlertaSistema) -> dict:
    return {
        "id": alerta.id,
        "clave_unica": alerta.clave_unica,
        "categoria": alerta.categoria,
        "categoria_label": alerta.get_categoria_display(),
        "severidad": alerta.severidad,
        "severidad_label": alerta.get_severidad_display(),
        "titulo": alerta.titulo,
        "mensaje": alerta.mensaje,
        "referencia_tipo": alerta.referencia_tipo,
        "referencia_id": alerta.referencia_id,
        "enlace": alerta.enlace,
        "leida": alerta.leida,
        "leida_en": alerta.leida_en.isoformat() if alerta.leida_en else None,
        "resuelta": alerta.resuelta,
        "resuelta_en": alerta.resuelta_en.isoformat() if alerta.resuelta_en else None,
        "nota_resolucion": alerta.nota_resolucion,
        "metadata": alerta.metadata or {},
        "creada_en": alerta.creada_en.isoformat(),
        "actualizada_en": alerta.actualizada_en.isoformat(),
    }


class CentroAlertasView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        params = request.query_params
        if params.get("evaluar") == "1":
            evaluar_alertas_sistema()

        if params.get("solo_conteo") == "1":
            resumen = _resumen_alertas(request.user)
            resumen.pop("por_categoria", None)
            return Response(resumen)

        qs = _filtrar_alertas_por_usuario(AlertaSistema.objects.all(), request.user)
        estado = (params.get("estado") or "activas").strip().lower()
        if estado == "activas":
            qs = qs.filter(resuelta=False)
        elif estado == "resueltas":
            qs = qs.filter(resuelta=True)

        categoria = (params.get("categoria") or "").strip().lower()
        if categoria and categoria in set(CategoriaAlerta.values):
            qs = qs.filter(categoria=categoria)

        severidad = (params.get("severidad") or "").strip().lower()
        if severidad and severidad in set(SeveridadAlerta.values):
            qs = qs.filter(severidad=severidad)

        if params.get("solo_no_leidas") == "1":
            qs = qs.filter(leida=False)

        qs = qs.annotate(
            sev_order=Case(
                When(severidad=SeveridadAlerta.CRITICA, then=0),
                When(severidad=SeveridadAlerta.ADVERTENCIA, then=1),
                default=2,
                output_field=IntegerField(),
            )
        ).order_by("resuelta", "sev_order", "-creada_en", "-id")

        return Response(
            {
                "resumen": _resumen_alertas(request.user),
                "alertas": [_serializar_alerta(a) for a in qs[:200]],
            }
        )


class CentroAlertasEvaluarView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        resultado = evaluar_alertas_sistema()
        return Response({"resultado": resultado, "resumen": _resumen_alertas(request.user)})


class CentroAlertaLeerView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        alerta = get_object_or_404(AlertaSistema, pk=pk)
        if not alerta.leida:
            alerta.leida = True
            alerta.leida_por = request.user
            alerta.leida_en = timezone.now()
            alerta.save(update_fields=["leida", "leida_por", "leida_en", "actualizada_en"])
        return Response({"alerta": _serializar_alerta(alerta), "resumen": _resumen_alertas(request.user)})


class CentroAlertaLeerTodasView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        now = timezone.now()
        updated = _filtrar_alertas_por_usuario(
            AlertaSistema.objects.filter(resuelta=False, leida=False),
            request.user,
        ).update(
            leida=True,
            leida_por=request.user,
            leida_en=now,
        )
        return Response({"marcadas": updated, "resumen": _resumen_alertas(request.user)})


class CentroAlertaResolverView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        role_code = getattr(getattr(request.user, "role", None), "code", "")
        if role_code == RoleCode.CHEQUEO and not request.user.is_superuser:
            raise PermissionDenied("El rol de Chequeo y Control es de solo lectura.")

        alerta = get_object_or_404(AlertaSistema, pk=pk)
        nota = str(request.data.get("nota") or "").strip()[:255]
        now = timezone.now()
        alerta.resuelta = True
        alerta.resuelta_por = request.user
        alerta.resuelta_en = now
        if nota:
            alerta.nota_resolucion = nota
        if not alerta.leida:
            alerta.leida = True
            alerta.leida_por = request.user
            alerta.leida_en = now
        alerta.save()

        # Sincronizar resolución con modelos origen si aplica
        if alerta.referencia_tipo == "AlertaStockMinimo" and alerta.referencia_id:
            from bodega.models import AlertaStockMinimo

            AlertaStockMinimo.objects.filter(pk=alerta.referencia_id, resuelta=False).update(
                resuelta=True,
                resuelta_en=now,
            )
        elif alerta.referencia_tipo == "AlertaStockOffline" and alerta.referencia_id:
            from bodega.models import AlertaStockOffline

            AlertaStockOffline.objects.filter(pk=alerta.referencia_id, resuelta=False).update(resuelta=True)

        registrar_auditoria(
            usuario=request.user,
            modulo="ALERTAS",
            accion="ALERTA_RESUELTA",
            detalle=f"Alerta '{alerta.titulo}' marcada como resuelta. {nota}".strip(),
            referencia=alerta.clave_unica[:120],
            origen="WEB",
        )
        return Response(
            {"alerta": _serializar_alerta(alerta), "resumen": _resumen_alertas(request.user)},
            status=status.HTTP_200_OK,
        )
