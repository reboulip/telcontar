---
schema: 1
id: generic
version: 1
label:
  en: Generic
  fr: Générique
  de: Allgemein
description: 'Neutral profile for any folder of documents: the default.'
document_types:
- id: report
  label:
    en: Report
    fr: Rapport
- id: minutes
  label:
    en: Minutes
    fr: Compte rendu
- id: presentation
  label:
    en: Presentation
    fr: Présentation
- id: spreadsheet
  label:
    en: Spreadsheet
    fr: Tableur
- id: correspondence
  label:
    en: Correspondence
    fr: Correspondance
- id: contract
  label:
    en: Contract
    fr: Contrat
- id: invoice
  label:
    en: Invoice
    fr: Facture
- id: form
  label:
    en: Form
    fr: Formulaire
- id: other
  label:
    en: Other
    fr: Autre
roles:
- author
- mentioned
fields:
  title:
    required: true
    importance: 3
  type:
    required: true
    importance: 3
  summary:
    required: true
    importance: 2
  date:
    importance: 2
  author: {}
---

## Rules

- Read the document before naming its type; prefer `other` over a wrong type.
- Leave `author` and `date` empty unless the document states them.
