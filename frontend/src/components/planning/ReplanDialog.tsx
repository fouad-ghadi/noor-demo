/**
 * ⚡ IA — « Imprévu ? Réorganiser ma journée » (backend : week_planner.replan_day).
 *
 * Le délégué indique ce qui se passe :
 *   - un médecin annule : les rendez-vous CONFIRMÉS ne bougent jamais ; la place libérée est proposée à un médecin
 *     ciblé près du trajet (note d'arbitrage affichée), les visites non confirmées qui suivent sont remises dans
 *     l'ordre du trajet le plus court, et un nouveau rendez-vous est proposé au médecin qui annule ;
 *   - un retard (embouteillage, attente chez un médecin) : la suite est décalée, ce qui ne tient plus est reporté ;
 *   - un médecin absent : ses visites sont reportées au prochain jour où il reçoit ;
 *   - une journée interrompue (urgence, panne, maladie) : tout le reste est reporté, médecin par médecin.
 * NOOR propose les changements, chacun avec son pourquoi. Le délégué décoche ce qu'il ne veut pas, puis valide.
 * Le bouton « Confirmé » de chaque visite marque un rendez-vous confirmé avec le cabinet.
 */
import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, CalendarClock, CalendarPlus, Car, Clock, Loader2, Lock, LockOpen, PhoneOff, UserX, Zap } from "lucide-react";
import { toast } from "sonner";

import { aiApi, type ReplanItem, type ReplanMove, type ReplanProposal, type ReplanReason } from "@/api/ai";
import { api } from "@/api/client";
import type { Visit } from "@/api/types";
import { ArbitrationScore } from "@/components/planning/ArbitrationScore";
import { DemoStatusLegend } from "@/components/shared/DemoStatusLegend";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { invalidateVisitData } from "@/hooks/queries";
import { formatLongDay, formatTime, toApiDate, toApiDateTime } from "@/lib/format";
import { cn } from "@/lib/utils";

const REASONS: { value: ReplanReason; label: string; hint: string; icon: typeof Clock }[] = [
  { value: "annulation", label: "Un médecin annule", hint: "Les rendez-vous confirmés ne bougent pas", icon: PhoneOff },
  { value: "retard", label: "Je suis en retard", hint: "La suite de la journée est décalée", icon: Clock },
  { value: "medecin_absent", label: "Un médecin est absent", hint: "Sa visite est reportée", icon: UserX },
  { value: "journee_interrompue", label: "Je dois arrêter ma journée", hint: "Urgence, panne, maladie…", icon: Zap },
];
const DELAYS = [15, 30, 45, 60, 90, 120];
const km = (n: number) => n.toLocaleString("fr-FR", { maximumFractionDigits: 1 });

/** Clé stable d'un changement proposé (une visite ajoutée n'a pas encore d'identifiant). */
const moveKey = (m: ReplanMove) => `${m.kind}-${m.visit_id ?? m.doctor_id}-${m.new_at ?? ""}`;

/** Changement proposé → ce que le serveur doit faire à la validation. */
function toItem(m: ReplanMove): ReplanItem {
  if (m.kind === "annulee") return { kind: "annuler", visit_id: m.visit_id };
  if (m.kind === "ajoutee") return { kind: "ajouter", doctor_id: m.doctor_id, planned_at: m.new_at };
  return { kind: "deplacer", visit_id: m.visit_id, planned_at: m.new_at };
}

