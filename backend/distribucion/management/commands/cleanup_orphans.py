from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from distribucion.models import (
    Carga,
    EstadoCarga,
    EstadoSolicitudCarga,
    SolicitudCarga,
    Vehiculo,
)
from distribucion.workflow import estado_unico_vehiculo


ACTIVE_CARGA_STATES = [
    EstadoCarga.SOLICITADA,
    EstadoCarga.PENDIENTE_APROBACION,
    EstadoCarga.APROBADA,
    EstadoCarga.PENDIENTE_CHEQUEO_SALIDA,
    EstadoCarga.CONFIRMADA,
    EstadoCarga.EN_RUTA,
    EstadoCarga.REGRESO_PENDIENTE_CHEQUEO,
    EstadoCarga.PENDIENTE_AUTORIZACION_CIERRE,
]

ACTIVE_SOLICITUD_STATES = [
    EstadoSolicitudCarga.BORRADOR,
    EstadoSolicitudCarga.PENDIENTE_APROBACION,
    EstadoSolicitudCarga.APROBADA,
    EstadoSolicitudCarga.EN_PREPARACION,
    EstadoSolicitudCarga.PENDIENTE_CHEQUEO_BODEGA,
    EstadoSolicitudCarga.LISTA_PARA_SALIDA,
]


class Command(BaseCommand):
    help = "Limpia registros huérfanos o alertas antiguas que bloquean vehículos y pendientes fantasma."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Solo muestra lo que se limpiaría sin modificar la base de datos.",
        )

    def handle(self, *args, **options):
        dry_run = bool(options.get("dry_run"))
        hoy = timezone.localdate()

        cargas_viejas = Carga.objects.filter(fecha__lt=hoy, estado__in=ACTIVE_CARGA_STATES)
        solicitudes_viejas = SolicitudCarga.objects.filter(fecha_solicitada__lt=hoy, estado__in=ACTIVE_SOLICITUD_STATES)
        vehiculos_motivo_sucio = Vehiculo.objects.filter(en_mantenimiento=False).exclude(motivo_mantenimiento="")

        cargas_count = cargas_viejas.count()
        solicitudes_count = solicitudes_viejas.count()
        motivos_count = vehiculos_motivo_sucio.count()

        if dry_run:
            self.stdout.write(
                self.style.WARNING(
                    f"[DRY-RUN] Cargas antiguas bloqueantes: {cargas_count} | "
                    f"Solicitudes antiguas: {solicitudes_count} | "
                    f"Vehículos con motivo residual: {motivos_count}"
                )
            )
            return

        with transaction.atomic():
            if cargas_count:
                cargas_viejas.update(estado=EstadoCarga.CANCELADA)
            if solicitudes_count:
                solicitudes_viejas.update(estado=EstadoSolicitudCarga.CANCELADA)
            if motivos_count:
                vehiculos_motivo_sucio.update(motivo_mantenimiento="", mantenimiento_desde=None)

        disponibles = 0
        for v in Vehiculo.objects.filter(activo=True):
            if estado_unico_vehiculo(v)["codigo"] == "disponible":
                disponibles += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"Limpieza completada: {cargas_count} cargas antiguas canceladas, "
                f"{solicitudes_count} solicitudes antiguas canceladas, "
                f"{motivos_count} motivos residuales limpiados. "
                f"Vehículos en estado Disponible: {disponibles}/{Vehiculo.objects.filter(activo=True).count()}."
            )
        )
