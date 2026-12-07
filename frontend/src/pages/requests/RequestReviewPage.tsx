/**
 * Examen d'une demande de fiche médecin par l'administrateur CRM (/demandes/:id).
 *
 * À gauche (ou en haut sur tablette) : ce que le délégué a soumis (photo de la carte, champs, message).
 * À droite (ou en dessous) : les fiches qui ressemblent (doublons), et la décision :
 *   - « Mettre à jour la fiche » : tableau champ par champ (fiche actuelle / demande), cases à cocher ;
 *   - « Créer la fiche » : nouveau médecin dans le portefeuille du délégué ;
 *   - « Refuser » : motif obligatoire, lu par le délégué dans « Mes demandes ».
 * Demande de MODIFICATION (le délégué a cliqué « Modifier » sur une fiche) : pas de recherche de doublons,
 * seulement le tableau de ce qui change ; « Appliquer les modifications » (champs cochés) ou « Refuser ».
 * Le délégué peut aussi ouvrir cette page : il voit sa demande, sans les actions.
 */
import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, ExternalLink, FilePlus2, FileSpreadsheet, GitMerge, Loader2, X } from "lucide-react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";

import {
  REQUEST_STATUS,
  requestsApi,
  type DoctorRequest,
  type DoctorRequestDetail,
  type FieldComparison,
  type RequestCandidate,
} from "@/api/doctorRequests";
import type { PracticeType } from "@/api/types";
import { useAuth } from "@/auth/AuthContext";
import { usePageContext } from "@/components/assistant/AssistantContext";
import { DemoStatus } from "@/components/shared/DemoStatus";
import { PageHeader } from "@/components/shared/PageHeader";
import { StatusPill } from "@/components/shared/badges";
import { ErrorState, LoadingState } from "@/components/shared/states";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Textarea } from "@/components/ui/textarea";
import { formatDateTime, plural } from "@/lib/format";
import { PRACTICE_TYPE } from "@/lib/labels";
import { cn } from "@/lib/utils";

/** Niveau de ressemblance (mêmes couleurs que le formulaire « Nouveau médecin »). */
const LEVEL: Record<RequestCandidate["level"], { label: string; dot: string }> = {
  tres_probable: { label: "Très probablement le même médecin", dot: "bg-rose-500" },
  probable: { label: "Probablement le même médecin", dot: "bg-amber-400" },
  possible: { label: "Ressemblance possible", dot: "bg-slate-400" },
};

/** Ce que devient chaque champ si on le coche. */
const ACTION: Record<FieldComparison["action"], { label: string; className: string }> = {
  ajout: { label: "Nouveau", className: "bg-emerald-50 text-emerald-800 border-emerald-200" },
  remplacement: { label: "Différent", className: "bg-amber-50 text-amber-900 border-amber-200" },
  orthographe: { label: "Écrit autrement", className: "bg-sky-50 text-sky-900 border-sky-200" },
  suppression: { label: "Vidé", className: "bg-rose-50 text-rose-800 border-rose-200" },
  identique: { label: "Identique", className: "bg-white text-muted-foreground border-line" },
};

/** Motifs de refus fréquents (un clic remplit le motif, modifiable). */
const REJECT_REASONS = [
  "Doublon : la fiche existe déjà et la carte n'apporte rien de nouveau.",
  "Carte illisible ou informations incomplètes : merci de reprendre la photo.",
  "Médecin hors de votre secteur : la fiche relève d'un autre délégué.",
  "Spécialité hors de la cible du laboratoire.",
];

/** Champs de la demande affichés à gauche (ordre de la carte de visite). */
const SUBMITTED_FIELDS: { key: keyof DoctorRequest["doctor"]; label: string }[] = [
  { key: "civility", label: "Civilité" },
  { key: "last_name", label: "Nom" },
  { key: "first_name", label: "Prénom" },
  { key: "specialty", label: "Spécialité" },
  { key: "practice_type", label: "Exercice" },
  { key: "establishment", label: "Établissement" },
  { key: "address", label: "Adresse" },
  { key: "city", label: "Ville" },
  { key: "district", label: "Quartier" },
  { key: "phone", label: "Téléphone" },
  { key: "fax", label: "Fax" },
  { key: "email", label: "E-mail" },
];

