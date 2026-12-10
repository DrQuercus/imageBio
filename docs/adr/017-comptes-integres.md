# ADR 017 : comptes intégrés et page de connexion, pour une installation en HTTP sans proxy

**État :** acceptée (10 décembre 2026). Elle amende l'ADR 005 (l'authentification déléguée au proxy n'est plus la seule voie), l'ADR 010 (la pile livrée par défaut), l'ADR 014 (« les mots de passe restent au proxy » ne vaut plus que dans le mode proxy) et l'ADR 015 (ce que deviennent les clés personnelles dans ce mode).

## Contexte

La demande : « une page d'authentification propre ; finalement rester en HTTP, c'est plus simple ».

Jusqu'ici, un serveur imageBio joignable du réseau exigeait un proxy devant lui : Caddy, un certificat, un fichier de mots de passe tenu à la main, et pour se connecter la fenêtre grise du navigateur (authentification « basic »), sans bouton pour se déconnecter. Pour le réseau d'un laboratoire, c'est beaucoup de pièces, et la plus visible est la moins soignée.

## Décision

### Un troisième mode d'authentification

`[auth] mode = "accounts"` : imageBio garde lui-même des comptes, montre une page de connexion et ouvre des sessions. Dans ce mode il peut écouter sur le réseau sans proxy, en HTTP. Les deux autres modes restent : `none` (un poste seul) et `proxy` (HTTPS, comptes du proxy ou authentification unique).

La pile Docker livrée par défaut devient « imageBio seul, en HTTP » ; la pile Caddy en HTTPS est conservée à côté (`docker-compose.caddy.yml`).

### Comptes

- **Nom** : 1 à 64 caractères parmi les minuscules, les chiffres, `.`, `_`, `-`, `@`, commençant par une lettre ou un chiffre. Ce qui est tapé est mis en minuscules.
- **Mot de passe** : 10 à 256 caractères, sur une ligne, différent du nom. Pas d'autre règle de composition : la longueur compte, pas les symboles.
- **Rangement** : `<état>/accounts.json` (droits 0600, écrit en entier puis renommé, un verrou de fichier entre le serveur et la ligne de commande). Le mot de passe n'y est jamais : seulement son empreinte **scrypt** (N = 2¹⁵, r = 8, p = 3, sel de 16 octets), qui est dans la bibliothèque standard de Python. Deux empreintes au plus se calculent à la fois (32 Mio chacune). Une empreinte faite à un coût plus ancien est refaite au coût du jour à la connexion suivante.
- **Le premier compte se fait en ligne de commande**, sous le compte du serveur : `imagebio account set NOM --admin --config FICHIER`. Tant qu'aucun compte n'existe, la page le dit et personne n'entre. Il n'y a pas de page « le premier arrivé devient administrateur » : sur un réseau, le premier arrivé peut être n'importe qui.
- **Les autres comptes se font dans la page** (Paramètres › Comptes). L'administrateur donne un **mot de passe provisoire** ; la personne doit le remplacer à sa première connexion, et tant qu'elle ne l'a pas fait sa session n'ouvre rien d'autre que ce changement.
- **Les administrateurs nommés dans le fichier de configuration** (`auth.admins`) ne reçoivent leur mot de passe que par la ligne de commande : la page ne peut ni les rétrograder, ni les supprimer, ni leur donner un mot de passe. Sans cela, n'importe quel administrateur fait dans la page pourrait prendre leur place.
- **Un administrateur ne se redonne pas un mot de passe par la route d'administration** : il change le sien comme tout le monde, avec l'ancien.
- **Supprimer un compte** révoque ses clés, ferme ses sessions, puis retire ses groupes et son rôle. En ligne de commande : `imagebio account remove NOM`, pris en compte par le serveur qui tourne dans la seconde.
- **Les comptes ne sont pas dans les sauvegardes**, comme les clés : restaurer ne doit pas ramener un mot de passe changé depuis. Les groupes et les rôles, eux, sont dans `settings.json`, qui est sauvegardé.
- **Un fichier de comptes abîmé n'est pas « aucun compte »** : tronqué ou illisible, il rend une erreur (503) et personne n'entre. Seul un mot de passe donné en ligne de commande (ou par un administrateur) le met de côté (`accounts.json.unusable-…`) et en commence un autre. Une entrée qui n'est pas un compte (une ligne retouchée à la main) est laissée de côté à la lecture mais **reste dans le fichier**. Une écriture qui échoue (disque plein) n'est pas crue : le fichier est relu.

