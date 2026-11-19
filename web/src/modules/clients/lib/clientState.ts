import { Badge } from "@/components/ui/badge";
import { createElement } from "react";
import type { ClientWithSubscription } from "../queries";

// Vista de la lista de clientes: una sola idea en vez de "estado del cliente" + "estado de la suscripción".
//  activos  = tienen una membresía vigente (al día o con saldo)
//  deben    = membresía vigente con saldo pendiente
//  antiguos = ya no tienen membresía vigente (vencida, cancelada o nunca tuvieron)
export type ClientView = "activos" | "deben" | "antiguos" | "todos";
export const CLIENT_VIEWS: ClientView[] = ["activos", "deben", "antiguos", "todos"];
export const DEFAULT_CLIENT_VIEW: ClientView = "activos";

// Estados en los que la membresía cuenta como vigente. "Pendiente de pago" no significa que no pueda entrenar:
// es una membresía en curso que aún no está paga completa (un abono ya la deja así).
export const CURRENT_SUBSCRIPTION_STATUSES = ["active", "pending_payment", "scheduled"] as const;
// Estados que cuentan para avisos de vencimiento: las membresías en curso (pagadas o con saldo).
export const RUNNING_SUBSCRIPTION_STATUSES = ["active", "pending_payment"] as const;

type State = { label: string; className: string };

export function clientState(c: ClientWithSubscription): State {
  switch (c.subscription_status) {
    case "active":
    case "pending_payment":
      return c.remaining != null && c.remaining > 0
        ? { label: "Debe", className: "bg-warning/10 text-warning" }
        : { label: "Al día", className: "bg-success/10 text-success" };
    case "scheduled":
      return { label: "Programada", className: "bg-warning/10 text-warning" };
    case "expired":
      return { label: "Vencida", className: "bg-muted text-muted-foreground" };
    default:
      return { label: "Sin membresía", className: "bg-muted text-muted-foreground" };
  }
}

export function ClientStateBadge({ client }: { client: ClientWithSubscription }) {
  const s = clientState(client);
  return createElement(Badge, { className: s.className }, s.label);
}
