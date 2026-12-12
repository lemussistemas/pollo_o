import sqlite3
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone


class Command(BaseCommand):
    help = (
        "Genera un respaldo online íntegro de la base de datos SQLite usando sqlite3.Connection.backup "
        "sin bloquear el sistema en uso, guardándolo con marca de tiempo y conservando los últimos 30 respaldos."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--output-dir",
            dest="output_dir",
            default=None,
            help="Directorio destino para los respaldos (por defecto: backend/backups).",
        )
        parser.add_argument(
            "--keep",
            dest="keep",
            type=int,
            default=30,
            help="Número máximo de respaldos recientes a conservar (por defecto: 30).",
        )

    def handle(self, *args, **options):
        db_cfg = settings.DATABASES.get("default", {})
        engine = db_cfg.get("ENGINE", "")
        if "sqlite3" not in engine:
            raise CommandError(f"backup_db solo soporta SQLite; motor actual: {engine}")

        db_name = db_cfg.get("NAME")
        if not db_name or str(db_name) == ":memory:":
            raise CommandError("No se puede respaldar una base de datos SQLite en memoria.")

        db_path = Path(db_name).resolve()
        if not db_path.exists():
            raise CommandError(f"No se encontró el archivo de base de datos en {db_path}.")

        keep = max(int(options.get("keep") or 30), 1)
        out_dir_opt = options.get("output_dir")
        backup_dir = Path(out_dir_opt).resolve() if out_dir_opt else Path(getattr(settings, "BACKUP_DIR", settings.BASE_DIR / "backups")).resolve()
        backup_dir.mkdir(parents=True, exist_ok=True)

        now = timezone.localtime(timezone.now())
        base_name = f"pollo_o_backup_{now.strftime('%Y%m%d_%H%M%S')}"
        final_path = backup_dir / f"{base_name}.sqlite3"
        if final_path.exists():
            final_path = backup_dir / f"{base_name}_{now.strftime('%f')}.sqlite3"
        tmp_path = backup_dir / f".{final_path.name}.tmp"

        src_conn = None
        dst_conn = None
        try:
            src_conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=30)
            dst_conn = sqlite3.connect(str(tmp_path), timeout=30)
            src_conn.backup(dst_conn, pages=100, sleep=0.01)

            integrity = dst_conn.execute("PRAGMA integrity_check;").fetchone()
            if not integrity or str(integrity[0]).lower() != "ok":
                raise CommandError(f"Fallo en la verificación de integridad del respaldo: {integrity}")
        except Exception as exc:
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass
            if isinstance(exc, CommandError):
                raise
            raise CommandError(f"Error durante el respaldo online de SQLite: {exc}") from exc
        finally:
            if dst_conn is not None:
                dst_conn.close()
            if src_conn is not None:
                src_conn.close()

        tmp_path.replace(final_path)
        size_bytes = final_path.stat().st_size

        # Rotación: conservar únicamente los últimos `keep` respaldos
        backups = sorted(
            backup_dir.glob("pollo_o_backup_*.sqlite3"),
            key=lambda p: (p.stat().st_mtime, p.name),
            reverse=True,
        )
        removed = []
        for stale in backups[keep:]:
            try:
                stale.unlink()
                removed.append(stale.name)
            except OSError:
                pass
        kept_count = min(len(backups), keep)

        # Registro inmutable en bitácora (best-effort para no fallar si la tabla aún no existe)
        try:
            from libros.accounting import registrar_trazabilidad

            registrar_trazabilidad(
                usuario=None,
                modulo="respaldos",
                accion="respaldo_bd",
                referencia=final_path.name,
                detalle=(
                    f"Respaldo online SQLite generado exitosamente ({size_bytes:,} bytes). "
                    f"Conservados: {kept_count}/{keep}, purgados: {len(removed)}."
                ),
                datos_nuevos={
                    "archivo": final_path.name,
                    "directorio": str(backup_dir),
                    "tamano_bytes": size_bytes,
                    "integridad": "ok",
                    "conservados": kept_count,
                    "purgados": len(removed),
                },
            )
        except Exception:
            pass

        self.stdout.write(
            self.style.SUCCESS(
                f"Respaldo completado: {final_path} ({size_bytes:,} bytes, integridad OK). "
                f"Respaldos retenidos: {kept_count}/{keep} (eliminados: {len(removed)})."
            )
        )
