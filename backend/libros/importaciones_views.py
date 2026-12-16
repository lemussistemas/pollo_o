from django.http import HttpResponse
from rest_framework import status
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsGerenciaOnly
from config.file_validation import SPREADSHEET_EXTENSIONS, validate_uploaded_file

from .cargas_masivas import (
    TIPOS_IMPORTACION,
    ejecutar_importacion_excel,
    generar_plantilla_xlsx,
    validar_archivo_excel,
)
from .models import HistorialImportacion, ModoDuplicadosImportacion


class ImportacionPlantillaView(APIView):
    permission_classes = [IsGerenciaOnly]

    def get(self, request, tipo):
        if tipo not in TIPOS_IMPORTACION:
            return Response(
                {"detail": f"Tipo de plantilla inválido: {tipo}."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        contenido = generar_plantilla_xlsx(tipo)
        response = HttpResponse(
            contenido,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = f'attachment; filename="plantilla_{tipo}.xlsx"'
        return response


class ImportacionValidarView(APIView):
    permission_classes = [IsGerenciaOnly]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        tipo = (request.data.get("tipo") or "").strip().lower()
        archivo = request.FILES.get("archivo")
        modo = (request.data.get("modo_duplicados") or ModoDuplicadosImportacion.OMITIR).strip().lower()

        if tipo not in TIPOS_IMPORTACION:
            return Response(
                {"detail": "Debe seleccionar un tipo de importación válido."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not archivo:
            return Response(
                {"detail": "Debe adjuntar un archivo Excel (.xlsx)."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        validate_uploaded_file(
            archivo,
            allowed_extensions=SPREADSHEET_EXTENSIONS,
            field_name="archivo",
        )

        try:
            resultado = validar_archivo_excel(tipo, archivo, modo_duplicados=modo)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(resultado, status=status.HTTP_200_OK)


class ImportacionEjecutarView(APIView):
    permission_classes = [IsGerenciaOnly]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        tipo = (request.data.get("tipo") or "").strip().lower()
        archivo = request.FILES.get("archivo")
        modo = (request.data.get("modo_duplicados") or ModoDuplicadosImportacion.OMITIR).strip().lower()

        if tipo not in TIPOS_IMPORTACION:
            return Response(
                {"detail": "Debe seleccionar un tipo de importación válido."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not archivo:
            return Response(
                {"detail": "Debe adjuntar un archivo Excel (.xlsx)."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        validate_uploaded_file(
            archivo,
            allowed_extensions=SPREADSHEET_EXTENSIONS,
            field_name="archivo",
        )

        try:
            resultado = ejecutar_importacion_excel(
                tipo,
                archivo,
                usuario=request.user,
                modo_duplicados=modo,
            )
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(resultado, status=status.HTTP_200_OK)


class ImportacionHistorialView(APIView):
    permission_classes = [IsGerenciaOnly]

    def get(self, request):
        registros = HistorialImportacion.objects.select_related("usuario").order_by("-fecha", "-id")[:50]
        data = [
            {
                "id": reg.id,
                "usuario_nombre": (
                    (reg.usuario.get_full_name() or reg.usuario.username)
                    if reg.usuario
                    else "Sistema"
                ),
                "tipo": reg.tipo,
                "tipo_label": reg.get_tipo_display(),
                "archivo": reg.archivo,
                "modo_duplicados": reg.modo_duplicados,
                "total_filas": reg.total_filas,
                "insertados": reg.insertados,
                "actualizados": reg.actualizados,
                "omitidos": reg.omitidos,
                "errores": reg.errores,
                "fecha": reg.fecha.isoformat(),
            }
            for reg in registros
        ]
        return Response(data, status=status.HTTP_200_OK)
