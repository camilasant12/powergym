#!/usr/bin/env bash
# Prueba B: simula lo que pasará en producción, pero en una COPIA local.
#   1) deja la base de la copia con las migraciones 1-53 (lo que la base de tu hermano tiene hoy)
#   2) le carga su backup de datos reales
#   3) aplica SOLO nuestras migraciones 54-65
#   4) compara los datos antes y después y prueba que el bot funciona sobre ellos
# Corre SOLO dentro de ~/powergym-integracion (se niega en cualquier otro sitio) y nunca toca la nube.
#
#   cd ~/powergym-integracion && bash scripts/probar_migraciones_en_copia.sh ~/backup_prod_2026-11-14_datos.sql
set -euo pipefail

DATOS="${1:-}"
[ -f "$DATOS" ] || { echo "Falta el backup de datos. Uso: bash $0 ~/backup_prod_2026-11-14_datos.sql"; exit 1; }
grep -q '^project_id = "powergym-integracion"' supabase/config.toml \
  || { echo "ALTO: esto solo corre dentro de la copia (project_id = powergym-integracion)."; exit 1; }
DB=supabase_db_powergym-integracion
docker ps --format '{{.Names}}' | grep -qx "$DB" || { echo "La copia no está encendida: pnpm supabase start"; exit 1; }

psqlq() { docker exec -i "$DB" psql -U supabase_admin -d postgres -v ON_ERROR_STOP=1 -At "$@"; }
foto() { psqlq -c "select concat_ws(' | ',
  'clientes='||(select count(*) from public.clients),
  'membresías='||(select count(*) from public.subscriptions),
  'pagos='||(select count(*) from public.payments),
  'suma_pagos='||(select coalesce(sum(amount),0) from public.payments),
  'suma_precios_membresías='||(select coalesce(sum(final_price),0) from public.subscriptions),
  'planes='||(select count(*) from public.plans),
  'precios_plan='||(select count(*) from public.plan_prices),
  'perfiles='||(select count(*) from public.profiles),
  'cuentas='||(select count(*) from public.bank_accounts))"; }

echo "== 1/5  Aparto nuestras migraciones 54-65 y dejo la base en la versión 53"
mkdir -p supabase/_pendientes
mv supabase/migrations/0000000000005[4-9]_*.sql supabase/migrations/0000000000006[0-5]_*.sql supabase/_pendientes/ 2>/dev/null || true
echo "   migraciones en carpeta: $(ls supabase/migrations | wc -l) (deben ser 53)"
pnpm supabase db reset --no-seed >/dev/null 2>&1 || pnpm supabase db reset --no-seed

echo "== 2/5  Cargo el backup de datos reales"
psqlq -c "DO \$\$ DECLARE r record; BEGIN FOR r IN SELECT tablename FROM pg_tables WHERE schemaname='public' LOOP EXECUTE format('TRUNCATE TABLE public.%I CASCADE', r.tablename); END LOOP; END \$\$;" >/dev/null
# el backup trae el bucket de fotos y los archivos; la copia ya creó el bucket con las migraciones
psqlq -c "TRUNCATE TABLE storage.buckets CASCADE" >/dev/null
docker exec -i "$DB" psql -U supabase_admin -d postgres -v ON_ERROR_STOP=1 -q < "$DATOS" >/dev/null
ANTES="$(foto)"; AUDIT_ANTES="$(psqlq -c 'select count(*) from public.audit_log')"
echo "   ANTES:   $ANTES"

echo "== 3/5  Aplico SOLO nuestras migraciones 54-65"
mv supabase/_pendientes/*.sql supabase/migrations/
pnpm supabase migration up

echo "== 4/5  Compruebo que los datos siguen iguales"
DESPUES="$(foto)"
echo "   DESPUÉS: $DESPUES"
if [ "$ANTES" = "$DESPUES" ]; then echo "   OK: clientes, membresías, pagos y sumas idénticos."; else echo "   REVISAR: los datos cambiaron."; fi
echo "   pagos numerados (P#): $(psqlq -c "select count(*)||' de '||(select count(*) from public.payments)||'  (mín '||coalesce(min(number),0)||', máx '||coalesce(max(number),0)||')' from public.payments where number is not null")"
echo "   filas de audit_log antes → después: $AUDIT_ANTES → $(psqlq -c 'select count(*) from public.audit_log')"

echo "== 5/5  Pruebo el bot sobre estos datos (todo se deshace)"
echo "   clientes que ve el bot: $(psqlq -c 'select jsonb_array_length(public.bot_clients())')"
echo "   membresías activas (bot_expiring 800 días): $(psqlq -c 'select jsonb_array_length(public.bot_expiring(800))')"
echo "   deudores: $(psqlq -c 'select jsonb_array_length(public.bot_debtors())')"
PLAN="$(psqlq -c "select p.number from public.plans p where p.is_active and public.plan_price_at(p.id, public.today_bogota()) is not null order by p.number limit 1")"
PRECIO="$(psqlq -c "select public.plan_price_at(p.id, public.today_bogota())::int from public.plans p where p.number = $PLAN")"
echo "   plan de prueba: número $PLAN a \$$PRECIO"
psqlq <<SQL
begin;
select public.bot_register_payment(null, 'Cliente Copia Prueba', 'EFECTIVO',
  '[{"kind":"membership","amount":$PRECIO,"plan_number":$PLAN}]'::jsonb, 'Prueba', 'Cliente Copia Prueba pagó') is not null as pago_registrado;
select 'en audit_log (trigger de tu hermano): ' || count(*) from public.audit_log
  where table_name = 'payments' and action = 'INSERT' and new_data ->> 'reported_by' = 'Prueba';
select 'en events (nuestro): ' || count(*) from public.events where reported_by = 'Prueba' and type = 'PAYMENT_RECEIVED';
rollback;
SQL
echo; echo "Listo. Pégame TODO lo que salió arriba (no lleva datos de clientes)."