/** Valeur lisible d'un champ (type d'exercice : libellé français). */
function display(field: string, value: unknown): string {
  if (value === null || value === undefined || value === "") return "";
  if (field === "practice_type") return PRACTICE_TYPE[value as PracticeType] ?? String(value);
  if (field === "civility") return value === "M" ? "M." : String(value);
  return String(value);
}

type Target = { kind: "update"; doctorId: number } | { kind: "create" };

export function RequestReviewPage() {
  const id = Number(useParams().id);
  const { isAdmin } = useAuth();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const request = useQuery({ queryKey: ["doctor-requests", id], queryFn: () => requestsApi.get(id) });
  const r = request.data;
  usePageContext({ page: "doctors", title: r ? `Demande de fiche : ${r.doctor_name}` : "Demande de fiche" });

  // Fiche visée : la fiche la plus ressemblante si elle est probable, sinon une nouvelle fiche
  const [target, setTarget] = useState<Target | null>(null);
  const [checked, setChecked] = useState<Record<number, string[]>>({});
  const [rejectOpen, setRejectOpen] = useState(false);
  const [reason, setReason] = useState("");

  useEffect(() => {
    if (!r || target) return;
    if (r.kind === "modification" && r.target_doctor_id) {
      // Modification : la fiche visée est connue, tout ce qui change est coché
      setTarget({ kind: "update", doctorId: r.target_doctor_id });
      setChecked({ [r.target_doctor_id]: r.changes.filter((f) => f.selected).map((f) => f.field) });
      return;
    }
    const best = r.candidates[0];
    setTarget(best && best.level !== "possible" ? { kind: "update", doctorId: best.doctor_id } : { kind: "create" });
    setChecked(Object.fromEntries(r.candidates.map((c) => [c.doctor_id, c.comparison.filter((f) => f.selected).map((f) => f.field)])));
  }, [r, target]);

  /** Lignes du tableau pour une fiche : ce qui change (modification) ou la comparaison avec un doublon. */
  const rowsFor = (doctorId: number): FieldComparison[] =>
    r?.kind === "modification" ? r.changes : (r?.candidates.find((c) => c.doctor_id === doctorId)?.comparison ?? []);
  const targetId = target?.kind === "update" ? target.doctorId : null;
  const targetName = r?.kind === "modification" ? r.target_doctor_name : r?.candidates.find((c) => c.doctor_id === targetId)?.doctor_name;
  const fields = targetId !== null ? (checked[targetId] ?? []) : [];

  /** Après une décision : demande suivante dans la file, sinon retour à la file. */
  const afterDecision = async (message: string, description: string) => {
    toast.success(message, { description });
    await queryClient.invalidateQueries({ queryKey: ["doctor-requests"] });
    queryClient.invalidateQueries({ queryKey: ["doctors"] });
    queryClient.invalidateQueries({ queryKey: ["doctor"] });
    const list = await queryClient.fetchQuery({ queryKey: ["doctor-requests"], queryFn: requestsApi.list });
    const next = list.find((x) => x.status === "en_attente" && x.id !== id);
    navigate(next ? `/demandes/${next.id}` : "/demandes");
  };

  const decide = useMutation({
    mutationFn: (action: "create" | "update" | "reject") => {
      if (action === "create") return requestsApi.create(id);
      if (action === "update") return requestsApi.update(id, targetId!, fields);
      return requestsApi.reject(id, reason.trim());
    },
    onSuccess: (out, action) => {
      setRejectOpen(false);
      if (action === "create") void afterDecision("Fiche créée", `${out.result_doctor_name} ajouté au portefeuille de ${out.delegue_name}.`);
      else if (action === "update")
        void afterDecision(r?.kind === "modification" ? "Modifications appliquées" : "Fiche mise à jour", `${out.result_doctor_name} : ${plural(out.applied_changes?.length ?? 0, "champ")} mis à jour.`);
      else void afterDecision("Demande refusée", `${out.delegue_name} verra le motif dans « Mes demandes ».`);
    },
    onError: (e: Error) => toast.error(e.message),
  });

  /** Coche ou décoche un champ (ville et quartier vont ensemble). */
  const onCheck = (doctorId: number, field: string, on: boolean) =>
    setChecked((prev) => {
      const linked = field === "city" || field === "district" ? ["city", "district"] : [field];
      const current = new Set(prev[doctorId] ?? []);
      const available = new Set(rowsFor(doctorId).filter((f) => f.action !== "identique").map((f) => f.field));
      for (const f of linked) if (available.has(f)) (on ? current.add(f) : current.delete(f));
      return { ...prev, [doctorId]: [...current] };
    });

  if (request.isLoading) return <LoadingState />;
  if (request.isError || !r) return <ErrorState error={request.error} onRetry={() => request.refetch()} />;

  const pending = r.status === "en_attente";
  const canDecide = isAdmin && pending;
  const status = REQUEST_STATUS[r.status];

  return (
    <div className={cn(canDecide && "pb-24 lg:pb-20")}>
      <PageHeader
        backTo="/demandes"
        backLabel={isAdmin ? "Demandes de fiches" : "Mes demandes"}
        title={r.doctor_name}
        description={
          <span className="flex flex-wrap items-center gap-2">
            Demande de {r.delegue_name} ({r.delegue_region}), le {formatDateTime(r.created_at)}.
            <StatusPill dot={status.dot} label={status.label} />
          </span>
        }
        actions={
          isAdmin && (
            <Button
              variant="outline"
              onClick={() => requestsApi.exportCreationTable(r.id).catch((e: Error) => toast.error(e.message))}
            >
              <FileSpreadsheet /> Exporter (tableau de création)
            </Button>
          )
        }
      />

      <div className="grid gap-5 xl:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
        <Submitted r={r} />

        <div className="space-y-5">
          {!pending && <Outcome r={r} />}
          {canDecide && r.kind === "modification" && (
            <EditDecision r={r} checked={checked[r.target_doctor_id ?? 0] ?? []} onCheck={(field, on) => onCheck(r.target_doctor_id!, field, on)} />
          )}
          {/* Le délégué relit sa demande de modification en attente (sans cases à cocher) */}
          {!canDecide && pending && r.kind === "modification" && <EditDecision r={r} checked={[]} readOnly />}
          {canDecide && r.kind === "creation" && (
            <Decision
              r={r}
              target={target}
              onTarget={setTarget}
              checked={checked}
              onCheck={onCheck}
            />
          )}
        </div>
      </div>

      {/* Barre de décision, toujours visible (au pouce sur tablette) */}
      {canDecide && target && (
        <div className="border-line shadow-pine/10 fixed inset-x-3 bottom-[4.5rem] z-20 flex flex-wrap items-center justify-end gap-2 rounded-xl border bg-white/95 p-3 shadow-lg backdrop-blur lg:right-6 lg:bottom-4 lg:left-[17.5rem]">
          <p className="text-muted-foreground mr-auto hidden text-[13px] md:block">
            {target.kind === "create"
              ? `Nouvelle fiche dans le portefeuille de ${r.delegue_name}.`
              : targetName && `Fiche de ${targetName} : ${plural(fields.length, "champ")} à ${r.kind === "modification" ? "modifier" : "reporter"}.`}
          </p>
          <Button variant="outline" className="min-h-10 border-rose-200 text-rose-700 hover:bg-rose-50 hover:text-rose-800" onClick={() => setRejectOpen(true)} disabled={decide.isPending}>
            <X /> Refuser
          </Button>
          {target.kind === "create" ? (
            <Button className="min-h-10" onClick={() => decide.mutate("create")} disabled={decide.isPending}>
              {decide.isPending ? <Loader2 className="animate-spin" /> : <FilePlus2 />} Créer la fiche
            </Button>
          ) : (
            <Button className="min-h-10" onClick={() => decide.mutate("update")} disabled={decide.isPending || fields.length === 0}>
              {decide.isPending ? <Loader2 className="animate-spin" /> : <GitMerge />}
              {/* Libellé court sur téléphone : les deux boutons tiennent sur une ligne */}
              <span className="sm:hidden">{r.kind === "modification" ? "Appliquer" : "Mettre à jour"}</span>
              <span className="hidden sm:inline">{r.kind === "modification" ? "Appliquer les modifications" : "Mettre à jour la fiche"}</span>
            </Button>
          )}
        </div>
      )}

      <Dialog open={rejectOpen} onOpenChange={setRejectOpen}>
        <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>Refuser la demande</DialogTitle>
            <DialogDescription>{r.delegue_name} lira ce motif dans « Mes demandes ». Choisissez un motif ou écrivez le vôtre.</DialogDescription>
          </DialogHeader>
          <div className="flex flex-wrap gap-2">
            {REJECT_REASONS.map((text) => (
              <button
                key={text}
                type="button"
                onClick={() => setReason(text)}
                className={cn(
                  "border-line hover:border-pine/50 cursor-pointer rounded-lg border px-3 py-2 text-left text-sm transition-colors",
                  reason === text ? "border-pine bg-mint-wash/60 text-ink" : "text-ink bg-white",
                )}
              >
                {text}
              </button>
            ))}
          </div>
          <Textarea aria-label="Motif du refus" value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} placeholder="Motif du refus" />
          <DialogFooter>
            <Button variant="outline" onClick={() => setRejectOpen(false)}>
              Annuler
            </Button>
            <Button className="bg-rose-700 hover:bg-rose-800" disabled={reason.trim().length < 3 || decide.isPending} onClick={() => decide.mutate("reject")}>
              {decide.isPending ? <Loader2 className="animate-spin" /> : <X />} Refuser la demande
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Ce que le délégué a soumis
// ---------------------------------------------------------------------------

function Submitted({ r }: { r: DoctorRequestDetail }) {
  if (r.kind === "modification") {
    return (
      <section className="border-line h-fit rounded-xl border bg-white">
        <div className="border-line flex flex-wrap items-center justify-between gap-2 border-b px-5 py-4">
          <h2 className="font-display text-ink text-[17px] font-semibold">Demande du délégué</h2>
          <DemoStatus status="direct" text="Bouton « Modifier » de la fiche" />
        </div>
        <div className="space-y-3 px-5 py-4 text-sm">
          <p className="text-ink">
            {r.delegue_name} a modifié la fiche de {r.target_doctor_name} et demande votre validation.
            Rien n'a encore changé dans la fiche.
          </p>
          {r.message && (
            <div>
              <p className="text-muted-foreground text-xs">Message de {r.delegue_name}</p>
              <p className="text-ink mt-1">« {r.message} »</p>
            </div>
          )}
          {r.target_doctor_id && (
            <Button variant="outline" size="sm" asChild>
              <Link to={`/medecins/${r.target_doctor_id}`} target="_blank" rel="noreferrer">
                <ExternalLink /> Voir la fiche actuelle
              </Link>
            </Button>
          )}
        </div>
      </section>
    );
  }
  return (
    <section className="border-line h-fit rounded-xl border bg-white">
      <div className="border-line flex flex-wrap items-center justify-between gap-2 border-b px-5 py-4">
        <h2 className="font-display text-ink text-[17px] font-semibold">Demande du délégué</h2>
        <DemoStatus status="direct" text={r.source === "carte_de_visite" ? "Lu sur la carte" : "Saisie manuelle"} />
      </div>
      <div className="grid gap-4 p-5 sm:grid-cols-2 xl:grid-cols-1">
        {r.image && (
          <img src={r.image} alt={`Carte de visite de ${r.doctor_name}`} className="border-line w-full rounded-lg border object-contain" />
        )}
        <dl className={cn("divide-line divide-y text-sm", !r.image && "sm:col-span-2 xl:col-span-1")}>
          {SUBMITTED_FIELDS.map(({ key, label }) => {
            const value = display(key, r.doctor[key]);
            if (!value) return null;
            return (
              <div key={key} className="flex justify-between gap-4 py-2">
                <dt className="text-muted-foreground shrink-0">{label}</dt>
                <dd className="text-ink text-right font-medium">
                  {value}
                  {r.uncertain_fields.includes(key) && (
                    <span className="ml-1.5 rounded bg-amber-100 px-1.5 py-px text-[11px] font-medium text-amber-800">deviné</span>
                  )}
                </dd>
              </div>
            );
          })}
        </dl>
      </div>
      {r.message && (
        <div className="border-line border-t px-5 py-4">
          <p className="text-muted-foreground text-xs">Message de {r.delegue_name}</p>
          <p className="text-ink mt-1 text-sm">« {r.message} »</p>
        </div>
      )}
      {r.raw_text && (
        <details className="border-line border-t px-5 py-3 text-sm">
          <summary className="text-ink cursor-pointer font-medium">Texte lu sur la carte</summary>
          <pre className="bg-paper text-ink mt-2 rounded-md p-3 font-sans text-[13px] whitespace-pre-wrap">{r.raw_text}</pre>
        </details>
      )}
    </section>
  );
}

// ---------------------------------------------------------------------------
// Décision de l'administrateur
// ---------------------------------------------------------------------------

function Decision({
  r,
  target,
  onTarget,
  checked,
  onCheck,
}: {
  r: DoctorRequestDetail;
  target: Target | null;
  onTarget: (t: Target) => void;
  checked: Record<number, string[]>;
  onCheck: (doctorId: number, field: string, on: boolean) => void;
}) {
  return (
    <section className="border-line rounded-xl border bg-white">
      <div className="border-line flex flex-wrap items-center justify-between gap-2 border-b px-5 py-4">
        <div>
          <h2 className="font-display text-ink text-[17px] font-semibold">
            {r.candidates.length > 0 ? `Fiches qui ressemblent (${r.candidates.length})` : "Aucune fiche ne ressemble à cette demande"}
          </h2>
          <p className="text-muted-foreground text-[13px]">
            {r.candidates.length > 0
              ? "Choisissez la fiche à mettre à jour, ou créez une nouvelle fiche si ce n'est pas le même médecin."
              : "Recherche faite dans toutes les fiches (orthographes, téléphones, e-mails et adresses comparés)."}
          </p>
        </div>
        <DemoStatus status="direct" text="Doublons cherchés maintenant" />
      </div>

      <div className="space-y-3 p-4 sm:p-5" role="radiogroup" aria-label="Fiche visée par la demande">
        {r.candidates.map((c) => {
          const active = target?.kind === "update" && target.doctorId === c.doctor_id;
          return (
            <div key={c.doctor_id} className={cn("rounded-xl border transition-colors", active ? "border-pine ring-mint ring-2" : "border-line")}>
              <button
                type="button"
                role="radio"
                aria-checked={active}
                onClick={() => onTarget({ kind: "update", doctorId: c.doctor_id })}
                className="flex w-full cursor-pointer items-start gap-3 p-4 text-left"
              >
                <Radio on={active} />
                <span className="min-w-0 flex-1 space-y-1">
                  <span className="flex flex-wrap items-center gap-2">
                    <span className="text-ink font-semibold">Mettre à jour {c.doctor_name}</span>
                    <StatusPill dot={LEVEL[c.level].dot} label={LEVEL[c.level].label} />
                  </span>
                  <span className="text-muted-foreground block text-sm">
                    {c.specialty} à {c.city}, {c.district}. Suivi par {c.delegue_name}.
                  </span>
                  <span className="text-ink block text-sm">{c.reasons.map((x) => x[0].toUpperCase() + x.slice(1)).join(". ")}.</span>
                </span>
              </button>
              {active && (
                <div className="border-line border-t px-4 pt-3 pb-4">
                  <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                    <p className="text-ink text-sm font-medium">Champs à reporter dans la fiche</p>
                    <Button variant="ghost" size="sm" className="text-pine h-8" asChild>
                      <Link to={`/medecins/${c.doctor_id}`} target="_blank" rel="noreferrer">
                        <ExternalLink /> Voir la fiche
                      </Link>
                    </Button>
                  </div>
                  <Comparison rows={c.comparison} checked={checked[c.doctor_id] ?? []} onCheck={(field, on) => onCheck(c.doctor_id, field, on)} />
                </div>
              )}
            </div>
          );
        })}

        <button
          type="button"
          role="radio"
          aria-checked={target?.kind === "create"}
          onClick={() => onTarget({ kind: "create" })}
          className={cn(
            "flex w-full cursor-pointer items-start gap-3 rounded-xl border p-4 text-left transition-colors",
            target?.kind === "create" ? "border-pine ring-mint ring-2" : "border-line",
          )}
        >
          <Radio on={target?.kind === "create"} />
          <span>
            <span className="text-ink block font-semibold">{r.candidates.length > 0 ? "C'est un autre médecin : créer une nouvelle fiche" : "Créer la fiche"}</span>
            <span className="text-muted-foreground block text-sm">
              Le médecin entre dans le portefeuille de {r.delegue_name}, hors cible tant qu'il n'est pas ciblé.
            </span>
          </span>
        </button>
      </div>
    </section>
  );
}

/** Demande de modification : ce qui change dans la fiche, champ par champ. */
function EditDecision({ r, checked, onCheck, readOnly }: {
  r: DoctorRequestDetail;
  checked: string[];
  onCheck?: (field: string, on: boolean) => void;
  readOnly?: boolean;
}) {
  return (
    <section className="border-line rounded-xl border bg-white">
      <div className="border-line flex flex-wrap items-center justify-between gap-2 border-b px-5 py-4">
        <div>
          <h2 className="font-display text-ink text-[17px] font-semibold">Modifications demandées ({r.changes.length})</h2>
          <p className="text-muted-foreground text-[13px]">
            {readOnly
              ? "Ce que vous avez demandé de changer. L'administrateur CRM peut tout accepter, ou seulement une partie."
              : "Décochez ce que vous ne voulez pas appliquer à la fiche."}
          </p>
        </div>
        <DemoStatus status="direct" text="Comparé à la fiche actuelle" />
      </div>
      <div className="p-4 sm:p-5">
        {r.changes.length === 0 ? (
          <p className="text-ink text-sm">La fiche est déjà comme le délégué le demande : rien à modifier.</p>
        ) : (
          <Comparison rows={r.changes} checked={checked} onCheck={onCheck ?? (() => {})} readOnly={readOnly} />
        )}
      </div>
    </section>
  );
}

function Radio({ on }: { on: boolean }) {
  return (
    <span aria-hidden className={cn("mt-0.5 flex size-5 shrink-0 items-center justify-center rounded-full border-2", on ? "border-pine" : "border-line")}>
      {on && <span className="bg-pine size-2.5 rounded-full" />}
    </span>
  );
}

/** Tableau champ par champ : fiche actuelle / demande, avec une case à cocher par champ modifiable. */
function Comparison({ rows, checked, onCheck, readOnly }: {
  rows: FieldComparison[];
  checked: string[];
  onCheck: (field: string, on: boolean) => void;
  readOnly?: boolean;
}) {
  return (
    <div className="border-line overflow-hidden rounded-lg border">
      <table className="w-full text-sm">
        <thead className="bg-paper text-muted-foreground text-left text-xs">
          <tr>
            <th className="w-10 px-3 py-2 font-medium">
              <span className="sr-only">Reporter</span>
            </th>
            <th className="px-2 py-2 font-medium">Champ</th>
            <th className="hidden px-2 py-2 font-medium sm:table-cell">Fiche actuelle</th>
            <th className="hidden px-2 py-2 font-medium sm:table-cell">Demande</th>
          </tr>
        </thead>
        <tbody className="divide-line divide-y">
          {rows.map((row) => {
            const editable = row.action !== "identique" && !readOnly;
            const on = checked.includes(row.field);
            const id = `champ-${row.field}`;
            return (
              <tr key={row.field} className={cn(on && "bg-mint-wash/40")}>
                <td className="px-3 py-2.5 align-top">
                  {readOnly ? (
                    <span aria-hidden className="bg-pine mt-2 block size-1.5 rounded-full" />
                  ) : editable ? (
                    <Checkbox id={id} checked={on} onCheckedChange={(v) => onCheck(row.field, v === true)} className="size-5" aria-label={`Reporter ${row.label}`} />
                  ) : (
                    <Check className="text-muted-foreground size-4" aria-label="Identique" />
                  )}
                </td>
                <td className="px-2 py-2.5 align-top">
                  <label htmlFor={editable ? id : undefined} className={cn("text-ink block font-medium", editable && "cursor-pointer")}>
                    {row.label}
                  </label>
                  <span className={cn("mt-1 inline-block rounded border px-1.5 py-px text-[11px] font-medium", ACTION[row.action].className)}>
                    {ACTION[row.action].label}
                  </span>
                  {/* Sur téléphone : les deux valeurs l'une sous l'autre */}
                  <span className="mt-1.5 block space-y-0.5 text-[13px] sm:hidden">
                    <span className={cn("block break-words", on ? "text-muted-foreground line-through" : "text-ink")}>
                      Fiche : {row.current_display || "vide"}
                    </span>
                    <span className={cn("block break-words", on ? "text-ink font-medium" : "text-muted-foreground")}>
                      Demande : {row.proposed_display || "vide"}
                    </span>
                  </span>
                </td>
                <td className={cn("hidden px-2 py-2.5 align-top break-words sm:table-cell", on ? "text-muted-foreground line-through" : "text-ink")}>
                  {row.current_display || <span className="text-muted-foreground italic">vide</span>}
                </td>
                <td className={cn("hidden px-2 py-2.5 align-top break-words sm:table-cell", on ? "text-ink font-medium" : "text-muted-foreground")}>
                  {row.proposed_display || <span className="text-muted-foreground italic">vide</span>}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {rows.some((x) => x.action === "orthographe") && (
        <p className="text-muted-foreground border-line border-t px-3 py-2 text-xs">
          Le nom garde par défaut l'orthographe de la fiche ; celle de la carte est notée dans les notes. L'ancien téléphone est aussi noté.
        </p>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Demande déjà traitée
// ---------------------------------------------------------------------------

function Outcome({ r }: { r: DoctorRequest }) {
  return (
    <section className={cn("rounded-xl border px-5 py-4", r.status === "refusee" ? "border-rose-200 bg-rose-50" : "border-pine/30 bg-mint-wash/50")}>
      <h2 className="font-display text-ink text-[17px] font-semibold">
        {r.status === "refusee"
          ? "Demande refusée"
          : r.decision === "creation"
            ? "Fiche créée"
            : r.kind === "modification"
              ? "Modifications appliquées"
              : "Fiche existante mise à jour"}
      </h2>
      <p className="text-ink mt-1 text-sm">
        Par {r.reviewer_name}
        {r.reviewed_at && <>, le {formatDateTime(r.reviewed_at)}</>}.
      </p>
      {r.rejection_reason && (
        <p className="mt-2 text-sm text-rose-900">
          <span className="font-medium">Motif :</span> {r.rejection_reason}
        </p>
      )}
      {r.applied_changes && r.applied_changes.length > 0 && (
        <ul className="text-ink mt-2 space-y-0.5 text-sm">
          {r.applied_changes.map((c) => (
            <li key={c.label}>
              <span className="font-medium">{c.label}</span> : {c.old ? <>{c.old} remplacé par {c.new}</> : <>{c.new} ajouté</>}
            </li>
          ))}
        </ul>
      )}
      {r.doctor_id && (
        <Button variant="outline" size="sm" className="mt-3" asChild>
          <Link to={`/medecins/${r.doctor_id}`}>
            Voir la fiche de {r.result_doctor_name}
          </Link>
        </Button>
      )}
    </section>
  );
}
