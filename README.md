# flatpak-update-booster

> **⚠️ Outil non testé.** La logique (parallélisme, retries, résumé) a été validée
> avec un simulateur de `flatpak` (`tests/mock-flatpak`), mais le script n'a jamais
> été exécuté contre un vrai `flatpak`. À valider sur une machine avec flatpak
> installé avant toute utilisation sérieuse.

Petit outil bash dont le seul but : **télécharger les mises à jour flatpak en
parallèle** au lieu de les télécharger une par une (ce que fait `flatpak update`).

## Pourquoi c'est possible

`flatpak update` télécharge séquentiellement — une demande de téléchargement
parallèle natif existe depuis 2022 ([flatpak/flatpak#5162](https://github.com/flatpak/flatpak/issues/5162))
et n'est toujours pas implémentée.

Mais d'après le code de flatpak (`common/flatpak-dir.c`) :

- les **pulls** (téléchargements ostree) prennent un verrou **partagé** du dépôt
  (`repo-lock`, `LOCK_SH`) → plusieurs processus peuvent télécharger en même temps ;
- seul le **déploiement** prend le verrou exclusif (`lock`) — il est rapide et local ;
- la **purge** (`prune`) est la seule opération à verrou exclusif sur le dépôt.

Donc : un `flatpak update <app>` par application, lancés en parallèle,
parallélise la phase réseau (la lente) ; les déploiements se serialisent
brièvement sans blocage.

## Usage

```bash
./flatpak-update-booster              # tout mettre à jour, 3 en parallèle
./flatpak-update-booster -j 5         # 5 téléchargements simultanés
./flatpak-update-booster -u           # installation utilisateur uniquement
./flatpak-update-booster org.gimp.GIMP org.videolan.VLC   # apps précises
./flatpak-update-booster --dry-run    # voir la liste sans télécharger
./flatpak-update-booster --runtimes   # inclure les runtimes
```

Options : `-j/--jobs N`, `-r/--retries N` (défaut 1), `-u/--user`, `-s/--system`,
`--runtimes`, `-n/--dry-run`, `-h/--help`, `-V/--version`.

Code de sortie : `0` si tout est à jour/mis à jour, `1` si des échecs restent
après retries (journaux par app dans un dossier temporaire, chemin affiché),
`2` en cas d'erreur d'usage.

## Limites honnêtes

- Les **déploiements** restent séquentiels (verrou exclusif de flatpak) — mais
  c'est la phase rapide ; c'est le téléchargement qui est parallélisé.
- Pour l'installation **système**, flatpak passera par polkit/root selon ta
  config ; l'outil ne contourne rien.
- Un très grand nombre de jobs (`-j 10+`) sature probablement ton lien et le
  disque ; 3–5 est un bon point de départ.
- Nécessite bash ≥ 4.3 (`wait -n`) et `flatpak` dans le PATH.

## Test

`tests/mock-flatpak` simule flatpak (5 apps, 1 s de « téléchargement » chacune,
une échoue la première fois) pour valider la logique sans flatpak installé :

```bash
mkdir -p /tmp/mockbin
cp tests/mock-flatpak /tmp/mockbin/flatpak
PATH=/tmp/mockbin:$PATH ./flatpak-update-booster -j 3
```

Résultat attendu : ~3 s au lieu de ~6 s, retry automatique de l'app en échec,
résumé « 4 mis à jour, 1 déjà à jour, 0 en échec ».

Ce test valide la **logique du script** (pool de jobs, retries, classification,
codes de sortie), pas son interaction avec flatpak — d'où l'avertissement « non
testé » en tête de ce README.

## Licence

GNU GPL v3 — voir le fichier [LICENSE](LICENSE).
Copyright (C) 2026 Julien.