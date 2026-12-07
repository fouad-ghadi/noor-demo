/**
 * Formulaire de création / modification d'un médecin.
 * - /medecins/nouveau          → délégué : DEMANDE de création (scan de carte de visite, doublons signalés),
 *                                validée ensuite par l'administrateur CRM (page /demandes) ;
 *                                superviseur ou administrateur : création directe.
 * - /medecins/:id/modifier     → délégué : DEMANDE de modification, validée aussi par l'administrateur CRM ;
 *                                superviseur ou administrateur : modification directe.
 *
 * Retour du laboratoire (5 déc. 2026) : le délégué ne choisit plus lui-même « Compléter cette fiche »
 * ou « Créer quand même ». Il vérifie les champs et soumet ; l'administrateur décide.
 */
import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2, Save, ScanLine, Send } from "lucide-react";
import { useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";

import { aiApi, type CardScanResult } from "@/api/ai";
import { api } from "@/api/client";
import { requestsApi } from "@/api/doctorRequests";
import type { DoctorInput, PrescribingStatus } from "@/api/types";
import { useAuth } from "@/auth/AuthContext";
import { AiFeatureButton } from "@/components/ai/AiFeatureButton";
import { CardScanDialog } from "@/components/doctors/CardScanDialog";
import { DuplicatePanel } from "@/components/doctors/DuplicatePanel";
import { usePageContext } from "@/components/assistant/AssistantContext";
import { RequestSteps } from "@/components/doctors/RequestSteps";
import { PageHeader } from "@/components/shared/PageHeader";
import { ErrorState, LoadingState } from "@/components/shared/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { useMeta, useProducts, useTeamUsers } from "@/hooks/queries";
import { useDebounce } from "@/hooks/useDebounce";
import { PRACTICE_TYPE, PRESCRIBING, TIME_SLOT } from "@/lib/labels";
import { cn } from "@/lib/utils";

const EMPTY: DoctorInput = {
  civility: null,
  first_name: "",
  last_name: "",
  specialty: "Généraliste",
  practice_type: "cabinet",
  address: "",
  establishment: "",
  city: "",
  district: "",
  phone: "",
  fax: "",
  email: "",
  latitude: null,
  longitude: null,
  segment: "B",
  // Nouvelle fiche : hors cible tant que le superviseur ne l'a pas ciblée (ciblage revu mi-juin et mi-décembre)
  frequency: null,
  preferred_slot: "matin",
  patients_per_day: null,
  reception_days: null,
  notes: "",
  prescriptions: [],
};

/**
 * Jours où le médecin reçoit les délégués (lun. → sam.). Aucun jour coché = tous les jours.
 * Stocké comme "1,3" (0 = lundi) ; sert à « Remplir ma semaine ».
 */
function ReceptionDays({ value, onChange }: { value: string | null; onChange: (v: string | null) => void }) {
  const days = new Set((value ?? "").split(",").filter(Boolean));
  const toggle = (d: string) => {
    const next = new Set(days);
    if (next.has(d)) next.delete(d);
    else next.add(d);
    onChange(next.size ? [...next].sort().join(",") : null);
  };
  return (
    <div className="flex flex-wrap gap-1.5" role="group" aria-label="Jours de réception">
      {["lun.", "mar.", "mer.", "jeu.", "ven.", "sam."].map((label, i) => {
        const on = days.has(String(i));
        return (
          <button
            key={label}
            type="button"
            aria-pressed={on}
            onClick={() => toggle(String(i))}
            className={cn(
              "h-9 rounded-lg border px-3 text-sm transition-colors",
              on ? "bg-pine border-pine text-white" : "border-line text-ink hover:bg-mint-wash/60 bg-white",
            )}
          >
            {label}
          </button>
        );
      })}
      {days.size === 0 && <span className="text-muted-foreground self-center text-xs">Tous les jours</span>}
    </div>
  );
}

/** Champ de formulaire : libellé + contenu. `uncertain` : champ deviné sur la carte, à vérifier. */
function Field({ label, htmlFor, children, required, uncertain }: { label: string; htmlFor?: string; children: React.ReactNode; required?: boolean; uncertain?: boolean }) {
  return (
    <div className="space-y-2">
      <Label htmlFor={htmlFor}>
        {label} {required && <span className="text-rose-600">*</span>}
        {uncertain && <span className="ml-1 rounded bg-amber-100 px-1.5 py-px text-[11px] font-medium text-amber-800">à vérifier</span>}
      </Label>
      {children}
    </div>
  );
}

/** Liste déroulante simple à partir d'un objet {valeur: libellé}. */
function SimpleSelect({ value, onChange, options, placeholder }: {
  value: string;
  onChange: (v: string) => void;
  options: Record<string, string>;
  placeholder?: string;
}) {
  return (
    <Select value={value} onValueChange={onChange}>
      <SelectTrigger className="w-full">
        <SelectValue placeholder={placeholder} />
      </SelectTrigger>
      <SelectContent className="max-h-72">
        {Object.entries(options).map(([v, label]) => (
          <SelectItem key={v} value={v}>
            {label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

/** La page est « remise à zéro » quand on passe de la création à la modification (état du scan). */
export function DoctorFormPage() {
  const params = useParams();
  return <DoctorForm key={params.id ?? "nouveau"} />;
}

function DoctorForm() {
  const params = useParams();
  const editId = params.id ? Number(params.id) : null;
  const isEdit = editId !== null;
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { isSupervisor, user } = useAuth();
  // Un délégué ne crée ni ne modifie la fiche lui-même : il envoie une demande à l'administrateur CRM
  const isRequest = user?.role === "delegue";

  usePageContext({ page: "doctor_form", title: isEdit ? "Modification d'un médecin" : "Nouveau médecin", doctorId: editId ?? undefined });

  const meta = useMeta();
  const products = useProducts();
  const team = useTeamUsers();
  const existing = useQuery({ queryKey: ["doctor", editId], queryFn: () => api.doctor(editId!), enabled: isEdit });

  const [form, setForm] = useState<DoctorInput>(EMPTY);
  const [prescriptions, setPrescriptions] = useState<Record<number, PrescribingStatus>>({});
  const [delegueId, setDelegueId] = useState<string>("");
  // Scan de carte de visite (création)
  const [scanOpen, setScanOpen] = useState(false);
  const [scan, setScan] = useState<{ result: CardScanResult; image: string } | null>(null);
  const [uncertain, setUncertain] = useState<string[]>([]);
  const [dismissedIds, setDismissedIds] = useState<number[]>([]);
  // Mot du délégué pour l'administrateur CRM (demande de création)
  const [message, setMessage] = useState("");

  // En modification : on pré-remplit le formulaire avec la fiche existante
  useEffect(() => {
    const d = existing.data;
    if (!d) return;
    setForm({
      civility: d.civility ?? null,
      first_name: d.first_name,
      last_name: d.last_name,
      specialty: d.specialty,
      practice_type: d.practice_type,
      address: d.address,
      establishment: d.establishment ?? "",
      city: d.city,
      district: d.district,
      phone: d.phone ?? "",
      fax: d.fax ?? "",
      email: d.email ?? "",
      latitude: d.latitude,
      longitude: d.longitude,
      segment: d.segment,
      frequency: d.frequency,
      preferred_slot: d.preferred_slot,
      patients_per_day: d.patients_per_day ?? null,
      reception_days: d.reception_days ?? null,
      notes: d.notes ?? "",
    });
    setPrescriptions(Object.fromEntries(d.prescriptions.map((p) => [p.product_id, p.status])));
  }, [existing.data]);

  const set = <K extends keyof DoctorInput>(key: K, value: DoctorInput[K]) => {
    setForm((f) => ({ ...f, [key]: value }));
    setUncertain((u) => u.filter((k) => k !== key)); // champ corrigé : plus « à vérifier »
  };

  // Villes proposées : celles connues par le référentiel (toutes régions)
  const cities = Object.keys(meta.data?.districts ?? {}).sort();
  const districts = meta.data?.districts[form.city] ?? [];

  // Doublons possibles, recalculés pendant la saisie (création seulement)
  const identity = useDebounce(
    { first_name: form.first_name, last_name: form.last_name, phone: form.phone, email: form.email, city: form.city, address: form.address },
    400,
  );
  const canCheck = identity.last_name.trim().length >= 2 || (identity.phone ?? "").replace(/\D/g, "").length >= 9 || !!identity.email;
  const duplicates = useQuery({
    queryKey: ["duplicates", identity],
    queryFn: () => aiApi.duplicates({ ...identity, phone: identity.phone || null, email: identity.email || null }),
    enabled: !isEdit && canCheck,
    staleTime: 30_000,
  });
  const visibleDuplicates = useMemo(
    () => (canCheck ? (duplicates.data ?? []).filter((m) => !dismissedIds.includes(m.doctor_id)) : []),
    [duplicates.data, dismissedIds, canCheck],
  );
  const strongDuplicate = visibleDuplicates.some((m) => m.level !== "possible");

  /** Remplit le formulaire avec ce qui a été lu sur la carte. */
  const applyScan = (result: CardScanResult, image: string) => {
    const c = result.doctor;
    const place = c.city && c.district ? meta.data?.districts[c.city]?.find((x) => x.name === c.district) : undefined;
    setForm((f) => ({
      ...f,
      first_name: c.first_name || f.first_name,
      last_name: c.last_name || f.last_name,
      specialty: c.specialty && meta.data?.specialties.includes(c.specialty) ? c.specialty : f.specialty,
      practice_type: (c.practice_type as DoctorInput["practice_type"]) || f.practice_type,
      address: c.address || f.address,
      establishment: c.establishment || f.establishment,
      city: c.city || f.city,
      district: c.district || (c.city && c.city !== f.city ? "" : f.district),
      latitude: place?.latitude ?? f.latitude,
      longitude: place?.longitude ?? f.longitude,
      phone: c.phone || f.phone,
      fax: c.fax || f.fax,
      email: c.email || f.email,
    }));
    setScan({ result, image });
    // Le potentiel n'est jamais écrit sur une carte : « B » n'est qu'une valeur par défaut
    setUncertain([...result.uncertain_fields, "segment"]);
    setDismissedIds([]);
    toast.success("Fiche pré-remplie depuis la carte", {
      description: isRequest ? "Vérifiez les champs, puis soumettez la demande." : "Relisez les champs avant d'enregistrer.",
    });
  };

  /** Délégué : envoie la fiche relue à l'administrateur CRM (rien n'est créé tout de suite). */
  const submitRequest = useMutation({
    mutationFn: () =>
      requestsApi.submit({
        doctor: {
          ...form,
          phone: form.phone || null,
          fax: form.fax || null,
          email: form.email || null,
          establishment: form.establishment?.trim() || null,
          notes: form.notes || null,
          source: scan ? "carte_de_visite" : isEdit ? (existing.data?.source ?? "manuel") : "manuel",
          prescriptions: Object.entries(prescriptions).map(([product_id, status]) => ({ product_id: Number(product_id), status })),
        },
        raw_text: scan?.result.raw_text ?? null,
        image: scan?.image ?? null,
        uncertain_fields: uncertain,
        message: message.trim() || null,
        target_doctor_id: isEdit ? editId : null,
      }),
    onSuccess: (req) => {
      queryClient.invalidateQueries({ queryKey: ["doctor-requests"] });
      toast.success(isEdit ? "Modification envoyée à l'administrateur CRM" : "Demande envoyée à l'administrateur CRM", {
        description: `${req.doctor_name} : vous verrez sa décision dans « Mes demandes ».`,
      });
      navigate("/demandes");
    },
    onError: (e: Error) => toast.error(e.message),
  });

  const mutation = useMutation({
    mutationFn: () => {
      const payload: DoctorInput = {
        ...form,
        phone: form.phone || null,
        fax: form.fax || null,
        email: form.email || null,
        establishment: form.establishment?.trim() || null,
        notes: form.notes || null,
        prescriptions: Object.entries(prescriptions).map(([product_id, status]) => ({
          product_id: Number(product_id),
          status,
        })),
      };
      if (isEdit) return api.updateDoctor(editId, payload);
      return api.createDoctor({
        ...payload,
        delegue_id: isSupervisor ? Number(delegueId) : undefined,
        source: scan ? "carte_de_visite" : "manuel",
      });
    },
    onSuccess: (doctor) => {
      queryClient.invalidateQueries({ queryKey: ["doctors"] });
      queryClient.invalidateQueries({ queryKey: ["doctor"] });
      queryClient.invalidateQueries({ queryKey: ["duplicates"] });
      toast.success(isEdit ? "Fiche mise à jour" : "Médecin créé", {
        description: `Dr ${doctor.first_name} ${doctor.last_name}`,
      });
      navigate(`/medecins/${doctor.id}`);
    },
    onError: (e: Error) => toast.error(e.message),
  });

  if (isEdit && existing.isLoading) return <LoadingState />;
  if (isEdit && existing.isError) return <ErrorState error={existing.error} />;

  return (
    <div className="mx-auto max-w-3xl">
      <PageHeader
        backTo={isEdit ? `/medecins/${editId}` : "/medecins"}
        title={isEdit ? `Modifier Dr ${existing.data?.first_name} ${existing.data?.last_name}` : "Nouveau médecin"}
        description={
          isEdit
            ? isRequest
              ? "Vos modifications sont envoyées à l'administrateur CRM : la fiche change quand il les a validées."
              : "Mettez à jour la fiche du médecin."
            : isRequest
              ? "Vérifiez la fiche puis soumettez-la : l'administrateur CRM la valide avant qu'elle n'entre dans votre portefeuille."
              : "Le médecin sera ajouté au portefeuille du délégué choisi."
        }
      />

      <form
        className="space-y-5"
        onSubmit={(e) => {
          e.preventDefault();
          if (!form.city || !form.district) return toast.error("Choisissez la ville et le quartier");
          if (!isEdit && isSupervisor && !delegueId) return toast.error("Choisissez le délégué responsable");
          if (isRequest) submitRequest.mutate();
          else mutation.mutate();
        }}
      >
        {/* Parcours de la demande : scanner, vérifier, soumettre ; l'administrateur valide */}
        {isRequest && !isEdit && <RequestSteps current={scan ? 2 : 1} />}

        {/* 📷 IA : scan de carte de visite (backend/app/ai/card_scanner.py) */}
        {!isEdit && (
          <div className="bg-pine flex flex-col gap-3 rounded-xl p-4 text-white sm:flex-row sm:items-center sm:justify-between sm:p-5">
            <p className="text-[15px] text-[#CFEDE7]">
              {scan
                ? "Fiche remplie depuis la carte de visite. Vérifiez chaque champ, surtout ceux marqués « à vérifier »."
                : "Vous avez sa carte de visite ? Photographiez-la : NOOR remplira la fiche et vérifiera les doublons."}
            </p>
            <AiFeatureButton
              icon={<ScanLine className="size-4" />}
              label={scan ? "Scanner une autre carte" : "Scanner une carte de visite"}
              description="Prenez la carte en photo : la fiche est pré-remplie et NOOR signale si le médecin existe déjà (ex. « Ouazzani » / « Wazzani »)."
              enabled
              onClick={() => setScanOpen(true)}
              className="shrink-0"
            />
          </div>
        )}
        {!isEdit && <CardScanDialog open={scanOpen} onOpenChange={setScanOpen} onResult={applyScan} />}

        {scan && (
          <details className="border-line rounded-xl border bg-white px-4 py-3 text-sm">
            <summary className="text-ink cursor-pointer font-medium">
              Ce que NOOR a lu sur la carte{" "}
              <span className="text-muted-foreground font-normal">
                ({scan.result.method === "claude" ? "lecture par Claude" : "lecture du texte dans le navigateur, puis règles"})
              </span>
            </summary>
            <div className="mt-3 grid gap-3 sm:grid-cols-[200px_1fr]">
              <img src={scan.image} alt="Carte de visite scannée" className="border-line w-full rounded-md border object-contain" />
              <pre className="bg-paper text-ink rounded-md p-3 font-sans text-[13px] whitespace-pre-wrap">{scan.result.raw_text}</pre>
            </div>
          </details>
        )}

        {!isEdit && (
          <DuplicatePanel
            matches={visibleDuplicates}
            mode={isRequest ? "demande" : "direct"}
            onDismiss={() => setDismissedIds((ids) => [...ids, ...visibleDuplicates.map((m) => m.doctor_id)])}
          />
        )}

        <Card>
          <CardHeader>
            <CardTitle>Identité</CardTitle>
          </CardHeader>
          <CardContent className="grid gap-4 sm:grid-cols-2">
            <Field label="Civilité">
              <SimpleSelect
                value={form.civility ?? ""}
                placeholder="M ou Mme"
                onChange={(v) => set("civility", v as DoctorInput["civility"])}
                options={{ M: "M.", Mme: "Mme" }}
              />
            </Field>
            <Field label="Prénom" htmlFor="first_name" required uncertain={uncertain.includes("first_name")}>
              <Input id="first_name" value={form.first_name} onChange={(e) => set("first_name", e.target.value)} required />
            </Field>
            <Field label="Nom" htmlFor="last_name" required uncertain={uncertain.includes("last_name")}>
              <Input id="last_name" value={form.last_name} onChange={(e) => set("last_name", e.target.value)} required />
            </Field>
            <Field label="Spécialité" required uncertain={uncertain.includes("specialty")}>
              <SimpleSelect
                value={form.specialty}
                onChange={(v) => set("specialty", v)}
                options={Object.fromEntries((meta.data?.specialties ?? []).map((s) => [s, s]))}
              />
            </Field>
            <Field label="Potentiel cabinet" required uncertain={uncertain.includes("segment")}>
              <SimpleSelect
                value={form.segment}
                onChange={(v) => set("segment", v as DoctorInput["segment"])}
                options={{ A: "A — fort potentiel", B: "B — potentiel moyen", C: "C — faible potentiel" }}
              />
              {uncertain.includes("segment") && (
                <p className="mt-1 text-xs text-muted-foreground">
                  Valeur par défaut : une carte ne dit rien du potentiel. Choisissez A, B ou C ; si vous
                  renseignez « Patients par jour », NOOR proposera le bon potentiel sur la fiche.
                </p>
              )}
            </Field>
            <Field label="Ciblage (fréquence de visite)">
              <SimpleSelect
                value={form.frequency ?? "hors_cible"}
                onChange={(v) => set("frequency", v === "hors_cible" ? null : (v as DoctorInput["frequency"]))}
                options={{ F2: "F2, deux visites par mois", F1: "F1, une visite par mois", hors_cible: "Hors cible" }}
              />
            </Field>
            {!isEdit && isSupervisor && (
              <Field label="Délégué responsable" required>
                <SimpleSelect
                  value={delegueId}
                  onChange={setDelegueId}
                  placeholder="Choisir un délégué"
                  options={Object.fromEntries((team.data ?? []).map((u) => [String(u.id), `${u.name} (${u.region})`]))}
                />
              </Field>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Lieu d'exercice</CardTitle>
          </CardHeader>
          <CardContent className="grid gap-4 sm:grid-cols-2">
            <Field label="Exercice" required>
              <SimpleSelect
                value={form.practice_type}
                onChange={(v) => set("practice_type", v as DoctorInput["practice_type"])}
                options={PRACTICE_TYPE}
              />
            </Field>
            <Field label="Établissement" htmlFor="establishment">
              <Input
                id="establishment"
                value={form.establishment ?? ""}
                onChange={(e) => set("establishment", e.target.value)}
                placeholder="Ex. Clinique Les Orangers (facultatif)"
              />
            </Field>
            <Field label="Adresse" htmlFor="address" required uncertain={uncertain.includes("address")}>
              <Input
                id="address"
                value={form.address}
                onChange={(e) => set("address", e.target.value)}
                placeholder="Ex. 45, Bd Zerktouni"
                required
              />
            </Field>
            <Field label="Ville" required uncertain={uncertain.includes("city")}>
              <SimpleSelect
                value={form.city}
                placeholder="Choisir une ville"
                onChange={(v) => {
                  setForm((f) => ({ ...f, city: v, district: "" }));
                  setUncertain((u) => u.filter((k) => k !== "city"));
                }}
                options={Object.fromEntries((form.city && !cities.includes(form.city) ? [form.city, ...cities] : cities).map((c) => [c, c]))}
              />
            </Field>
            <Field label="Quartier" required uncertain={uncertain.includes("district")}>
              <SimpleSelect
                value={form.district}
                placeholder={form.city ? "Choisir un quartier" : "Choisissez d'abord la ville"}
                onChange={(v) => {
                  // Position GPS approximative = centre du quartier (pour la carte du planning)
                  const place = districts.find((x) => x.name === v);
                  setUncertain((u) => u.filter((k) => k !== "district"));
                  setForm((f) => ({
                    ...f,
                    district: v,
                    latitude: place?.latitude ?? f.latitude,
                    longitude: place?.longitude ?? f.longitude,
                  }));
                }}
                options={Object.fromEntries(
                  (form.district && !districts.some((x) => x.name === form.district)
                    ? [{ name: form.district }, ...districts]
                    : districts
                  ).map((x) => [x.name, x.name]),
                )}
              />
            </Field>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Contact et visites</CardTitle>
          </CardHeader>
          <CardContent className="grid gap-4 sm:grid-cols-2">
            <Field label="Téléphone" htmlFor="phone" uncertain={uncertain.includes("phone")}>
              <Input
                id="phone"
                type="tel"
                value={form.phone ?? ""}
                onChange={(e) => set("phone", e.target.value)}
                placeholder="05 22 00 00 00"
              />
            </Field>
            <Field label="Fax" htmlFor="fax">
              <Input
                id="fax"
                type="tel"
                value={form.fax ?? ""}
                onChange={(e) => set("fax", e.target.value)}
                placeholder="05 22 00 00 01 (facultatif)"
              />
            </Field>
            <Field label="Email" htmlFor="email">
              <Input id="email" type="email" value={form.email ?? ""} onChange={(e) => set("email", e.target.value)} />
            </Field>
            <Field label="Créneau de visite préféré">
              <SimpleSelect
                value={form.preferred_slot ?? ""}
                onChange={(v) => set("preferred_slot", v as DoctorInput["preferred_slot"])}
                options={TIME_SLOT}
              />
            </Field>
            <Field label="Patients par jour (fréquentation du cabinet)" htmlFor="patients_per_day">
              <Input
                id="patients_per_day"
                type="number"
                min={0}
                max={200}
                inputMode="numeric"
                value={form.patients_per_day ?? ""}
                onChange={(e) => set("patients_per_day", e.target.value === "" ? null : Number(e.target.value))}
                placeholder="Ex. 25 (sert au calcul du potentiel A/B/C)"
              />
            </Field>
            <Field label="Jours de réception des délégués">
              <ReceptionDays value={form.reception_days ?? null} onChange={(v) => set("reception_days", v)} />
            </Field>
            <div className="sm:col-span-2">
              <Field label="Notes" htmlFor="notes">
                <Textarea
                  id="notes"
                  value={form.notes ?? ""}
                  onChange={(e) => set("notes", e.target.value)}
                  placeholder="Ex. ne reçoit que sur rendez-vous, secrétaire Mme Naima…"
                />
              </Field>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Statut de prescription</CardTitle>
            <CardDescription>Ce que le médecin prescrit aujourd'hui, produit par produit.</CardDescription>
          </CardHeader>
          <CardContent className="grid gap-3 sm:grid-cols-2">
            {products.data?.map((p) => (
              <div key={p.id} className="border-line flex items-center justify-between gap-3 rounded-lg border px-3 py-2">
                <div className="min-w-0">
                  <p className="truncate text-sm font-medium">{p.brand_name}</p>
                  <p className="text-muted-foreground truncate text-xs">{p.molecule}</p>
                </div>
                <div className="w-40 shrink-0">
                  <SimpleSelect
                    value={prescriptions[p.id] ?? "non_prescripteur"}
                    onChange={(v) => setPrescriptions((prev) => ({ ...prev, [p.id]: v as PrescribingStatus }))}
                    options={Object.fromEntries(Object.entries(PRESCRIBING).map(([k, v]) => [k, v.label]))}
                  />
                </div>
              </div>
            ))}
          </CardContent>
        </Card>

        {isRequest && (
          <Card>
            <CardHeader>
              <CardTitle>Message pour l'administrateur CRM</CardTitle>
              <CardDescription>
                {isEdit
                  ? "Facultatif : pourquoi la fiche change (nouveau numéro, déménagement, nouveaux jours de réception...)."
                  : "Facultatif : où vous avez rencontré le médecin, ce qui a changé, un doute sur un champ."}
              </CardDescription>
            </CardHeader>
            <CardContent>
              <Textarea
                id="request-message"
                aria-label="Message pour l'administrateur CRM"
                value={message}
                maxLength={1000}
                onChange={(e) => setMessage(e.target.value)}
                placeholder="Ex. il a changé de cabinet le mois dernier, nouveau numéro au dos de la carte."
              />
            </CardContent>
          </Card>
        )}

        <div className="border-line shadow-pine/10 sticky bottom-20 z-10 flex flex-wrap items-center justify-end gap-2 rounded-xl border bg-white/95 p-3 shadow-lg backdrop-blur lg:bottom-4">
          {isRequest && (
            <p className="text-muted-foreground mr-auto hidden text-[13px] sm:block">
              {isEdit ? "Rien ne change dans la fiche avant la validation de l'administrateur." : "Rien n'est créé avant la validation de l'administrateur."}
            </p>
          )}
          <Button type="button" variant="outline" onClick={() => navigate(-1)}>
            Annuler
          </Button>
          {isRequest ? (
            <Button type="submit" disabled={submitRequest.isPending}>
              {submitRequest.isPending ? <Loader2 className="animate-spin" /> : <Send />}
              Soumettre la demande
            </Button>
          ) : (
            <Button type="submit" disabled={mutation.isPending}>
              {mutation.isPending ? <Loader2 className="animate-spin" /> : <Save />}
              {isEdit ? "Enregistrer" : strongDuplicate ? "Créer quand même" : "Créer le médecin"}
            </Button>
          )}
        </div>
      </form>
    </div>
  );
}
