/**
 * Demandes de fiches médecins (/demandes).
 *
 * - Délégué : « Mes demandes » : les fiches qu'il a soumises (après le scan d'une carte de visite),
 *   les modifications de fiches qu'il a demandées (« Modifier »), et la décision de l'administrateur CRM
 *   (en attente, validée, refusée + motif).
 * - Administrateur CRM : la file des demandes à traiter (la plus ancienne en tête), puis l'historique.
 *   Un clic ouvre la demande : comparaison avec les fiches qui ressemblent, puis Créer / Mettre à jour / Refuser.
 */
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ChevronRight, FileSpreadsheet, ScanLine } from "lucide-react";
import { toast } from "sonner";
import { Link } from "react-router-dom";

import { REQUEST_STATUS, requestsApi, type DoctorRequest } from "@/api/doctorRequests";
import { useAuth } from "@/auth/AuthContext";
import { usePageContext } from "@/components/assistant/AssistantContext";
import { RequestDemoScope } from "@/components/doctors/RequestDemoScope";
import { PageHeader } from "@/components/shared/PageHeader";
import { StatusPill } from "@/components/shared/badges";
import { EmptyState, ErrorState, LoadingState } from "@/components/shared/states";
import { Button } from "@/components/ui/button";
import { formatDateTime, plural } from "@/lib/format";
import { cn } from "@/lib/utils";

export function RequestsPage() {
  const { isAdmin } = useAuth();
  return isAdmin ? <AdminQueue /> : <MyRequests />;
}

/** Spécialité et ville de la fiche proposée. */
function where(r: DoctorRequest) {
  return [r.doctor.specialty, r.doctor.city && `à ${r.doctor.city}`].filter(Boolean).join(" ");
}

const SOURCE: Record<string, string> = { carte_de_visite: "Carte de visite", manuel: "Saisie manuelle", import: "Import" };

/** Nature de la demande : nouvelle fiche (carte ou saisie) ou modification d'une fiche existante. */
const origin = (r: DoctorRequest) => (r.kind === "modification" ? "Modification de la fiche" : (SOURCE[r.source] ?? r.source));

// ---------------------------------------------------------------------------
// Délégué : mes demandes
// ---------------------------------------------------------------------------

function MyRequests() {
  usePageContext({ page: "doctors", title: "Mes demandes de fiches" });
  const requests = useQuery({ queryKey: ["doctor-requests"], queryFn: requestsApi.list });
  const pending = requests.data?.filter((r) => r.status === "en_attente").length ?? 0;

  return (
    <div className="mx-auto max-w-3xl">
      <PageHeader
        backTo="/medecins"
        backLabel="Médecins"
        title="Mes demandes de fiches"
        description="Les fiches et les modifications que vous avez soumises, et la décision de l'administrateur CRM."
        actions={
          <Button asChild>
            <Link to="/medecins/nouveau">
              <ScanLine /> Nouvelle demande
            </Link>
          </Button>
        }
      />
      <RequestDemoScope className="mb-5" />

      {requests.isLoading && <LoadingState />}
      {requests.isError && <ErrorState error={requests.error} onRetry={() => requests.refetch()} />}
      {requests.data && requests.data.length === 0 && (
        <EmptyState
          title="Aucune demande pour l'instant"
          description="Scannez la carte de visite d'un médecin : NOOR remplit la fiche, vous la vérifiez puis la soumettez."
        />
      )}
      {requests.data && requests.data.length > 0 && (
        <>
          <p className="text-muted-foreground mb-3 text-sm">
            {pending > 0 ? `${plural(pending, "demande")} en attente de validation.` : "Toutes vos demandes ont été traitées."}
          </p>
          <ul className="space-y-3">
            {requests.data.map((r) => (
              <MyRequestItem key={r.id} r={r} />
            ))}
          </ul>
        </>
      )}
    </div>
  );
}

function MyRequestItem({ r }: { r: DoctorRequest }) {
  const status = REQUEST_STATUS[r.status];
  return (
    <li className="border-line rounded-xl border bg-white">
      <div className="flex flex-wrap items-start justify-between gap-2 px-4 pt-4 sm:px-5">
        <div className="min-w-0">
          <p className="font-display text-ink text-[17px] font-semibold">{r.doctor_name}</p>
          <p className="text-muted-foreground text-sm">
            {where(r)}. {origin(r)}, envoyée le {formatDateTime(r.created_at)}.
          </p>
        </div>
        <StatusPill dot={status.dot} label={status.label} />
      </div>

      <div className="px-4 pt-3 pb-4 text-sm sm:px-5">
        {r.status === "en_attente" && (
          <p className="text-ink">
            L'administrateur CRM n'a pas encore traité cette demande. Rien n'a été créé ni modifié.{" "}
            <Link to={`/demandes/${r.id}`} className="text-pine font-medium underline underline-offset-2">
              Voir le détail
            </Link>
          </p>
        )}

        {r.status === "validee" && (
          <div className="bg-mint-wash/50 rounded-lg px-3 py-2.5">
            <p className="text-ink">
              {r.decision === "creation"
                ? `Fiche créée dans votre portefeuille par ${r.reviewer_name}`
                : r.kind === "modification"
                  ? `Modifications appliquées à la fiche par ${r.reviewer_name}`
                  : `Fiche existante de ${r.result_doctor_name} complétée par ${r.reviewer_name}`}
              {r.reviewed_at && <>, le {formatDateTime(r.reviewed_at)}</>}.
            </p>
            {r.applied_changes && r.applied_changes.length > 0 && (
              <ul className="text-ink mt-1.5 space-y-0.5">
                {r.applied_changes.map((c) => (
                  <li key={c.label} className="flex gap-2">
                    <span aria-hidden className="bg-pine mt-2 size-1 shrink-0 rounded-full" />
                    <span>
                      <span className="font-medium">{c.label}</span> : {c.old ? <>{c.old} remplacé par {c.new}</> : <>{c.new} ajouté</>}
                    </span>
                  </li>
                ))}
              </ul>
            )}
            {r.doctor_id && (
              <Button variant="link" size="sm" className="text-pine mt-1 h-auto px-0" asChild>
                <Link to={`/medecins/${r.doctor_id}`}>
                  Voir la fiche <ChevronRight />
                </Link>
              </Button>
            )}
          </div>
        )}

        {r.status === "refusee" && (
          <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2.5 text-rose-900">
            <p>
              Refusée par {r.reviewer_name}
              {r.reviewed_at && <> le {formatDateTime(r.reviewed_at)}</>}.
            </p>
            <p className="mt-1">
              <span className="font-medium">Motif :</span> {r.rejection_reason}
            </p>
          </div>
        )}
      </div>
    </li>
  );
}

