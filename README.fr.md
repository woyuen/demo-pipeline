# La vitrine, en français

> **Traduction.** Cette page est la déclinaison française de la vitrine du
> dépôt. Les pages anglaises restent la source
> canonique — [README.md](README.md) et les pages de `docs/` qu'il
> relie. Rien ici ne va au-delà de ce qu'elles disent : une seule substance,
> deux déclinaisons, et la version anglaise fait foi. Les pages
> françaises sont indexées dans
> [docs/fr/README.md](docs/fr/README.md).

Un petit projet Node.js/TypeScript d'API de notes privées, délibérément
minimal, construit pour démontrer une chaîne d'approvisionnement logicielle
sécurisée de bout en bout. Le code produit reste réduit ; c'est le pipeline,
ses barrières de contrôle (_gates_) et les comportements de sécurité qu'elles
prouvent, le livrable.

## Les trois faits

1. **Chaque outil tourne depuis une identité immuable.** Chaque image de
   conteneur est référencée sous la forme `tag@sha256:<digest>` — une
   référence sans empreinte fait échouer le pipeline ([la garde aux
digests](ci/common/gates/check_digests.py), câblée dans [les deux
adaptateurs](docs/gitlab-pipeline.md)) — et chaque outil installé depuis une
   version est épinglé par sa version **et** le sha256 engagé de son
   artefact de publication, vérifié en échec fermé avant toute installation
   ([la discipline d'épinglage](docs/pins.md)).
2. **Rien n'est publié avant que les barrières ne passent.** Le pipeline
   suit _stage → scan → evidence → promote_ : l'image est construite et
   mise en scène, scannée par empreinte, habillée de preuves SBOM/VEX/CBOM
   signées, et seulement alors copiée vers sa balise publiée
   `<commit SHA>` — et la promotion relit l'empreinte que conserve le
   registre et échoue fermée au moindre écart ([le wrapper de
promotion](ci/common/wrappers/run-docker-promote.sh), raconté dans
   [les phases](docs/phases.md)). Une découverte CRITICAL/HIGH bloque, sauf si une
   déclaration [OpenVEX engagée](vex/openvex.json) la justifie.
3. **Chaque affirmation est mesurée, et le processus est exposé.** Les
   durées de pipeline citent leur exécution et leur date ([les
mesures](docs/performance.md)), les changements datés qui ont mené
   à cet état sont archivés et racontés ([le journal des
décisions](docs/decisions.md), [l'archive](openspec/changes/archive/)),
   et chaque barrière est prouvée contre un mauvais échantillon
   délibéré que l'on peut voir échouer ([la voir échouer](docs/watch-it-fail.md)).

## Le pipeline en une image

```
 stage ──────────────► scan ─────────────────► evidence ────────────────► promote
 docker-build          grype sur l'empreinte   syft SBOM (SPDX + CDX)    copie regctl par empreinte
 pousse :staging       mise en scène           grype + OpenVEX engagé    publie <commit SHA>
 enregistre l'empreinte D (CRITICAL/HIGH bloque  cbom (dépôt + image)     seulement si l'empreinte
                       sauf justification      attestations cosign,      conservée égale à celle
                       OpenVEX)                vérifiables hors ligne    scannée
```

Les huit phases — quelle attaque chacune répond, quel fichier chacune
produit — tiennent dans un tableau dans [docs/phases.md](docs/phases.md).

## Le règlement (UE) 2024/2847, en bref

La synthèse française — ce qu'est le règlement, ses dates, les six
obligations et les fichiers qui les prouvent, la règle d'honnêteté — est
dans [docs/fr/cra-evidence-map.md](docs/fr/cra-evidence-map.md), marquée
comme résumé de la [page canonique](docs/cra-evidence-map.md).

## Pour le lecteur pressé

- **Vérifiez par vous-même en cinq minutes** : la surface de commandes
  `pnpm` épinglée et le parcours inscription → connexion → tentative d'IDOR
  — [docs/quickstart.md](docs/quickstart.md).
- **Pourquoi toute cette complexité** : chaque artefact du pipeline relié à
  l'obligation qu'il atteste au sens du règlement (UE) 2024/2847 — la
  preuve est produite ; la conformité reste du travail en avant, et la
  page nomme précisément ce qui reste —
  [docs/fr/cra-evidence-map.md](docs/fr/cra-evidence-map.md) ; et les
  barrières elles-mêmes en mots simples, avec l'attaque que chacune arrête
  — [docs/why-the-gates.md](docs/why-the-gates.md).
- **Prouvez que les barrières ne mentent pas** : les mauvais échantillons
  délibérés — [docs/watch-it-fail.md](docs/watch-it-fail.md).

## Ce que cette démo laisse délibérément de côté

Chaque exclusion ci-dessous est une décision, enregistrée là où elle a été
prise — jamais un oubli. Le tableau est la traduction fidèle de la section
anglaise du [README](README.md) ; les pages anglaises citées font foi.

| Laissé de côté                                                                                                                                     | Pourquoi                                                                                                                                                                                                                                                                                                                                                                        |
| -------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| DAST — tests dynamiques contre un déploiement en cours                                                                                             | Les barrières ici prouvent _l'artefact_ avant l'expédition ; le DAST prouverait un _déploiement_ après. Les comportements de sécurité de l'API de notes (IDOR, escalade de privilèges, charges utiles d'injection répondues littéralement) sont prouvés hermétiquement par sa propre suite de tests — une phase DAST est une vraie phase suivante, pas un trou.                 |
| Publication hors du registre de la plateforme                                                                                                      | La barrière de promotion et son audit d'égalité d'empreintes sont le produit ; la démo publie la balise `<commit SHA>` dans le registre du projet et s'arrête là. Un upload public ajouterait une surface d'identifiants et une responsabilité de distribution sans gate à prouver.                                                                                             |
| Signature Cosign keyless (Fulcio/Rekor, journal de transparence)                                                                                   | Rejetée sur des faits de plateforme mesurés : l'endpoint de token du registre n'authentifie que du HTTP Basic, donc aucun échange OIDC n'existe pour les identifiants du registre, et le mode keyless exige un accès sortant à un journal de transparence — la paire de clés éphémères par job est le chemin de signature ([docs/github-pipeline.md](docs/github-pipeline.md)). |
| Coffre de secrets, rotation, intégration d'un gestionnaire de secrets                                                                              | Chaque identifiant arrive de l'environnement à l'exécution et échoue fermé en nommant ce qui manque ; la démo prouve qu'aucun secret n'atteint jamais le dépôt. Opérer un coffre est une préoccupation d'opérateur, pas une barrière de pipeline.                                                                                                                               |
| Bots de mise à jour des dépendances (Renovate, Dependabot)                                                                                         | Un bump de version ou d'empreinte est un changement reviewable avec une procédure écrite ([docs/pins.md](docs/pins.md)) ; un bot ferait muter silencieusement les identités épinglées contre lesquelles chaque barrière est prouvée.                                                                                                                                            |
| Protection à l'exécution et posture de cluster (Falco, admission control, manifests appliqués à un cluster)                                        | La démo s'arrête à la balise publiée — ce qui tourne ensuite dans un cluster est une autre démo ; la barrière IaC couvre la configuration qui existe dans le dépôt.                                                                                                                                                                                                             |
| Ampleur du produit : refresh tokens, logout, réinitialisation de mot de passe, vérification d'e-mail, limitation de débit, frontend, multi-tenancy | Le produit est la plus petite surface qui démontre les comportements pertinents pour l'OWASP ([docs/notes-api.md](docs/notes-api.md)) ; chaque fonctionnalité ajoutée est une chose de plus que les barrières devraient prouver.                                                                                                                                                |
| Verdicts de policy sur le CBOM                                                                                                                     | Le CBOM est aujourd'hui une preuve sans verdict de policy ([docs/cra-evidence-map.md](docs/cra-evidence-map.md)) — le scanner est un changement ultérieur délibéré, pas une omission.                                                                                                                                                                                           |
| Revendications de conformité, nulle part                                                                                                           | La page CRA dit _aligné_ — la preuve est produite et les quatre limites restantes sont nommées ([docs/cra-evidence-map.md](docs/cra-evidence-map.md)).                                                                                                                                                                                                                          |

Sous [licence MIT](LICENSE) ; les pages anglaises restent canoniques.
