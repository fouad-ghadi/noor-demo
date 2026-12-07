/**
 * Fiche médecin : informations, statut de prescription par produit,
 * prochaine visite, réceptivité par créneau et historique complet des visites.
 */
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  ArrowLeft,
  Building2,
  CalendarPlus,
  CalendarDays,
  ClipboardList,
  Clock,
  Mail,
  MapPin,
  Pencil,
  Phone,
  Printer,
  UserRound,
  Users,
} from "lucide-react";
import { Link, useParams } from "react-router-dom";

import { api } from "@/api/client";
import { requestsApi } from "@/api/doctorRequests";
import type { DoctorDetail } from "@/api/types";
import { useAuth } from "@/auth/AuthContext";
import { usePageContext } from "@/components/assistant/AssistantContext";
import { FrequencyBadge, PrescribingBadge, SegmentBadge } from "@/components/shared/badges";
import { EmptyState, ErrorState, LoadingState } from "@/components/shared/states";
import { ZelligeField } from "@/components/brand/ZelligeField";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { PotentialCard } from "@/components/doctors/PotentialCard";
import { PlanVisitDialog } from "@/components/visits/PlanVisitDialog";
import { VisitPrepSheet } from "@/components/visits/VisitPrepSheet";
import { VisitHistory } from "@/components/visits/VisitHistory";
import { useProducts } from "@/hooks/queries";
import { formatDate, formatDateTime, formatLongDay, formatShortDate, formatTime, initials, plural } from "@/lib/format";
import { FREQUENCY, OUT_OF_TARGET, PRACTICE_TYPE, SEGMENT, SOURCE, TIME_SLOT, receptionText } from "@/lib/labels";
import { cn } from "@/lib/utils";

