# imageBio : l'interface web

La visionneuse : React, TypeScript et un canevas WebGL2. Elle parle à l'API du backend (voir [`../backend/README.md`](../backend/README.md)).

## Utilisation

Une fois construite, l'interface est servie par le backend lui-même :

```bash
npm ci
```

```bash
npm run build
```

```bash
imagebio serve --local /chemin/vers/mes/donnees
```

Puis ouvrir `http://127.0.0.1:8000`. La construction écrit dans `backend/src/imagebio/static/`, qui n'est pas versionné.

Pour développer, avec rechargement à chaud (le serveur de Vite relaie `/api` vers le backend sur le port 8000) :

```bash
npm run dev
```

## Ce que fait la visionneuse

- **Affichage sur la carte graphique.** Le serveur envoie les valeurs brutes des pixels. La fenêtre de contraste, le gamma, l'inversion et la palette sont calculés dans le shader : les régler ne déclenche aucune requête.
- **Deux niveaux de détail.** Une vue d'ensemble binnée de tout le plan, puis la région visible à la résolution que l'écran peut montrer. Une image de 4K ou plus ne voyage jamais en entier à pleine résolution.
- **Vraie valeur sous le curseur**, avec la mention « moyenne N×N » quand l'affichage est binné.
- **Taille de pixel avec sa provenance.** Si le fichier ne la donne pas, elle est marquée inconnue et peut être saisie ; la règle n'affiche alors que des pixels.
- **Règle et barre d'échelle** en Å, nm ou µm.
- **Piles** : curseurs T, Z et C ; le lecteur ne demande le plan suivant qu'une fois le plan courant affiché.
- **Galerie** (bouton « Galerie », touche `G`) : tous les plans d'une pile côte à côte, pour des particules extraites, les sections d'un volume ou des moyennes de classes. Un clic ouvre le plan dans la visionneuse. Les moyennes de classes 2D de RELION (`*_classes.mrcs`) portent la part des particules et la résolution de chaque classe, lues dans le fichier `_model.star` voisin, et se trient par population ou par numéro.
- **Palettes** : gris, Fire et Ice d'ImageJ, Viridis, HiLo, couleurs pures, import d'un fichier `.lut`.
- **Lien partageable** : le fichier, le plan, le zoom, la fenêtre, la palette et les réglages du mode Cryo sont dans l'adresse.
- **Ouvrir dans Fiji** : télécharge le plan affiché, tel qu'il est traité, en TIFF ImageJ avec sa taille de pixel ; « + pile » télécharge tout le fichier tel qu'il est enregistré (1 Gio au plus). imageBio ne mesure pas de régions et ne seuille pas : cela se fait dans Fiji ([ADR 009](../docs/adr/009-perimetre-cryo-et-live.md)).

## Mode Live

Le bouton **Live** de la barre du haut ouvre le suivi d'une session d'acquisition. Une session est désignée par l'adresse (`#live=<dossier>`) : ouvrir ce lien surveille le dossier, ou retrouve la surveillance qu'on a déjà dessus.

