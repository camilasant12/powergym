import {
  StatusBadge,
  ContactLinks,
  EditClientDialog,
  DeactivateClientDialog,
  type Client,
  type CatalogEntry,
} from "@/modules/clients";
import { ClientEditHistory, OriginNote, type ClientTrace } from "@/modules/trace";

function formatDateTime(d: string) {
  return new Date(d).toLocaleString("es-CO", {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function Field({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div>
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="text-sm font-medium">{value ?? "—"}</dd>
    </div>
  );
}

export function ClientInfoSidebar({
  client,
  documentTypes,
  genderTypes,
  trace,
}: {
  client: Client;
  documentTypes: CatalogEntry[];
  genderTypes: CatalogEntry[];
  trace: ClientTrace;
}) {
  const documentTypeName = client.dni_type
    ? (documentTypes.find((d) => d.code === client.dni_type)?.name ??
      client.dni_type)
    : null;
  const genderName = client.gender
    ? (genderTypes.find((g) => g.code === client.gender)?.name ??
      client.gender)
    : null;

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="font-heading text-xl font-bold tracking-tight">
          {client.first_name} {client.last_name}
        </h1>
        {client.alias && (
          <p className="text-sm text-muted-foreground">({client.alias})</p>
        )}
        <div className="mt-2">
          <StatusBadge isActive={client.is_active} />
        </div>
      </div>

      <dl className="flex flex-col gap-4">
        <Field
          label="Documento"
          value={
            client.dni_number
              ? `${documentTypeName ?? ""} ${client.dni_number}`.trim()
              : null
          }
        />
        <Field
          label="Teléfono"
          value={client.phone ? <ContactLinks phone={client.phone} /> : null}
        />
        <Field
          label="Teléfono alternativo"
          value={client.alternative_phone}
        />
        <Field label="Género" value={genderName} />
        <Field
          label="Cliente desde"
          value={new Date(client.created_at).toLocaleDateString("es-CO")}
        />
        <Field
          label="Última actualización"
          value={formatDateTime(client.updated_at)}
        />
      </dl>

      <div className="flex flex-col gap-3 border-t pt-4">
        <p className="text-xs font-medium">Origen</p>
        <OriginNote origin={trace.created} what="Cliente" />
        <ClientEditHistory edits={trace.edits} />
      </div>

      <div className="flex flex-col gap-2">
        <EditClientDialog
          client={client}
          documentTypes={documentTypes}
          genderTypes={genderTypes}
        />
        <DeactivateClientDialog
          clientId={client.id}
          clientName={`${client.first_name} ${client.last_name}`}
          isActive={client.is_active}
        />
      </div>
    </div>
  );
}
