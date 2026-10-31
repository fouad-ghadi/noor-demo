# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

- **Délégué médical** d'un laboratoire pharmaceutique marocain (utilisateur principal) : il utilise
  l'application **sur son téléphone, en déplacement**, entre deux cabinets, pour voir sa tournée du jour,
  planifier ses visites, rédiger ses comptes-rendus et suivre ses objectifs.
- **Superviseur** (chef d'équipe) : il compare les délégués de son équipe, plutôt sur ordinateur, et ouvre le
  tableau de bord d'un délégué en lecture seule.
- **Jury de l'École Centrale Casablanca** : il évalue la démonstration (scénario de 5 à 7 minutes, README).

*Décision ouverte* : la priorité entre « démo pour le jury » et « outil utilisable au quotidien par de vrais
délégués » n'a pas été tranchée.

## Product Purpose

NOOR est une réplique de démonstration d'un CRM pharmaceutique pour délégués médicaux, construite par 5 étudiants
dans le cadre d'un projet d'innovation. Elle sert de base réaliste sur laquelle brancher des fonctionnalités d'IA.
Réussite : un délégué voit en un coup d'œil où il en est (visites, couverture des médecins A, comptes-rendus en
attente) et sait quoi faire ensuite ; le jury comprend la valeur de l'IA dans ce métier.

## Positioning

**Une IA qui aide le délégué sur le terrain** : compte-rendu dicté (darija / français), assistant produit qui
répond uniquement à partir des documents validés avec citations, détection automatique des effets indésirables
(pharmacovigilance), scan de cartes de visite avec détection des doublons, recommandations de visites.
L'IA propose, l'humain valide, et chaque résultat est expliqué.

## Operating Context

- Journée type d'un délégué : tournée de visites chez des médecins (créneaux matin / après-midi, samedi matin),
  compte-rendu après chaque visite, objectifs mensuels (nombre de visites, couverture des médecins A,
  présentations par produit).
- Médecins segmentés A / B / C ; statut de prescription par produit (non prescripteur / occasionnel / régulier).
- Démonstration : scénario jury décrit dans `README.md` (Hamza en retard, puis Nadia superviseur).
- En ligne sur https://noor-demo.onrender.com ; données régénérées chaque nuit.

## Capabilities and Constraints

- Application web responsive : vues délégué conçues d'abord pour le téléphone (navigation en bas),
  vues superviseur pour l'ordinateur.
- Interface **entièrement en français** ; dates au format « 16 oct. 2026 ».
- Connexion simulée (pas de vraie sécurité) : aucune donnée réelle.
- Modules d'IA : points d'extension prêts, non implémentés (réponse « Bientôt disponible »).
- La carte de la tournée (OpenStreetMap) nécessite une connexion internet.
- Le code est lu par le jury : code lisible, commentaires en français.

## Brand Commitments

- Nom **NOOR** (« lumière ») et emblème en étoile à 8 branches (`frontend/src/components/brand/NoorMark.tsx`).
- Identité visuelle existante et validée, décrite dans `CLAUDE.md` (à préserver).
- Couleurs des graphiques validées pour le daltonisme et le contraste (`frontend/src/lib/chartColors.ts`) :
  ne pas les modifier.

## Evidence on Hand

- Données fictives mais réalistes (`backend/seed.py`) : 5 utilisateurs, 200 médecins marocains (dont 10
  quasi-doublons volontaires), 10 produits fictifs à molécules réelles, ~1 600 visites sur 6 mois,
  7 comptes-rendus mentionnant un effet indésirable.
- Captures d'écran dans `docs/screenshots/`.
- **Absences** : aucun utilisateur réel, aucun témoignage, aucun laboratoire partenaire, aucun document produit
  (PDF) dans `docs/products/`. Ne rien inventer de tel.

## Product Principles

1. **Le terrain d'abord** : chaque écran délégué doit être utilisable sur téléphone, en quelques gestes, entre
   deux visites.
2. **Dire quoi faire ensuite** : prochaine visite, comptes-rendus à rédiger, médecins à revoir avant les
   chiffres décoratifs.
3. **L'IA propose, l'humain valide** : jamais d'enregistrement automatique sans relecture ; toujours expliquer
   (citations, raisons, extraits).
4. **Chiffres cohérents partout** : les indicateurs sont calculés côté serveur et se mettent à jour après chaque
   modification.
5. **Lisible par un jury** : code, libellés et parcours compréhensibles sans explication.