### Sessions

- Un jeton de 256 bits d'aléa, dont le serveur ne garde que l'empreinte SHA-256. Il voyage dans un cookie `imagebio_session` : `HttpOnly` (aucun script de la page ne le lit), `SameSite=Strict` (un autre site ne le fait pas envoyer). `Secure` n'est mis qu'en HTTPS : en HTTP le navigateur ne renverrait jamais un cookie `Secure`.
- Une session finit après 14 jours sans usage, et dans tous les cas après 90 jours. Vingt sessions au plus par compte : la plus ancienne cède la place.
- **Se déconnecter** ferme la session sur le serveur, quoi que garde le navigateur.
- **Changer son mot de passe** ferme les autres sessions du compte et **révoque ses clés personnelles** : qui connaissait l'ancien mot de passe, ou tenait une clé faite sous lui, est dehors. Un mot de passe redonné par un administrateur fait de même.

### Ce qui n'est pas cru

- **Aucun en-tête n'est une identité** dans ce mode : ni `X-Forwarded-User`, ni les groupes. Le serveur n'écoute pas non plus `X-Forwarded-For` ni `X-Forwarded-Proto` : l'adresse d'un client est celle de sa connexion.
- **Une requête qui modifie et vient d'un autre site est refusée** (l'intergiciel existant), connexion comprise.
- **Une clé personnelle à côté d'un cookie de session n'est aucune identité** (401), et la clé d'un compte supprimé est refusée.
- **Une clé personnelle vaut ce que vaut le mot de passe sous lequel elle a été faite.** Chaque mot de passe donné porte un identifiant tiré au hasard, que la clé enregistre à sa création ; dès que le compte en a un autre (changé, redonné, en ligne de commande ou par un autre serveur), la clé n'ouvre plus rien. Révoquer les clés au changement ne suffisait pas : entre la révocation et le nouveau mot de passe, une session encore ouverte pouvait en refaire une. Les clés sont aussi révoquées une seconde fois après le changement, pour que celle-là disparaisse des listes.
- **Sans `allowed_hosts`, le serveur ne répond que sous une adresse** (`http://192.168.1.20`) ou sous un nom de la machine elle-même (`localhost`), jamais sous un nom : un autre site peut faire pointer un nom à lui vers le serveur (« DNS rebinding ») et parler alors à la page de connexion comme à la sienne. Pour être joint par un nom, on le déclare dans `[server] allowed_hosts` ; seuls les noms et adresses déclarés répondent alors. À qui tape un nom non déclaré dans un navigateur, le serveur répond par une page qui le dit.

### Essais limités

- Sur cinq minutes : 8 mauvais mots de passe pour un même nom depuis une même adresse, 30 depuis une même adresse, 40 pour un même nom ; 8 pour un changement de mot de passe. Au-delà : 429 et le temps à attendre. Une adresse IPv6 compte pour son /64.
- Les compteurs sont bornés (10 000 entrées) et **ferment** quand ils sont pleins : sous un déluge, on refuse de nouveaux essais plutôt que d'oublier ceux déjà comptés.
- Un nom inconnu coûte le même calcul qu'un mauvais mot de passe et reçoit la même réponse : la page ne dit pas quels comptes existent.
- Au plus deux vérifications à la fois, seize en attente ; au-delà le serveur demande de réessayer, sans compter d'essai.

### Interface

- **Page de connexion** : nom, mot de passe, un message qui garde sa place. Tant qu'aucun compte n'existe, elle dit comment faire le premier. Avec un mot de passe provisoire, elle passe à « choisir un mot de passe ». En HTTP, une ligne dit que le mot de passe circule en clair sur le réseau.
- Une session qui finit pendant qu'on travaille ramène la page de connexion **sans recharger** ; ce qui était tapé dans le formulaire n'est jamais effacé par une réponse.
- Le nom et « Se déconnecter » sont dans la barre du haut. « Paramètres › Mon compte » change le mot de passe ; « Paramètres › Comptes » fait, redonne et supprime des comptes.

