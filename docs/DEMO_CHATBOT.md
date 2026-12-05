# Démonstration du chatbot NOOR (retour du laboratoire, 5 déc. 2026)

Le laboratoire veut voir quatre questions, plus une analyse du CPA. Tout marche **sans clé API**
(c'est le cas du site en ligne) : les réponses viennent des documents validés et des calculs de NOOR.

## Avant de commencer

1. Ouvrir https://noor-demo.onrender.com sur la tablette (ou l'ordinateur).
2. Se connecter avec **Youssef El Idrissi** (délégué, Casablanca).
3. Ouvrir l'assistant : bouton **Assistant NOOR** (en bas à droite sur ordinateur, en haut sur tablette et mobile).
4. Entre deux questions, le bouton ↺ **Nouvelle conversation** (en haut du panneau) vide l'écran.

Les données de démo sont régénérées chaque nuit à 4 h. Les chiffres ci-dessous ont été vérifiés pour les
5 et 8 déc. 2026 (identiques ces deux jours).

## Les 5 questions à taper

| # | Question exacte | Ce que l'on montre | Statut |
|---|---|---|---|
| 1 | `Peut-on donner Amoxira à un enfant de moins de 6 ans ?` | Réponse tirée du RCP, une ligne par section. Sous « Sources », cliquer **Voir le passage dans le document** : la section entière s'affiche, les phrases utilisées sont surlignées. | En direct |
| 2 | `Comment remplir ma semaine ?` | Mode d'emploi pour un nouveau délégué, tiré du guide d'utilisation (section 20), passage consultable. | En direct |
| 3 | `Quel est mon CPA ?` | CPA de décembre à date (15 % environ : le mois vient de commencer), puis le dernier mois complet : **novembre, CPA 87,2 %, CPA F1 85,8 % (139 sur 162)**. Même chiffre que la page Statistiques (lien « Vérifier dans la page »). | En direct |
| 4 | `Quel est le prix d'Amoxira ?` | Refus clair : l'information n'est pas dans les documents validés, l'assistant dit ce que le RCP contient et n'invente rien. | En direct |
| 5 | `Quels médecins F1 ne sont pas conformes en novembre ?` | L'analyse demandée par le laboratoire, détaillée ci-dessous. | En direct |

### Question 5 : l'analyse du CPA

Réponse attendue pour Youssef :

- « Votre CPA F1 en novembre 2026 (mois complet) est de **85,8 %** : 139 médecins F1 sur 162 ont été vus à la fréquence prévue. »
- « **23 médecins F1** ne sont pas conformes au ciblage : aucun n'a été visité dans le mois.
  Vérification : 139 conformes + 23 non conformes = 162 ciblés. »
- « Pourquoi ? D'après le planning : 21 n'avaient aucune visite planifiée ce mois-là ; 2 avaient une visite reportée. »
- Puis la **liste des 23 médecins** : prévu / réalisé, la cause, la date de la dernière visite.
  Toucher un nom ouvre la fiche du médecin ; rouvrir l'assistant : la conversation est toujours là.

Variantes qui marchent aussi :

- `Mon CPA F1 est de 85 %, liste les médecins non conformes à mon ciblage` (la phrase du laboratoire)
- `Quels médecins F2 ne sont pas conformes en novembre ?` (2 médecins F2 vus une seule fois au lieu de deux, visites annulées)
- `Pourquoi mon CPA est bas ?` (F1 et F2 ensemble)
- Superviseur (connexion par e-mail `nadia.tazi@noor-demo.ma`, mot de passe `demo`) :
  `Analyse le CPA F1 de Youssef en novembre`. Un délégué, lui, ne peut pas analyser un collègue.

Pour vérifier devant le jury : page **Statistiques**, choisir « novembre 2026 » : CPA F1 85,8 %.

## Questions de secours (si le jury en propose d'autres)

- Produit : `Quelles sont les contre-indications de Cardiovex ?`, `Amoxira est-il autorisé pendant la grossesse ?`
- Information médicale : `Quelle différence entre Gram positif et Gram négatif ?`
- Mode d'emploi : `Comment rédiger le compte-rendu d'une visite ?`, `Comment est calculé le CPA ?`
- Hors sujet : `Qui a gagné la coupe du monde ?` → refus poli, aucune source inventée.

## En direct, simulé, à intégrer

- **En direct** : les 5 questions ci-dessus, calculées à chaque question sur le site en ligne.
- **Simulé** : les données (médecins, visites, ventes) et les documents (RCP simplifiés, guide) sont fictifs,
  écrits pour la démonstration.
- **À intégrer dans NOOR** : brancher les vrais documents validés du laboratoire (RCP, guide de NOOR),
  le vrai ciblage et les visites du délégué. Avec une clé API, Claude rédige des réponses plus naturelles,
  mais les chiffres et la liste viennent toujours du calcul de NOOR (testé).

## Tests automatiques

```powershell
cd backend
python -m pytest tests/test_chatbot_demo.py
```

41 tests : chaque question ci-dessus, pour les 4 délégués, avec un recalcul indépendant des médecins non conformes.
