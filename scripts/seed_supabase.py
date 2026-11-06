# scripts/seed_supabase.py
"""
Seed de PRUEBA para el Supabase local: el equivalente a scripts/seed_completo.py (que llena la base vieja).
Deja lo que necesitan las evaluaciones (python -m evals.run_eval) y las pruebas en el grupo:
planes mensualidad / quincena / semana, productos y servicios, y los clientes de prueba.

    python -m scripts.seed_supabase

- Idempotente: lo que ya existe no se toca ni se duplica.
- NO cambia precios existentes: si un plan o producto ya existe con otro precio, solo avisa.
- Se conecta con DATABASE_URL (la misma del bot) y se niega a correr si no es una base local,
  para no llenar de datos de prueba un Supabase de verdad. Con --forzar se salta esa protección.
"""
import os
import sys
import unicodedata
from decimal import Decimal

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

# slug, nombre, precio, unidad, cantidad  -- los mismos del catálogo con el que se evalúa el bot
PLANES = [
    ("mensualidad", "Mensualidad", Decimal("50000"), "day", 30),
    ("quincena", "Quincena", Decimal("28000"), "day", 15),      # ⚠️ confirmar precio real
    ("semana", "Semana", Decimal("18000"), "day", 7),
]
# nombre, precio, tipo
PRODUCTOS = [
    ("rutina", Decimal("5000"), "service"),
    ("agua", Decimal("500"), "product"),
    ("gatorade", Decimal("2500"), "product"),
    ("speed", Decimal("2500"), "product"),
    ("squash", Decimal("2500"), "product"),        # ⚠️ precio estimado, sin confirmar
    ("gatorlite", Decimal("2500"), "product"),     # ⚠️ precio estimado, sin confirmar
]
# Los mismos de scripts/seed_completo.py (nombres que aparecen en los casos de evals/)
CLIENTES = [
    "Daniel Luna", "Alexandra", "Linda Briyith Sánchez Soto", "Adriana Pulecio", "Nelson Grajales",
    "Sandra Valentina Tapazco", "Deyvis Luna", "Santiago Gómez", "Jessica Herrera",
    "Karol Viviana Bustamante", "Sebastián Cumbe", "Maicol Cumbe", "Buitrago", "Santiago Cortés",
    "Iván David", "Diana Núñez", "Santiago Afanador", "Michell Rubio", "Consuelo Ramírez",
    "Sofía Herrera", "Viviana Oviedo", "Tomas García", "Nidia Gómez", "Angélica María Camacho",
    "Mario Gómez", "Natalia Silva", "Banny Córdoba", "María Martinez", "Laura Juliana Trujillo",
    "Edwin Arias Marín", "David Toledo",
    "Camilo Prueba Nuevo", "Laura Prueba Nueva",
]

# Clientes de prueba CON plata pendiente (para los casos de pago de deuda de evals/casos_clientes_lotes.py):
#  - Deudor Prueba: una deuda suelta de $10.000
#  - Abono Prueba: abonó $40.000 de una mensualidad de $50.000 (le quedan $10.000)
DEUDOR = "Deudor Prueba"
ABONADO = "Abono Prueba"


def _norm(nombre: str) -> str:
    sin_tildes = "".join(c for c in unicodedata.normalize("NFD", nombre) if unicodedata.category(c) != "Mn")
    return " ".join(sin_tildes.lower().split())


def main() -> int:
    load_dotenv()
    url = os.getenv("DATABASE_URL")
    if not url:
        print("Falta DATABASE_URL en el .env")
        return 1
    host = make_url(url).host or ""
    if host not in ("127.0.0.1", "localhost", "::1", "") and "--forzar" not in sys.argv:
        print(f"DATABASE_URL apunta a '{host}', que no es una base local. Este seed es solo para pruebas.\n"
              "Si de verdad quieres correrlo ahí: python -m scripts.seed_supabase --forzar")
        return 1

    engine = create_engine(url)
    with engine.begin() as conn:
        print("Planes:")
        for slug, nombre, precio, unidad, cantidad in PLANES:
            plan = conn.execute(text("select id from plans where slug = :s or lower(name) = :n"),
                                {"s": slug, "n": nombre.lower()}).first()
            if plan is None:
                # el precio rige desde hace un año, para poder registrar pagos tardíos con inicio en el pasado
                conn.execute(text("select public.create_plan(:n, :p, cast(:u as duration_type_enum), :c, null, :s, 'COP', "
                                  "public.today_bogota() - 365)"),
                             {"n": nombre, "p": precio, "u": unidad, "c": cantidad, "s": slug})
                print(f"  + {nombre} ${precio} ({cantidad} {unidad})")
                continue
            actual = conn.execute(text("select public.plan_price_at(:id, public.today_bogota())"),
                                  {"id": plan.id}).scalar()
            aviso = "" if actual == precio else f"   ⚠️ tiene precio ${actual}, las evaluaciones esperan ${precio}"
            print(f"  = {nombre} ya existe{aviso}")

        print("Productos y servicios:")
        for nombre, precio, tipo in PRODUCTOS:
            fila = conn.execute(text("select reference_price, is_active from products where lower(name) = :n"),
                                {"n": nombre}).first()
            if fila is None:
                conn.execute(text("insert into products (name, reference_price, kind) values (:n, :p, :k)"),
                             {"n": nombre, "p": precio, "k": tipo})
                print(f"  + {nombre} ${precio} ({tipo})")
            else:
                avisos = []
                if fila.reference_price != precio:
                    avisos.append(f"tiene precio ${fila.reference_price}, las evaluaciones esperan ${precio}")
                if not fila.is_active:
                    avisos.append("está inactivo")
                print(f"  = {nombre} ya existe" + (f"   ⚠️ {'; '.join(avisos)}" if avisos else ""))

        print("Clientes de prueba:")
        existentes = {_norm(n) for (n,) in conn.execute(
            text("select public.bot_full_name(c) from clients c"))}
        for nombre in CLIENTES:
            if _norm(nombre) in existentes:
                continue
            conn.execute(text("select public.bot_create_client(:n)"), {"n": nombre})
            existentes.add(_norm(nombre))
            print(f"  + {nombre}")

        print("Clientes con deuda:")
        if _norm(DEUDOR) not in existentes:
            conn.execute(text("select public.bot_register_debt(null, :n, 10000, 'Deuda general', 'Seed', 'seed')"),
                         {"n": DEUDOR})
            print(f"  + {DEUDOR} debe $10000")
        if _norm(ABONADO) not in existentes:
            plan = conn.execute(text("select number from plans where slug = 'mensualidad'")).scalar()
            conn.execute(text(
                "select public.bot_register_payment(null, :n, 'EFECTIVO', "
                "cast(:l as jsonb), 'Seed', 'seed')"),
                {"n": ABONADO, "l": '[{"kind":"membership","amount":40000,"expected":50000,"plan_number":%s}]' % plan})
            print(f"  + {ABONADO} abonó $40000 de $50000")
    print("\nSeed de Supabase completo.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
