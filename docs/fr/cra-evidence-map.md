# La carte des preuves CRA, en bref

> Résumé en français de [la page canonique](../cra-evidence-map.md) — même
> substance, pas de revendication absente de la page anglaise ; c'est elle
> qui fait foi.

Le _Cyber Resilience Act_ est la loi de l'Union européenne qui impose des
exigences de sécurité aux **produits à éléments numériques** vendus dans
l'UE — y compris un logiciel comme celui-ci. Le fabricant doit maintenir
son produit sûr sur tout son cycle de vie : bâtir les mesures que l'Annexe I
liste, comprendre et gérer les vulnérabilités que son produit transporte,
signaler celles activement exploitées (Article 14), et **documenter le
tout** — avant l'évaluation de conformité et le marquage CE. L'idée que
cette page construit : l'essentiel de ce que la loi exige comme
_documentation_ est exactement ce qu'un pipeline discipliné produit comme
_preuve_.

## Le texte de loi

L'acte est le **règlement (UE) 2024/2847 du Parlement européen et du
Conseil du 23 octobre 2024** relatif aux exigences horizontales de
cybersécurité pour les produits à éléments numériques, publié au Journal
officiel le 20 novembre 2024 (CELEX `32024R2847`). C'est un acte unique à
texte unique : EUR-Lex le publie dans toutes les langues officielles de
l'Union, et chaque édition linguistique est **également authentique** — les
sources anglaise et française ci-dessous sont le même document, pas deux
textes ni une paire de traductions :

- Édition anglaise : <https://eur-lex.europa.eu/legal-content/EN/TXT?uri=CELEX:32024R2847>
- Édition française : <https://eur-lex.europa.eu/legal-content/FR/TXT?uri=CELEX:32024R2847>

Les dates citées dans cette page se lisent dans ce texte (Article 14 pour
les obligations de signalement, ses considérants et l'Article 113 pour le
calendrier d'application).

## Les dates (vérifiées le 2026-12-16)

- Entrée en vigueur : **10 décembre 2024**.
- Obligations de signalement de l'Article 14 applicables depuis le
  **11 septembre 2026** (la plateforme de signalement unique de l'ENISA est
  opérationnelle).
- Application intégrale : **11 décembre 2027**.

## Ce que le règlement demande, et le fichier que le pipeline produit déjà

| Le CRA demande                                                                        | Le pipeline produit                                                                                                                                                   |
| ------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Une nomenclature logicielle (SBOM) lisible par machine, dans un format ouvert reconnu | Syft catalogue l'empreinte mise en scène en **SPDX et CycloneDX** en une seule passe — `reports/sbom.spdx.json`, `reports/sbom.cdx.json`                              |
| L'identification des vulnérabilités du produit et de ses dépendances                  | Grype, base téléchargée à l'avance, sur l'image et sur le dépôt — `reports/grype.json`, `reports/grype-sca.json` ; CRITICAL/HIGH **bloque**                           |
| Les limitations connues, documentées                                                  | Les déclarations OpenVEX engagées, publiées telles quelles — `vex/openvex.json` → `reports/vex.openvex.json`                                                          |
| Des processus de développement sécurisé, avec preuves                                 | Toutes les barrières en échec fermé, SAST et secrets compris — `reports/semgrep.sarif`, `reports/kingfisher.sarif`                                                    |
| Des mises à jour dont l'intégrité est vérifiable                                      | Attestations Cosign liées à l'empreinte, promotion en échec fermé sur toute inégalité d'empreinte — `reports/cosign-*.bundle.json`, `reports/pushed-image-digest.txt` |
| L'agilité cryptographique                                                             | Le CBOM du dépôt et de l'image, CycloneDX — `reports/cbom.cdx.json` — et le hachage des mots de passe configurable au démarrage (`argon2id`/`bcrypt`)                 |

## La règle d'honnêteté

Cette page dit _aligné_ : le pipeline produit la preuve, et atteindre la
conformité est du travail encore en avant — les quatre limites ci-dessous
sont précisément ce travail restant, nommé plutôt que caché :
aucune période de support déclarée,
aucune politique de divulgation, aucun processus Article 14 câblé, aucune
évaluation de conformité effectuée ou revendiquée. Les limites détaillées,
comme la table complète obligation → artefact, sont dans
[la page canonique](../cra-evidence-map.md).
