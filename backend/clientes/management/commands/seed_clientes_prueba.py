import random
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from clientes.models import Cliente, DiaRuta, PuntoVenta, RutaCliente, ZonaCliente

User = get_user_model()

NOMBRES_NEGOCIO = [
    "Pulpería La Esperanza",
    "Mercadito El Centro",
    "Comedor Doña Rosa",
    "Bodega San José",
    "Pollo Asado El Rey",
    "Abarrotería Bendición",
    "Supermercado La Familia",
    "Tienda El Progreso",
    "Asados La Esquina",
    "Mini Súper Victoria",
    "Comedor Las Delicias",
    "Pulpería Santa Lucía",
    "Restaurante El Valle",
    "Tienda Los Pinos",
    "Mercadito La Palma",
    "Pulpería El Buen Precio",
    "Comedor Mi Tierra",
    "Abarrotes Don Carlos",
    "Asadero La Terminal",
    "Pulpería El Mirador",
    "Tienda San Antonio",
    "Mini Mercado Central",
    "Comedor La Roca",
    "Pulpería Nueva Era",
    "Bodega El Ahorro",
    "Restaurante Brisas del Aguán",
    "Pulpería El Carmen",
    "Tienda La Unión",
    "Comedor El Buen Sabor",
    "Abarrotería Los Ángeles",
    "Pulpería Monte Verde",
    "Super Tienda La Económica",
    "Asados Don Pepe",
    "Mercadito San Juan",
    "Pulpería Las Flores",
    "Comedor El Triunfo",
    "Tienda La Bendición",
    "Pulpería El Crucero",
    "Mini Súper El Sol",
    "Abarrotería La Confianza",
    "Comedor Doña Mary",
    "Pulpería El Paraíso",
    "Tienda El Camino",
    "Restaurante La Hacienda",
    "Pulpería San Pedro",
    "Mercadito La Guadalupe",
    "Asados El Fogón",
    "Tienda La Primavera",
    "Pulpería El Esfuerzo",
    "Comedor La Amistad",
]

ZONA_CENTERS = {
    ZonaCliente.VEINTICUATRO_DE_MAYO: (15.4835, -86.5735),
    ZonaCliente.TIERRA_BLANCA: (15.4775, -86.5645),
}


class Command(BaseCommand):
    help = "Crea 50 clientes de prueba con coordenadas GPS realistas alrededor de Olanchito."

    def add_arguments(self, parser):
        parser.add_argument("--cantidad", type=int, default=50, help="Cantidad de clientes de prueba (default: 50)")

    def handle(self, *args, **options):
        cantidad = options["cantidad"]
        punto = PuntoVenta.objects.filter(activo=True).first()
        if punto is None:
            punto = PuntoVenta.objects.create(code="olanchito", name="Olanchito Principal", sort_order=1, activo=True)

        vendedores = list(User.objects.filter(role__code="vendedor", is_active=True).order_by("id"))
        zonas = [ZonaCliente.VEINTICUATRO_DE_MAYO, ZonaCliente.TIERRA_BLANCA]
        rutas = [RutaCliente.OLANCHITO, RutaCliente.VALLE_ARRIBA]
        dias = list(DiaRuta.values)

        rng = random.Random(20261215)
        creados = 0
        actualizados_gps = 0

        for idx in range(cantidad):
            base_nombre = NOMBRES_NEGOCIO[idx % len(NOMBRES_NEGOCIO)]
            sufijo = "" if idx < len(NOMBRES_NEGOCIO) else f" #{idx + 1}"
            nombre = f"{base_nombre}{sufijo}"
            telefono = f"9{800 + idx:03d}-{1000 + idx * 7:04d}"
            zona = zonas[idx % len(zonas)]
            ruta = rutas[idx % len(rutas)]
            dia_ruta = dias[idx % len(dias)]
            vendedor = vendedores[idx % len(vendedores)] if vendedores else None
            categoria_precio = (idx % 5) + 1

            base_lat, base_lon = ZONA_CENTERS[zona]
            lat = Decimal(f"{base_lat + rng.uniform(-0.018, 0.018):.6f}")
            lon = Decimal(f"{base_lon + rng.uniform(-0.022, 0.022):.6f}")

            existente = Cliente.objects.filter(nombre=nombre).first()
            if existente is not None:
                if existente.latitud is None or existente.longitud is None:
                    existente.latitud = lat
                    existente.longitud = lon
                    existente.save(update_fields=["latitud", "longitud", "actualizado_en"])
                    actualizados_gps += 1
                continue

            Cliente.objects.create(
                nombre=nombre,
                telefono=telefono,
                zona=zona,
                ruta=ruta,
                direccion=f"Barrio / Sector {zona.replace('_', ' ').title()}, casa #{idx + 10}",
                punto=punto,
                dia_ruta=dia_ruta,
                vendedor=vendedor,
                latitud=lat,
                longitud=lon,
                categoria_precio=categoria_precio,
                notas="Cliente de prueba con coordenadas GPS",
                activo=True,
            )
            creados += 1

        total_con_gps = Cliente.objects.filter(activo=True, latitud__isnull=False, longitud__isnull=False).count()
        self.stdout.write(
            self.style.SUCCESS(
                f"Seed completado: {creados} cliente(s) creado(s), {actualizados_gps} actualizado(s) con GPS. "
                f"Total clientes activos con GPS: {total_con_gps}."
            )
        )