## Ce que coûte le HTTP

C'est dit dans la page, dans la fiche d'exploitation et ici, parce que c'est le prix de la simplicité demandée :

- **Le mot de passe et le cookie de session circulent en clair** sur le réseau entre le navigateur et le serveur. Qui peut écouter ce réseau (un poste compromis sur le même segment, un Wi-Fi partagé, un équipement mal tenu) peut les lire et se faire passer pour la personne. Aucun réglage d'imageBio n'y change rien : seul HTTPS protège du réseau.
- Donc : un réseau de laboratoire, **jamais Internet** ; et un mot de passe **propre à imageBio**, pas celui de l'institut.
- Un autre service du même nom d'hôte, sur un autre port, peut poser un cookie du même nom dans le navigateur : il ne peut pas lire la session, mais peut en imposer une (la sienne). C'est inhérent aux cookies en HTTP.
- **Le client fourni pour les assistants (`imagebio_ai.py`) refuse d'envoyer une clé en HTTP à un autre poste** : la règle de l'ADR 015 n'est pas assouplie. Sur un serveur en HTTP, il ne marche donc que lancé sur le serveur lui-même ; la page le dit. Un script écrit à la main peut envoyer sa clé en HTTP : elle circule alors en clair, comme le reste.

## Limites acceptées

