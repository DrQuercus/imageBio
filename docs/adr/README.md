# Décisions d'architecture (ADR)

Une décision par fichier. Chaque fichier donne le contexte, la décision, ses conséquences et les alternatives écartées. Une décision se remplace par un nouvel ADR ; on ne réécrit pas l'ancien, on le marque « remplacé par ».

| N° | Décision | État |
|---|---|---|
| [001](001-licence.md) | Cœur sous licence MIT, code GPL isolé dans un worker | Proposée (à confirmer) |
| [002](002-stack.md) | Backend Python FastAPI, frontend React/TypeScript WebGL2 | Acceptée |
| [003](003-chemins-logiques-api-sans-etat.md) | Chemins logiques et API de datasets sans état | Acceptée |
| [004](004-modele-de-donnees.md) | Modèle de données : axes TCZYX, plans 2D, calibration avec provenance | Acceptée |
| [005](005-authentification.md) | Authentification déléguée au reverse proxy, écoute en local | Proposée (à confirmer), amendée par 017 |
| [006](006-traitements-cote-serveur.md) | Traitements du mode Cryo côté serveur, dans un ordre fixe | Acceptée, amendée par 013 |
| [007](007-live.md) | Mode Live : scrutation par dossier, index SQLite, suivi par numéro de séquence | Acceptée |
| [008](008-pointes-et-galeries.md) | Pointés et galeries : lus par le serveur, jamais retournés d'office | Acceptée |
| [009](009-perimetre-cryo-et-live.md) | Périmètre recentré sur le cryo et le suivi en direct : pas de cœur ImageJ | Acceptée |
| [010](010-exploitation.md) | Exploitation : pile réduite, secret partagé avec le proxy, sauvegarde de l'index, `/metrics` | Acceptée |
| [011](011-programmes-externes.md) | Programmes externes (MotionCor3, CTFFIND) : listes d'arguments déclarées, isolement, tour de rôle | Acceptée, jamais essayée avec les vrais programmes |
| [012](012-rapport-de-collecte.md) | Rapport de qualité d'une collecte (HTML autonome, JSON, CSV) et microscope d'une session | Acceptée |
| [013](013-filtrer-la-vue-reduite.md) | Une vue réduite filtrée est réduite dans Fourier, puis filtrée ; profil de filtre net | Acceptée, point 7 remplacé par 016 |
| [014](014-page-de-parametres.md) | Page de paramètres : groupes et rôle d'administrateur gérés par imageBio, réglages modifiables par un administrateur | Acceptée |
| [015](015-cles-et-assistants.md) | Clés personnelles en lecture seule, client et serveur MCP pour les scripts et les assistants | Acceptée, jamais essayée avec un vrai assistant |
| [016](016-profil-naturel-du-passe-bas.md) | Trois profils de filtre nommés ; le naturel, celui du passe-bas de cryoSPARC, par défaut | Acceptée, jamais comparée sur de vraies images |
| [017](017-comptes-integres.md) | Comptes intégrés et page de connexion : imageBio seul, en HTTP, sans proxy ; le mode proxy reste pour HTTPS | Acceptée, jamais essayée sur un vrai réseau de laboratoire |