export function DoctorDetailPage() {
  const id = Number(useParams().id);
  const { isSupervisor, user } = useAuth();
  // Délégué : une demande de modification de cette fiche attend-elle l'administrateur CRM ?
  const requests = useQuery({ queryKey: ["doctor-requests"], queryFn: requestsApi.list, enabled: user?.role === "delegue" });
  const pendingEdit = requests.data?.find((r) => r.status === "en_attente" && r.target_doctor_id === id);
  const [planOpen, setPlanOpen] = useState(false);
  const [prepOpen, setPrepOpen] = useState(false);
  const doctor = useQuery({ queryKey: ["doctor", id], queryFn: () => api.doctor(id) });

  const d = doctor.data;
  const name = d ? `Dr ${d.first_name} ${d.last_name}` : "Médecin";
  usePageContext({ page: "doctor_detail", title: name, doctorId: id });

  if (doctor.isLoading) return <LoadingState />;
  if (doctor.isError || !d) return <ErrorState error={doctor.error} onRetry={() => doctor.refetch()} />;

  const now = new Date();
  const history = d.visits.filter((v) => v.status !== "planifiee" || new Date(v.planned_at) < now);
  const upcoming = d.visits.filter((v) => v.status === "planifiee" && new Date(v.planned_at) >= now).reverse();

  return (
    <>
      <Link to="/medecins" className="text-muted-foreground hover:text-foreground mb-3 inline-flex items-center gap-1 text-sm">
        <ArrowLeft className="size-4" /> Médecins
      </Link>

      {pendingEdit && (
        <p className="mb-4 flex flex-wrap items-center gap-x-2 gap-y-1 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-950">
          <span aria-hidden className="size-1.5 rounded-full bg-amber-400" />
          Votre demande de modification du {formatDateTime(pendingEdit.created_at)} attend la validation de l'administrateur CRM.
          <Link to={`/demandes/${pendingEdit.id}`} className="font-medium underline underline-offset-2">
            Voir la demande
          </Link>
        </p>
      )}

      {/* En-tête « fiche » : monogramme, identité, actions, puis les chiffres clés sur un filet */}
      <section className="border-line mb-5 overflow-hidden rounded-xl border bg-white lg:mb-6">
        <div className="flex flex-col gap-4 p-5 sm:flex-row sm:items-center lg:p-6">
          <div className="flex min-w-0 flex-1 items-center gap-4">
            {/* Monogramme : tuile vert pin au motif zellige (même signature que la connexion) */}
            <span className="bg-pine font-display text-mint relative isolate flex size-16 shrink-0 items-center justify-center overflow-hidden rounded-2xl text-2xl font-semibold tracking-tight lg:size-20 lg:text-[1.75rem]">
              <ZelligeField className="-z-10" interactive={false} intensity={0.7} />
              {initials(name)}
            </span>
            <div className="min-w-0">
              <h1 className="font-display text-ink text-[1.6rem] leading-tight font-semibold tracking-[-0.02em] lg:text-[2rem]">
                <span className="line-mask">
                  <span className="line-reveal">{name}</span>
                </span>
              </h1>
              <p className="text-muted-foreground mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-[15px]">
                <SegmentBadge segment={d.segment} className="size-5 text-[11px]" />
                <FrequencyBadge frequency={d.frequency} />
                <span>
                  {d.specialty}, {PRACTICE_TYPE[d.practice_type].toLowerCase()}, {d.district}
                </span>
              </p>
            </div>
          </div>
          <div className="flex flex-wrap gap-2">
            {d.phone && (
              <Button variant="outline" asChild className="sm:hidden">
                <a href={`tel:${d.phone.replace(/[^\d+]/g, "")}`}>
                  <Phone /> Appeler
                </a>
              </Button>
            )}
            <Button variant="outline" asChild>
              <Link to={`/medecins/${d.id}/modifier`}>
                <Pencil /> Modifier
              </Link>
            </Button>
            {!isSupervisor && (
              <Button variant="outline" onClick={() => setPrepOpen(true)}>
                <ClipboardList /> Préparer la visite
              </Button>
            )}
            {!isSupervisor && (
              <Button onClick={() => setPlanOpen(true)}>
                <CalendarPlus /> Planifier une visite
              </Button>
            )}
          </div>
        </div>
        <dl className="border-line bg-line grid grid-cols-3 gap-px border-t">
          <MiniStat label="Visites réalisées" value={String(d.visits_count)} />
          <MiniStat
            label="Dernière visite"
            value={d.days_since_last_visit === null ? "Jamais" : d.days_since_last_visit === 0 ? "Aujourd'hui" : `il y a ${d.days_since_last_visit} j`}
            tone={d.days_since_last_visit === null || d.days_since_last_visit > 30 ? "warning" : "default"}
          />
          <MiniStat label="Prochaine visite" value={d.next_visit ? formatShortDate(d.next_visit.planned_at) : "Non planifiée"} />
        </dl>
      </section>

      <div className="grid gap-5 lg:grid-cols-3">
        {/* Colonne gauche : infos */}
        <div className="space-y-5">
          <InfoCard doctor={d} />
          <PotentialCard doctorId={d.id} readOnly={isSupervisor} />
          <ReceptivityCard doctor={d} />
        </div>

        {/* Colonne droite : prochaine visite, prescriptions, historique */}
        <div className="space-y-5 lg:col-span-2">
          {upcoming.length > 0 && (
            <Card className="border-mint bg-mint-wash/60">
              <CardHeader className="border-mint">
                <CardTitle>Visites planifiées</CardTitle>
              </CardHeader>
              <CardContent className="space-y-2">
                {upcoming.map((v) => (
                  <div key={v.id} className="border-mint/60 flex items-center justify-between rounded-lg border bg-white px-3 py-2 text-sm">
                    <span className="first-letter:uppercase">
                      {formatLongDay(v.planned_at)} à <strong>{formatTime(v.planned_at)}</strong>
                    </span>
                    {v.notes && <span className="text-muted-foreground hidden truncate pl-3 text-xs sm:block">{v.notes}</span>}
                  </div>
                ))}
              </CardContent>
            </Card>
          )}

          <PrescriptionsCard doctor={d} />

          <Card>
            <CardHeader>
              <CardTitle>Historique des visites</CardTitle>
              <CardDescription>{plural(history.length, "visite")}, de la plus récente à la plus ancienne</CardDescription>
            </CardHeader>
            <CardContent>
              {history.length === 0 ? (
                <EmptyState title="Aucune visite pour l'instant" />
              ) : (
                <VisitHistory visits={history} readOnly={isSupervisor} />
              )}
            </CardContent>
          </Card>
        </div>
      </div>

      <VisitPrepSheet doctorId={prepOpen ? d.id : null} onOpenChange={setPrepOpen} />
      <PlanVisitDialog
        open={planOpen}
        onOpenChange={setPlanOpen}
        doctor={{ id: d.id, name, preferred_slot: d.preferred_slot }}
      />
    </>
  );
}

function MiniStat({ label, value, tone = "default" }: { label: string; value: string; tone?: "default" | "warning" }) {
  return (
    <div className="bg-paper px-4 py-3 lg:px-6">
      <dt className="text-muted-foreground text-xs sm:text-[13px]">{label}</dt>
      <dd className={cn("font-display tabular text-ink mt-0.5 text-base font-semibold sm:text-xl", tone === "warning" && "text-amber-700")}>
        {value}
      </dd>
    </div>
  );
}

function InfoRow({ icon: Icon, children }: { icon: typeof Phone; children: React.ReactNode }) {
  return (
    <div className="flex gap-3 text-sm">
      <Icon className="text-muted-foreground mt-0.5 size-4 shrink-0" />
      <div className="min-w-0">{children}</div>
    </div>
  );
}