// ---------------------------------------------------------------------------
// Administrateur CRM : file des demandes
// ---------------------------------------------------------------------------

function AdminQueue() {
  usePageContext({ page: "doctors", title: "Demandes de fiches à valider" });
  const requests = useQuery({ queryKey: ["doctor-requests"], queryFn: requestsApi.list });
  const [tab, setTab] = useState<"todo" | "done">("todo");
  const todo = requests.data?.filter((r) => r.status === "en_attente") ?? [];
  const done = requests.data?.filter((r) => r.status !== "en_attente") ?? [];
  const shown = tab === "todo" ? todo : done;

  return (
    <>
      <PageHeader
        title="Demandes de fiches"
        description="Les délégués soumettent les nouvelles fiches et les modifications ; vous comparez avec les fiches existantes, puis vous créez, mettez à jour ou refusez."
        actions={
          // Même colonnes que le tableau de création du laboratoire (procédure actuelle)
          <Button
            variant="outline"
            onClick={() =>
              requestsApi
                .exportCreationTable()
                .then(() => toast.success("Tableau de création téléchargé", { description: "Une ligne par demande, au format du laboratoire." }))
                .catch((e: Error) => toast.error(e.message))
            }
          >
            <FileSpreadsheet /> Tableau de création (Excel)
          </Button>
        }
      />
      <RequestDemoScope className="mb-5" />

      {/* Onglets : à traiter / traitées */}
      <div className="border-line mb-4 inline-flex rounded-lg border bg-white p-1" role="tablist">
        {(
          [
            ["todo", `À traiter (${todo.length})`],
            ["done", `Traitées (${done.length})`],
          ] as const
        ).map(([key, label]) => (
          <button
            key={key}
            type="button"
            role="tab"
            aria-selected={tab === key}
            onClick={() => setTab(key)}
            className={cn(
              "min-h-10 cursor-pointer rounded-md px-4 text-sm font-medium transition-colors",
              tab === key ? "bg-pine text-white" : "text-ink hover:bg-mint-wash/60",
            )}
          >
            {label}
          </button>
        ))}
      </div>

      {requests.isLoading && <LoadingState />}
      {requests.isError && <ErrorState error={requests.error} onRetry={() => requests.refetch()} />}
      {requests.data && shown.length === 0 && (
        <EmptyState
          title={tab === "todo" ? "Aucune demande à traiter" : "Aucune demande traitée"}
          description={tab === "todo" ? "Les nouvelles demandes des délégués apparaîtront ici." : undefined}
        />
      )}
      {shown.length > 0 && (
        <ul className="grid gap-3 md:grid-cols-2 2xl:grid-cols-3">
          {shown.map((r) => (
            <QueueItem key={r.id} r={r} />
          ))}
        </ul>
      )}
    </>
  );
}

function QueueItem({ r }: { r: DoctorRequest }) {
  const status = REQUEST_STATUS[r.status];
  return (
    <li>
      <Link
        to={`/demandes/${r.id}`}
        className="border-line hover:border-pine/50 focus-visible:ring-ring/50 group flex h-full flex-col rounded-xl border bg-white p-4 transition-colors focus-visible:ring-2 focus-visible:outline-none sm:p-5"
      >
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <p className="font-display text-ink text-[17px] font-semibold">{r.doctor_name}</p>
            <p className="text-muted-foreground text-sm">{where(r)}</p>
          </div>
          <ChevronRight className="text-muted-foreground group-hover:text-pine mt-1 size-5 shrink-0 transition-colors" />
        </div>
        <p className="text-ink mt-3 text-sm">
          De {r.delegue_name} ({r.delegue_region}), le {formatDateTime(r.created_at)}.
        </p>
        <p className="text-muted-foreground text-sm">{origin(r)}</p>
        <div className="mt-auto flex flex-wrap gap-2 pt-3">
          {r.status === "en_attente" ? (
            r.kind === "modification" ? (
              <StatusPill dot="bg-sky-500" label="Modification de fiche" />
            ) : r.possible_duplicates > 0 ? (
              <StatusPill dot="bg-rose-500" label={`${plural(r.possible_duplicates, "fiche proche", "fiches proches")} à comparer`} />
            ) : (
              <StatusPill dot="bg-emerald-500" label="Aucune fiche proche" />
            )
          ) : (
            <StatusPill
              dot={status.dot}
              label={r.status === "validee" ? (r.decision === "creation" ? "Fiche créée" : r.kind === "modification" ? "Modification appliquée" : "Fiche mise à jour") : "Refusée"}
            />
          )}
          {r.uncertain_fields.length > 0 && r.status === "en_attente" && (
            <StatusPill dot="bg-amber-400" label={`${plural(r.uncertain_fields.length, "champ")} à vérifier`} />
          )}
        </div>
      </Link>
    </li>
  );
}

