# Déploiement

Mode d'emploi : [`docs/exploitation.md`](../docs/exploitation.md).

Deux installations, au choix :

- **imageBio seul, en HTTP** (le plus simple, pour le réseau d'un laboratoire) : imageBio montre sa page de connexion et garde ses comptes ([ADR 017](../docs/adr/017-comptes-integres.md)). Pas de certificat, pas de proxy. En HTTP, les mots de passe et les sessions passent en clair sur ce réseau.
- **Derrière Caddy, en HTTPS** : les comptes sont ceux du proxy (un fichier de mots de passe, ou l'authentification unique de l'institut).

| Fichier | Rôle |
|---|---|
| `Dockerfile` | l'image : interface construite par Node, servie par le paquet Python |
| `compose/docker-compose.yml`, `compose/imagebio.toml` | imageBio seul, HTTP, comptes d'imageBio |
| `compose/docker-compose.caddy.yml`, `compose/imagebio.proxy.toml`, `compose/caddy/` | Caddy + imageBio, HTTPS, comptes de Caddy (`caddy/users`) |
| `compose/docker-compose.sso.yml` | à ajouter à la pile Caddy pour l'authentification unique (oauth2-proxy, OIDC) |
| `compose/env.example` | variables des piles, à copier en `.env` |
| `compose/smoke-test.sh`, `compose/smoke-test-caddy.sh` | construisent et lancent chaque pile sur une machine vierge, puis la vérifient de l'extérieur (lancés par l'intégration continue) |
| `systemd/` | installation sans Docker : unité durcie, sauvegarde quotidienne, `imagebio.toml` (seul, HTTP) ou `imagebio.proxy.toml` et `Caddyfile` (HTTPS) |
| `processing.example.toml` | déclaration de MotionCor3 et CTFFIND, à adapter : jamais essayée avec les vrais programmes |

Les deux piles Docker sont lancées et vérifiées par l'intégration continue à chaque modification, jamais sur une vraie machine de laboratoire. La pile SSO et les fichiers de `systemd/` n'ont jamais tourné : voir la fin de la fiche d'exploitation.
