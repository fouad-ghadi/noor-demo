/**
 * 💬 IA — « Assistant NOOR » : trois sortes de questions, toujours avec la source citée.
 *   - produits (posologie, contre-indications...) : RCP validés (app/ai/rag_assistant.py) ;
 *   - infos médicales (antibiotiques, bactériologie) : fiches validées docs/medical/ (app/ai/medical_info.py) ;
 *   - mode d'emploi du CRM : guide docs/guide/guide_noor.md (app/ai/crm_guide.py) ;
 *   - vos chiffres (CPA, médecins à voir, tournée...) : outils qui lisent vos données (app/ai/crm_data.py),
 *     avec un lien vers la page où vérifier.
 * Route : POST /api/ai/assistant/ask (le serveur choisit la bonne source).
 *
 * Panneau latéral présent sur toutes les pages. Il reçoit en props le contexte de la
 * page courante (médecin, visite, produit affichés : voir AssistantContext.tsx) et
 * l'envoie avec chaque question : sur la fiche d'un produit, l'assistant cherche
 * d'abord dans les documents de ce produit.
 *
 * Règle d'or : l'assistant ne répond qu'à partir des documents validés et cite
 * toujours sa source. S'il ne trouve pas, il le dit (réponse « refused »).
 *
 * Pour vérifier une réponse :
 *   - document (RCP, fiche, guide) : « Voir le passage dans le document » affiche la section
 *     complète, avec les phrases utilisées surlignées ;
 *   - vos chiffres : lien vers la page où vérifier, et liste cliquable des médecins concernés
 *     (ex. médecins non conformes au ciblage, avec prévu / réalisé et la cause).
 * La conversation est gardée dans AssistantContext : elle survit à la fermeture du panneau.
 */
import { useEffect, useRef, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { format, subMonths } from "date-fns";
import { fr } from "date-fns/locale";
import {
  BarChart3,
  BookOpen,
  ChevronDown,
  ChevronRight,
  FileText,
  Info,
  Loader2,
  RotateCcw,
  SendHorizontal,
  Stethoscope,
  X,
  type LucideIcon,
} from "lucide-react";
import { Link } from "react-router-dom";

import { aiApi, type AskItem, type AskKind } from "@/api/ai";
import { SothemaBadge } from "@/components/brand/SothemaLogo";
import { DemoStatus } from "@/components/shared/DemoStatus";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useProducts } from "@/hooks/queries";
import { useMediaQuery } from "@/hooks/useMediaQuery";
import { highlightPassage } from "@/lib/highlight";
import { cn } from "@/lib/utils";
import { useAssistant, type PageContext } from "./AssistantContext";

interface AssistantPanelProps {
  context: PageContext;
  onClose: () => void;
}

/** Icône de la source : document produit, guide du CRM, ou vos données. */
const SOURCE_ICON: Record<AskKind, LucideIcon> = { produit: FileText, medical: Stethoscope, guide: BookOpen, donnees: BarChart3 };

/** Section complète du document, repliée par défaut, avec les phrases utilisées surlignées. */
function SourcePassage({ passage, excerpt }: { passage: string; excerpt: string }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="mt-1.5">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        className="text-pine inline-flex cursor-pointer items-center gap-1 text-xs font-medium underline-offset-2 hover:underline"
      >
        {open ? <ChevronDown className="size-3.5" /> : <ChevronRight className="size-3.5" />}
        {open ? "Masquer le passage" : "Voir le passage dans le document"}
      </button>
      {open && (
        <blockquote className="border-mint bg-paper text-ink/85 mt-1.5 rounded-r-md border-l-2 px-2.5 py-2 text-xs leading-relaxed">
          {highlightPassage(passage, excerpt).map((part, k) =>
            part.mark ? (
              <mark key={k} className="bg-mint/60 text-ink rounded-sm px-0.5">
                {part.text}
              </mark>
            ) : (
              <span key={k}>{part.text}</span>
            ),
          )}
          <span className="text-muted-foreground mt-1.5 block">Surligné : les phrases reprises dans la réponse.</span>
        </blockquote>
      )}
    </div>
  );
}

/** Liste détaillée d'une réponse (ex. médecins non conformes) : 8 lignes, puis « Afficher les autres ». */
function AnswerItems({ items, onNavigate }: { items: AskItem[]; onNavigate?: () => void }) {
  const [all, setAll] = useState(false);
  const shown = all ? items : items.slice(0, 8);
  return (
    <div className="space-y-1.5">
      <p className="text-muted-foreground text-xs">Détail : touchez un médecin pour ouvrir sa fiche.</p>
      <ol className="border-line divide-line divide-y rounded-lg border bg-white">
        {shown.map((item, k) => (
          <li key={k} className="px-2.5 py-2">
            {item.link ? (
              <Link to={item.link} onClick={onNavigate} className="text-pine text-sm font-medium underline-offset-2 hover:underline">
                {item.text}
              </Link>
            ) : (
              <p className="text-ink text-sm">{item.text}</p>
            )}
            {item.detail && <p className="text-muted-foreground mt-0.5 text-xs leading-relaxed">{item.detail}</p>}
          </li>
        ))}
      </ol>
      {items.length > 8 && (
        <button
          type="button"
          onClick={() => setAll((a) => !a)}
          className="text-pine cursor-pointer text-xs font-medium underline underline-offset-2"
        >
          {all ? "Réduire la liste" : `Afficher les ${items.length - 8} autres`}
        </button>
      )}
    </div>
  );
}

