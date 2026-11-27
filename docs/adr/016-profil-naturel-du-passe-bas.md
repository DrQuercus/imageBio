# ADR 016 : le profil « naturel » des filtres, celui du passe-bas de cryoSPARC, devient le profil par défaut

**État :** acceptée (27 novembre 2026). Elle remplace le point 7 de l'[ADR 013](013-filtrer-la-vue-reduite.md).

## Contexte

L'utilisateur trouve le passe-bas de cryoSPARC bien meilleur que celui d'imageBio, à coupure égale. imageBio avait deux profils : un gaussien, par défaut, et un Butterworth d'ordre 4 (« Net »), ajouté par l'ADR 013 comme une proposition, sans que le profil de cryoSPARC soit connu.

Ce qui a été regardé :

- **Le passe-bas que publie cryoSPARC.** `cryosparc.tools.lowpass2` (cryosparc-tools 5.1.0, licence BSD à trois clauses, Structura Biotechnology) multiplie la transformée par `1 / (1 + (r / r_c)^(2·ordre))`, avec `r_c = taille de pixel × N / coupure` et un ordre de 1 par défaut. Le gain vaut donc ½ à la fréquence `1 / coupure` : la même convention que celle d'imageBio. Une image non carrée est complétée par sa moyenne ; la ligne et la colonne de Nyquist sont mises à zéro.
- **L'affichage.** `viewer/gl.ts` moyenne les quatre pixels voisins quand il réduit et montre le pixel tel quel quand il agrandit ; la fenêtre automatique va du 2ᵉ au 98ᵉ centile. Rien de cela ne distingue un profil d'un autre.
- **Le rendu des profils à coupure égale**, sur une micrographie de synthèse (2048 × 2048 à 1,66 Å/px, particules de 130 Å faites de petits domaines, CTF à 1,6 µm de défocus, signal très en dessous du bruit, pente d'épaisseur de glace), filtrée à 20 Å et vue dans imageBio.

À coupure égale, les trois profils ne montrent pas la même image, parce qu'ils ne laissent pas la même chose au-delà de la coupure :

| Profil | Gain à la fréquence `f`, coupure `d` | Reste à `2d` | à `d/2` | à `d/4` | Bruit blanc gardé (puissance, gaussien = 1) |
|---|---|---|---|---|---|
| Naturel (Butterworth d'ordre 1, au carré) | `1 / (1 + (f·d)²)` | 80 % | 20 % | 6 % | 1,39 |
| Gaussien | `0,5^((f·d)²)` | 84 % | 6 % | 0,002 % | 1 |
| Net (Butterworth d'ordre 4, au carré) | `1 / (1 + (f·d)⁸)` | 99,6 % | 0,4 % | rien | 1,16 |

- Le **gaussien** ne laisse presque rien du détail deux fois plus fin que la coupure, et rien au-delà. Les bords des particules sont flous, et le bruit qui reste n'a plus que des fréquences basses : il fait des taches de la taille de la coupure, qui ressemblent à de petites particules.
- Le **net** coupe comme un mur. Le bruit qui reste est concentré juste sous la coupure : il dessine des vermicelles de période voisine de la coupure, et le filtre oscille autour des bords francs.
- Le **naturel** baisse lentement et garde une traîne : le détail plus fin que la coupure est atténué, pas supprimé. Les particules gardent leurs bords et le bruit reste un grain fin, que l'œil sépare des particules. Il laisse passer plus de bruit (39 % de puissance en plus que le gaussien) : c'est le prix de ce rendu.

## Décision

1. **Les filtres ont trois profils nommés** (`proc/fourier.py`, `PROFILES`) : `natural`, `gauss`, `sharp`. Tous ont un gain de ½ à la coupure : changer de profil ne déplace pas la coupure.
2. **Le profil naturel est le profil par défaut**, sur le serveur comme dans l'interface. Une demande de filtre sans profil reçoit le naturel, et non plus le gaussien : les étiquettes (`ETag`) des plans et des statistiques passent à la version 4.
3. **Le paramètre est `profile=natural|gauss|sharp`** sur les routes `plane`, `stats` et `export`. `sharp=true`, l'ancienne écriture, reste lu comme `profile=sharp` ; un nom inconnu est refusé (400) avec la liste des noms. Le profil fait partie de `Processing.key()`, donc des clés de cache et de l'étiquette ; sans filtre, il n'y entre pas.
4. **Dans l'interface**, trois boutons sur la ligne des filtres : **Naturel**, **Lisse** (gaussien), **Net**. Le texte sous la souris de chacun donne ce qu'il garde et ce qu'il laisse à 20 Å, calculé par la même formule que le serveur (`lowpassGain`, `viewer/cryo.ts`). Un lien porte le profil (`fp=gauss`, `fp=sharp`) s'il n'est pas le naturel ; `fs=1`, l'ancienne écriture du profil net, reste lu.
5. **Le passe-haut suit le même profil** : un moins le passe-bas de même coupure, comme avant. Avec le profil naturel il mord donc plus loin sous sa coupure : un passe-haut de 500 Å retire 6 % d'un détail de 125 Å, quand le gaussien n'y touche pas.
6. **L'image est prolongée en miroir d'une coupure entière** avant la transformée pour le profil naturel, contre 0,75 pour le gaussien. Sa réponse décroît comme `exp(−2π r / d)`, moins vite qu'une gaussienne à la longue : 3 % de son poids est au-delà de 0,75 coupure, 0,6 % au-delà d'une coupure. Avec 0,75, le bord opposé d'une image en pente (épaisseur de glace) débordait sur les premiers pixels : 1,4 % du contraste, mesuré ; avec une coupure, moins de 0,1 %.
7. **Le reste ne change pas** : moyenne gardée par le passe-haut, réduction dans Fourier puis filtre pour une vue réduite (ADR 013), taille de pixel par axe.
8. **La ligne et la colonne de Nyquist ne sont pas mises à zéro**, contrairement à `lowpass2` : elles sont atténuées comme le reste. L'écart est celui d'un damier d'un pixel, sous 2 % du contraste de l'image filtrée.

## Options écartées

- **Un réglage de l'ordre** (un curseur de 0,5 à 4) : un réglage de plus à comprendre pour un effet que trois noms couvrent. À reprendre si l'usage le demande.
- **Garder le gaussien par défaut** et proposer le naturel : le défaut est ce que l'on voit en ouvrant une image, et c'est lui que l'utilisateur comparait à cryoSPARC.
- **Compléter l'image par sa moyenne**, comme `lowpass2` : le miroir d'imageBio évite que les bords opposés se mélangent, et ne change rien loin des bords.

## Vérification

- `backend/tests/proc/test_fourier.py` mesure le gain du profil naturel sur des ondes planes (½ à la coupure, 80 % à `2d`, 20 % à `d/2`, 1/17 à `d/4`), à trois tailles de pixel, et compare l'image filtrée à celle de la formule publiée par cryoSPARC, écrite dans le test en numpy seul (image périodique, Nyquist à zéro), sur du bruit blanc, pour quatre couples taille de pixel et coupure. Loin des bords : écart quadratique sous 0,4 % du contraste et écart maximal sous 2 % une fois Nyquist mis de côté ; sous 2 % et 8 % en le laissant. Les deux autres profils s'en écartent de plus de 30 % : le test les distingue. Un dernier test compare les bords à ceux d'un miroir six fois plus large, écrit en numpy, sur une image en pente, en passe-bas et en passe-haut : il échoue avec le prolongement de 0,75 coupure.
- `backend/tests/service/test_reduced_filter.py` vérifie pour les trois profils que réduire puis filtrer donne la réduction du plan filtré (ADR 013). Mesuré pour le profil naturel : 0,2 à 0,6 % au centre, 2 à 9 % bords compris, dans les bornes du tableau de l'ADR 013.
- `backend/tests/api/test_cryo.py` : les trois noms, le défaut, l'ancienne écriture, un nom inconnu, une étiquette par profil.
- `frontend/tests/cryo.test.ts`, `tests/api.test.ts` : formules des trois profils, textes des boutons, liens d'avant et d'après. `frontend/e2e/cryo.spec.ts` : sur un réseau de 10 Å filtré à 20 Å, l'écart-type affiché est celui que prévoit chaque profil (0,145, 0,052, 0,030). `e2e/layout.spec.ts` : changer de profil ne déplace rien.

## Limites

- **Rien n'a été comparé sur de vraies images**, ni côte à côte avec l'écran de cryoSPARC : c'est à l'utilisateur de juger sur ses micrographies.
- **La fonction publiée n'a pas été exécutée ici** : le paquet n'a pas été installé dans la session de développement. La référence du test est sa formule, relue dans le code source de la version 5.1.0.
- **Le code de l'interface web de cryoSPARC n'est pas publié.** `lowpass2` est la seule définition accessible ; rien ne dit que l'interface utilise le même ordre, ni que son rendu ne tient pas aussi à autre chose (fenêtre de contraste, débruitage).
- **Une pente d'épaisseur de glace** étale la fenêtre de contraste automatique, quel que soit le profil. Le passe-haut (1000 ou 500 Å) la retire ; imageBio ne l'applique pas d'office.

## Conséquences

- Une image filtrée ouverte sans préciser de profil change d'aspect : plus de grain, des particules plus nettes. Un lien fait avant ce changement, sans `fs=1`, montrait un gaussien ; il montre maintenant le profil naturel. Le gaussien est à un clic (« Lisse »).
- Les réponses gardées par un navigateur avant ce changement ne sont pas resservies (version de l'étiquette).
- L'écart-type d'une image filtrée au profil naturel est plus grand qu'au gaussien, à coupure égale : la fenêtre automatique s'y adapte.