- **Le mode comptes derrière un proxy HTTPS n'est pas pris en charge** : le serveur, qui ne croit aucun en-tête, se voit en HTTP et refuse comme venant d'un autre site les requêtes que le navigateur envoie en HTTPS. Pour HTTPS : le mode proxy.
- **Quand le serveur voit tout le monde sous une seule adresse** (traduction d'adresses, Docker sans privilèges) : 30 mauvais mots de passe en cinq minutes ferment la connexion à tous pour cinq minutes. Les sessions ouvertes continuent.
- **Un nom peut être bloqué de l'extérieur** par 40 mauvais essais venus d'au moins cinq adresses : son propriétaire attend cinq minutes, ou garde sa session ouverte. Les compteurs qui ferment quand ils sont pleins donnent la même nuisance à qui inonde le serveur.
- **Les comptes ne sont pas restaurés** : après la perte du dossier d'état, on les refait en ligne de commande.
- **Pas de récupération de mot de passe par courriel** : un administrateur en redonne un provisoire ; celui d'un administrateur du fichier se redonne en ligne de commande.
- **Qui tient une session volée peut gêner son propriétaire** : huit mauvais « mot de passe actuel » depuis cette session bloquent le changement de mot de passe du compte pour cinq minutes. Un administrateur redonne alors un mot de passe, ce qui ferme toutes les sessions.
- **Une connexion réussie remet à zéro le compteur « ce nom depuis cette adresse »** : sur une adresse partagée, quelqu'un d'autre y regagne huit essais sur ce nom. Les compteurs par adresse (30) et par nom (40) ne sont pas remis à zéro et bornent le tout.
- **Un mot de passe provisoire n'expire pas** : tant que la personne ne s'est pas connectée, il reste valable. L'administrateur le redonne ou supprime le compte.
- **Une clé faite dans la seconde qui suit un `account set`** (par une session que le serveur croit encore) n'ouvre rien, mais peut rester dans la liste des clés du compte jusqu'à ce qu'on la révoque.
- **Sans nom déclaré, on joint le serveur par son adresse** : c'est une ligne de configuration de plus pour qui veut un nom, et le prix du refus ci-dessus.

## Vérification

- Tests du serveur : le rangement des comptes (`tests/admin/test_accounts.py`), les routes et les limites d'essais (`tests/api/test_session.py`, dont un essai sur une vraie connexion réseau), la ligne de commande, le verrou partagé avec la page de paramètres.
- Tests de l'interface dans un vrai navigateur, contre un vrai serveur en mode comptes (`frontend/e2e/signin.spec.ts`).
- La pile HTTP est lancée et vérifiée de l'extérieur par l'intégration continue (`deploy/compose/smoke-test.sh`).
- **Relecture de sécurité.** Une relecture indépendante de la première écriture avait trouvé des défauts, chacun corrigé avec son test : un changement de mot de passe et une connexion qui se croisent (la preuve du mot de passe est revérifiée sous le verrou, à l'écriture comme à l'ouverture de la session) ; la remise à niveau d'une empreinte qui pouvait réécrire un mot de passe changé entre-temps ; des compteurs d'essais qu'un déluge faisait oublier ; l'IPv6 compté adresse par adresse ; le calcul des empreintes sans limite ; les clés qui survivaient au mot de passe ; un administrateur du fichier dont la page pouvait redonner le mot de passe ; les en-têtes `X-Forwarded-*` crus ; les groupes du proxy lus hors du mode proxy ; la clé d'un compte supprimé ; et « aucun compte » annoncé à tort.
- **Ce qu'il faut savoir de cette vérification.** Cette première écriture, avec ses tests vus en échec avant correction, a été perdue avant d'être poussée (le conteneur de la session de développement a été remplacé). Le code a été réécrit d'après la même conception. Dans la réécriture, chaque garde a été vérifiée autrement : on la retire, son test doit échouer, on la remet. C'est une preuve que le test surveille la garde, pas une seconde relecture indépendante.
- **Seconde relecture, indépendante, du code réécrit.** Elle a trouvé un défaut sérieux et plusieurs moindres, tous corrigés, chacun avec un test vu en échec sur le code d'avant : une clé personnelle qui survivait au mot de passe (faite entre la révocation et le changement, ou dans la seconde où le serveur croit encore une session fermée par la ligne de commande) ; les verrous `keys.lock` et `live.lock` lisibles par tous les comptes de la machine (qui pouvaient donc les tenir) ; le serveur qui répondait sous n'importe quel nom ; un fichier de comptes abîmé pris pour « aucun compte », puis remplacé par la déconnexion de n'importe qui ; des entrées du fichier perdues à l'écriture suivante ; une écriture échouée qui laissait la mémoire en avance sur le fichier ; une déconnexion sans session qui réécrivait le fichier ; un mot de passe provisoire gardé sous une autre graphie (NFKC) ; un coût scrypt lu dans le fichier borné en mémoire seulement ; deux connexions simultanées à un ancien coût dont la seconde échouait ; la ligne de commande qui lisait les réglages avant de demander le mot de passe, et qui retirait un rôle d'après une lecture ancienne ; une vignette gardée cinq minutes par le navigateur sans `Vary`. La relecture a aussi vérifié sans rien trouver : le contournement des routes, les croisements sous charge, le comptage des essais, l'égalité des temps de réponse entre nom connu et inconnu, les droits des fichiers. Elle n'a pas porté sur l'interface, les navigateurs, NFS, ni `imagebio_ai.py`.
- **Jamais essayé** : sur un vrai réseau de laboratoire, avec de vrais utilisateurs ; d'autres navigateurs que Chromium ; un dossier d'état sur NFS (le verrou de fichier y dépend du montage).

## Alternatives écartées

- **HTTPS obligatoire avec un certificat fait sur place** : chaque navigateur avertit tant que l'autorité n'est pas installée sur chaque poste. C'est ce que la demande écarte ; la pile Caddy reste pour qui le veut.
- **L'authentification « basic » servie par imageBio** : pas de vraie page, pas de déconnexion, et le mot de passe renvoyé à chaque requête.
- **Une page « premier visiteur = administrateur »** : sur un réseau, n'importe qui peut être le premier.
- **Des jetons signés sans état (JWT)** : pas de déconnexion ni de révocation sans liste côté serveur, et une clé de signature à garder.
- **argon2 ou bcrypt** : une dépendance de plus ; scrypt est dans la bibliothèque standard.
- **Ne pas envoyer le mot de passe en clair grâce à un échange calculé dans la page (SRP, défi-réponse)** : le cookie de session circulerait toujours en clair, et qui peut modifier le trafic peut modifier la page elle-même. Cela compliquerait sans protéger.
- **Faire marcher le mode comptes derrière un proxy HTTPS** en croyant ses en-têtes : c'est rouvrir ce que ce mode ferme. Le mode proxy existe pour cela.