export function AssistantPanel({ context, onClose }: AssistantPanelProps) {
  const [question, setQuestion] = useState("");
  const { exchanges, setExchanges } = useAssistant();
  const bottomRef = useRef<HTMLDivElement>(null);
  // Grand écran : l'assistant est une colonne à côté de la page, il reste ouvert quand on suit un lien.
  // Tablette et mobile : il recouvre la page, on le ferme (la conversation est gardée).
  const isWide = useMediaQuery("(min-width: 1280px)");
  const onNavigate = isWide ? undefined : onClose;
  const lastMonth = format(subMonths(new Date(), 1), "MMMM", { locale: fr });
  const products = useProducts();
  const product = products.data?.find((p) => p.id === context.productId);

  // Questions d'exemple : une par sorte de question (produit adapté à la page affichée)
  const suggestions: { group: string; questions: string[] }[] = [
    {
      group: "Produits",
      questions: [
        product ? `Contre-indications de ${product.brand_name} ?` : "Peut-on donner Amoxira à un enfant de moins de 6 ans ?",
        "Posologie de Cardiovex ?",
      ],
    },
    { group: "Informations médicales", questions: ["Quelle différence entre Gram positif et Gram négatif ?"] },
    { group: "Utiliser NOOR", questions: ["Comment remplir ma semaine ?", "Comment déclarer un effet indésirable ?"] },
    {
      group: "Mes chiffres",
      questions: ["Quel est mon CPA ?", `Quels médecins F1 ne sont pas conformes en ${lastMonth} ?`],
    },
  ];

  const ask = useMutation({
    mutationFn: (q: string) =>
      aiApi.ask(q, {
        page: context.page,
        doctor_id: context.doctorId,
        visit_id: context.visitId,
        product_id: context.productId,
      }),
    onSuccess: (response) =>
      setExchanges((list) => list.map((e, i) => (i === list.length - 1 ? { ...e, response } : e))),
    onError: (err: Error) =>
      setExchanges((list) => list.map((e, i) => (i === list.length - 1 ? { ...e, error: err.message } : e))),
  });

  const send = (q: string) => {
    const text = q.trim();
    if (text.length < 2 || ask.isPending) return;
    setExchanges((list) => [...list, { question: text }]);
    setQuestion("");
    ask.mutate(text);
  };

  // Faire défiler jusqu'à la dernière réponse.
  // ⚠️ Accolades obligatoires : les navigateurs récents font renvoyer une promesse à scrollIntoView ;
  // sans accolades, React prendrait cette promesse pour une fonction de nettoyage et planterait
  // (« destroy is not a function », affiché « l is not a function » / « d is not a function »).
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [exchanges]);

  return (
    <div className="flex h-full flex-col bg-white">
      <div className="bg-pine flex items-center justify-between px-4 py-3.5 text-white">
        <div className="flex items-center gap-2.5">
          <SothemaBadge className="size-8" />
          <div>
            <p className="font-display text-[17px] font-semibold">Assistant NOOR</p>
            <p className="text-xs text-[#CFEDE7]">Produits, mode d'emploi et vos chiffres</p>
          </div>
        </div>
        <div className="flex items-center gap-1">
          {exchanges.length > 0 && (
            <Button
              variant="ghost"
              size="icon"
              className="text-mint hover:bg-white/10 hover:text-white"
              onClick={() => setExchanges([])}
              aria-label="Nouvelle conversation"
              title="Nouvelle conversation"
            >
              <RotateCcw />
            </Button>
          )}
          <Button variant="ghost" size="icon" className="text-mint hover:bg-white/10 hover:text-white" onClick={onClose} aria-label="Fermer l'assistant">
            <X />
          </Button>
        </div>
      </div>

      <div className="flex-1 space-y-5 overflow-y-auto p-4" aria-live="polite">
        {exchanges.length === 0 && (
          <div className="space-y-4">
            <p className="text-ink text-sm leading-relaxed">
              Posez une question sur un produit (posologie, contre-indications, grossesse…), sur le fonctionnement de
              NOOR, ou sur vos chiffres (CPA, médecins à voir, tournée, objectifs). NOOR répond à partir des documents
              validés et de vos données, et cite toujours sa source.
            </p>
            <div className="space-y-3">
              {suggestions.map((g) => (
                <div key={g.group} className="space-y-1.5">
                  <p className="text-muted-foreground text-xs">{g.group}</p>
                  {g.questions.map((q) => (
                    <button
                      key={q}
                      type="button"
                      onClick={() => send(q)}
                      className="border-line hover:bg-mint-wash/60 text-ink block w-full cursor-pointer rounded-lg border px-3 py-2 text-left text-sm transition-colors"
                    >
                      {q}
                    </button>
                  ))}
                </div>
              ))}
            </div>
            {/* Ce qui marche vraiment, ce qui est imité, ce qui reste à brancher (demande du laboratoire) */}
            <div className="space-y-1.5">
              <DemoStatus status="direct" text="Réponses calculées à chaque question, à partir des documents et de vos données." />
              <DemoStatus status="simule" text="Documents (RCP, fiches, guide) et données fictifs, écrits pour la démo." />
              <DemoStatus status="a_integrer" text="Les documents validés du laboratoire et les vraies données NOOR." />
            </div>
            <p className="border-line bg-paper text-muted-foreground rounded-lg border px-3 py-2 text-xs leading-relaxed">
              Prototype de démonstration : les fiches produits et médicales sont des documents fictifs rédigés pour
              la démo (produits fictifs, molécules réelles). Elles ne sont ni validées par un laboratoire, ni un avis
              médical : en pratique, se référer au RCP officiel.
            </p>
          </div>
        )}

        {exchanges.map((e, i) => (
          <div key={i} className="space-y-2">
            {/* Question du délégué */}
            <p className="bg-pine ml-8 rounded-2xl rounded-br-md px-3.5 py-2 text-sm text-white">{e.question}</p>

            {/* Réponse */}
            {!e.response && !e.error && (
              <p className="text-muted-foreground flex items-center gap-2 text-sm">
                <Loader2 className="size-4 animate-spin" /> Recherche en cours…
              </p>
            )}
            {e.error && <p className="rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-800">{e.error}</p>}
            {e.response && (
              <div className={cn("mr-4 space-y-2.5 rounded-2xl rounded-bl-md border px-3.5 py-3", e.response.refused ? "border-line bg-paper" : "border-mint bg-mint-wash/50")}>
                {/* whitespace-pre-line : les listes (médecins, visites) s'affichent une ligne par élément */}
                <p className={cn("text-sm leading-relaxed whitespace-pre-line", e.response.refused ? "text-muted-foreground flex gap-2" : "text-ink")}>
                  {e.response.refused && <Info className="mt-0.5 size-4 shrink-0" />}
                  {e.response.answer}
                </p>
                {e.response.items && e.response.items.length > 0 && (
                  <AnswerItems items={e.response.items} onNavigate={onNavigate} />
                )}
                {e.response.citations.length > 0 && (
                  <div className="space-y-2">
                    <p className="text-muted-foreground text-xs">Sources</p>
                    {e.response.citations.map((c, j) => {
                      const Icon = SOURCE_ICON[e.response!.kind] ?? FileText;
                      return (
                      <figure key={j} className="border-line rounded-lg border bg-white p-2.5">
                        <figcaption className="text-ink flex items-center gap-1.5 text-xs font-medium">
                          <Icon className="text-pine size-3.5 shrink-0" />
                          <span>
                            {c.document_title}
                            {c.page !== null && <span className="text-muted-foreground font-normal">{`, section ${c.page}`}</span>}
                          </span>
                        </figcaption>
                        {c.section && <p className="text-muted-foreground mt-0.5 text-xs">{c.section}</p>}
                        {/* L'extrait n'est pas répété s'il figure déjà mot pour mot dans la réponse */}
                        {!e.response!.answer.includes(c.excerpt) && (
                          <blockquote className="border-mint text-ink/80 mt-1.5 border-l-2 pl-2 text-xs leading-relaxed">
                            {c.excerpt}
                          </blockquote>
                        )}
                        {c.passage && <SourcePassage passage={c.passage} excerpt={c.excerpt} />}
                        {c.link && (
                          <Link to={c.link} onClick={onNavigate} className="text-pine mt-1.5 inline-block text-xs font-medium underline underline-offset-2">
                            Vérifier dans la page
                          </Link>
                        )}
                      </figure>
                      );
                    })}
                  </div>
                )}
              </div>
            )}
          </div>
        ))}
        <div ref={bottomRef} />
      </div>

      <form
        className="border-line flex gap-2 border-t p-3"
        onSubmit={(e) => {
          e.preventDefault();
          send(question);
        }}
      >
        <Input
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="Un produit, une page, vos chiffres…"
          aria-label="Question pour l'assistant"
          disabled={ask.isPending}
        />
        <Button type="submit" size="icon" disabled={ask.isPending || question.trim().length < 2} aria-label="Envoyer la question">
          <SendHorizontal />
        </Button>
      </form>
    </div>
  );
}