- **Choisir un dossier** dans le navigateur de gauche, puis « Surveiller ce dossier ». Les sessions suivies restent listées ; le carré arrête la surveillance sans effacer ce qui a été indexé, la croix d'une session arrêtée l'oublie.
- **Cartes d'état** : nombre d'images, débit des arrivées (sur 5 minutes et sur l'heure), temps écoulé depuis la dernière image (vert sous 2 minutes, orange sous 10, rouge au-delà), place restante sur le disque, état du scrutateur.
- **Graphe** des acquisitions par minute : les arrêts de la collecte se voient d'un coup d'œil.
- **Grille de vignettes**, la plus récente d'abord. Seules les tuiles visibles existent dans la page : une session de 50 000 images défile comme une de 50. Une image en cours d'écriture est montrée en pointillés, avec la raison, et n'a pas de vignette tant qu'elle n'est pas complète. « Non vérifié » marque les images indexées depuis un dossier au repos, sans contrôle du fichier.
- **Glace.** Chaque tuile porte la glace de son image. Sans étalonnage, c'est la glace relative ln(I₀/I) par rapport aux images les plus claires de la session : 0 pour une image aussi claire qu'elles, 1 pour 2,7 fois moins de coups. Le panneau « Glace » reçoit les coups moyens d'un trou vide (lus dans l'info-bulle d'une tuile prise dans un trou) et le libre parcours moyen du microscope : l'épaisseur est alors en nanomètres, et les trous vides sont marqués. Une marque signale aussi la glace cristalline (rapport de l'anneau de glace au-dessus de 1,2) et les images dix fois plus sombres que la référence ; l'info-bulle donne les nombres, dont la dérive du film quand le serveur la mesure. La carte « Glace » résume les 50 dernières images mesurées.
- **Tri, filtre, vues.** La grille se trie par heure, glace, anneau de glace, défocus, dose ou dérive (les images sans la valeur vont à la fin), se limite aux images marquées ou sans marque, et montre au choix les acquisitions ou les vues d'ensemble d'EPU : trous, carrés, atlas.
- **CTF.** Chaque tuile porte le défocus estimé et la résolution jusqu'à laquelle les anneaux de Thon suivent (« fit »). C'est un indicateur de suivi : ajustement rapide, sans astigmatisme.
- **Seuils d'acceptation**, dans le panneau de gauche : résolution du fit, glace, anneau de glace, dérive, bornes du défocus. Une tuile hors seuils est entourée et dit pourquoi ; la carte « Acceptées » donne la part d'images qui passent ; la grille se limite aux acceptées ou aux rejetées. Une mesure qu'une image n'a pas ne compte pas contre elle. Rien n'est supprimé ni déplacé.
- **Traitement**, quand le serveur déclare des programmes (alignement des films, ajustement du CTF) : une case par session les demande pour ce qui arrive. L'info-bulle d'une tuile donne ce que chaque programme a rendu, ou pourquoi il n'a rien rendu ; le tri et les seuils prennent l'ajustement du programme à la place de l'estimation rapide, et le mouvement suivi par l'alignement à la place de la dérive.
- **Graphiques** (à côté de « Carte ») : images et verdicts dans le temps, défocus mesuré face au défocus visé, résolution du CTF et glace dans le temps, histogrammes (CTF, défocus, glace, mouvement, astigmatisme, anneau de glace), tableau par carré de grille ; pour les images montrées. Calculés par `live/stats.ts` comme le rapport du serveur.
- **Rapport de qualité** : l'écrire maintenant, l'écrire ou non à la fin de la surveillance, le lire dans le navigateur ou le télécharger (zip, page, JSON, CSV). La ligne « Atlas » dit quel atlas la page montrera (celui d'EPU trouvé dans la session, ou un autre choisi dans l'explorateur de fichiers : « Choisir… », « Retirer »).
- **Microscope** : tension, Cs et contraste d'amplitude de la session, avec ce qui est en vigueur et d'où cela vient.
- **Carte des acquisitions** : les positions de platine des images montrées, à la même échelle sur les deux axes, colorées selon le verdict ; un clic ouvre l'image.
- **Un clic sur une tuile** ouvre l'image dans la visionneuse ; le bouton Live y ramène à la session.
- **Alertes**, dans le panneau de gauche : cocher les canaux proposés par le serveur, saisir un ou plusieurs seuils (minutes sans image, pourcentage d'espace libre, pourcentage du débit horaire), enregistrer. « Tester » envoie un message d'essai et dit quels canaux l'ont pris. Les règles appartiennent à la surveillance : elles sont gardées par le serveur. Une alerte en cours entoure de rouge la carte concernée.

La page demande toutes les trois secondes ce qui a changé depuis le dernier changement qu'elle connaît.

## Paramètres

Quand le serveur garde ses comptes ([ADR 017](../docs/adr/017-comptes-integres.md)), la page commence par demander `GET /api/session` (`Root.tsx`) et montre une **page de connexion** (`components/SignIn.tsx`) à qui n'est pas connecté : nom, mot de passe, puis le choix d'un mot de passe quand celui donné est provisoire. Une session qui finit en cours de travail ramène cette page sans recharger (`SESSION_EVENT` dans `api/client.ts`) ; ce qui est tapé n'est jamais effacé par une réponse, et le message garde sa place. En HTTP, une ligne dit que le mot de passe circule en clair. Le nom et « Se déconnecter » sont dans la barre du haut (`components/UserMenu.tsx`).

Le bouton « Paramètres » (adresse `#settings`) montre son compte à chacun : nom, rôle, groupes (du serveur d'accès et donnés par un administrateur), dossiers lisibles ; en mode comptes, on y change son mot de passe, et un administrateur y fait, redonne et supprime des comptes. L'onglet « Scripts et IA » (`#settings=ai`) fait ses clés personnelles et donne de quoi brancher un assistant ([ADR 015](../docs/adr/015-cles-et-assistants.md), [`docs/ia.md`](../docs/ia.md)) ; la clé n'est montrée qu'une fois et n'est mise dans aucun extrait. Un administrateur y trouve aussi les onglets Comptes, Dossiers de données, Microscope et Live, Alertes, Configuration (lecture seule) et Journal ([ADR 014](../docs/adr/014-page-de-parametres.md)). Les formulaires sont vérifiés par `settings/forms.ts` avant l'envoi ; le serveur vérifie de nouveau. Chaque section dit si elle vient du fichier de configuration ou a été changée ici ; « Revenir au fichier » l'oublie. Un enregistrement refusé parce qu'un autre administrateur a enregistré entre-temps recharge la page avec ses réglages.

## Mode Cryo

Le panneau **Cryo** apparaît pour toute image qui n'est pas en couleurs. Les calculs sont faits par le serveur, à pleine résolution, avant la découpe et le binning (sauf une vue réduite filtrée, réduite dans Fourier puis filtrée : [ADR 013](../docs/adr/013-filtrer-la-vue-reduite.md)) ; les réglages se conservent d'un fichier au suivant.

- **Passe-bas et passe-haut en Å.** Un curseur sur une échelle logarithmique (passe-bas de Nyquist à 200 Å, passe-haut de 50 à 5000 Å, valeurs arrondies à deux chiffres), des préréglages (30, 20, 10, 5 Å ; 2000, 1000, 500 Å) et une valeur libre validée par Entrée. Tenu, le curseur envoie une valeur toutes les 90 ms au plus : la vue d'ensemble suit (35 ms de calcul au bin 4 d'une image 4k), et le détail en pleine résolution n'est chargé qu'au relâchement ; pendant ce temps, l'histogramme et la fenêtre automatique viennent de la vue d'ensemble, puis de nouveau du plan entier. Les flèches du clavier passent à la valeur voisine (20, 21, 22 Å). Trois profils, tous de gain ½ à la coupure ([ADR 016](../docs/adr/016-profil-naturel-du-passe-bas.md)) : **Naturel** (par défaut, le passe-bas de cryoSPARC : il baisse lentement, les particules restent nettes sur un grain fin), **Lisse** (gaussien) et **Net** (Butterworth d'ordre 4). Le texte sous la souris de chaque bouton dit ce qu'il garde et ce qu'il laisse à 20 Å (`lowpassGain`, la formule du serveur). Le profil est envoyé (`profile=`) et mis dans le lien (`fp=`) s'il n'est pas le naturel ; `fs=1`, l'ancien lien du profil net, reste lu. **Filtres actifs** ou la touche `L` coupent et rallument les filtres sans perdre leurs réglages. Si la taille de pixel est inconnue, le filtre attend qu'elle soit saisie ; si le passe-bas n'est pas plus fin que le passe-haut, il n'est pas envoyé. Le panneau dit pourquoi dans les deux cas.
- **Moyenne de frames.** Une fenêtre de N frames à partir de la frame courante : « 5 frames » sur la frame 3 donne la moyenne des frames 3 à 7. La fenêtre suit le curseur de frames et le lecteur ; « Toutes » couvre le film entier.
- **Fractions EER par frame** : le nombre de fractions sommées dans chaque frame affichée. Le bouton « ≈ 1 e⁻/Å² » le calcule à partir de la dose par fraction donnée par le film et de la taille de pixel.
- **Référence de gain.** La liste propose les fichiers dont le nom contient « gain » dans le dossier du film et dans le dossier parent, en commençant par celui que le film nomme dans ses métadonnées. Le serveur vérifie l'orientation de la référence sur le film : confirmée, non vérifiable (trop peu de dose), ou enregistrée dans une autre orientation, avec un bouton **Corriger**. L'orientation et l'inversion (image de coups) se règlent aussi à la main. Un gain n'est conservé d'un fichier au suivant que dans le même dossier et pour le même type de fichier, pour ne pas corriger deux fois une image déjà traitée.
- **Réduction dans Fourier.** Les vues réduites (image entière, zoom arrière) gardent les basses fréquences de la transformée au lieu de moyenner des blocs de pixels : pas de repliement, et les détails plus gros que le nouveau pixel gardent tout leur contraste. Une transformée par plan : plus lent, donc au choix. Une vue filtrée passe toujours par Fourier, case cochée ou non.
- **Pointés.** Un fichier `.star`, `.box`, `.cbox` ou `.cs` cliqué dans la liste de gauche est superposé à l'image en cercles à la taille des boîtes ; celui qui porte le nom de l'image est proposé dans le panneau. Un fichier de jeu entier (`particles.star`) suit d'une image à l'autre et ne montre que les particules de l'image affichée. Réglages : diamètre des cercles, seuil de score, et « Retourner Y » pour les programmes qui comptent les lignes depuis le bas (rien n'est retourné d'office). Le panneau dit combien de particules sont montrées et ce que le serveur a remarqué (points hors de l'image, aucune micrographie du fichier ne correspondant).
- **Spectre de puissance** (touche `P`), à côté de l'image : spectre en échelle logarithmique, anneaux de résolution en Å, anneau de la glace à 3,7 Å, moyenne radiale, résolution sous le curseur, agrandissement du centre ×2 et ×4. Il est calculé sur l'image après moyenne et gain, mais sans les filtres.
- **Défocus.** Le bouton « CTF » du spectre demande au serveur le défocus d'après les anneaux de Thon et dessine les zéros attendus sur le spectre et sur la moyenne radiale. Quand le spectre ne montre pas d'anneaux, il le dit et ne donne pas de valeur.

| Touche | Action |
|---|---|
| `←` `→` | Plan précédent / suivant |
| `Espace` | Lecture / pause |
| `A` | Contraste automatique |
| `I` | Inverser |
| `R` | Règle ; `Échap` pour revenir au déplacement |
| `P` | Spectre de puissance |
| `G` | Galerie des plans d'une pile |
| `L` | Couper ou rallumer les filtres (réglages gardés) |
| `C` | Cercle d'un diamètre en Å autour du curseur |
| `N` ou `Page ↓`, `B` ou `Page ↑` | Image suivante, précédente du dossier (réglages gardés ; une taille de pixel saisie, seulement vers une image de même taille et de même taille de pixel dans son fichier). Sur un curseur, `Page ↑` et `Page ↓` déplacent le curseur |
| `F` ou `0` | Ajuster à la fenêtre |
| `1` | 1 pixel image = 1 pixel écran |
| `+` `-` | Zoom |
| Molette | Zoom centré sur le curseur |
| Double-clic | Ajuster à la fenêtre |

## Tenue à l'usage

Ajouté le 27 novembre 2026, après un tour de l'application à l'écran et une relecture indépendante de l'interface.

- **Rien ne bouge sous la souris.** Ce qui apparaît pendant qu'on tient un curseur ou qu'on zoome ne prend pas de ligne : la note de l'histogramme réduit est posée sur l'histogramme, le niveau à l'écran et Nyquist ont chacun leur ligne, les options de filtre sont toujours là (grisées sans filtre). Les colonnes gardent la place de leur barre de défilement, la barre du haut tient sur une ligne. `e2e/layout.spec.ts` mesure la position de chaque commande pendant un glissement, un zoom, un défilement de frames et à trois largeurs de fenêtre.
- **Panneaux repliables** (`components/Panel.tsx`) : un clic sur le titre, un résumé quand c'est replié, l'état gardé par le navigateur. Dans le Live, les six panneaux de réglages d'une session sont repliés au départ. Un panneau replié n'affiche pas son contenu, mais garde ses saisies.
- **Erreurs** (`api/errors.ts`) : le serveur répond un code stable et une phrase en anglais ; l'interface dit en français ce qui s'est passé et ce qu'on peut faire (`ErrorBanner` : « Réessayer », « Recharger »). Tout composant remonte l'erreur brute (`onError(e)`), jamais un texte. Un message tombe dès qu'un fichier s'ouvre. Une réponse qui n'est pas du JSON, ou une redirection (jamais suivie), est dite comme une session à renouveler.
- **Serveur absent.** Visionneuse : « Réessayer », ou recliquer le fichier. Live : la barre d'état le dit, l'écran reste, la boucle redemande de moins en moins souvent (30 s au plus) et tout de suite quand le réseau ou l'onglet revient ; une session oubliée ailleurs arrête la boucle. Les vignettes qui ont échoué sont redemandées (`components/Thumb.tsx`).
- **Chargement** : un trait court en haut de l'image tant que des pixels sont en route, sauf pour une réponse immédiate.
- **Page blanche** : `ErrorBoundary` affiche un message et un bouton pour recharger. Un canevas dont la carte graphique a repris la surface est remplacé, et l'image revient.
- **Saisie** : le noir et le blanc de la fenêtre se tapent en entier et s'appliquent à `Entrée` ; les champs des panneaux du Live ne sont plus réécrits par le serveur pendant qu'on y tape (`live/drafts.ts`).
- **Navigateur de fichiers** : chemin cliquable, bouton pour relire le dossier, filtre qui cherche dans tout le dossier, liste gardée quand le serveur ne répond pas.
- **Aide** : `?` liste les raccourcis. Les boutons de zoom sont en bas, à côté du pourcentage.
- **Carte des acquisitions** sur un canevas : 30 000 images ne coûtent plus 30 000 éléments de page.

Non fait : replier les colonnes latérales pour donner toute la largeur à l'image sur un petit écran.

## Organisation du code

```
src/
  api/client.ts, types.ts     client typé de l'API ; décodage des plans
  api/errors.ts               ce qui a échoué, dit à l'utilisateur (fonctions pures)
  viewer/view.ts              géométrie de la vue, choix du niveau de détail (fonctions pures)
  viewer/gl.ts                moteur de rendu WebGL2 (textures flottantes, shader de contraste)
  viewer/planes.ts            chargement des plans, cache côté client
  viewer/luts.ts              palettes et lecture des fichiers .lut
  viewer/ViewerCanvas.tsx     canevas, interactions, règle, barre d'échelle, cercle du curseur
  viewer/profile.ts, siblings.ts   profil le long de la règle, images voisines d'un dossier (fonctions pures)
  viewer/cryo.ts              mode Cryo : traitements demandés au serveur, pointés, géométrie du spectre (fonctions pures)
  viewer/gallery.ts, Gallery.tsx   galerie d'une pile : ordre et étiquettes (fonctions pures), grille de vignettes
  viewer/SpectrumView.tsx     spectre de puissance, anneaux de résolution, moyenne radiale
  live/store.ts               mode Live : fusion des changements, grille virtuelle, libellés (fonctions pures)
  live/drafts.ts              champs qui suivent le serveur sans écraser ce qu'on tape ; mention
                              « enregistré » qui ne vaut que pour ce qui a été envoyé (useSaved)
  live/LiveView.tsx           mode Live : sessions suivies, boucle de suivi, mise en page
  live/ImageGrid.tsx, StatsBar.tsx, RateGraph.tsx   grille de vignettes, cartes d'état, graphe
  live/AlertsPanel.tsx, IcePanel.tsx   règles d'alerte de la session, étalonnage de la glace
  live/QualityPanel.tsx, StageMap.tsx  seuils d'acceptation, carte des positions de platine
  live/stats.ts, Charts.tsx    statistiques d'une session (fonctions pures), graphiques en SVG
  live/ReportPanel.tsx, MicroscopePanel.tsx  rapports de qualité, microscope de la session
  live/ProcessingPanel.tsx    programmes du serveur : la case de la session, le décompte
  Root.tsx                    qui est connecté (mode comptes), puis choix du mode d'après l'adresse
                              (visionneuse, Live ou paramètres)
  settings/forms.ts           formulaires de la page de paramètres (fonctions pures)
  settings/SettingsView.tsx   page de paramètres : mon compte, scripts et IA (clés personnelles,
                              client, configuration MCP) ; pour les administrateurs, comptes,
                              dossiers, microscope et Live, alertes, configuration, journal
  settings/assistant.ts       configuration MCP et commandes à copier (fonctions pures)
  components/                 navigateur de fichiers, contraste, pile, panneau Cryo, informations,
                              taille de pixel (ScalePanel), règle, profil et cercle (MeasurePanel),
                              panneau repliable (Panel), bandeau d'erreur (ErrorBanner), garde-fou
                              d'affichage (ErrorBoundary), vignette qui se redemande (Thumb), aide (Help),
                              page de connexion (SignIn), nom et déconnexion (UserMenu)
  clipboard.ts                copie d'un texte, avec ou sans presse-papier du navigateur
  state/url.ts                état de la vue dans l'adresse
  state/passwords.ts          ce que le serveur refuserait d'un mot de passe, dit avant l'envoi ;
                              page servie en clair ou non (fonctions pures)
  App.tsx                     l'application
tests/                        tests unitaires (vitest)
e2e/                          tests de bout en bout (Playwright) et générateur de fichiers
```

## Tests

```bash
npm run typecheck
```

```bash
npm test
```

```bash
npm run build && npm run e2e
```

Les tests de bout en bout lancent le vrai backend sur des fichiers générés par `e2e/make_fixtures.py`, dont les valeurs sont prévisibles à partir de la position du pixel. Un second serveur, en mode proxy (port 8767, fichiers de `e2e/proxy_fixtures.py`), sert aux clés personnelles : les tests y jouent le proxy en envoyant `X-Forwarded-User`. Le port 8766 est pris par le récepteur d'alertes de `e2e/live.spec.ts`.

- `e2e/viewer.spec.ts` vérifie les critères du jalon M2 : valeur exacte sous le curseur, aucun plan redemandé quand on règle le contraste, une seule requête de plan en vol pendant la lecture, affichage des images avec NaN et pixel chaud, lien qui reproduit la vue, nom de fichier hostile affiché comme du texte ; l'export vers Fiji relu comme un TIFF calibré ; un lien qui arrive pendant que la page s'apprête à réécrire son adresse, et qui ne doit pas être perdu ; et la galerie d'une pile de moyennes de classes, triée par population d'après le fichier de RELION ; l'image suivante et précédente d'un dossier avec les réglages gardés, le cercle du curseur dessiné à son diamètre, et le profil le long de la règle copié pour un tableur.
- `e2e/live.spec.ts` vérifie le mode Live sur une session de 120 expositions écrite par le microscope simulé : affichage immédiat, tuiles limitées à ce qui est visible, image écrite en deux moitiés qui reste « en cours » entre les deux, aller-retour avec la visionneuse, démarrage, arrêt et oubli d'une surveillance, image de glace cristalline déposée dans la session et marquée comme telle, réglage d'une alerte et message d'essai reçu par un récepteur local ; étalonnage de la glace en nanomètres, marques, tri, filtre et vue des carrés ; seuils d'acceptation (tuile rejetée, décompte, filtre) et carte des acquisitions ; graphiques, rapport de qualité (écrit, lu, téléchargé, réglage gardé ; l'atlas trouvé dans la session et la vue de chaque carré dans la page, un autre atlas choisi dans l'explorateur puis retiré) et microscope de la session ; programmes du serveur (un remplaçant de CTFFIND déclaré par le serveur de test : la case, le résultat sur la tuile d'une image qui arrive, le choix gardé par le serveur).
- `e2e/settings.spec.ts` vérifie la page de paramètres (serveur de test en mode autonome : son utilisateur est administrateur) : son compte, atteint depuis la visionneuse et le Live ; un dossier hors des parents permis refusé sans chemin dans le message, un dossier voisin ajouté, servi aussitôt, gardé, puis le retour au fichier ; microscope, Live, canal d'alerte (dont les utilisateurs ne voient que le nom), compte ajouté puis retiré, journal sans adresse ; et un changement refusé parce qu'un autre administrateur a enregistré entre-temps.
- `e2e/signin.spec.ts` vérifie la connexion (troisième serveur de test, en mode comptes, `e2e/accounts_fixtures.py`) : refus, connexion, déconnexion, mot de passe provisoire à remplacer, comptes gérés par un administrateur, changement de son mot de passe, et la mise en page du formulaire (rien ne bouge quand un message arrive).
- `e2e/keys.spec.ts` vérifie les clés personnelles (serveur en mode proxy) : une clé faite dans la page, montrée une fois et plus après un rechargement, qui lit avec les droits de sa propriétaire, se voit refuser une écriture et ne marche plus une fois révoquée ; un administrateur qui voit les clés d'un compte et les révoque ; le client téléchargé ; les extraits de configuration sans la clé. `e2e/settings.spec.ts` vérifie aussi l'onglet « Scripts et IA » en mode autonome (pas de clé, configuration sans clé, fichiers et description de l'API servis).
- `e2e/layout.spec.ts` vérifie que rien ne bouge : chaque commande garde sa place pendant qu'un curseur de filtre est tenu, pendant un zoom à travers les niveaux, pendant le défilement des frames, et la barre du haut tient sur une ligne à 1280, 1024 et 900 pixels.
- `e2e/robust.spec.ts` vérifie ce qui se passe quand ça va mal, en refusant, retardant ou remplaçant des réponses : erreurs en français et oubliées à l'ouverture suivante, « Réessayer », session expirée, trait de chargement, perte de la surface graphique, page qui échoue à se dessiner, panneaux repliés et retrouvés, aide, navigateur de fichiers (chemin, relecture, panne), Live sans serveur puis de retour, session oubliée ailleurs, copie du lien sans presse-papier.
- `e2e/review.spec.ts` : une régression par défaut trouvé à la relecture indépendante de l'interface (dix scénarios, vérifiés en échec sur le code d'avant).
- `e2e/cryo.spec.ts` vérifie le mode Cryo sur des fichiers dont la réponse est connue : un réseau de période 10 Å (passe-bas, pic du spectre sur l'anneau de 10 Å), une pile en escalier (moyenne des frames 3 à 7), un film EER (regroupement des fractions) et un détecteur synthétique dont le gain est enregistré tête en bas (détection et correction) ; des pointés dessinés au pixel près (fichier de boîtes, fichier d'un jeu entier, retournement, diamètre, seuil de score) ; et la réduction dans Fourier demandée pour la vue d'ensemble comme pour le détail ; les trois profils de filtre, l'ancien lien `fs=1` et la touche `L` ; un curseur de filtre tenu qui ne demande que la vue d'ensemble, puis le détail au relâchement ; la taille de pixel saisie qui remplace celle de l'en-tête (filtre, lien, export) puis la rétablit ; le défocus lu sur une image synthétique de CTF connu, et aucune valeur annoncée sur une image sans anneaux.

La page interdit `eval` et les scripts en ligne (Content-Security-Policy). Dans un test Playwright, passez une fonction à `page.waitForFunction`, pas une chaîne.
