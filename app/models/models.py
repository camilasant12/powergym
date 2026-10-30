import enum
from datetime import datetime, date
from decimal import Decimal

from sqlalchemy import JSON, String, Text, Numeric, Date, DateTime, ForeignKey, Enum
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func

from app.database import Base


class EstadoMembresia(str, enum.Enum):
    ACTIVA = "ACTIVA"
    VENCIDA = "VENCIDA"
    CANCELADA = "CANCELADA"

class TipoMembresiaEnum(str, enum.Enum):
    MENSUALIDAD = "MENSUALIDAD"
    QUINCENA = "QUINCENA"
    SEMANA = "SEMANA"


class TipoProductoServicio(str, enum.Enum):
    PRODUCTO = "PRODUCTO"
    SERVICIO = "SERVICIO"


class MetodoPago(str, enum.Enum):
    EFECTIVO = "EFECTIVO"
    NEQUI = "NEQUI"
    QR = "QR"
    TRANSFERENCIA = "TRANSFERENCIA"
    DAVIPLATA = "DAVIPLATA"


class EstadoPago(str, enum.Enum):
    CONFIRMADO = "CONFIRMADO"
    PENDIENTE_ACLARACION = "PENDIENTE_ACLARACION"
    RECHAZADO = "RECHAZADO"
    ANULADO = "ANULADO"  # el pago se registró por error: no se borra, deja de contar (ver anulaciones.py)


class TipoPago(str, enum.Enum):
    GYM = "GYM" #ESTO PUEDER UN PAGO DEL GYM, COMO RUTINA, MENSUALIDAD, ETC
    PRODUCTO = "PRODUCTO" #ESTO PUEDE SER AGUA, SPEED, GATOREADE, ETC

class EstadoDeuda(str, enum.Enum):
    PENDIENTE = "PENDIENTE"
    PAGADA = "PAGADA"
    ANULADA = "ANULADA"  # nació de un pago parcial que luego se anuló

class Cliente(Base):
    __tablename__ = "clientes"

    id: Mapped[int] = mapped_column(primary_key=True)
    nombre: Mapped[str] = mapped_column(String(150), nullable=False)
    telefono: Mapped[str | None] = mapped_column(String(30), nullable=True)
    fecha_registro: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    membresias: Mapped[list["Membresia"]] = relationship(back_populates="cliente")

class Membresia(Base):
    __tablename__ = "membresias"

    id: Mapped[int] = mapped_column(primary_key=True)
    cliente_id: Mapped[int] = mapped_column(ForeignKey("clientes.id"), nullable=False)
    tipo_membresia_id: Mapped[int] = mapped_column(ForeignKey("tipos_membresia.id"), nullable=False)  # NUEVO
    fecha_inicio: Mapped[date] = mapped_column(Date, nullable=False)
    fecha_fin: Mapped[date] = mapped_column(Date, nullable=False)
    estado: Mapped[EstadoMembresia] = mapped_column(
        Enum(EstadoMembresia, name="estado_membresia"), default=EstadoMembresia.ACTIVA
    )
    pago_id: Mapped[int | None] = mapped_column(ForeignKey("pagos.id"), nullable=True)

    cliente: Mapped["Cliente"] = relationship(back_populates="membresias")
    tipo_membresia: Mapped["TipoMembresia"] = relationship()


class ProductoServicio(Base):
    __tablename__ = "productos_servicios"

    id: Mapped[int] = mapped_column(primary_key=True)
    nombre: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    precio_referencia: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    tipo: Mapped[TipoProductoServicio] = mapped_column(Enum(TipoProductoServicio, name="tipo_producto_servicio"))
    activo: Mapped[bool] = mapped_column(default=True)