export function ReplanDialog({ open, onOpenChange, day }: { open: boolean; onOpenChange: (o: boolean) => void; day?: Date }) {
  const queryClient = useQueryClient();
  const target = day ?? new Date();
  const dayKey = toApiDate(target);
  const [reason, setReason] = useState<ReplanReason>("annulation");
  const [delay, setDelay] = useState(30);
  const [chosen, setChosen] = useState<number[]>([]);
  const [proposal, setProposal] = useState<ReplanProposal | null>(null);
  const [dropped, setDropped] = useState<Set<string>>(new Set());

  useEffect(() => {
    if (open) {
      setProposal(null);
      setChosen([]);
      setDropped(new Set());
    }
  }, [open]);

  // Visites encore planifiées ce jour-là (pour choisir le médecin qui annule ou qui est absent)
  const visitsKey = ["visits", { replan: dayKey }];
  const visits = useQuery({
    queryKey: visitsKey,
    queryFn: () =>
      api.visits({ start: `${dayKey}T00:00:00`, end: toApiDateTime(new Date(target.getFullYear(), target.getMonth(), target.getDate() + 1)), status: "planifiee" }),
    enabled: open,
  });
  const planned = (visits.data ?? []).filter((v) => !v.report_pending);
  const needsVisits = reason === "medecin_absent" || reason === "annulation";

  // Rendez-vous confirmé avec le cabinet (ou non) : le copilote ne déplacera jamais un rendez-vous confirmé
  const confirmVisit = useMutation({
    mutationFn: (v: Visit) => api.confirmVisit(v.id, !v.confirmed),
    onSuccess: (updated) => {
      queryClient.setQueryData<Visit[]>(visitsKey, (list) => list?.map((v) => (v.id === updated.id ? updated : v)));
      invalidateVisitData(queryClient);
    },
    onError: (e: Error) => toast.error(e.message),
  });

  const propose = useMutation({
    mutationFn: () =>
      aiApi.replanDay({ day: dayKey, reason, delay_min: reason === "retard" ? delay : 0, visit_ids: needsVisits ? chosen : [] }),
    onSuccess: (p) => {
      setProposal(p);
      setDropped(new Set());
    },
    onError: (e: Error) => toast.error(e.message),
  });

  const keptMoves = proposal ? proposal.moves.filter((m) => m.required || !dropped.has(moveKey(m))) : [];
  const apply = useMutation({
    mutationFn: () => aiApi.applyReplan(keptMoves.map(toItem)),
    onSuccess: () => {
      invalidateVisitData(queryClient);
      const added = keptMoves.filter((m) => m.kind === "ajoutee").length;
      const moved = keptMoves.filter((m) => m.kind === "decalee" || m.kind === "reportee").length;
      const cancelled = keptMoves.filter((m) => m.kind === "annulee").length;
      const parts = [
        cancelled && `${cancelled} annulée${cancelled > 1 ? "s" : ""}`,
        moved && `${moved} déplacée${moved > 1 ? "s" : ""}`,
        added && `${added} ajoutée${added > 1 ? "s" : ""}`,
      ].filter(Boolean);
      toast.success(`Journée réorganisée : ${parts.join(", ")}`, { description: "Votre planning est à jour." });
      onOpenChange(false);
    },
    onError: (e: Error) => toast.error(e.message),
  });

  const toggle = (key: string) =>
    setDropped((d) => {
      const next = new Set(d);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle className="font-display flex items-center gap-2 text-xl">
            <CalendarClock className="text-pine size-5" /> Imprévu : réorganiser ma journée
          </DialogTitle>
          <DialogDescription className="first-letter:uppercase">
            {formatLongDay(target)}. NOOR propose une nouvelle organisation, vous validez.
          </DialogDescription>
        </DialogHeader>

        {!proposal && (
          <div className="space-y-4">
            <div className="grid grid-cols-2 gap-2" role="radiogroup" aria-label="Que se passe-t-il ?">
              {REASONS.map((r) => (
                <button
                  key={r.value}
                  type="button"
                  role="radio"
                  aria-checked={reason === r.value}
                  onClick={() => {
                    setReason(r.value);
                    setChosen([]);
                  }}
                  className={cn(
                    "border-line flex min-h-11 cursor-pointer flex-col items-start gap-1 rounded-xl border p-3 text-left transition-colors",
                    reason === r.value ? "border-pine bg-mint-wash" : "hover:bg-mint-wash/50 bg-white",
                  )}
                >
                  <r.icon className="text-pine size-4" />
                  <span className="text-ink text-sm font-medium">{r.label}</span>
                  <span className="text-muted-foreground text-xs">{r.hint}</span>
                </button>
              ))}
            </div>

            {reason === "retard" && (
              <div className="space-y-2">
                <Label>Retard estimé</Label>
                <div className="flex flex-wrap gap-1.5">
                  {DELAYS.map((d) => (
                    <button
                      key={d}
                      type="button"
                      aria-pressed={delay === d}
                      onClick={() => setDelay(d)}
                      className={cn(
                        "min-h-9 cursor-pointer rounded-full border px-3 py-1.5 text-sm",
                        delay === d ? "border-pine bg-pine text-white" : "border-line hover:bg-mint-wash bg-white",
                      )}
                    >
                      {d < 60 ? `${d} min` : `${Math.floor(d / 60)} h${d % 60 ? ` ${d % 60}` : ""}`}
                    </button>
                  ))}
                </div>
              </div>
            )}

            {needsVisits && (
              <div className="space-y-2">
                <Label>{reason === "annulation" ? "Quel médecin annule ?" : "Quelle visite ?"}</Label>
                {reason === "annulation" && (
                  <p className="text-muted-foreground text-xs">
                    Un rendez-vous <span className="text-ink font-medium">confirmé</span> avec le cabinet garde toujours son heure.
                    Touchez « Confirmé » pour changer son état.
                  </p>
                )}
                {planned.length === 0 && <p className="text-muted-foreground text-sm">Aucune visite encore prévue ce jour-là.</p>}
                <ul className="space-y-1.5">
                  {planned.map((v) => (
                    <li key={v.id} className="border-line flex items-center gap-2 rounded-lg border bg-white pr-2 text-sm">
                      <label className="flex min-h-11 min-w-0 flex-1 cursor-pointer items-center gap-3 py-2 pl-3">
                        <Checkbox
                          checked={chosen.includes(v.id)}
                          onCheckedChange={(c) => setChosen((a) => (c === true ? [...a, v.id] : a.filter((x) => x !== v.id)))}
                        />
                        <span className="tabular w-11 font-medium">{formatTime(v.planned_at)}</span>
                        <span className="text-ink min-w-0 flex-1 truncate">{v.doctor_name}</span>
                        <span className="text-muted-foreground hidden text-xs sm:inline">{v.doctor_district}</span>
                      </label>
                      <button
                        type="button"
                        aria-pressed={v.confirmed}
                        onClick={() => confirmVisit.mutate(v)}
                        disabled={confirmVisit.isPending}
                        title={v.confirmed ? "Rendez-vous confirmé avec le cabinet" : "Rendez-vous non confirmé"}
                        className={cn(
                          "flex min-h-9 shrink-0 cursor-pointer items-center gap-1 rounded-full border px-2.5 text-xs font-medium",
                          v.confirmed ? "border-pine bg-pine text-white" : "border-line text-muted-foreground hover:bg-mint-wash bg-white",
                        )}
                      >
                        {v.confirmed ? <Lock className="size-3.5" /> : <LockOpen className="size-3.5" />}
                        {v.confirmed ? "Confirmé" : "Non confirmé"}
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}

        {proposal && (
          <div className="space-y-3">
            <p className="border-line bg-mint-wash/50 text-ink rounded-lg border px-3 py-2 text-sm">
              <span className="font-medium">{proposal.reason_label}.</span> {proposal.summary}
              {proposal.unchanged > 0 && ` ${proposal.unchanged} visite${proposal.unchanged > 1 ? "s" : ""} ne bouge${proposal.unchanged > 1 ? "nt" : ""} pas.`}
            </p>
            {proposal.route_km_before !== null && proposal.route_km_after !== null && (
              <p className="text-ink flex items-center gap-1.5 text-xs">
                <Car className="text-pine size-3.5" /> Trajet de la journée : environ {km(proposal.route_km_before)} km avant,{" "}
                {km(proposal.route_km_after)} km après.
              </p>
            )}

            {proposal.locked.length > 0 && (
              <section>
                <h4 className="text-ink mb-1 text-sm font-medium">Rendez-vous confirmés, gardés à leur heure</h4>
                <ul className="border-line divide-line divide-y rounded-lg border bg-white">
                  {proposal.locked.map((l) => (
                    <li key={l.visit_id} className="flex items-center gap-3 px-3 py-2 text-sm">
                      <Lock className="text-pine size-4 shrink-0" aria-label="Confirmé" />
                      <span className="tabular w-11 font-medium">{formatTime(l.at)}</span>
                      <span className="text-ink min-w-0 flex-1 truncate">{l.doctor_name}</span>
                      <span className="text-muted-foreground text-xs">{l.district}</span>
                    </li>
                  ))}
                </ul>
              </section>
            )}

            {proposal.moves.length > 0 && (
              <section>
                {proposal.locked.length > 0 && <h4 className="text-ink mb-1 text-sm font-medium">Changements proposés</h4>}
                <ul className="space-y-1.5">
                  {proposal.moves.map((m) => (
                    <MoveRow key={moveKey(m)} move={m} on={m.required || !dropped.has(moveKey(m))} onToggle={() => toggle(moveKey(m))} />
                  ))}
                </ul>
              </section>
            )}

            {reason === "annulation" && (
              <DemoStatusLegend
                items={[
                  { status: "direct", text: "Réorganisation et note d'arbitrage du médecin proposé : calculées à l'instant." },
                  { status: "simule", text: "Rendez-vous confirmés : marqués dans la démo. Distances à vol d'oiseau × 1,3." },
                  { status: "a_integrer", text: "Confirmation venant du cabinet, message automatique aux cabinets concernés, GPS réel." },
                ]}
              />
            )}
          </div>
        )}

        <DialogFooter>
          {proposal ? (
            <>
              <Button variant="outline" onClick={() => setProposal(null)}>
                Changer le motif
              </Button>
              <Button onClick={() => apply.mutate()} disabled={!keptMoves.length || apply.isPending}>
                {apply.isPending && <Loader2 className="animate-spin" />} Valider {keptMoves.length} changement
                {keptMoves.length > 1 ? "s" : ""}
              </Button>
            </>
          ) : (
            <>
              <Button variant="outline" onClick={() => onOpenChange(false)}>
                Annuler
              </Button>
              <Button onClick={() => propose.mutate()} disabled={propose.isPending || (needsVisits && !chosen.length)}>
                {propose.isPending ? <Loader2 className="animate-spin" /> : <Zap />} Proposer une réorganisation
              </Button>
            </>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/** Une ligne de la proposition : annulation (obligatoire), déplacement ou visite ajoutée (à cocher). */
function MoveRow({ move: m, on, onToggle }: { move: ReplanMove; on: boolean; onToggle: () => void }) {
  const sameDayAdd = m.kind === "ajoutee" && m.breakdown;
  const when =
    m.kind === "annulee" ? null : m.kind === "decalee" || sameDayAdd ? formatTime(m.new_at!) : `${formatLongDay(m.new_at!)} à ${formatTime(m.new_at!)}`;
  const content = (
    <span className="min-w-0 flex-1">
      <span className="text-ink flex flex-wrap items-center gap-x-2 gap-y-1 text-sm font-medium">
        {m.doctor_name} <span className="text-muted-foreground text-xs font-normal">{m.district}</span>
        {m.kind === "annulee" && (
          <span className="flex items-center gap-1 rounded-full border border-rose-200 bg-rose-50 px-2 py-px text-[11px] font-medium text-rose-800">
            <span className="size-1.5 rounded-full bg-rose-500" /> Annulée
          </span>
        )}
        {m.kind === "ajoutee" && (
          <span className="bg-mint-wash text-pine flex items-center gap-1 rounded-full px-2 py-px text-[11px] font-medium">
            <CalendarPlus className="size-3" /> {sameDayAdd ? "Ajoutée à la place libérée" : "Nouveau rendez-vous"}
          </span>
        )}
      </span>
      <span className="text-ink mt-0.5 flex flex-wrap items-center gap-1.5 text-[13px]">
        {m.old_at && <span className={cn("text-muted-foreground", m.kind !== "annulee" && "line-through")}>{formatTime(m.old_at)}</span>}
        {m.old_at && when && <ArrowRight className="size-3.5" />}
        {when && <span className="font-medium first-letter:uppercase">{when}</span>}
      </span>
      <span className="text-muted-foreground mt-0.5 block text-xs">{m.why}.</span>
      {m.breakdown && <ArbitrationScore breakdown={m.breakdown} className="mt-0.5" />}
    </span>
  );
  if (m.required) {
    return <li className="border-line flex gap-3 rounded-lg border bg-white px-3 py-2.5">{content}</li>;
  }
  return (
    <li className={cn("border-line flex gap-3 rounded-lg border bg-white px-3 py-2.5", !on && "opacity-50")}>
      <Checkbox className="mt-1" checked={on} onCheckedChange={onToggle} aria-label={`Garder le changement pour ${m.doctor_name}`} />
      {content}
    </li>
  );
}
