export type HelpArea = "bodega" | "caja" | "rutas" | "contabilidad" | "gerencia"

export interface HelpStep {
  number: number
  title: string
  description: string
  owner: string
  goldenRule?: string
  route?: string
  routeLabel?: string
}

export interface HelpFlow {
  id: string
  area: HelpArea
  areaLabel: string
  title: string
  subtitle: string
  screenKeys: Array<"facturas" | "bodega" | "compras" | "despacho" | "caja">
  steps: HelpStep[]
}

export const HELP_FLOWS: HelpFlow[] = [
  // BODEGA
  {
    id: "bodega-recepcion-compras",
    area: "bodega",
    areaLabel: "Bodega",
    title: "Recepción y comprobación física de compras",
    subtitle: "Cómo recibir mercadería del proveedor y confirmar que entró completa a bodega.",
    screenKeys: ["compras", "bodega"],
    steps: [
      {
        number: 1,
        title: "Registrar la factura de compra",
        description: "Se ingresa la compra con proveedor, productos, cantidades e impuesto. Queda pendiente de revisión en bodega.",
        owner: "Compras / Gerencia",
        route: "/compras",
        routeLabel: "Ir a Compras y CxP",
      },
      {
        number: 2,
        title: "Contar y pesar el producto físico",
        description: "Al llegar el camión del proveedor, revisa cajas, libras o unidades reales antes de firmar.",
        owner: "Bodega",
        goldenRule: "Nunca confirmes la entrada sin contar físicamente el producto.",
        route: "/bodega",
        routeLabel: "Ir a Bodega",
      },
      {
        number: 3,
        title: "Confirmar entrada en Bodega",
        description: "En la pantalla de Bodega, abre la compra pendiente y confirma las cantidades recibidas.",
        owner: "Bodega",
        goldenRule: "Al confirmar, el inventario sube de inmediato y se actualiza el costo promedio.",
        route: "/bodega",
        routeLabel: "Ir a Bodega",
      },
    ],
  },
  {
    id: "bodega-despacho",
    area: "bodega",
    areaLabel: "Bodega",
    title: "Despacho a camiones y puntos de venta",
    subtitle: "Preparación de carga y entrega controlada hacia rutas o sucursales.",
    screenKeys: ["despacho", "bodega"],
    steps: [
      {
        number: 1,
        title: "Revisar solicitud aprobada",
        description: "Verifica que la carga del camión o traslado tenga visto bueno de Gerencia.",
        owner: "Bodega",
        route: "/despacho",
        routeLabel: "Ir a Despacho",
      },
      {
        number: 2,
        title: "Alistar y verificar cantidades",
        description: "Saca de bodega exactamente las cajas o libras indicadas y haz el chequeo físico de salida.",
        owner: "Bodega",
        goldenRule: "Si falta producto, ajusta la cantidad antes de dar salida; nunca despaches de más sin registro.",
        route: "/despacho",
        routeLabel: "Ir a Despacho",
      },
      {
        number: 3,
        title: "Autorizar salida del camión",
        description: "Confirma la salida para que el inventario pase de Bodega al camión o punto destino.",
        owner: "Bodega",
        route: "/despacho",
        routeLabel: "Ir a Despacho",
      },
    ],
  },
  {
    id: "bodega-regreso-mermas",
    area: "bodega",
    areaLabel: "Bodega",
    title: "Chequeo de regreso y mermas",
    subtitle: "Revisión de producto sobrante o dañado cuando regresa el camión.",
    screenKeys: ["bodega", "despacho"],
    steps: [
      {
        number: 1,
        title: "Recibir el camión en el portón",
        description: "Cuenta el producto bueno que sobró y separa aparte cualquier producto dañado o vencido.",
        owner: "Bodega",
        route: "/regreso",
        routeLabel: "Ir a Regreso",
      },
      {
        number: 2,
        title: "Registrar sobrante y merma",
        description: "Anota lo que vuelve sano a bodega y reporta la merma con su motivo claro.",
        owner: "Bodega",
        goldenRule: "Toda merma debe quedar pesada y registrada el mismo día para no descuadrar el inventario.",
        route: "/regreso",
        routeLabel: "Ir a Regreso",
      },
    ],
  },

  // CAJA / PUNTO DE VENTA
  {
    id: "caja-apertura-billetaje",
    area: "caja",
    areaLabel: "Caja / Ventas",
    title: "Apertura de turno y billetaje",
    subtitle: "Cómo abrir la caja al iniciar el día contando cada denominación de billetes.",
    screenKeys: ["caja"],
    steps: [
      {
        number: 1,
        title: "Contar el efectivo inicial",
        description: "Cuenta billetes y monedas del fondo de caja antes de atender al primer cliente.",
        owner: "Caja / Facturación",
        route: "/caja",
        routeLabel: "Ir a Caja y CxC",
      },
      {
        number: 2,
        title: "Ingresar el desglose de billetes",
        description: "En Caja, abre el turno anotando cuántos billetes hay de L 500, L 200, L 100, etc.",
        owner: "Caja / Facturación",
        goldenRule: "No emitas ninguna factura sin haber abierto primero tu turno de caja.",
        route: "/caja",
        routeLabel: "Ir a Caja y CxC",
      },
    ],
  },
  {
    id: "caja-emision-factura",
    area: "caja",
    areaLabel: "Caja / Ventas",
    title: "Emisión de factura paso a paso y cobro",
    subtitle: "Cobro en mostrador con efectivo, vuelto exacto o voucher bancario.",
    screenKeys: ["facturas", "caja"],
    steps: [
      {
        number: 1,
        title: "Elegir cliente y productos",
        description: "Selecciona el cliente (o Consumidor Final) y agrega los productos con su cantidad correcta.",
        owner: "Caja / Facturación",
        route: "/facturas",
        routeLabel: "Ir a Facturas",
      },
      {
        number: 2,
        title: "Confirmar forma de pago",
        description: "Elige Contado (efectivo, transferencia o tarjeta con número de voucher) o Crédito autorizado.",
        owner: "Caja / Facturación",
        goldenRule: "En pagos con tarjeta o transferencia, escribe siempre el número de voucher o referencia.",
        route: "/facturas",
        routeLabel: "Ir a Facturas",
      },
      {
        number: 3,
        title: "Cobrar, dar vuelto e imprimir",
        description: "Ingresa el efectivo recibido, verifica el vuelto en pantalla y entrega la factura al cliente.",
        owner: "Caja / Facturación",
        route: "/facturas",
        routeLabel: "Ir a Facturas",
      },
    ],
  },
  {
    id: "caja-reabastecimiento-cierre",
    area: "caja",
    areaLabel: "Caja / Ventas",
    title: "Solicitud de producto a Gerencia y cierre de caja",
    subtitle: "Pedir mercadería para el punto de venta y cuadrar el efectivo al final del turno.",
    screenKeys: ["caja", "facturas"],
    steps: [
      {
        number: 1,
        title: "Pedir reabastecimiento si falta producto",
        description: "Si el punto se queda sin inventario, envía solicitud de traslado para que Gerencia la apruebe.",
        owner: "Caja / Facturación",
        route: "/bodega",
        routeLabel: "Ir a Bodega",
      },
      {
        number: 2,
        title: "Contar efectivo y vouchers al cierre",
        description: "Al terminar el turno, cuenta los billetes en gaveta y suma los vouchers del POS bancario.",
        owner: "Caja / Facturación",
        goldenRule: "El efectivo contado más los vouchers debe coincidir con las ventas del turno.",
        route: "/caja",
        routeLabel: "Ir a Caja y CxC",
      },
    ],
  },

  // RUTAS / VENDEDOR
  {
    id: "rutas-carga",
    area: "rutas",
    areaLabel: "Rutas",
    title: "Solicitud y verificación de carga",
    subtitle: "Cómo pedir la mercadería del camión y revisarla antes de salir.",
    screenKeys: ["despacho"],
    steps: [
      {
        number: 1,
        title: "Enviar solicitud de carga",
        description: "Indica el vehículo y los productos que necesitas llevar para tu ruta del día.",
        owner: "Vendedor / Ruta",
        route: "/carga",
        routeLabel: "Ir a Carga",
      },
      {
        number: 2,
        title: "Esperar aprobación y chequeo de Bodega",
        description: "Gerencia aprueba la carga y Bodega verifica físicamente cada caja al subirla al camión.",
        owner: "Gerencia / Bodega",
        goldenRule: "Cuenta tu carga junto con Bodega antes de arrancar; después eres responsable del producto.",
        route: "/despacho",
        routeLabel: "Ir a Despacho",
      },
    ],
  },
  {
    id: "rutas-venta-cobro",
    area: "rutas",
    areaLabel: "Rutas",
    title: "Venta y cobro en ruta",
    subtitle: "Facturación a clientes durante el recorrido.",
    screenKeys: ["facturas"],
    steps: [
      {
        number: 1,
        title: "Seleccionar cliente de la ruta",
        description: "Busca el cliente en tu lista, verifica su saldo y agrega los productos entregados.",
        owner: "Vendedor / Ruta",
        route: "/ruta",
        routeLabel: "Ir a En ruta",
      },
      {
        number: 2,
        title: "Registrar cobro o crédito",
        description: "Anota si pagó en efectivo, transferencia o si queda al crédito según su límite autorizado.",
        owner: "Vendedor / Ruta",
        goldenRule: "No entregues crédito a clientes bloqueados o con saldo vencido sin permiso de Gerencia.",
        route: "/ruta",
        routeLabel: "Ir a En ruta",
      },
    ],
  },
  {
    id: "rutas-liquidacion",
    area: "rutas",
    areaLabel: "Rutas",
    title: "Liquidación física y monetaria al regresar",
    subtitle: "Entrega de producto sobrante y dinero recaudado al finalizar la jornada.",
    screenKeys: ["caja", "despacho"],
    steps: [
      {
        number: 1,
        title: "Entregar producto sobrante a Bodega",
        description: "Bodega cuenta lo que regresó en el camión y registra cualquier merma.",
        owner: "Vendedor / Bodega",
        route: "/regreso",
        routeLabel: "Ir a Regreso",
      },
      {
        number: 2,
        title: "Entregar efectivo y comprobantes",
        description: "Cuadra el dinero cobrado contra tus facturas emitidas para cerrar la ruta.",
        owner: "Vendedor / Caja",
        goldenRule: "Toda ruta debe quedar liquidada el mismo día para liberar el camión para mañana.",
        route: "/caja",
        routeLabel: "Ir a Caja y CxC",
      },
    ],
  },

  // CONTABILIDAD
  {
    id: "conta-kardex",
    area: "contabilidad",
    areaLabel: "Contabilidad",
    title: "Revisión de Kárdex valorizado",
    subtitle: "Control de entradas, salidas y costo promedio ponderado por producto.",
    screenKeys: ["bodega", "compras"],
    steps: [
      {
        number: 1,
        title: "Verificar entradas por compras",
        description: "Confirma que las compras comprobadas en Bodega hayan actualizado el costo promedio.",
        owner: "Contabilidad",
        route: "/libros",
        routeLabel: "Ir a Libros",
      },
      {
        number: 2,
        title: "Revisar traslados y salidas",
        description: "Valida que los traslados entre bodega y puntos mantengan el mismo costo unitario.",
        owner: "Contabilidad",
        goldenRule: "El saldo físico del Kárdex debe coincidir con el conteo real de Bodega.",
        route: "/libros",
        routeLabel: "Ir a Libros",
      },
    ],
  },
  {
    id: "conta-libros-sar",
    area: "contabilidad",
    areaLabel: "Contabilidad",
    title: "Libros SAR y conciliación de vouchers/bancos",
    subtitle: "Cuadre fiscal de ventas, compras con ISV y depósitos bancarios.",
    screenKeys: ["facturas", "caja", "compras"],
    steps: [
      {
        number: 1,
        title: "Revisar Libro de Ventas y Compras",
        description: "Verifica correlativos CAI, montos gravados, exentos e ISV del 15%.",
        owner: "Contabilidad",
        route: "/libros",
        routeLabel: "Ir a Libros",
      },
      {
        number: 2,
        title: "Conciliar vouchers y transferencias",
        description: "Cruza los vouchers registrados en Caja contra el estado de cuenta del banco.",
        owner: "Contabilidad",
        goldenRule: "Cualquier diferencia en voucher debe aclararse antes del cierre mensual.",
        route: "/cierre-dia",
        routeLabel: "Ir a Cierre del Día",
      },
    ],
  },
  {
    id: "conta-partidas-cierre",
    area: "contabilidad",
    areaLabel: "Contabilidad",
    title: "Partidas manuales, compensaciones y cierre de mes",
    subtitle: "Registro de ajustes contables, anulaciones y cierre del período.",
    screenKeys: ["facturas"],
    steps: [
      {
        number: 1,
        title: "Verificar partidas cuadradas",
        description: "Asegura que toda partida manual o automática tenga Debe igual a Haber.",
        owner: "Contabilidad",
        route: "/libros",
        routeLabel: "Ir a Libros",
      },
      {
        number: 2,
        title: "Emitir nota de compensación si aplica",
        description: "Ante una anulación o devolución, valida que se haya revertido inventario y asiento.",
        owner: "Contabilidad",
        goldenRule: "Nunca borres un documento fiscal; usa siempre anulación o nota de compensación.",
        route: "/facturas",
        routeLabel: "Ir a Facturas",
      },
    ],
  },

  // GERENCIA
  {
    id: "gerencia-control",
    area: "gerencia",
    areaLabel: "Control Gerencial",
    title: "Aprobaciones y supervisión diaria",
    subtitle: "Control rápido de solicitudes, flota, créditos y resumen financiero.",
    screenKeys: ["despacho", "caja", "compras"],
    steps: [
      {
        number: 1,
        title: "Aprobar cargas y traslados",
        description: "Revisa solicitudes de camiones y puntos de venta para autorizar su despacho.",
        owner: "Gerencia",
        route: "/despacho",
        routeLabel: "Ir a Despacho",
      },
      {
        number: 2,
        title: "Supervisar cierre del día",
        description: "Consulta ventas, efectivo en caja, cuentas por cobrar y estado de la flota.",
        owner: "Gerencia",
        goldenRule: "Revisa diariamente el resumen del día para detectar mermas o diferencias a tiempo.",
        route: "/cierre-dia",
        routeLabel: "Ir a Cierre del Día",
      },
    ],
  },
]

export const AREA_LABELS: Record<HelpArea, string> = {
  bodega: "Bodega",
  caja: "Caja / Ventas",
  rutas: "Rutas",
  contabilidad: "Contabilidad",
  gerencia: "Control Gerencial",
}