function InfoCard({ doctor: d }: { doctor: DoctorDetail }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Coordonnées</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        <InfoRow icon={MapPin}>
          {d.establishment && <p className="text-ink font-medium">{d.establishment}</p>}
          <p>{d.address}</p>
          <p className="text-muted-foreground">
            {d.district}, {d.city}
          </p>
        </InfoRow>
        <InfoRow icon={Phone}>
          {d.phone ? (
            <a className="text-[#0D7F75] hover:underline" href={`tel:${d.phone.replace(/[^\d+]/g, "")}`}>
              {d.phone}
            </a>
          ) : (
            <span className="text-muted-foreground">Non renseigné</span>
          )}
        </InfoRow>
        {d.fax && (
          <InfoRow icon={Printer}>
            <span className="text-muted-foreground">Fax :</span> {d.fax}
          </InfoRow>
        )}
        <InfoRow icon={Mail}>
          {d.email ? (
            <a className="break-all text-[#0D7F75] hover:underline" href={`mailto:${d.email}`}>
              {d.email}
            </a>
          ) : (
            <span className="text-muted-foreground">Non renseigné</span>
          )}
        </InfoRow>
        <InfoRow icon={Building2}>{PRACTICE_TYPE[d.practice_type]}</InfoRow>
        <InfoRow icon={Clock}>
          Créneau préféré : {d.preferred_slot ? TIME_SLOT[d.preferred_slot] : "non renseigné"}
        </InfoRow>
        <InfoRow icon={CalendarDays}>Réception des délégués : {receptionText(d.reception_days)}</InfoRow>
        <InfoRow icon={Users}>
          Fréquentation : {d.patients_per_day != null ? `${d.patients_per_day} patients par jour` : "non renseignée"}
        </InfoRow>
        <InfoRow icon={UserRound}>
          <p>Délégué : {d.delegue_name}</p>
          <p className="text-muted-foreground text-xs">
            {SEGMENT[d.segment].label}. {d.frequency ? FREQUENCY[d.frequency].long : OUT_OF_TARGET}. Territoire{" "}
            {d.territory}. Fiche créée le {formatDate(d.created_at)} ({SOURCE[d.source].toLowerCase()})
          </p>
        </InfoRow>
        {d.notes && <p className="bg-paper border-line text-ink rounded-lg border px-3 py-2 text-[13px] leading-relaxed">{d.notes}</p>}
      </CardContent>
    </Card>
  );
}

/** Réceptivité selon le créneau : part des visites avec un retour favorable. */
function ReceptivityCard({ doctor: d }: { doctor: DoctorDetail }) {
  const withVisits = d.slot_stats.filter((s) => s.visits > 0);
  const best = [...withVisits].sort((a, b) => b.favorable_rate - a.favorable_rate)[0];
  return (
    <Card>
      <CardHeader>
        <CardTitle>Réceptivité par créneau</CardTitle>
        <CardDescription>% de visites avec un retour favorable</CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        {withVisits.length === 0 && <p className="text-muted-foreground text-sm">Pas encore assez de visites.</p>}
        {d.slot_stats.map((s) => (
          <div key={s.slot} className="space-y-1">
            <div className="flex justify-between text-xs">
              <span className={cn(best?.slot === s.slot && "text-pine font-semibold")}>
                {TIME_SLOT[s.slot]} {best?.slot === s.slot && "(le meilleur)"}
              </span>
              <span className="text-muted-foreground tabular">
                {s.visits ? `${Math.round(s.favorable_rate)} % sur ${plural(s.visits, "visite")}` : "Aucune visite"}
              </span>
            </div>
            <div className="bg-muted h-2 overflow-hidden rounded-full">
              <div
                className={cn("h-full rounded-full", best?.slot === s.slot ? "bg-pine" : "bg-mint")}
                style={{ width: `${s.favorable_rate}%` }}
              />
            </div>
          </div>
        ))}
      </CardContent>
    </Card>
  );
}

function PrescriptionsCard({ doctor: d }: { doctor: DoctorDetail }) {
  const products = useProducts();
  // Produits ciblant la spécialité du médecin en premier
  const targeted = new Set(
    (products.data ?? []).filter((p) => p.target_specialties.includes(d.specialty)).map((p) => p.id),
  );
  const sorted = [...d.prescriptions].sort((a, b) => Number(targeted.has(b.product_id)) - Number(targeted.has(a.product_id)));

  return (
    <Card>
      <CardHeader>
        <CardTitle>Statut de prescription par produit</CardTitle>
        <CardDescription>Les produits ciblant la spécialité « {d.specialty} » apparaissent en premier.</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-2 sm:grid-cols-2">
        {sorted.map((p) => (
          <Link
            to={`/produits/${p.product_id}`}
            key={p.product_id}
            className={cn(
              "border-line hover:bg-mint-wash/50 flex items-center justify-between gap-2 rounded-lg border px-3 py-2 transition-colors",
              !targeted.has(p.product_id) && "opacity-60",
            )}
          >
            <div className="min-w-0">
              <p className="truncate text-sm font-medium">{p.brand_name}</p>
              <p className="text-muted-foreground truncate text-xs">{p.molecule}</p>
            </div>
            <PrescribingBadge status={p.status} />
          </Link>
        ))}
      </CardContent>
    </Card>
  );
}
