# flatpak-update-booster

> **⚠️ Pas entièrement testé.** La v1.0 (téléchargement parallèle), la v1.1
> (détection groupée via `flatpak remote-ls --updates`), la v1.2.1 (barre de
> progression par paquet) et la v1.2.2 (barres qui restent en place, redessin
> sur l'écran alternatif) ont été validées en réel avec flatpak. La v1.2.3
> (colonnes alignées, récapitulatif final des paquets mis à jour) attend encore
> une validation réelle — les retours d'un test sont les bienvenus.

Petit outil bash dont le seul but : **télécharger les mises à jour flatpak en
parallèle** au lieu de les télécharger une par une (ce que fait `flatpak update`).

## Installation

Paquets construits depuis `packaging/`, publiés dans les
[releases](https://depoa.julien68.fr/Linuxon/flatpak-update-booster/releases) :

| Format | Fichier | Dépôt |
|---|---|---|
| Solus (.eopkg) | `flatpak-update-booster-1.2.2-3-1-x86_64.eopkg` | [Linuxon/eopkg-repo](https://depoa.julien68.fr/Linuxon/eopkg-repo) (`f/flatpak-update-booster/`) |
| Debian/Ubuntu (.deb) | `flatpak-update-booster_1.2.2-1_all.deb` | release v1.2.2 |
| Fedora/openSUSE (.rpm) | `flatpak-update-booster-1.2.2-1.noarch.rpm` | release v1.2.2 |

Prérequis : `flatpak` et `util-linux` (binaire `script`, pour la barre de
progression v1.2).

Reconstruction locale des trois paquets :

```bash
python3 packaging/build_eopkg.py   # dist/*.eopkg (format binaire Solus)
bash packaging/build_deb.sh        # dist/*.deb (dpkg-deb)
python3 packaging/build_rpm.py     # dist/*.rpm (sans rpmbuild : lead + en-têtes + cpio/xz)
```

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

## Ce qui est mis à jour (v1.1)

Par défaut, le script ne vérifie plus **tous** les paquets installés un par un
(chaque `flatpak update <app>` refaisait sa propre résolution réseau).

Il demande d'abord à flatpak `remote-ls --updates` (disponible depuis flatpak
0.9.11) : cette commande ne liste que les refs **installées** dont le commit
distant diffère du commit installé, en **une seule passe réseau par remote**
(refresh groupé de l'état des remotes). Seuls ces paquets sont ensuite
téléchargés, en parallèle.

- Si la détection est impossible (remote injoignable, flatpak très ancien…),
  le script retombe sur l'ancien comportement : vérification de chaque paquet
  installé (avec un avertissement).
- S'il n'y a aucune mise à jour : « Rien à mettre à jour. » et exit 0.
- Les applications indiquées explicitement en ligne de commande court-circuitent
  la pré-vérification (`flatpak update` signale lui-même celles qui sont à jour).
- `-n/--dry-run` affiche donc « les paquets ayant une mise à jour disponible ».

## Barre de progression par paquet (v1.2)

Comme `flatpak update`, chaque paquet affiche sa progression — en vue agrégée,
une ligne par paquet :

```
Mise à jour de 4 élément(s), 4 en parallèle…
  org.aaa.Foo  [████████████░░░░░░░░]  60%     5.0 MB/s
  org.bbb.Bar  [████████░░░░░░░░░░░░]  40%     3.2 MB/s
  org.ccc.Baz  [░░░░░░░░░░░░░░░░░░░░]             en attente…
  org.ddd.Qux  [████████████████████] 100%     4.1 MB/s  ✓ mis à jour
```

Chaque ligne a la même forme — **colonnes alignées** : nom (largeur adaptée au
pool), barre, pourcentage, vitesse, statut. À la fin, un récapitulatif liste
les paquets effectivement mis à jour.

- flatpak ne dessine sa barre que sur un terminal ; chaque paquet est donc mis
  à jour sous pseudo-TTY (`script -qec`, util-linux) et la progression est
  extraite de la sortie de flatpak lui-même (% + vitesse) — rien n'est simulé.
- Actif automatiquement en terminal ; `--progress` pour forcer, `--no-progress`
  pour couper. Hors terminal sans `--progress` : lignes `[OK]`/`[ECHEC]` classiques.
- Sans `script` (util-linux) : avertissement et repli sans barre.

## Usage

```bash
./flatpak-update-booster              # tout mettre à jour, 5 en parallèle
./flatpak-update-booster -j 3         # 3 téléchargements simultanés
./flatpak-update-booster -u           # installation utilisateur uniquement
./flatpak-update-booster org.gimp.GIMP org.videolan.VLC   # apps précises
./flatpak-update-booster --dry-run    # lister les paquets avec mise à jour (sans télécharger)
./flatpak-update-booster --runtimes   # inclure les runtimes
```

Options : `-j/--jobs N` (défaut 5), `-r/--retries N` (défaut 1), `-u/--user`, `-s/--system`,
`--runtimes`, `--progress`/`--no-progress`, `-n/--dry-run`, `-h/--help`, `-V/--version`.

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
- La détection groupée (`remote-ls --updates`) ignore les paquets en fin de vie
  (EOL) et les installations hors remote configuré (sideload) : elles ne sont
  pas mises à jour automatiquement.

## Test

`tests/mock-flatpak` simule flatpak (5 apps + 2 runtimes, 1 s de « téléchargement »
chacune, une échoue la première fois ; 3 apps ont une mise à jour disponible)
pour valider la logique sans flatpak installé :

```bash
mkdir -p /tmp/mockbin
cp tests/mock-flatpak /tmp/mockbin/flatpak
PATH=/tmp/mockbin:$PATH ./flatpak-update-booster -j 3
```

Résultat attendu : seuls les 3 paquets avec mise à jour sont traités (au lieu
des 5 installés), retry automatique de l'app en échec, résumé « 3 mis à jour,
0 déjà à jour, 0 en échec ».

Variantes simulées : `MOCK_REMOTE_LS_MODE=empty` (rien à mettre à jour) ou
`MOCK_REMOTE_LS_MODE=fail` (détection impossible → repli sur la vérification
de tous les paquets installés).

Le simulateur émet de fausses lignes de progression (format de flatpak : `\r` +
ANSI + % + vitesse) : `--progress` affiche alors une ligne par paquet avec
barre/%/vitesse, retry visible ; `--no-progress` garde les lignes `[OK]`/`[ECHEC]`.

Ce test valide la **logique du script** (détection groupée, pool de jobs,
retries, classification, codes de sortie), pas son interaction avec un vrai
flatpak.

## Licence

GNU GPL v3 — voir le fichier [LICENSE](LICENSE).
Copyright (C) 2026 Julien.