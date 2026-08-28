# Power Gym — Business Context

## Business

Power Gym is a small gym located in Colombia with approximately
50–60 active customers per month.

## Current Operations

Most daily operations are coordinated manually through Whatsapp.

The gym administration is primarily handled by the owner/administrator
with operational information reported by gym staff.

## Current Problems

- Manual customer registration
- Manual membership tracking
- Membership expiration tracking
- Payment reporting
- Partial and pending payments
- Cash reconciliation
- Product sales
- Inventory discrepancies
- Manual reporting through Whatsapp
- Manual access verification using security cameras

## Project Objective

Design a low-cost system that reduces manual administrative work
while adapting to the existing operational behavior of the gym.

The system should use AI only where it provides measurable value,
while deterministic business rules and the database remain the
source of truth.

## Current Hypothesis

A Whatsapp-first AI operational interface may reduce the amount
of structured manual data entry required from gym staff.

This hypothesis must be validated during the project.

## Estructure
                         POWER GYM OS
                              │
         ┌────────────────────┼────────────────────┐
         │                    │                    │
         ▼                    ▼                    ▼
   Whatsapp / Agent      Access System        Dashboard
                        NFC / QR / Camera
         │                    │
         └──────────────┬─────┘
                        ▼
                  Backend / API
                        │
       ┌────────────────┼─────────────────┐
       ▼                ▼                 ▼
   Customers        Payments        Memberships
   Products         Sales           Debts
   Inventory        Cash            Check-ins
                        │
                        ▼
                    PostgreSQL
                        │
                        ▼
                   Event Ledger
                        │
        ┌───────────────┼────────────────┐
        ▼               ▼                ▼
     Reports         Reminders       Analytics

## Architecture MVP
                       Whatsapp
                          │
                          ▼
                    AI INTERPRETER
                          │
                          ▼
                Validation / Resolution
                          │
               ┌──────────┴─────────┐
               │                    │
            Claro               Ambiguo
               │                    │
               ▼                    ▼
            Ejecutar           Preguntar
               │
               ▼
              Tools
               │
               ▼
          Power Gym Core
               │
      ┌────────┼─────────┐
      ▼        ▼         ▼
 Customers Payments Memberships
 Sales     Debts    Inventory
 Cash      Events
               │
               ▼
           PostgreSQL
               │
        ┌──────┼──────┐
        ▼      ▼      ▼
     Reports Alerts Dashboard

## Agent Tools 
Escritura:
  find_customer()          register_payment()
  create_customer()        register_partial_payment()
  register_membership()    register_debt()
  renew_membership()       register_product_sale()   ← liviano, sin inventario

Lectura (consultas directas):
  get_membership_status()  get_customer_balance()
  get_expiring_memberships()  listar_clientes_con_deudas()
  get_daily_close()

Proactivo (programado, sin que nadie pregunte):
  daily_expiring_report()      ← reemplaza el chequeo diario de Nana
  daily_pending_confirmation() ← pagos/transferencias sin identificar aún
  daily_pending_clarification_report() ← lo que discutimos antes

## SQL Tables
clientes             (id, nombre, telefono?, fecha_registro)
membresias           (id, cliente_id, fecha_inicio, fecha_fin, estado)
productos_servicios  (id, nombre, precio_referencia, tipo: producto|servicio, activo)

pagos                (id, cliente_id?, monto_total, metodo_pago,
                       reportado_por, mensaje_original, comprobante_url?,
                       transcripcion_audio?, timestamp,
                       estado: confirmado|pendiente_aclaracion|rechazado)

pago_lineas           (id, pago_id, tipo: MEMBERSHIP_PAYMENT|PRODUCT_SALE|DEBT_PAYMENT,
                       monto, producto_servicio_id?, membresia_id?)

eventos               (id, tipo, cliente_id?, reportado_por, mensaje_original,
                       timestamp, estado, ref_pago_id?)  ← ledger general,
                       incluye check-ins futuros, registros de cliente, etc.