class Pago(Base):
    __tablename__ = "pagos"

    id: Mapped[int] = mapped_column(primary_key=True)
    cliente_id: Mapped[int | None] = mapped_column(ForeignKey("clientes.id"), nullable=True)
    monto_total: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    metodo_pago: Mapped[MetodoPago] = mapped_column(Enum(MetodoPago, name="metodo_pago"))
    reportado_por: Mapped[str] = mapped_column(String(50), nullable=False)
    mensaje_original: Mapped[str| None] = mapped_column(Text, nullable=True)
    comprobante_url: Mapped[str | None] = mapped_column(String(300), nullable=True)
    transcripcion_audio: Mapped[str | None] = mapped_column(Text, nullable=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    estado: Mapped[EstadoPago] = mapped_column(Enum(EstadoPago, name="estado_pago"), default=EstadoPago.CONFIRMADO)

    lineas: Mapped[list["PagoLinea"]] = relationship(back_populates="pago")


class PagoLinea(Base):
    __tablename__ = "pago_lineas"

    id: Mapped[int] = mapped_column(primary_key=True)
    pago_id: Mapped[int] = mapped_column(ForeignKey("pagos.id"), nullable=False)
    tipo: Mapped[TipoPago] = mapped_column(Enum(TipoPago, name="tipo_pago"))
    monto: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    producto_servicio_id: Mapped[int | None] = mapped_column(ForeignKey("productos_servicios.id"), nullable=True)
    tipo_membresia_id: Mapped[int | None] = mapped_column(ForeignKey("tipos_membresia.id"), nullable=True)
    pago: Mapped["Pago"] = relationship(back_populates="lineas")
    producto_servicio: Mapped["ProductoServicio | None"] = relationship()  
    tipo_membresia: Mapped["TipoMembresia | None"] = relationship()  # NUEVO


class Evento(Base):
    __tablename__ = "eventos"

    id: Mapped[int] = mapped_column(primary_key=True)
    tipo: Mapped[str] = mapped_column(String(50), nullable=False)
    cliente_id: Mapped[int | None] = mapped_column(ForeignKey("clientes.id"), nullable=True)
    reportado_por: Mapped[str] = mapped_column(String(50), nullable=False)
    mensaje_original: Mapped[str | None] = mapped_column(Text, nullable=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    estado: Mapped[str] = mapped_column(String(30), nullable=False)
    ref_pago_id: Mapped[int | None] = mapped_column(ForeignKey("pagos.id"), nullable=True)
    datos: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class TipoMembresia(Base):
    __tablename__ = "tipos_membresia"

    id: Mapped[int] = mapped_column(primary_key=True)
    nombre: Mapped[TipoMembresiaEnum] = mapped_column(
        Enum(TipoMembresiaEnum, name="tipo_membresia_enum"), unique=True
    )
    dias: Mapped[int] = mapped_column(nullable=False)
    precio_referencia: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    activo: Mapped[bool] = mapped_column(default=True)


# app/models/models.py, dentro de la clase Deuda
class Deuda(Base):
    __tablename__ = "deudas"

    id: Mapped[int] = mapped_column(primary_key=True)
    cliente_id: Mapped[int] = mapped_column(ForeignKey("clientes.id"), nullable=False)
    monto: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    concepto: Mapped[str | None] = mapped_column(String(200), nullable=True)
    reportado_por: Mapped[str] = mapped_column(String(50), nullable=False)
    mensaje_original: Mapped[str | None] = mapped_column(Text, nullable=True)
    fecha: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    estado: Mapped[EstadoDeuda] = mapped_column(Enum(EstadoDeuda, name="estado_deuda"), default=EstadoDeuda.PENDIENTE)
    pago_id: Mapped[int | None] = mapped_column(ForeignKey("pagos.id"), nullable=True)

    cliente: Mapped["Cliente"] = relationship()  # <- AGREGAR ESTA LÍNEA

# Las tres tablas siguientes (mensajes, acciones pendientes, aclaraciones) viven en Supabase, en las
# tablas que crea la migración 0041 (nombres en inglés). Aquí se conservan los nombres en español de
# los campos en Python; el primer argumento de mapped_column es el nombre real de la columna.
class MensajeRaw(Base):
    __tablename__ = "whatsapp_messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    telefono: Mapped[str] = mapped_column("phone", String(30), nullable=False)
    tipo: Mapped[str] = mapped_column("kind", nullable=False)
    mensaje: Mapped[str] = mapped_column("message", Text, nullable=False)
    timestamp: Mapped[datetime | None] = mapped_column("message_timestamp", DateTime(), nullable=True)
    payload_raw: Mapped[str] = mapped_column("raw_payload", String(), nullable=False)
    # id que WhatsApp le da a cada mensaje. UNIQUE: la base de datos misma impide guardar
    # dos veces el mismo mensaje. Nullable: los mensajes viejos y las pruebas con curl no lo traen
    # (en PostgreSQL varios NULL no cuentan como repetidos).
    mensaje_id: Mapped[str | None] = mapped_column("external_id", String(100), nullable=True, unique=True)

##Tabla de acciones pentientes
class EstadoAccionPendiente(str, enum.Enum):
    ESPERANDO_CONFIRMACION = "ESPERANDO_CONFIRMACION"
    CONFIRMADA = "CONFIRMADA"
    RECHAZADA = "RECHAZADA"
    EXPIRADA = "EXPIRADA"


# valor del enum en Python -> valor del enum en la base de Supabase
_ESTADO_ACCION_DB = {"ESPERANDO_CONFIRMACION": "waiting", "CONFIRMADA": "confirmed",
                     "RECHAZADA": "rejected", "EXPIRADA": "expired"}
_ESTADO_ACLARACION_DB = {"PENDIENTE": "pending", "RESUELTA": "resolved"}
# jsonb en Postgres; JSON genérico en SQLite (tests)
_JSON = JSON().with_variant(JSONB(), "postgresql")


class AccionPendiente(Base):
    __tablename__ = "pending_actions"

    id: Mapped[int] = mapped_column(primary_key=True)
    telefono: Mapped[str] = mapped_column("phone", String(30), nullable=False)
    tool: Mapped[str] = mapped_column(String(50), nullable=False)
    argumentos: Mapped[dict] = mapped_column("arguments", _JSON, nullable=False)
    mensaje_original: Mapped[str] = mapped_column("original_message", Text, nullable=False)
    reportado_por: Mapped[str] = mapped_column("reported_by", String(50), nullable=False)
    estado: Mapped[EstadoAccionPendiente] = mapped_column(
        "status",
        Enum(EstadoAccionPendiente, name="pending_action_status", create_type=False,
             values_callable=lambda e: [_ESTADO_ACCION_DB[m.value] for m in e]),
        default=EstadoAccionPendiente.ESPERANDO_CONFIRMACION,
    )
    timestamp: Mapped[datetime] = mapped_column("created_at", DateTime(timezone=True), server_default=func.now())

##Tabla de aclaraciones
class EstadoAclaracion(str, enum.Enum):
    PENDIENTE = "PENDIENTE"
    RESUELTA = "RESUELTA"


class Aclaracion(Base):
    __tablename__ = "clarifications"

    id: Mapped[int] = mapped_column(primary_key=True)  # es el número D12 que se dice en el chat
    telefono: Mapped[str] = mapped_column("phone", String(30), nullable=False)
    mensaje_original: Mapped[str] = mapped_column("original_message", Text, nullable=False)
    pregunta_generada: Mapped[str] = mapped_column("question", Text, nullable=False)
    reportado_por: Mapped[str] = mapped_column("reported_by", String(50), nullable=False)
    estado: Mapped[EstadoAclaracion] = mapped_column(
        "status",
        Enum(EstadoAclaracion, name="clarification_status", create_type=False,
             values_callable=lambda e: [_ESTADO_ACLARACION_DB[m.value] for m in e]),
        default=EstadoAclaracion.PENDIENTE,
    )
    respuesta: Mapped[str | None] = mapped_column("answer", Text, nullable=True)
    timestamp: Mapped[datetime] = mapped_column("created_at", DateTime(timezone=True), server_default=func.now())
    resuelto_timestamp: Mapped[datetime | None] = mapped_column("resolved_at", DateTime(timezone=True), nullable=True)