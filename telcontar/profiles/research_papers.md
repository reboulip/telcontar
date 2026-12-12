---
schema: 1
id: research_papers
version: 1
label:
  en: Research papers
  fr: Articles de recherche
  de: Forschungsarbeiten
description: Academic research-paper corpus (publications, preprints, theses, reviews).
document_types:
- id: journal_article
  label:
    en: Journal article
    fr: Article de revue
  description: Peer-reviewed article published in an academic journal.
- id: preprint
  label:
    en: Preprint
    fr: Prépublication
  description: Manuscript shared before peer review (e.g. arXiv, bioRxiv, SSRN).
- id: conference_paper
  label:
    en: Conference paper
    fr: Article de conférence
  description: Paper published in conference or workshop proceedings.
- id: review
  label:
    en: Review / survey
    fr: Revue de littérature
  description: Literature review, survey or systematic review of a field.
- id: thesis
  label:
    en: Thesis / dissertation
    fr: Thèse / mémoire
  description: Master's or doctoral thesis.
- id: book_chapter
  label:
    en: Book chapter
    fr: Chapitre d'ouvrage
  description: Chapter in an edited volume or monograph.
- id: technical_report
  label:
    en: Technical report
    fr: Rapport technique
  description: Working paper, white paper or institutional technical report.
- id: dataset_doc
  label:
    en: Dataset / supplementary
    fr: Jeu de données / complément
  description: Data paper, dataset description or supplementary material.
- id: notes
  label:
    en: Reading notes
    fr: Notes de lecture
  description: Personal reading notes or annotations, not a published work.
- id: autre
  label:
    en: Other (specify)
    fr: Autre (préciser)
  description: Type not covered above; specify in attributes.
roles:
- author
- coauthor
- advisor
- editor
- reviewer
- cited
- institution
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
taxonomy_templates: [by_activity]
synthesis_template: |-
  # Research corpus synthesis

  ## Overview — scope of the corpus and the research themes it covers

  ## Key researchers — who appears most and in what role (authors, advisors, cited), from the ranked actors (get_actors)

  ## Timeline — key dated milestones (publications, submissions), in chronological order from the event journal

  ## Key works — the most significant papers and their contribution (provenance)

  ## Themes & threads — recurring topics and how the works relate

  ## Duplicates & versions — duplicate files and modified versions detected

  ## Gaps & open questions — only where supported by the documents
---

## Synthesis

Write SUMMARY.md in English as a structured literature synthesis, one Markdown ## section per item above. Draw on the registry (list_documents / get_registry), the event journal (list_events), the knowledge graph (get_graph) and the ranked researchers (get_actors). Write continuous prose under each heading; never invent a citation, author, venue or date absent from the data, and leave a section short rather than padding it with guesses.

## Naming

Use snake_case file names of the form firstauthor_year_keyword (e.g. smith_2021_transformers.pdf). Use the first author's last name, the publication year when known, and one or two keywords from the title. Transliterate accented and special characters to ASCII and keep the original extension. Drop redundant suffixes such as "final" or "v2" when the year already disambiguates.
