/**
 * Détail d'une visite (clic dans le planning ou l'agenda du jour) + actions :
 * préparer la visite, rédiger le compte-rendu, déplacer, annuler / reporter, itinéraire, fiche médecin.
 */
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarClock, CalendarX2, ClipboardList, FileText, Lock, LockOpen, MapPin, Navigation, Stethoscope } from "lucide-react";
import { Link } from "react-router-dom";
import { toast } from "sonner";

import { aiApi } from "@/api/ai";
import { api } from "@/api/client";
import { ArbitrationScore } from "@/components/planning/ArbitrationScore";
import type { Visit } from "@/api/types";
import { SegmentBadge, VisitStatusBadge } from "@/components/shared/badges";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { invalidateVisitData } from "@/hooks/queries";
import { daysFromToday, formatLongDay, formatTime } from "@/lib/format";
import { cn } from "@/lib/utils";
import { VisitHistoryItem } from "./VisitHistory";

interface Props {
  visit: Visit | null;
  readOnly?: boolean;
  onOpenChange: (open: boolean) => void;
  onMove: (v: Visit) => void;
  onCancel: (v: Visit) => void;
  onPrepare?: (v: Visit) => void;
}

/** Lien d'itinéraire Google Maps vers le cabinet (pratique sur le terrain). */
export function directionsUrl(v: Pick<Visit, "doctor_latitude" | "doctor_longitude" | "doctor_address" | "doctor_city">) {
  const dest =
    v.doctor_latitude && v.doctor_longitude
      ? `${v.doctor_latitude},${v.doctor_longitude}`
      : encodeURIComponent(`${v.doctor_address}, ${v.doctor_city}`);
  return `https://www.google.com/maps/dir/?api=1&destination=${dest}`;
}

export function VisitDetailDialog({ visit, readOnly, onOpenChange, onMove, onCancel, onPrepare }: Props) {
  if (!visit) return null;
  const isPlanned = visit.status === "planifiee";
  // Compte-rendu possible pour une visite planifiée aujourd'hui ou dans le passé
  const canReport = isPlanned && daysFromToday(visit.planned_at) <= 0;

  return (
    <Dialog open={!!visit} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2.5 pr-6">
            <SegmentBadge segment={visit.doctor_segment} /> {visit.doctor_name}
          </DialogTitle>
          <DialogDescription>
            <span className="inline-block first-letter:uppercase">{formatLongDay(visit.planned_at)}</span> à{" "}
            <span className="text-ink font-medium">{formatTime(visit.planned_at)}</span>, {visit.doctor_specialty.toLowerCase()}
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-3 text-sm">
          <div className="flex items-start gap-2">
            <MapPin className="text-muted-foreground mt-0.5 size-4 shrink-0" />
            <span>
              {visit.doctor_address}
              <span className="text-muted-foreground">
                , {visit.doctor_district}, {visit.doctor_city}
              </span>
            </span>
          </div>
          {visit.status === "realisee" ? (
            <ol>
              <VisitHistoryItem visit={visit} readOnly />
            </ol>
          ) : (
            <div className="flex flex-wrap items-center gap-2">
              <VisitStatusBadge status={visit.status} pending={visit.report_pending} />
              {isPlanned && !visit.report_pending && (
                <ConfirmedToggle key={`${visit.id}-${visit.confirmed}`} visit={visit} readOnly={readOnly} />
              )}
              {visit.cancel_reason && <span className="text-muted-foreground text-xs">Motif : {visit.cancel_reason}</span>}
              {visit.notes && <p className="text-muted-foreground w-full text-xs">Objectif : {visit.notes}</p>}
              {isPlanned && !visit.report_pending && <VisitWhy visitId={visit.id} />}
            </div>
          )}
        </div>

        <div className="grid gap-2 sm:grid-cols-2">
          {!readOnly && (canReport || visit.status === "realisee") && (
            <Button asChild className="sm:col-span-2">
              <Link to={`/visites/${visit.id}/compte-rendu`}>
                <FileText /> {visit.status === "realisee" ? "Modifier le compte-rendu" : "Rédiger le compte-rendu"}
              </Link>
            </Button>
          )}
          {!readOnly && isPlanned && new Date(visit.planned_at) > new Date() && onPrepare && (
            <Button className="sm:col-span-2" onClick={() => onPrepare(visit)}>
              <ClipboardList /> Préparer la visite
            </Button>
          )}
          {!readOnly && isPlanned && (
            <>
              <Button variant="outline" onClick={() => onMove(visit)}>
                <CalendarClock /> Déplacer
              </Button>
              <Button variant="outline" className="text-rose-700 hover:text-rose-800" onClick={() => onCancel(visit)}>
                <CalendarX2 /> Annuler / reporter
              </Button>
            </>
          )}
          <Button variant="outline" asChild>
            <Link to={`/medecins/${visit.doctor_id}`}>
              <Stethoscope /> Fiche médecin
            </Link>
          </Button>
          <Button variant="outline" asChild>
            <a href={directionsUrl(visit)} target="_blank" rel="noreferrer">
              <Navigation /> Itinéraire
            </a>
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

/**
 * Rendez-vous confirmé avec le cabinet (ou non). « Imprévu ? » ne déplace jamais un rendez-vous confirmé.
 * Déplacer la visite le remet « non confirmé » (nouvelle heure à reconfirmer).
 */
function ConfirmedToggle({ visit, readOnly }: { visit: Visit; readOnly?: boolean }) {
  const queryClient = useQueryClient();
  const [confirmed, setConfirmed] = useState(visit.confirmed);
  const toggle = useMutation({
    mutationFn: () => api.confirmVisit(visit.id, !confirmed),
    onSuccess: (v) => {
      setConfirmed(v.confirmed);
      invalidateVisitData(queryClient);
      toast.success(v.confirmed ? "Rendez-vous confirmé" : "Rendez-vous à confirmer", {
        description: v.confirmed ? "Il gardera son heure en cas d'imprévu." : undefined,
      });
    },
    onError: (e: Error) => toast.error(e.message),
  });
  if (readOnly) {
    return confirmed ? (
      <span className="text-pine flex items-center gap-1 text-xs font-medium">
        <Lock className="size-3.5" /> RDV confirmé
      </span>
    ) : null;
  }
  return (
    <button
      type="button"
      aria-pressed={confirmed}
      onClick={() => toggle.mutate()}
      disabled={toggle.isPending}
      className={cn(
        "flex min-h-8 cursor-pointer items-center gap-1 rounded-full border px-2.5 text-xs font-medium",
        confirmed ? "border-pine bg-pine text-white" : "border-line text-muted-foreground hover:bg-mint-wash bg-white",
      )}
    >
      {confirmed ? <Lock className="size-3.5" /> : <LockOpen className="size-3.5" />}
      {confirmed ? "RDV confirmé" : "Marquer le RDV comme confirmé"}
    </button>
  );
}

/** « Pourquoi cette visite ? » : note du copilote (ciblage, fréquence, proximité), comme dans « Remplir ma semaine ». */
function VisitWhy({ visitId }: { visitId: number }) {
  const why = useQuery({ queryKey: ["visit-arbitration", visitId], queryFn: () => aiApi.visitArbitration(visitId) });
  if (!why.data) return null;
  return (
    <div className="border-line bg-mint-wash/40 w-full rounded-lg border px-3 py-2">
      <p className="text-ink text-xs">
        <span className="font-medium">Pourquoi cette visite : </span>
        {why.data.arbitration}.
      </p>
      <ArbitrationScore breakdown={why.data.breakdown} />
    </div>
  );
}
