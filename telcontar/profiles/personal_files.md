---
schema: 1
id: personal_files
version: 1
label:
  en: Personal files
  fr: Documents personnels
  de: Persönliche Unterlagen
description: Corpus de documents personnels et administratifs d'un foyer.
document_types:
- id: facture
  label:
    en: Invoice
    fr: Facture
  description: Facture ou reçu d'achat (énergie, télécom, commerce, santé…).
- id: contrat
  label:
    en: Contract
    fr: Contrat
  description: Contrat ou convention (bail, assurance, abonnement, prêt).
- id: releve_bancaire
  label:
    en: Bank statement
    fr: Relevé bancaire
  description: Relevé de compte, relevé de carte ou document bancaire.
- id: courrier_administratif
  label:
    en: Administrative letter
    fr: Courrier administratif
  description: Courrier d'une administration ou d'un organisme (CAF, impôts, sécu).
- id: attestation
  label:
    en: Certificate / proof
    fr: Attestation / justificatif
  description: Attestation, certificat ou justificatif (domicile, assurance, scolarité).
- id: fiche_de_paie
  label:
    en: Payslip
    fr: Fiche de paie
  description: Bulletin de salaire ou document lié à la rémunération.
- id: impot
  label:
    en: Tax document
    fr: Document fiscal
  description: Avis d'imposition, déclaration de revenus ou document fiscal.
- id: sante
  label:
    en: Health document
    fr: Document de santé
  description: Document médical, remboursement, ordonnance ou mutuelle.
- id: notes
  label:
    en: Notes
    fr: Notes
  description: Notes personnelles non structurées.
- id: autre
  label:
    en: Other (specify)
    fr: Autre (préciser)
  description: Type non couvert ci-dessus ; préciser dans les attributs.
roles:
- titulaire
- emetteur
- destinataire
- organisme
- mentionne
- autre
salient_actor_cap: 5
fields:
  title:
    required: true
    importance: 3
  summary:
    required: true
    importance: 3
  purpose:
    required: true
    importance: 3
  type:
    required: true
    importance: 3
  date:
    importance: 2
taxonomy_templates: [by_life_domain]
synthesis_template: |-
  # Synthèse des documents personnels

  ## Vue d'ensemble — nature du corpus et période couverte

  ## Acteurs et organismes — foyer concerné et organismes récurrents, d'après les acteurs classés (get_actors)

  ## Chronologie — pièces datées par ordre chronologique (journal d'évènements)

  ## Pièces importantes — contrats, documents fiscaux et pièces à conserver (provenance)

  ## Doublons et versions — duplicats et versions modifiées repérés

  ## Points d'attention — échéances, pièces manquantes ou à renouveler, uniquement si étayés
---

## Synthesis

Rédige SUMMARY.md en français comme une synthèse structurée par les sections ci-dessus (une rubrique Markdown ## par section). Appuie-toi sur le registre (list_documents / get_registry), le journal d'évènements (list_events), le graphe de connaissance (get_graph) et les acteurs classés (get_actors). Écris en prose continue sous chaque titre ; n'invente jamais une date, un montant ou un organisme absent des données et laisse une rubrique courte plutôt que de combler par des suppositions.

## Naming

Utilise des noms de fichier en snake_case. Préfixe par la date de la pièce au format AAAA-MM-JJ lorsqu'elle est connue, suivie du type et de l'organisme (ex. 2024-03-12_facture_edf.pdf). Translittère les accents et caractères spéciaux en ASCII et conserve l'extension d'origine. Supprime les suffixes redondants (« copie », « v2 ») quand la date suffit à distinguer la pièce.
