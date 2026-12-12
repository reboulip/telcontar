---
schema: 1
id: is_it_project
version: 1
label:
  en: IS/IT project
  fr: Projet SI
  de: IT-Projekt
description: Corporate IS/IT project document corpus (PMO-flavoured).
document_types:
- id: communication_formelle
  label:
    en: Formal communication
    fr: Communication formelle
  description: Note, courrier ou annonce officielle adressée aux parties prenantes.
- id: releve_de_decision
  label:
    en: Decision record
    fr: Relevé de décision
  description: Compte rendu actant des décisions prises (instance, arbitrage).
- id: document_de_travail
  label:
    en: Working document
    fr: Document de travail
  description: Livrable ou analyse en cours d'élaboration, non figé.
- id: support_copil
  label:
    en: Steering committee deck
    fr: Support de comité de pilotage
  description: Slides ou dossier présenté en COPIL.
- id: support_reunion
  label:
    en: Working meeting material
    fr: Support de réunion de travail
  description: Support d'une réunion de travail opérationnelle.
- id: draft_officiel
  label:
    en: Draft of an official document
    fr: Draft de document officiel
  description: Version préparatoire d'un document destiné à être officialisé.
- id: notes
  label:
    en: Notes
    fr: Notes
  description: Notes personnelles ou de réunion, non structurées.
- id: echanges
  label:
    en: Exchanges
    fr: Échanges
  description: Fil d'e-mails ou de messages, correspondance.
- id: autre
  label:
    en: Other (specify)
    fr: Autres (préciser)
  description: Type non couvert ci-dessus ; préciser dans les attributs.
roles:
- author
- mentioned
- sponsor
- chef_de_projet
- metier
- prestataire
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
  author:
    importance: 2
domain_concept_types:
- application
- work_package
- deliverable
- governance_body
- milestone
- risk
ku_types:
- architecture_principle
- risk
capitalisation:
  durable:
  - decision
  - architecture_principle
  - requirement
  - lesson
  - commitment
  dispositions:
    reference: 0.75
    useful: 0.5
    contextual: 0.2
taxonomy_templates: [by_process, by_work_package]
synthesis_template: |-
  # Synthèse du projet

  ## Vue d'ensemble — objet du corpus et état d'avancement général

  ## Acteurs principaux — qui intervient et à quel titre (rôles), d'après les acteurs classés (get_actors)

  ## Chronologie — les évènements clés datés (journal d'évènements), par ordre chronologique

  ## Documents clés — les livrables majeurs et leur apport (provenance)

  ## Doublons et versions — duplicats et versions modifiées repérés

  ## Points d'attention — risques, manques ou décisions en suspens, uniquement si étayés
---

## Synthesis

Rédige SUMMARY.md en français comme une synthèse de projet structurée par les sections ci-dessus (une rubrique Markdown ## par section). Appuie-toi sur le registre (list_documents / get_registry), le journal d'évènements (list_events), le graphe de connaissance (get_graph) et les acteurs classés (get_actors). Écris en prose continue sous chaque titre ; n'invente jamais un fait absent des données et laisse une rubrique courte plutôt que de combler par des suppositions.

## Naming

Use snake_case file names. Prefix with the document date as YYYY-MM-DD when known. Transliterate accented and special characters to ASCII. Keep the original extension. Drop redundant version suffixes when the date already disambiguates.
