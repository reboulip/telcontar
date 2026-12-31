# Security Model & Exposed Surface

This page is for IT and security reviewers who evaluate telcontar, and for the maintainers who harden
it. In telcontar, a model decides which local tools to call. So the page answers three questions: what
can the agent touch, what leaves the machine, and where does a person decide? It also lists the known
weak points.

| Section | Covers |
|---|---|
| [**9. Validation dossier**](#9-telcontar-2x-validation-dossier-dep-06) (DEP-06) | scope, trust boundaries, data flows, controls, threat model, residual risks, findings register: **start here** |
| [8. Known limits](#8-telcontar-2x-known-limits-recorded-in-phase-33) | the limits accepted in each development phase |

Sections 1 to 7 were the audit of telcontar 1.x. They were removed on 2026-12-24, and the other sections keep
their numbers. Findings S1 to S9 come from that audit; section 9.7 gives their state today.

---

## 8. Telcontar 2.x — known limits recorded in Phase 33

The security model is section 9; the specification is
[Safety and policy](v2/specs/safety-policy.md). These limits of the Phase 33
code (egress, sensitivity, search, analysis) are known and on purpose:

- **`app` is a local actor.** `LOCAL_ACTORS` in `telcontar/core/safety/egress.py` is `in-process`,
  `cli`, `app` and `daemon`: `doc.text` gives them the raw text and logs nothing. Any other actor name
  (an `mcp:<client>` name, chosen by the client) is treated as a runtime. The embedded runtime of
  Phase 37 must not call as `app`.
- **Person detection needs a sidecar.** The `person` class comes from `cache/text/<xx>/<hex>.pii.json`,
  which the tier-0 entity stage of `kb.analyze` writes. A `person` rule that masks or blocks with no
  sidecar fails closed (`egress_blocked`, reason `pii_unchecked`). E-mails, phones and IBANs are found
  by pattern. PDF XMP labels are not read (Office labels only).
- **Search is a membership oracle for fragments.** The number and order of the hits of `kb.search`
  tell a runtime which fragments match, even where `doc.text` would refuse it the text. The passage
  of a fragment hit (at most 400 characters) follows the policy of `doc.text`: it is left out where
  the fragment would be refused or masked, and each one shown is an `egress` row (reason `search`).
- **The other search snippets are not masked.** Content and note hits carry a one-line snippet that the
  sensitivity policy does not mask, and that is not logged in the `egress` table. The snippet is left
  out for a non-local actor only when local-only mode withholds text. `allowlist_dirs` is not applied
  to them.
- **Blocked documents are counted, not logged.** `kb.analyze` leaves out a document that the egress
  policy would refuse the runtime and counts it `blocked`; it writes no `egress` row (the later
  `doc.text` call logs its own). The decision is made for the actor that starts the job, or for the
  embedded runtime when the job has `embedded` (`tct analyze --run`, the app): a worklist started by
  `tct analyze` without `--run` (actor `cli`, local) counts `blocked: 0` under local-only mode.
  The MCP runtime that reads the worklist is still refused on each `doc_text` call, so no text
  leaks, but the estimate and the counts are optimistic.
- **A block is per call.** It is never stored on the document, so a policy change takes effect at
  once, and the `failed: sensitivity_blocked` marker of the design is not written.

Recorded in Phase 34 (the knowledge graph, `graph_query` and `graph_upsert`):

- **`graph_query` filters objects, not cells.** Under local-only mode, a non-local actor gets no
  free-text property in a node or relation object: `name` of a `Document` and of a `KnowledgeUnit`,
  `detail` of a `KnowledgeUnit` and of a `Concept`, `evidence` of a relation. A cell that returns
  one of them as a plain value (`RETURN d.name`) is not filtered, so a runtime that may not read
  documents can still read titles and KU statements through the graph. The `name` of a `Person`,
  `Organisation`, `Concept` or `Event` is not dropped either; those nodes come from what a runtime
  or the user wrote. Strings are cut at 1,000 characters and forged document delimiters are
  neutralised, whatever the mode.
- **Quantified path patterns are bounded by time only.** The Cypher allow-list refuses a
  variable-length pattern without an upper bound of 4 or less, but a pattern written
  `((a)-->(b))+` has a bound the checker cannot see. The 2-second statement timeout stops it.
- **The glossary and `concept.get` return labels under local-only mode.** `kb.glossary` and
  `concept.get` (the resources `tct://kb/glossary` and `tct://concept/{concept}`) read records only.
  The glossary applies no `text_withheld` check: by design, since only validated concepts, which the
  user accepted, reach it, and it returns labels, aliases and definitions. `concept.get` answers for
  a concept of any status. Under local-only mode it returns `definition: null` to a runtime that
  may not read documents (`text_withheld`), because a `proposed` concept's definition is text a
  runtime wrote from documents; labels and aliases still come back, a known limit. Text is cut,
  kept on one line in the glossary, and stripped of forged delimiters, but not wrapped in the
  untrusted-content delimiter.
- **~~The merge form cannot predict a refusal.~~ No merge form since gate G4 (see the Phase 37
  entry below).** The MCP facade no longer asks a form for an unmerge or a merge below confidence
  0.8; the core takes the model's call as the user's word relayed in the chat, including a merge
  that touches a node a person validated. Entity resolution (`similar`) only lists candidates; a bare surname matches
  every person with it, so a merge at confidence 0.8 or more on such a match goes through without
  a person unless a node was validated by one.
- **`ku_upsert` checks that a fragment exists, not that it was read.** A unit must name a live
  fragment record, and a contradiction's evidence too, but the core cannot know that the model read
  that fragment in this turn. Unit statements, rationales and quotes are text from documents: they
  are stored as the model gave them, `ku_upsert` returns no text (only ids, validity and flags), and
  `contradiction.list` keeps each string to one line, cuts it and removes forged delimiters. Source
  `human` and status `validated` are refused for a unit (a model proposes or rejects only), and only
  the user resolves a contradiction (at a terminal, or since Phase 36 through an MCP form: see
  below).
- **The README is a trust path the server cannot police.** The root `README.md` between the `tct:`
  markers is the identity sheet, and an edit inside it is read back as a confirmation by the user
  (source `human`, producer `user`). A model with a file tool could edit that block, and the server
  cannot tell who edited the file: the edit would count as the user's. The skill `tct-discover` and
  the `discover` prompt forbid editing `README.md`, and the base never writes outside the markers,
  but that is a rule for the model, not a check. The README is written without a plan: the markers
  are the standing consent (a README without markers is never touched).
- **Sheet text and paths come from documents.** Section texts, hypotheses, picked paths and zone
  names reach the runtime (`discovery_sample`, `kb.readme`, `tct://kb/readme`, the `discover`
  prompt). A non-local actor gets the sheet wrapped in the untrusted-content delimiter; paths,
  zones and statements in `discovery.sample` are kept to one line, cut and stripped of forged
  delimiters, but not wrapped. Under local-only mode `kb.readme` and the sample still return the
  sheet and the paths: they are not checked against `text_withheld`.
- **Search and graph rows carry document text.** Since AI6, `kb.search` returns `concept`, `entity`
  and `ku` hits, and `graph.query` rows return unit statements and concept or entity names, to a
  runtime. These strings come from documents (a model proposed them from text it read). They are
  withheld from a non-local actor only under local-only mode (snippets of search are null, free-text
  properties are dropped from node objects, as above). There is no masking of person names by the
  sensitivity policy, no `egress` row, and `allowlist_dirs` is not applied to these hits or to the graph.
- **A unit can outlive its fragment.** When a document changes, its tombstoned fragments stay
  referenced by the units that came from them. Search hides such a unit (a unit needs a live
  document), but `graph.query` can still return it, so a skill must not cite it. The `tct-dialogue`
  skill says so; nothing checks it.
- **The Mermaid text is sanitised, not escaped.** `view_text` removes the characters Mermaid and
  Markdown read as syntax, cuts labels at 40 characters, takes edge names from the ontology and never
  writes `click`, `href`, `style`, `classDef` or `init`. A label is therefore changed (it loses
  those characters) rather than quoted, and a client should still treat the text as data.
- **The main-actors check of the discovery acceptance is a copy of the world model.** In the
  Phase 34 acceptance test (`tests/journeys/test_phase34_acceptance.py`) the scripted discovery
  writes the theme and the main actors from the ground truth of the synthetic corpus, and the check
  compares the sheet with that same ground truth. It measures that the pipeline keeps what it is
  given, not an independent reading of the documents. The dialogue benchmark likewise measures
  retrieval and citation by a model-free asker, not the answer quality of a model.
- **A model cannot reject.** `graph_upsert` treats source `human` and the statuses `validated` and
  `rejected` as raising trust: they need the user, or (since gate G4, no form) the user's word relayed
  in the chat. A node that a person validated is not changed by a model, except by a relay for an
  item that itself raises trust. `ku_upsert` differs on purpose: a model may reject a
  unit, because it never validates one and a rejection only hides a proposal; a unit a person set is
  not changed by a model.

Recorded in Phase 35 (the shared views and the local view server):

- **The local browser link can approve a plan.** This is a user decision: the link of
  `plan.preview`'s view, with its token, is enough to approve, and the approval is recorded as
  `app`, like a person's. For a client without MCP Apps, `plan_preview` puts that link in its text
  result, so the model reads it. A model that also has a shell or an HTTP tool could replay it
  (send the headers the server checks) and approve its own plan. Same-user code is out of scope: it
  can already call `tct`. The token is valid 12 hours, also across a restart of the daemon, can be used more than once, and is bound to
  one view of one object. The server listens on `127.0.0.1` only and checks `Host` and `Origin`
  against other web pages.
- **Accepted risk: the port of the view links while no daemon runs.** The links outlive a restart (user decision,
  2026-12-24), so the daemon comes back on the same port. While it is stopped, another user of the machine could
  listen there and receive the token of a link that the user clicks. The token is then of no use to them: when
  the port is taken, the daemon changes the port and the key.
- **Accepted risk: the other view links act as the user too.** This is a user decision
  (2026-12-12): keep it as is. The link of a policy, taxonomy or review view runs as `app` like
  the plan link. `policy_propose`, `taxonomy_save`, `placement_suggest` pages and `placement_set`
  with a `run_id` put such a link in their text result for a client without MCP Apps. There, a
  model with an HTTP tool could approve a policy (then conforming plans apply with no person),
  validate a taxonomy, or record placements as the user's.
- **Known limit: the sheet view link acts as the user too (BL52).** `sheet_review` puts the same kind of link
  in its text result. A model with an HTTP tool could accept the sections of the identity sheet as the user
  (source `human`), which no model write then replaces. `sheet.decide` itself needs a person or a view, and
  has no MCP tool.
- **The bridge token relies on the host.** In a client with views, the token that lets `view_plan`,
  `view_taxonomy` or `view_review` act is in the result `_meta`, and the tools are marked
  app-only. telcontar cannot check that the host keeps `_meta` and the tools away from the model.
- **A conforming plan applies with no person.** This is a user decision: in the `policy` approval
  mode, a plan whose every operation conforms to the approved policy applies when any caller, a
  model included, calls `plan.apply`. It stays journaled and undoable.
- **The policy anchor is as safe as the local state.** The approval of a policy is a file in the
  local state of the machine. A program that runs as the same user can write it; same-user code is
  out of scope.
- **The digests do not cover all that conformance rests on.** The anchor holds digests of the
  policy rules and of the taxonomy categories, so an edited taxonomy ends the policy. Placement
  records and fields come from shared files and are not covered. A record synced in as
  `validated` counts as a person's, and a calibration run on this machine measures against such
  records. The calibration result itself is kept per machine (`calibration.json`), so a file that
  travels with the folder cannot grant it.
- **An automatic rename can rest on a model's reading.** Under a naming convention approved since
  ADR-44 (it has a `lang`), a field counts from `rename_min_confidence` whoever filled it, and the
  confidence is the one that the writer states. A prompt injection in a document can raise it: the
  person accepted this by approving the convention. A plan of such renames runs with no person in the
  `policy` and `destructive_only` modes (not when the machine policy sets `always` or
  `destructive_only`); it stays journaled and undoable. Since 2.2, a person's approval of a naming (the
  `policy_propose` form with no `structure`, or *Approve and rename N files* on the policy view) starts
  these renames at once, after showing the number and at most three examples; and `placement.plan` adds the
  rename of each document it files, and of the new ones it does not file.
- **A naming proposal brings no other rule.** For a proposal with no `structure`, the approval form
  shows the naming only, so `policy.propose` keeps the caller's `naming` and `rename_min_confidence`
  and leaves out any other rule sent; the other rules are those in force, else none.
- **Field sources are declarations.** Under a convention approved before ADR-44, an automatic rename
  needs every field of the pattern to come from `human`, `embedded`, `filename` or `path`, so a
  model-written value waits for a person. The check reads the recorded source. A field record synced
  in can claim any source.

Recorded in Phase 36 (bundle candidates and registers):

- **A model may export registers with no approval.** This is a user decision: `kb_export` without a
  folder writes into `.tct/notes/registers/` only, never over a file edited by hand. Any other
  folder goes by a plan.
- **Registers and candidate pages carry document-derived text.** `kb_export` returns paths and
  outcomes only, but the files it writes hold unit statements, names and titles, with no
  `text_withheld` check: a runtime with its own file access can read them. `bundle.page` nulls
  titles when `text_withheld` is true; paths are still returned.
- **The capitalisation view link acts as the user.** As for the Phase 35 views, `capitalise_list`
  and `capitalise_set` put a browser link in their text result for a client without MCP Apps, so a
  model with an HTTP tool could record dispositions as the user's choice. The plan made from them
  still follows the approval mode. `capitalise.review`, which the view loads, and `capitalise.page`
  leave titles and justifications empty when `text_withheld` is true; paths are still returned.
- **The decision guard is in the capitalisation commands only.** A document holding a decision in
  force, in its current text or an earlier one, is not proposed for, or sent to, the trash by
  `capitalise.set` and `capitalise.plan`. A `trash` op added by another route is not checked for it.
- **A contradiction can be settled in an MCP form.** `contradiction_resolve` records the user's
  decision when they accept a form, so this no longer needs a terminal. The form is always asked of
  a client with form support and shows both statements (cut at 300 characters), the decision and the
  model's justification in full; other clients get `approval_required`. It rests, like every form,
  on the host showing it to the user.
- **The bundle form does not show everything it vouches for.** Accepting it records the bundle as
  validated, rejected or written by the user. It shows the subject, the synthesis in full, members,
  roles, the relations of the call, the links among the stored members that the answer ends, and
  the reason, but not the quotes. A recorded link with a member that the call adds can be ended
  without being listed. No form is asked when the text is withheld and the call does not give both
  subject and synthesis.
- **The bundle view link acts as the user.** `bundle_upsert` opens the `bundle` view (app-only tool
  `view_bundle`, same bridge-token rule as the other views). For a client without MCP Apps its text
  result carries a browser link, so a model with an HTTP tool could validate or reject the bundle
  and settle its contradictions as the user. Since ADR-46, such a validation also moves the files at once
  (undoable; it waits in the `always` mode).
- **The health check follows local-only mode.** `kb.check` (`tct://kb/check`) empties a
  contradiction's `why` and the `expected` name of `nonconforming_names` when `text_withheld` is
  true; paths are still returned. The counts line of the `check` prompt holds no path and no text.
- **The placement review rows carry titles under local-only mode.** `review.get` (the `review`
  view, Phase 35) returns each document's title with no `text_withheld` check.
- **Bundle text comes from documents.** `tct://bundle/{id}` nulls subject, synthesis, titles,
  reasons, quotes and statements when `text_withheld` is true. Otherwise they are stripped of
  forged delimiters (the synthesis keeps its lines) and not wrapped in the untrusted-content
  delimiter.

Recorded in Phase 37 (approval relaxations after gate G4, AL10, [ADR-40](v2/decisions.md#adr-40-approval-relaxations-after-gate-g4)):

- **A model can claim the user's word.** This is a user decision (2026-12-18): Claude Desktop shows
  no form, and a form after a chat answer asks twice. `placement_set` with source `human`,
  `graph_upsert` (`validated`, `rejected`, source `human`, merges only a person may do) and
  `doc_set_metadata` with a `human` field take the model's call as what the user just said in the
  conversation. The core cannot check it: a prompt injection in a document, or a model error, can
  record a human value, a validation, a rejection or a placement as `chat`, and such a placement
  counts as validated (ground truth for a calibration, and a decided placement for a plan). The
  tool descriptions tell the model to send it only for the user's own words, never because a
  document says so; that is a rule for the model, not a check.
- **Mitigations.** The producer or `status_by`/`merged_by` is `chat`, not `user`. The history entry
  of `doc.set_metadata` and `graph.upsert` carries `via` `chat`, and a placement carries producer
  `chat` in its own record (`placement.set` writes no history event), so `tct log`, the history
  and the records tell a relayed word from a person's. A node validated or merged from the chat
  counts as a person's for the merge, unmerge and knowledge-unit rules (`chat` is in
  `telcontar.core.graph.lifecycle.PERSON`), so a model alone cannot merge over it or unmerge it. The
  `system` and `daemon` actors and the headless client of the embedded runtime (`tct-embedded-job`)
  are refused (`approval_required`, `person_needed`), including for `discovery_save`. A relay does
  not change a node or relation a person validated, unless the item itself raises trust. Every
  file operation stays behind a plan, journaled and undoable. The other trust-raising writes
  (`doc_set_state`, capitalisation, knowledge units, reviews, bundles, taxonomy, policy) keep
  their form.

Recorded in Phase 37 (the embedded runtime core, AL3a, `telcontar.agent`; see
[Safety and policy](v2/specs/safety-policy.md#embedded-runtime)):

- **A new outbound surface from the daemon process.** The embedded runtime sends HTTPS requests to
  the provider the user configured (`[providers.<id>]`, an OpenAI-compatible endpoint), carrying the
  prompts and every tool result the model asked for, so document text and graph content that
  `doc.text` and the other tools serve reach that provider. The user chooses the provider; telcontar
  cannot vouch for it. Nothing else is called: the runtime has no shell, no file tool and no web
  tool, only the telcontar facade in process.
- **Egress is logged apart.** The runtime's actors, `mcp:tct-embedded-job` and
  `mcp:tct-embedded-chat`, are not in `LOCAL_ACTORS`: `doc.text` applies local-only mode,
  `allowlist_dirs` and the sensitivity policy to them, and logs destination `embedded_runtime`.
  A user who lists one of them in `[egress] local_runtimes` declares it local (a trust decision).
- **The key stays in the keyring.** It is read only to build the model client, never returned by a
  command, logged or put in an error. With no OS keyring the store fails closed
  (`keyring_unavailable`). `runtime.key_set` takes the key as a secret value; the user types it in
  a terminal or the app, and no MCP tool carries it. `runtime.provider_remove` deletes the key before the
  entry, and removes nothing when the keyring cannot be reached.
- **The endpoint is user-only and checked.** `runtime.provider_set`, `runtime.provider_remove`,
  `runtime.key_set`, `runtime.check` and `runtime.providers` refuse every `mcp:*` actor (`approval_required`), so a
  model cannot redirect its own calls or read a key. `base_url` must be https, or http to
  `localhost`, `127.0.0.1` or `::1` (`bad_base_url` otherwise, also when the file was edited by
  hand); that check looks at the URL's host only, so an https endpoint the user names receives the
  key and the text whatever it is.
- **The runtime never approves.** Its elicitation handler declines every form and URL request, so
  a model cannot accept a form for the user (a test shows `plan_apply` gets `plan_not_approved`,
  `data.reason` `declined`). The chat relay of ADR-40 is the exception: only the dialogue client
  can relay the user's word, the headless one is refused.
- **The 400 retry is bounded.** The `reasoning_effort` ladder retries a request only when the
  provider's 400 names the parameter, and only downward (the value, then `none`, then left out), so
  it cannot loop.

Recorded in Phase 37 (the local app, AL1; `tct app`, see
[Daemon and CLI](v2/specs/daemon-cli.md#the-app-phase-37-al1)):

- **Two new token scopes on the local server.** The `boot` token is in the URL that `tct app` opens:
  valid 60 s and spent once (the server keeps a locked set of used codes), so a URL seen later in a
  history or a screen share opens nothing. The page trades it for an `app` token (30 days from its last
  renewal, bound to no base, voided by a daemon restart) kept in `sessionStorage`. `app.link`, which mints the boot
  code, refuses every `mcp:*` client (`approval_required`).
- **The app token acts as the user, from a fixed list.** `POST /api/call/<method>` runs as the actor
  `app` and accepts only `APP_METHODS` (`kb.list`, `kb.forget`, `kb.open`, `kb.init`, `kb.migrate`, `kb.scan`, `kb.status`,
  `kb.policy`, `kb.taxonomy`, `kb.log`, `kb.set_lang`, `plan.list`, `plan.undo`, `trash.list`,
  `trash.restore`, `trash.old`, `trash.empty_old`, `trash.remind`, `graph.names`, `job.status`, `view.load`, `view.act`, `settings.get`, `settings.save`,
  `profile.get`, `profile.save`, `runtime.providers`, `runtime.provider_set`, `runtime.provider_remove`, `runtime.key_set`,
  `runtime.check`, `runtime.chat`, `runtime.answer`, `runtime.chat_events`, `runtime.chats`,
  `runtime.chat_get`, `setup.facts`, `setup.check`, `setup.plan`, `setup.apply`, `update.check`,
  `update.apply`, `kb.allow_folders`, `kb.analyze`, `runtime.serve`, `job.cancel`, `kb.pick_folder`,
  `naming.survey`, `naming.apply`, `doc.by_hand`, `doc.open`, `doc.get`, `doc.set_metadata`, `kb.check_new`, `logs.report`; AL12 added the three dialogue commands, AL2a added `kb.init`, `kb.scan`,
  `plan.undo`, `trash.list` and `trash.restore`, AL2b added `kb.set_lang`, `profile.*` and the four
  provider commands, AL5b added the three `setup.*`, Phase 39 `kb.analyze`, `runtime.serve` and `job.cancel` for the analysis on the
  dashboard, and `kb.pick_folder`, which takes no parameter: nothing from the page reaches its PowerShell
  script). `trash.purge` is not on it, and `plan.approve` and `policy.approve` are not
  either: an approval goes through `view.act`, from the view that showed what is approved. A `link`
  or `bridge` token cannot call it. A relative `path` or `kb` is refused, as on the IPC.
- **The app can open a document (2.4).** `doc.open` hands one document of the base to the system's
  application: it is for the user only, and the path is confined to the base. A program or a script is
  refused, by its extension (also the one a link leads to), by `PATHEXT` on Windows, and elsewhere by the
  execute bit of a file with no extension. This is a deny list, so it cannot name every type that runs
  something. No shell is used. Not proven on Windows.
- **The log can be passed on (2.4).** telcontar's records in `daemon.log` hold no document name, folder or
  content: an exception keeps its type and lines of code, its words only when they cannot come from a
  document (quoted parts become `'...'`), and a base is named by its id
  ([Daemon and CLI](v2/specs/daemon-cli.md#daemon-lifecycle)). `logs.report` is for the user only, has no
  MCP tool, gives only the `telcontar` loggers' warnings and errors, shows the home folder as `~`, and sends
  nothing. Limits: a document name written without quotes in an internal or SQLite message would stay;
  records of other libraries and `daemon.err` are not filtered, and the report leaves them out.
- **The window token renews the app session (BL57).** Every app page holds a `link` token of view
  `window` (30 days from its last renewal, in `sessionStorage`, valid after a daemon restart). With it and
  no boot code, `POST /api/session` gives a new `app` token and a new window token; an open page does this
  every minute, so it does not expire and goes on after a daemon restart on the same port. With it too,
  `POST /api/window` gives the address of the next launch, which holds a boot code. `app.show`, which
  sends that address, refuses every `mcp:*` client and takes only an address of `app.link`. Why 30 days is
  accepted: the token stays in the tab's `sessionStorage`, out of reach of other users, and a program of
  the same user can already run `tct`. The `Host` and `Origin` checks are unchanged.
- **The window token goes only to a program that proves it knows it (BL57).** An open page renews also
  while no daemon runs, when another user of the machine can listen on its port. So before a renewal or
  `/api/window`, the page sends `POST /api/prove {payload, nonce}` and expects an HMAC-SHA256 of the nonce
  keyed by the token's signature. A program that only took the port gets the payload and a nonce, cannot
  answer, and never receives the token. `/api/prove` needs no token and does not give the signature away.
- **Known limits of the window token.** It cannot be revoked: a renewal leaves the older token valid to its
  end, and a holder can renew it again and again, until the `link` key changes (the port was taken at a
  daemon start). Not tested: the proof is not tied to the connection, so a program that keeps a page's
  request open until the daemon is back on that port could pass the proof on.
- **Host and Origin.** Every request needs the server's own `Host` (DNS rebinding). A write needs the
  page's own `Origin`, so another web page cannot post to it; a read takes no `Origin` or its own.
  The server listens on `127.0.0.1` only.
- **The URL is shown only to a person.** `tct app` prints it on stderr only when stdin and stderr are
  terminals; `--json` never carries it. A model that runs `tct app` through a shell tool gets no URL.
- **Known limit: a boot URL can be read before the page spends it.** Within its 60 s, anyone who can
  read it can open a session as the user: the arguments of the browser process that `tct app`
  starts, a terminal that is shared or recorded, a screen share. The page spends the code at once, so
  the window is short, and a second use is refused (`bad_token`), which also tells the user that
  something else got there first. Same-user code is out of scope (it can call `tct`).
- **Known limit: an app session can change the egress settings.** `settings.save` is on the list: a
  program that holds an `app` token can set `[egress] mode` back to `allowed`, or list a runtime in
  `local_runtimes`. Since 2026-12-24 it can also change the approval mode, `never` included (user decision:
  the mode is in the app's Settings); a machine policy still sets the floor. It is the same trust
  as the view links of Phase 35 (accepted risk above), now with more power for a longer time.

Recorded in Phase 37 (approval relaxations for plans, AL8,
[ADR-40](v2/decisions.md#adr-40-approval-relaxations-after-gate-g4)):

- **A plan of the user's own decisions runs with no approval.** This is a user decision
  (2026-12-18). In every mode except `always`, a plan whose operations are only `trash` or
  `archive` of what a person decided (a `duplicate` or `superseded` member of a bundle validated
  by `user`, `elicitation` or `view`; a document judged `no_value` or `contextual`) applies when
  any caller, a model included, calls `plan.apply` with the preview's `confirm_token`. The default
  mode is now `policy`, so this holds out of the box. The decision is read from the records, not
  from the plan, and judged again at apply: a bundle validated through `chat` does not count, a
  document a bundle still keeps never does, and a decision changed after the preview stops the
  apply. The approval holds for one run. A bundle validated in a form or view is what the user
  saw there, not the final plan. Every operation stays journaled, and `tct undo` reverts it; a
  `trash` is a move to the trash folder, never a deletion. Since 2026-12-31 (user decision,
  [ADR-46](v2/decisions.md#adr-46-a-reviewed-bundle-acts-at-once)), a validation in a view also makes and
  applies that plan itself (`bundle.apply`: a person, a form or a view; no MCP tool).
- **One gesture puts the default policy in force.** Validating a taxonomy also approves a policy for
  it (carried over, else the default: quarantine of failed extractions only, no trash, placement from
  0.9, a 10 % control sample), so sure filings then run with no person. The consent is the
  validation: the sentence is in the terminal, the chat question and the editor, but a user who
  validates by habit approves a policy too. A revoked policy stays revoked. The default policy never
  trashes.
- **Model placements conform without a calibration.** The `llm` stage has no floor above the policy
  threshold, so a model's placement at or above it (0.9 by default) conforms and runs without a
  person. Its confidence is the model's own, and `placement.plan` leaves the others out (`unsure`).
  The control sample lists a tenth of the automatic operations to check by hand, and `tct undo`
  reverts. A prompt injection in a document can raise a model's stated confidence; the filing is a
  move inside the base, journaled and undoable.

Recorded in Phase 37 (bundles, AL9,
[ADR-40](v2/decisions.md#adr-40-approval-relaxations-after-gate-g4)):

- **The bundle review is one click for many bundles.** `bundle_review` lists the proposed bundles,
  the sure ones checked, in the batch review view; the user validates them together. The core
  command `bundle.decide` needs a person (`require_user_or_form`: the CLI, the app, a form or the
  view) and no MCP tool calls it: the model gets only `bundle_review`, which is read-only. A
  validated bundle is what drives a decided plan (above), so the click is also the decision for
  the moves and archives it asks for.
- **An accept pins the members.** Each row of `bundle.review` has a digest of its members and roles
  (`seen`), which the view sends back: `bundle.decide` does not validate a bundle that a model changed since,
  so no file moves that was not on the screen. A caller that sends no `seen` is not checked.
- **Known limit: "sure" is a hint.** A byte copy is judged by the content id, and a confident
  bundle by the model's own confidence. The sure rows come checked, so a user who clicks without
  reading validates them. For a client without MCP Apps, `bundle_review` puts a browser link in its
  text result, with the same limit as the other view links of Phase 35 and 36.
- **Filtered contradictions are hidden, not deleted.** The bundle view, `tct://bundle/{id}` and
  `kb.check` show only the contradictions that change which document to read. The others are kept
  and listed by `contradiction.list` and `tct contradictions`, with the `matters` flag. A reader who
  relies on the bundle view alone does not see a contradiction between two texts that the rule
  treats as set aside (archived, duplicate or superseded).

Recorded in Phase 37 (the headless runs, AL3b, and the subgraph view, AL4):

- **A paid run starts only from the user.** `runtime.serve` calls `require_user`; no MCP tool calls
  it. `tct analyze --run` and `tct ventilate --llm` show the estimate and ask (default no), or take
  `--yes` for a scheduled task or a right-click action: with `--yes` nothing asks, so the limit is
  the only brake. The job stops at twice the estimate, or at the base's `cap_tokens`, and a run
  in progress is cut there. The estimate assumes a fixed overhead and number of requests per depth
  (`budget.runtime_tokens`), so the real spend may differ; the stop does not.
- **Each document gets only the tools of its journey.** The driver serves the batches itself and
  runs one agent per document with an allow-list (L2 `doc_text`, `doc_set_metadata`; L3 adds
  `graph_query`, `graph_upsert`, `ku_upsert`; placement `doc_text`, `placement_set`). No `analyze`,
  plan, trash or trust-raising tool is offered, so a prompt injection in a document cannot reach
  them. Within the allowed tools it can still make the model write wrong metadata, graph content or
  placements (as `proposed`; a model never validates, and a placement above the policy threshold
  can run: see the AL8 entry). The skill text is the instructions; document text is passed as data.
- **Local-only mode refuses the run.** `runtime.serve` fails with `egress_blocked` (`local_only`)
  when the base or the config is local-only and the embedded job client is not declared local; each
  `doc_text` call is still checked and logged (`embedded_runtime`). The price shown is the user's
  own figure, never a verified one.
- **The subgraph view reads the graph for the user.** `graph_show` and `graph.subgraph` are
  read-only. The ids come from the model and travel in the view link and token (at most 50, 8 KB);
  the view shows those nodes and their direct neighbours, so a model can choose what the user sees
  but cannot write through it. Under local-only mode a non-local actor gets no free-text property,
  as for `graph_query`, with the same limit (a plain value is not filtered). The view's read
  actions (`doc.get`, `doc.text`, `concept.get`) go through the same egress and sensitivity checks
  as the tools; on the local page they run as `app` (a person, so local text), under the
  accepted risk of the Phase 35 view links.

Recorded in Phase 37 (the setup wizard, AL5a, `tct setup`):

- **It lists every change first, and asks.** The plan of every step is printed before any change.
  At a terminal the wizard asks "Make these changes?" (default no). With `--answers` the file is the
  agreement and nothing asks: whoever can write the answer file, and run `tct setup` with it, can
  have telcontar connect to a runtime, point the embedded runtime at a provider, download models
  and create a base. It makes the same changes as the user's own commands, as the user.
- **It never writes the runtime's deny rules.** It prints the rules a runtime can use to block
  shell deletion, and where they go, and leaves the runtime's own settings alone: it cannot weaken or
  forge them, and it does not enforce them.
- **No key in a file.** An answer file never holds a key: a `key` field is refused, and the key
  comes from the environment variable named by `key_env` (refused if not set) or a hidden prompt, then
  goes to the OS keyring only. The provider's `base_url` follows the https-or-loopback rule. A key in
  the environment of the process is visible to same-user code, which is out of scope.
- **It records what it did.** `manifest.json["setup"]` lists the config keys written, the keyring
  entries, the downloaded tier-0 models and the bases it created, and `tct uninstall setup` removes
  exactly those (the pinned model files, inside the models folder). A base it created stays, with
  the user's documents. The record is in the local state of the machine, not in the shared folder; same-user
  code that edits it can change what `tct uninstall setup` removes (out of scope). The wizard adds
  no registry verb and no scheduled task.
- **The check can send a request.** Unless the answer `check` is false, the last step sends one
  short request to the provider with its key, as `runtime.check` does; a failure is reported as a
  note.

Recorded in Phase 37 (the bases, dashboard and journal screens, AL2a, and the embedded dialogue,
AL3c):

- **The app can create, scan, undo and restore, not purge.** An app session (as the user) can now
  call `kb.init` and `kb.scan` (the "New base" form and "Scan now"), `plan.undo` and `trash.restore`
  (the journal screen). Each is journaled and reversible as from the CLI. `trash.purge` is still not
  on the list. This widens what a
  stolen `app` token can do (see the AL1 limit above), not what a model can: no `mcp:*` actor holds
  an `app` token.
- **The app can delete old trash for good (BL53).** This is a user decision (2026-12-31,
  [ADR-47](v2/decisions.md#adr-47-the-app-may-empty-old-trash)): a reminder with a button, no automatic
  deletion. The dashboard asks with the number of files, then `trash.empty_old` deletes the named batches
  that are older than the base's `[trash] remind_days` (60 by default; 0: none). All of this is for the user
  only, with no MCP tool.
- **The app deletes nothing younger than 30 days** (`MIN_TRASH_DAYS`): a smaller `[trash] remind_days`, from
  `kb.toml` (which travels with the folder) or from `trash.remind`, counts as 30. **Known limit:** a holder
  of an `app` token can set the limit to 30 days, then delete every dated batch older than that, with no
  question (the question is in the page).
- **`kb_dashboard` is read-only.** It calls `kb.status`; the dashboard page has no action, and its
  "Scan now" button exists only in the app, never in a conversation.
- **A chat turn is a paid turn that only the user starts.** `runtime.chat` calls `require_user`
  and is refused under local-only mode unless the dialogue client is declared local. The turn runs
  as `mcp:tct-embedded-chat` with the whole facade as tools and the egress and sensitivity checks of
  any MCP client; it stops at 30 requests or the base's `cap_tokens`. A document that holds a prompt
  injection can steer the model among the tools it has (including the write tools that need no
  approval), the same exposure as in any MCP client; the approvals below still hold. The plugin's
  skills are loaded as capabilities from the package's own files, never from the base.
- **The model never answers a form.** A form of the server (for example the approval of a plan)
  goes to the user as `runtime.chat.ask` and is answered only by `runtime.answer`, which is
  user-only (`approval_required` for any `mcp:*` actor). A request that sends the user to a URL is
  declined without asking, so a server cannot send the user to a page of its choice. An unanswered
  form is cancelled after 15 minutes, and a cancelled turn answers `cancel`. A plan approved in this
  way is recorded with `via` `elicitation`. The app's Conversations screen (AL12) answers it as the user, see the AL12 block below.
- **The conversations are files of the user's local state** (changed on 2026-12-23, at the user's
  request; they were in memory only). `TCT_HOME/kbs/<id>/chats/` (a private folder, `0700` on POSIX)
  holds what was said and the messages for the model. They include tool results, so document text, like
  the text cache beside them; they never go in `.tct/`, which travels with the folder, and are never
  encrypted. `runtime.chats` and `runtime.chat_get` are user-only. A chat id names a file, so only a
  ULID is accepted. Nothing expires them: `tct uninstall --all --remove-data` removes them. A turn ended
  by a limit or an error is shown again, but the model does not see it.

Recorded in Phase 37 (the settings screen and the profile editor, AL2b):

- **The app stores provider keys, and never shows them.** The key form calls `runtime.key_set`,
  which sends the key to the OS keyring only. The page clears the field from its state as soon as the
  request is sent, and no command returns the key (`runtime.providers` says only whether one is
  stored). The key does cross the local HTTP request from the page to the daemon, over loopback with
  the `app` token and the `Origin` check, so the AL1 limit applies: a program that holds an `app`
  token can set a key or change the provider's `base_url` (`runtime.provider_set`), and so choose where
  the runtime sends document text, as it could already choose the egress mode with `settings.save`.
  Since 2026-12-24 `settings.save` changes the approval mode too.
- **The user-only commands stay user-only.** `kb.set_lang`, `profile.save`, `runtime.provider_set`,
  `runtime.provider_remove` and `runtime.key_set` call `require_user` (`approval_required` for any `mcp:*` actor), and no MCP
  tool exposes them: a model never changes a base's language or profile.
- **The profile is checked before it is written.** `profile.save` runs the same checks as loading
  (header schema, `extends` a built-in with no cycle and a depth of at most 8, the merge, the
  document types) on the exact text to be written, and writes nothing on a refusal. A stale `digest`
  is refused, so an edit made in the file meanwhile is not overwritten. The write is atomic and
  journaled as a `profile.saved` history event. A profile can change what the model is asked to
  extract and what the guardrails require; it is the user's own file, in the shared folder, so anyone
  who can write that folder can already edit it by hand.

Recorded in Phase 37 (the setup wizard in the app, AL5b, `setup.*`; same steps as `tct setup`, see
the AL5a block above):

- **Applying is the user's, and bound to what the user saw.** `setup.apply` calls `require_user`
  (`approval_required` for any `mcp:*` actor), and no MCP tool exposes it. It computes the plan again
  and refuses a different digest (`invalid_argument`, `stale_digest`), so the changes made are the
  ones the page listed. The digest covers the step names and their changes, not the notes. Changes
  that depend on the machine between the two calls (for example a new runtime detected) change the
  digest and are refused until the user looks again. `setup.facts` and `setup.plan` only read.
- **The key travels in memory, not in the job.** The key is typed in the page, sent in the `setup.plan`
  and `setup.apply` requests (loopback, `app` token), kept in the daemon's memory under a one-shot
  reference and taken out when the job starts, then stored in the OS keyring only. The job's stored
  parameters hold the reference, never the key; a test checks that no file under the home or the base
  holds it. If the job cannot start, the key is dropped. The page removes the key from its state once
  the changes are made. A program that holds an `app` token can still run the wizard as the user (the
  AL1 limit): it can connect a runtime, point the embedded runtime at a provider, download models and
  create a base.
- **An update runs a downloaded program.** `update.check` and `update.apply` are user-only, and
  `allow.updates = false` in the machine policy forbids them. telcontar asks
  `api.github.com` for the releases on a click, on `tct update`, and at each opening of the app unless
  the user turned `[updates] check` off (on by default). This is the only network call that telcontar
  makes by itself: GitHub sees an address and a request for a public list, nothing about the user's data.
  An installation never starts without the user. The address of the MSI is built from the
  repository's name, not read in the answer. The file runs only when its SHA-256 is the digest GitHub
  publishes for it. *Limit:* the packages are not signed, and the build attestation is not checked here
  (`gh attestation verify` does it by hand). So who controls the project's GitHub releases controls the
  update, as with a download by hand.
- **A permission in Defender's controlled folder access.** `kb.allow_folders` (user-only, no MCP tool) and
  `tct allow-folders` add the path of the running `tct.exe`, and no other, to the allowed programs. Windows
  asks for an administrator each time; nothing is done in silence. *Limit:* the MSI installs in a folder the
  user may write, and Defender trusts a path: a program that replaces `tct.exe` gets the permission. Uninstall
  takes it back when somebody is there to answer Windows; a silent uninstall leaves it, and says so.
- **`setup.check` sends the key to the address typed.** It is user-only, takes the same URL and machine
  policy checks as a saved provider, sends one request that holds no document text, and stores nothing.
  With no key typed it uses the one stored under that id, as saving the new address would.
- **Same limits as `tct setup`.** The wizard never writes the runtimes' deny rules or
  `~/.claude/settings.json`: the plan prints them. What it did is recorded in `manifest.json["setup"]`
  and `tct uninstall setup` takes it back. The job's nested calls (`kb.init`, `kb.open`, `kb.scan`,
  `kb.status`) run as the actor that started it (the app), not as a more powerful one.

Recorded in Phase 37 (the Conversations screen in the app, AL12, Gate G4 D-02):

- **The app can start paid turns and answer forms, as the user.** `runtime.chat`, `runtime.answer`
  and `runtime.chat_events` are on `APP_METHODS`. A program that holds an `app` token can now start a
  turn that spends the user's provider tokens (bounded by 30 requests and the base's `cap_tokens`),
  and can accept a server form, such as the approval of a plan, as the user: a plan the user did not
  look at can be approved that way. This is the AL1 limit again (an `app` token acts as the user), now
  with a larger reach; a model still cannot do either, since the three commands are user-only and no
  `mcp:*` actor holds an `app` token. Since Phase 39, `runtime.serve` is on the list too: such a program
  can start a headless analysis, which spends tokens up to twice the `budget_tokens` it sends (or the
  base's `cap_tokens`). The egress and sensitivity policy still applies to what the run reads.
- **Reading the events is user-only.** `runtime.chat_events` calls `require_user`
  (`approval_required` for any `mcp:*` actor, including the chat's own), because the events carry
  what the documents say. The buffer is in the daemon's memory only (the last 20 chats, 5,000 events
  each), numbered per chat, and is lost when the daemon stops. It may hold document text for the life of
  the process.
- **A link in an answer opens only a view of the app.** The page turns `http://127.0.0.1:<port>/ui/...`
  into a move to that screen and requests nothing. Any other address stays plain text, so a document
  that steers the model cannot give the user a link that carries data away.
- **The form is shown as the server sent it.** The page builds the question's form from the schema in
  the `runtime.chat.ask` event and sends the user's content to `runtime.answer`. A form's default now starts the field as the schema says (the approval box starts
  ticked), as accepting with no change sends. A URL request is still declined by the daemon before
  any event.

---

## 9. Telcontar 2.x — validation dossier (DEP-06)

> Audience: the security, privacy or IT team of an organisation that assesses telcontar 2.x before
> it runs on its machines. This is the state of `develop` on 2026-12-20 (Phase 38). Each claim names
> the code that makes it true; where a spec and the code differ, the code is the rule. Section 8
> lists the known limits of each 2.x phase in detail; this section gives the whole picture and
> points there. The specs behind it are [Safety and policy](v2/specs/safety-policy.md),
> [Daemon and CLI](v2/specs/daemon-cli.md), [App and embedded runtime](v2/specs/app-runtime.md),
> [Integration and deployment](v2/specs/integration-deployment.md) and the
> [decisions](v2/decisions.md).

### 9.1 Scope and system description

Telcontar 2.x keeps a local knowledge base about a folder of documents. It runs as the user, on the
user's machine. One Python library holds all the logic, three facades expose it, and one local
daemon per user owns the open bases (ARCH-01, ARCH-05, ADR-01, ADR-06).

| Component | Code | What it is | Who talks to it |
|---|---|---|---|
| Core library | `telcontar/core/` | Records, scan, extraction, analysis worklists, graph, search, plans, approval, policy, and the safety primitives (confinement, no-overwrite, delimiter, egress, sensitivity, keystore, machine policy). | The facades only. |
| Daemon | `telcontar/daemon/` (`tct daemon`) | One process per user and `TCT_HOME`, started on demand by the first client, stopped after 15 minutes with no client and no job. The single writer of every open base. Hosts the jobs, the file watcher, the local web server and the embedded runtime. | Facades over IPC; the browser over loopback HTTP. |
| MCP facade | `telcontar/mcp/` (`tct mcp`) | A stdio MCP server that each AI runtime starts. It holds no state and relays every call to the daemon. Its actor is always `mcp:<client>`. | The AI runtime. |
| CLI | `telcontar/cli/` (`tct`) | The person's command line. Actor `cli`. | The person, scripts, the Explorer verbs. |
| Local web app | `telcontar/web/`, `views/` | Screens and MCP Apps views, served by the daemon on `127.0.0.1`. Actor `app`. | The person's Microsoft Edge window (Windows) or browser. |
| Embedded runtime | `telcontar/agent/` | Optional. A Pydantic AI agent for a user with no AI runtime. It calls the user's OpenAI-compatible provider and has only the telcontar tools (no shell, file or web tool). Actors `mcp:tct-embedded-job` and `mcp:tct-embedded-chat`. | Started only by the person (`runtime.serve`, `runtime.chat`). |
| Local inference (tier 0) | `telcontar/core/inference/` (`telcontar[local]`) | Optional ONNX models in the daemon process (entities, personal data, classification), and the text recognition of scanned pages in the reader process (ADR-45, with Pillow). They send nothing out. | The analysis and ventilation jobs, `doc.text`, `doc.image`. |
| Installer | `telcontar/install/` (`tct install`, `tct setup`, `tct uninstall`) | Writes the MCP entry and the skills into each runtime's config, the Explorer verbs (HKCU) and the provider key (OS keyring), and records each change. | The person. |
| Windows packages | `packaging/windows/`, `.github/workflows/windows-build.yml` | Unsigned zip and per-user MSI (WiX, no admin) for x64 and ARM64, and an MCPB extension for Claude Desktop (`server/tct.exe mcp`). | Downloaded by the person. |
| Machine policy | `telcontar/core/machinepolicy.py` | Rules an administrator imposes (HKLM, an administrator-owned `policy.toml`), applied by every config load (DEP-04, ADR-41). | Read only. |

**Out of scope.** Code that runs as the same OS user: it can already run `tct`, read the local
state and the keyring, and edit the base folder, and no control below claims to stop it. A base
shared by several OS users (ADR-19: one user per base). The AI runtime's own model provider and its
own tools (shell, files, web): telcontar controls what it hands to the runtime, not what the runtime
does with it next.

### 9.2 Trust boundaries and data flow

```
 Person at the keyboard
   │ tct <command>    │ window or browser                 │ chat
   │ (actor cli)      │ (actor app)                       ▼
   │                  │ 127.0.0.1:<port>     ┌─────────────────────────┐
   │                  │ + view or app token  │ AI runtime (Claude Code,│ HTTPS [B5a]
   │                  │                      │ Desktop, VS Code,       │──▶ its own model
   │                  │                      │ opencode…): own model,  │    provider, outside
   │                  │                      │ maybe a shell tool      │    telcontar
   │                  │                      └────────────┬────────────┘
   │                  │                                   │ stdio MCP [B2]
   │                  │                      ┌────────────▼────────────┐
   │                  │                      │ tct mcp                 │
   │                  │                      │ (actor mcp:<client>)    │
   │                  │                      └────────────┬────────────┘
   │ IPC [B3]         │ HTTP [B4]                         │ IPC [B3]
   ▼                  ▼                                   ▼
┌──────────────────────────────────────────────────────────────────────────────┐
│ tct daemon: one per user and TCT_HOME; on demand; no service; no admin       │
│  core: confine · no-overwrite · plan → approve → apply → journal · undo      │
│        actor gates · egress at doc.text and doc.image · delimiter            │
│  web server: 127.0.0.1 only, random port, signed token per view or session   │
│  embedded runtime (optional) ── HTTPS [B5b] ──▶ the user's provider          │
│  tier-0 models (optional, in process) ◀── download, SHA-256 pinned [B5c]     │
└──────┬──────────────────────────────────────────┬────────────────────────────┘
       │ file I/O, confined to the base [B1]      │ local state
┌──────▼──────────────────────────┐  ┌────────────▼────────────────────────────┐
│ Base folder (may be synced)     │  │ TCT_HOME, per user: config.toml,        │
│ documents: untrusted input      │  │ kbs/ (state.db, graph, text cache),     │
│ .tct/: records, journal, notes, │  │ models/, daemon/ (lock, log),           │
│ policy, bin/ (the trash)        │  │ install/ (manifest, backups)            │
└─────────────────────────────────┘  └─────────────────────────────────────────┘

 tct install · setup · uninstall [B6] ──▶ runtime config files and skills,
                                          HKCU Explorer verbs, OS keyring
 machine policy [B7]: HKLM\Software\Policies\telcontar or an admin-owned
                      policy.toml ──▶ the effective config (floors, pins, allowlists)
```

The two main flows (analyse new documents, apply a reorganisation) are drawn step by step in the
[2.x architecture](v2/architecture.md). Seven boundaries matter:

1. **B1 — Documents are untrusted input.** Their text reaches a model only through `doc.text`, after
   the egress and sensitivity checks, inside the injection delimiter. A page image reaches it only
   through `doc.image`, after the same checks; an image cannot be wrapped. Extraction is bounded by size,
   time and compression ratio (`telcontar/core/extraction/text.py`). File changes stay inside the
   base (`confine`). The base folder may be synced to other machines, so its `.tct/` records are data
   too: a record synced in can claim any source (section 8). The approved policy's anchor and the
   calibration are kept per machine.
2. **B2 — The AI runtime is semi-trusted.** It is the user's chosen agent, but its model reads
   untrusted text and may be steered. The facade names its actor `mcp:<client>`, never a person, so
   the core refuses it every user-only command, and an approval or a trust-raising write needs a form
   the user answered or a view the user used (9.4 #6).
3. **B3 — Facades to the daemon (IPC).** JSON-RPC over a named pipe (Windows) or a Unix socket, with
   no network port. The OS restricts it to the same user (9.4 #10). The actor is the client name the
   caller sends at the handshake: same-user code can claim `cli` (out of scope).
4. **B4 — Browser to the local web server.** Loopback only, a random port, and a signed token on
   every call (9.4 #11). Another OS user can reach the port but holds no token.
5. **B5 — Data that leaves the machine.** (a) What telcontar hands to the AI runtime may go to that
   runtime's model provider, which telcontar does not choose; the egress policy decides at
   `doc.text` and `doc.image`. (b) The embedded runtime sends prompts and tool results to the provider the user
   configured, with a key from the OS keyring. (c) Tier-0 model downloads come in from the default
   source or the configured mirror and are checked against pinned hashes. (d) The look for a newer
   release asks GitHub for a public list and sends no user data.
6. **B6 — Installer and uninstaller.** They write outside the base: runtime config files and skill
   folders in the user profile, HKCU keys, keyring entries. Each change is listed first and recorded
   (9.4 #15).
7. **B7 — Machine policy.** An administrator's rules, read from HKLM (Windows) and an
   administrator-owned `policy.toml`. The user cannot relax them (9.4 #14).

### 9.3 Data processed and where it goes

| Data | Stored where | Can it leave the machine? | Control |
|---|---|---|---|
| The user's documents | The base folder. | Never as files. Their text leaves only through `doc.text` (below). | Moved only by an applied plan; never deleted or overwritten. |
| Extracted text, fragments, personal-data spans (`<hex>.pii.json`) | Text cache under `TCT_HOME/kbs/<id>/`. | Only through `doc.text`, after the egress checks. | Local, rebuildable. |
| Records: metadata, graph nodes and relations, knowledge units, bundles, placements, notes, `memory.md`, taxonomy, policy versions | `.tct/` in the base (travels with the folder). | Yes, to the AI runtime, through tools and resources (search hits, graph rows, glossary, registers, the README sheet). Many are text a model wrote from documents. | Withheld from a non-local actor only under local-only mode, and not everywhere (section 8). |
| Operational state: indexes, full-text search, jobs, the `egress` table | `state.db` under `TCT_HOME/kbs/<id>/`. | No. | Local, rebuildable from `.tct/`. |
| Undo journal and base history | `.tct/journal/`. | No (it travels with the folder). | Append-only; read by `tct undo` and `tct log`. |
| Trash | `.tct/bin/`. | No. | Removed only by the user: `tct purge`, or the app's button for old batches. |
| Provider keys (embedded runtime only) | OS keyring, service `telcontar.provider.<id>`, user `api_key`. | Only to the configured provider endpoint, as its credential. | No plaintext fallback; never returned, logged or put in an error. |
| User config | `TCT_HOME/config.toml`. | No. | `settings.save` is user-only; machine floors and pins apply at load. |
| Install manifest and runtime config backups | `TCT_HOME/install/manifest.json`, `TCT_HOME/install/backups/`. | No. | Read by `tct uninstall`. |
| Logs | `TCT_HOME/daemon/daemon.log` (rotated, 1 MB × 3), `daemon.err`. | Only if the user copies the error text into a report (`logs.report`). | Method, duration, error code and sizes, never parameters or results; the web server logs no request. Errors keep their lines of code, not the words that can come from a document (see "The log can be passed on" above). |
| Embedded dialogue history | `TCT_HOME/kbs/<id>/chats/`. | To the provider, as the chat's context (the last 10 turns). | Local, read by the user only; removed with the data folder. |
| Embedded dialogue events | Daemon memory only (20 chats). | No. | Lost when the daemon stops. |
| Tier-0 model weights | `TCT_HOME/models/`. | No (downloaded in). | Revision and SHA-256 pinned in a manifest shipped in the package (`telcontar/core/inference/manifest.py`). |
| Telemetry | None. | — | No telemetry, ever. |

**What may leave, and the checks** (`telcontar/core/safety/egress.py`, `telcontar/core/safety/pii.py`):

- **To the AI runtime, then to its own provider.** Document text only through `doc.text`. An actor
  in `LOCAL_ACTORS` (`in-process`, `cli`, `app`, `daemon`) gets the raw text. Any other actor goes
  through, in order: local-only mode (`[egress] mode` of the user or the base, the stricter wins; a
  runtime listed in `[egress] local_runtimes` is declared local, a trust decision), `allowlist_dirs`
  of the base, then the sensitivity policy when enabled. The text is masked, then wrapped in the
  delimiter. Each fragment gets one `egress` row (destination `runtime_llm`, `local_runtime` or
  `embedded_runtime`, decision, reason, characters), whatever the outcome.
- **Sensitivity** (MEC-16, Q-26; off by default, a machine policy may impose it): Microsoft Purview
  labels in Office files, e-mails, phone numbers and IBANs by pattern, persons from the tier-0
  sidecar; `allow`, `mask` or `block` per label and per class. A block is computed on each call
  (`egress_blocked`, with the reason).
- **Page images** (`doc.image`). Same `local_only`, `allowlist_dirs` and label checks. An image cannot be
  masked: when a rule masks or blocks, the local recognition reads the page first (ADR-45), and the call
  is refused if it finds such data or cannot check (`pii_unchecked`). The check reads text only: it does
  not see a face, a signature or handwriting.
- **To the embedded runtime's provider.** The same text and tool results, logged as
  `embedded_runtime`, plus one short request when the user runs `runtime.check` or the setup
  wizard's check.
- **Model downloads.** Requests to the default source or `models.mirror`; nothing of the user's is
  sent.

### 9.4 Controls

| # | Control | Requirement | Code | As built |
|---|---|---|---|---|
| 1 | Path confinement | Spec section 2, invariant 4 | `telcontar/core/safety/confinement.py` (`confine`), called again at apply in `telcontar/core/plans/apply.py` | Every path is resolved against the base root. Refused: `..`, an absolute path outside the base, a symlink or junction that escapes, any `.tct` component (except notes and the core's own trash moves), and on Windows drive-relative, UNC, device and alternate-stream paths. Paths that cross IPC must be absolute. |
| 2 | Never overwrite | Invariant 2 | `telcontar/core/safety/collisions.py`, `telcontar/core/plans/fsops.py` | Names collide after NFC and case folding, on every OS. On a collision: suffix, skip or fail. Moves use `renameat2(RENAME_NOREPLACE)` on Linux and `os.rename` on Windows; new files use `open(..., "xb")`. A move to another volume is refused. |
| 3 | Never delete | MEC-18, Q-10, ADR-10 | `tests/core/test_no_delete.py`, `telcontar/core/commands/trash.py`, `telcontar/core/repository/purge.py` | Quarantine is a marker; trash moves to `.tct/bin/`. An AST test bans deletion APIs and `shutil.move` outside `purge.py` and `install/uninstall.py`. `trash.purge` is user-only, has no MCP tool and is not on `APP_METHODS`; the app has `trash.empty_old` (user-only, batches over the base's age limit only, section 8). |
| 4 | Plan, approve, execute, undo | MEC-21, ARCH-03, ADR-11 | `telcontar/core/plans/`, `telcontar/core/commands/plan_apply.py` | Every file change is a typed operation in a plan. The preview checks collisions and confinement; each applied operation is journaled; `plan.undo` calls `require_user`. |
| 5 | Approval modes and the policy | MEC-21, Q-14, ADR-11, ADR-39, ADR-40 | `telcontar/core/approval.py` (`effective_mode`, `needs_approval`), `telcontar/core/policy.py`, `telcontar/core/conformance.py`, `telcontar/core/decided.py` | Modes `always`, `destructive_only`, `policy` (the default since Phase 37) and `never`, read from the user config. `kb.toml` can only tighten; no environment variable or tool argument is read; the machine policy can set a floor. A plan that conforms to a policy a person approved, or that only carries out the user's own decisions, applies with no person in every mode but `always`, journaled and undoable. |
| 6 | User-only commands and the trust rule | ARCH-03, ADR-36, ADR-40 | `telcontar/core/context.py` (`USER_ACTORS`, `require_user`, `require_user_or_form`, `person_or_chat`) | `cli`, `app` and `in-process` are a person. Undo, restore, purge, settings, profile, provider and key commands, `runtime.serve`, `runtime.chat`, `runtime.answer`, `runtime.chat_events` and `setup.apply` refuse every `mcp:*` actor (`approval_required`). An approval or a trust-raising write by `mcp:*` needs `via` `elicitation` (set by the facade after the user accepted a form) or `view` (set by `view.act` after the bridge token check); neither is in a tool schema. The embedded runtime declines every form; its dialogue's forms are answered only by the user-only `runtime.answer`. The exception is the chat relay of ADR-40, recorded as `chat`. |
| 7 | Injection delimiter | Invariant 5, DEP-03 | `telcontar/core/safety/delimiter.py`, `telcontar/core/safety/egress.py` | Served text is wrapped in the 1.x BEGIN and END markers, after masking. Forged markers (any case, spacing, full-width or zero-width characters) are neutralised first. Records keep raw text; a facade wraps at output. |
| 8 | Egress and sensitivity | DEP-03, MEC-16, Q-26 | `telcontar/core/safety/egress.py`, `telcontar/core/safety/pii.py` | See 9.3. |
| 9 | Secrets in the OS keyring only | DEP-05, Q-05, ADR-05 | `telcontar/core/safety/keystore.py`, `telcontar/agent/providers.py`, `telcontar/agent/model.py`, `telcontar/core/commands/setup.py` | One entry per provider; no plaintext fallback (`keyring_unavailable`); only `telcontar.agent`, `telcontar.cli` and the keystore import it (a test checks). The 1.x entry is read only. The key is never returned or logged, and the model client gets it passed explicitly. The setup wizard's key goes to its job as a one-shot reference in daemon memory, never in the job's stored parameters. A provider `base_url` must be https, or http to `localhost`, `127.0.0.1` or `::1` (`bad_base_url`). |
| 10 | IPC access control | DEP-02, ARCH-05 | `telcontar/daemon/transport.py`, `telcontar/daemon/_win32.py`, `telcontar/core/home.py` | POSIX: socket mode `0600` in a `0700` folder owned by the user; on Linux `SO_PEERCRED` is checked on both ends. Windows: a pipe with an owner-only DACL, `PIPE_REJECT_REMOTE_CLIENTS` and the first-instance flag; the client checks that the server process runs as the same user. No network port. |
| 11 | Loopback web server and tokens | DEP-02, APP-02 | `telcontar/web/server.py`, `telcontar/core/views.py` | Binds `127.0.0.1` only, on a random port that is kept from one start to the next. Every request needs the server's own `Host`; a write needs the page's own `Origin`. Tokens are HMAC-SHA-256 with a key made per daemon process (the `link` key is kept with the port in `daemon/links.json`, for the user only), each bound to one scope: `link` and `bridge` (one view and object, 12 hours), `boot` (60 seconds, spent once), `app` (bound to no base, 30 days from its last renewal). The app's window token (a `link` token of view `window`, 30 days) renews the `app` session. Before the page sends the window token, the server proves that it knows it (`/api/prove`). `/api/call` accepts only the commands of `APP_METHODS` (see [Daemon and CLI](v2/specs/daemon-cli.md#the-app-phase-37-al1); no purge, no direct approval). Responses carry a CSP (a page runs only its own inline scripts, by hash, and loads its images and fonts from `data:` only; any other response gets `default-src 'none'`), `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy: no-referrer` and `Cache-Control: no-store`. Bodies are JSON, at most 1 MiB. No cookie; no request is logged. |
| 12 | No elevation, no service | DEP-02 | `telcontar/daemon/spawn.py`, `packaging/windows/telcontar.wxs` (`Scope="perUser"`) | The daemon is a user process that a client starts. Nothing in `telcontar/` creates a service or a scheduled task. The MSI installs per user and declares no elevation. The Explorer verbs are under HKCU. |
| 13 | Supply chain | DEP-01, Q-17, ADR-20 | `uv.lock`, `.github/workflows/ci.yml` (job `audit`), `.github/pip-audit-exceptions.txt`, `.github/workflows/release.yml`, `.github/workflows/windows-build.yml` | Dependencies are locked. A pinned `pip-audit` checks the locked runtime closure on every CI run and fails on an advisory that the exceptions file does not name (each line: id, reason, review date). CycloneDX SBOMs: one for the source (both graph engines) and one per Windows architecture. Every wheel, sdist, zip, MSI, MCPB and SBOM has a `.sha256` and a build provenance attestation (`gh attestation verify <file> --repo reboulip/telcontar`). PyPI upload by Trusted Publishing (OIDC). Build tools are pinned (WiX 7.0.1; `@anthropic-ai/mcpb` 2.1.2 and `cyclonedx-bom` 9.0.2 by lockfile, `packaging/windows/mcpb-tools/package-lock.json` and `uv.lock`; the `relate-db` sdist hash is in `uv.lock`). The same CI job runs `npm audit` on the lockfiles of `views/` and of the packer, with no accepted advisory (`overrides` force fixed versions of the packer's `zod` and `tmp`). `release.yml` runs the same `pip-audit` as CI, and fails on an exception past its review date. |
| 14 | Machine policy | DEP-04, ADR-41 | `telcontar/core/machinepolicy.py` | Fixed sources: no environment variable, `TCT_HOME` or `platformdirs` path moves them. HKLM is trusted. The file is trusted only when SYSTEM or Administrators own it (Windows), or root owns it and no group or other user may write it (POSIX); another file is ignored and logged. A trusted source that is broken fails closed (`config_invalid`). Floors (approval, egress, sensitivity), pins (local runtimes, routing, model mirror) and allowlists (provider hosts, models, profiles, local inference). A refused value gives `policy_locked` (exit code 3) before any write. A running daemon reloads it live. `settings.get` shows `locked` and the source. |
| 15 | Announced install, complete uninstall | INT-01 to INT-06, spec section 9 ("Uninstall and system changes") | `telcontar/install/manage.py`, `telcontar/install/explorer.py`, `telcontar/install/setup.py`, `telcontar/install/uninstall.py` | Each change is listed before it is made and recorded in the manifest. `tct uninstall <target>` removes only what was recorded: an edited Explorer root stays, a root telcontar did not write is never touched. `tct uninstall --all` stops the daemon and removes the runtime entries and skills, the setup record, the Explorer verbs, the keyring entries and the fallback socket; it removes the data folder only when confirmed (default keep) and refuses when that folder is or holds the user's home, the 1.x folder or a `.tct`. It never touches HKLM, the machine policy, documents, `.tct/` folders or the trash. The MSI runs it with `--keep-data` at uninstall. |

### 9.5 Threat model

STRIDE letters: S spoofing, T tampering, R repudiation, I information disclosure, D denial of
service, E elevation of privilege. Controls refer to 9.4.

| # | Threat | Asset | Mitigation as built | Residual risk |
|---|---|---|---|---|
| T1 | Prompt injection through document content (T, E) | The base's files and records, the user's approvals, provider spend | #7. Text reaches a model only through `doc.text`. A model cannot delete, purge, undo, approve, change settings or providers (#3, #6). Every file change is a plan (#4). A model may lower trust, not raise it. Headless runs give each document only the tools of its journey. | Open in principle: a model has no hard trust boundary. Injected text can make the model write wrong metadata, graph content and proposals, relay a false "user's word" (recorded as `chat`, ADR-40), or state a high placement confidence so a filing conforms to the policy (journaled, undoable). A model with an HTTP tool could replay a view link it read (accepted risk, section 8). The marker text and the skills `tct-analyse-document` and `tct-dialogue` say what the delimiter means; the server instructions do not. |
| T2 | Malicious or compromised runtime or tool call (S, E) | Approvals, user-only actions, keys | #6. No MCP tool purges, undoes, changes settings, providers or keys, or approves. `via` never comes from a tool argument. Bridge tokens sit in the `_meta` of app-only tools. | Telcontar relies on the host to show a form to the user and to keep `_meta` away from the model (section 8). A runtime with a shell tool runs `tct` as `cli`, a person: `tct purge --yes` needs no terminal, while `tct plan approve` and `tct policy approve` do. `tct setup` prints deny rules a runtime can use against this but does not write them. `policy.revoke` has no person check (S10). |
| T3 | Another local user or process reaches the daemon (S, I) | The bases, the IPC, the web server | #10, #11 | Another OS user can reach the loopback port but holds no token. Same-user code is out of scope (it can connect to the IPC as `cli`). A boot URL seen within its 60 seconds (the browser's command line, a shared screen) opens a session. An `app` token in `sessionStorage` acts as the user for the commands of `APP_METHODS` ([Daemon and CLI](v2/specs/daemon-cli.md#the-app-phase-37-al1)): egress settings, provider and key, paid chat turns, answering forms (section 8). The window token beside it renews it and cannot be revoked; the page sends it only after a proof that a program which merely took the port cannot give (limits in section 8). On macOS the socket mode is the only check (no `SO_PEERCRED`). |
| T4 | Tampering with the policy file or the config (T) | Approval, egress and sensitivity settings | #14. `kb.toml` can only tighten the approval and egress modes. No environment variable or tool argument changes the approval mode. `settings.save` is user-only and checked against the machine policy. | Only the owner of the policy file is checked, not its DACL: an administrator-owned file that users may write is still trusted. A user-owned file is ignored with a log line, so an administrator should check the `machine_policy` note of `settings.get`. The user's `config.toml` and the policy anchor are same-user files (out of scope). Records synced in with a base can claim any source (section 8). |
| T5 | Supply-chain compromise (T) | The installed code | #13. Tier-0 weights pinned by revision and SHA-256. | Packages are unsigned (T6). ~~40 `filelock` advisories are accepted until 2027-03-01, with no per-advisory exposure analysis.~~ **[Remediated — 2026-12-27]** the lock now holds `filelock` 4.7. An attestation proves where a file was built, not that its dependencies are safe. |
| T6 | Unsigned binaries; SmartScreen warning (S) | The user's trust in the download | A `.sha256` and a provenance attestation per file. The release notes and the installation page explain the SmartScreen warning and how to verify a download. The per-user MSI needs no admin. | No Authenticode signature (ADR-20: SignPath Foundation refused for now; signing is in the backlog). Users learn to click past SmartScreen, and a tampered file that nobody verifies looks the same. |
| T7 | Key leakage in logs or jobs (I) | Provider keys | #9. The daemon log holds no parameters; the web server logs no request; the key is never in a job's parameters, an error or a result; the app page clears its key field once sent. | The key crosses loopback HTTP from the app page to the daemon, and a holder of an `app` token can set a key or change `base_url` (section 8). The `key_env` variable that the wizard reads is visible to same-user code. The `base_url` check looks at the scheme and host only: an https endpoint the user names receives the key. |
| T8 | Data egress to a model provider (I) | Document text and derived knowledge | 9.3, #8. Local-only mode, sensitivity, machine floors. Tier-0 stages send nothing. No telemetry. | Text served to a runtime goes to that runtime's provider, which telcontar does not choose. Search snippets, graph rows, the glossary, registers and the README sheet are not masked and not logged as egress, and search is a membership oracle (section 8). A `person` rule needs the tier-0 sidecar (`pii_unchecked`). PDF XMP labels are not read. Pattern detection can miss. |
| T9 | Installer changes beyond what the user docs say (T, R) | Runtime config files, registry, keyring | #12, #15 | The MSI custom actions, the Explorer submenu and Credential Manager from a custom action are not verified on a real Windows 11 (9.6). Empty folders that a runtime install created stay. |
| T10 | Loss or overwrite of the user's documents (T, D) | The user's documents | #1 to #4 | Where `renameat2` is missing (macOS, musl, some network or FUSE file systems), a move checks then renames, which leaves a short race window. The user's purge (`tct purge`, or the app's button for old batches) empties the trash for good. A runtime's own file or shell tools act outside telcontar. |

### 9.6 Residual risks and limits

- **Unsigned Windows packages.** The zip, the MSI and the MCPB carry no Authenticode signature
  (ADR-20). SmartScreen can warn at first launch; a download is verified only with its `.sha256` and
  its provenance attestation.
- **Windows checks that wait for gate G5 (a clean Windows 11 VM).** Verified so far only in CI dry
  runs, on runners where the user is an administrator: the MSI install, upgrade and uninstall
  (`msi_check.ps1`), the Explorer keys in the real registry under a disposable test key
  (`tests/install/test_explorer_windows.py`), and, in `ci-windows.yml`, the machine-policy registry
  reads under a disposable test key and the owner check with the real owners of the file and of its
  folder (`tests/core/test_machine_policy_windows.py`). Not verified at all: a
  standard user installing the MSI; the MSI's `StopDaemon` and `RemoveIntegrations` custom actions
  (`tct uninstall --all --keep-data`) for a standard user, stopping a daemon through the named pipe
  and Credential Manager from a custom action; the submenu in Windows 11 Explorer; Claude Desktop
  installing the MCPB. The check that
  `msiexec /x` leaves the runtime config byte-identical is written in `msi_check.ps1` but not yet
  run ([Integration and deployment](v2/specs/integration-deployment.md)).
- **`pii_unchecked`.** A sensitivity `person` rule of `mask` or `block` needs the spans that the
  tier-0 entity stage writes. With no sidecar, or with `allow.local_inference = false` in the
  machine policy, every `doc_text` to a non-local runtime is blocked (`egress_blocked`, reason
  `pii_unchecked`). It fails closed, so it blocks work rather than leaking.
- **The machine policy file's DACL is not walked** (`untrusted` in
  `telcontar/core/machinepolicy.py`, a marked shortcut). Only the owner of the file and of its
  folder is checked. An administrator must make sure standard users cannot write them. A file the
  checks reject is ignored, not fatal (shown in Settings), so a user who can plant files in a shared
  folder can only switch off a policy that was not out of their reach to begin with.
- ~~**40 accepted `filelock` advisories** (`.github/pip-audit-exceptions.txt`).~~ **[Remediated — 2026-12-27]**
  `huggingface-hub` now takes `filelock` 4.x: the lock holds 4.7 and the exceptions are gone.
- **A daemon started by a test reads the real machine policy.** The autouse fixture of
  `tests/conftest.py` replaces the policy file and the registry in the test process only; a daemon
  subprocess reads the real `/etc/telcontar/policy.toml` or HKLM. On a managed machine such tests can
  see the machine's floors. They never write the policy.
- **Same-user code is out of scope**, and with it a runtime that has a shell tool (T2, T3).
- **The accepted risks of section 8 stay:** view and app links act as the user; a plan that conforms
  to the approved policy, or that carries out the user's own decisions, applies with no person; a
  model can relay the user's word in the chat (ADR-40).

**Findings recorded in 2.x** (S1 to S9 are in section 9.7):

| ID | Severity | Finding | Remediation |
|---|---|---|---|
| **S10** | **Low** | `policy.revoke` has no person check (`telcontar/core/commands/policy.py`, `policy_revoke`): unlike `policy.approve`, it calls neither `require_user` nor `require_user_or_form`. The spec says it is open on purpose because it only lowers trust ([Safety and policy](v2/specs/safety-policy.md#policy-mec-21), "Revoke"), and no MCP tool or app method calls it today. But any caller that reaches the core command can end the policy the user approved, and a revoked policy stays revoked (validating a taxonomy does not put it back), so conforming plans silently wait for a person again. It fails safe, but it changes a user decision without the user. | ~~Call `ctx.require_user("policy revocation")` at the top of `policy_revoke`, with a test that an `mcp:*` actor gets `approval_required`, and update the spec's "Revoke" bullet.~~ **[Status — 2026-12-24, accepted]** The user keeps it open on purpose (Gate G5, D-03): revoking only lowers trust, and every plan then waits for a person. |

### 9.7 Findings S1 to S9

The findings of the first audit (severity as given then) and their state in 2.x.

| ID | Severity | Finding | State | Evidence |
|---|---|---|---|---|
| S1 | Critical | Tools changed files with no approval. | **Remediated.** No tool changes a file outside a plan, and undo is user-only. | `telcontar/core/commands/plan_apply.py:168`, `tests/core/test_no_delete.py` |
| S2 | Critical | Indirect prompt injection through document content. | **Mitigated**, not closed. A delimiter with forged markers neutralised in all wrapped text. The meaning is given by the marker text and the skills; `DELIMITER_NOTICE` is defined but the server instructions do not send it. | `telcontar/core/safety/delimiter.py:63-68`, `telcontar/core/safety/egress.py:185`, `telcontar/mcp/strings.py` |
| S3 | High | No path confinement; egress open by default. | **Remediated** (symlinks, junctions, `.tct`, Windows path syntax; checked again at apply). | `telcontar/core/safety/confinement.py:102`, `telcontar/core/plans/apply.py` |
| S4 | High | The approval screen can mislead the person who approves. | **Partially remediated**, not assessed again in 2.x: `tct plan preview` and the plan view show the changes, while the elicitation form shows only the kinds of operation, the counts and the reason, no path. | `telcontar/mcp/strings.py` (`APPROVAL_QUESTION`) |
| S5 | Medium | Untrusted documents parsed with no sandbox, size cap or timeout. | **Mitigated**: `too_large`, `suspicious_archive`, `timeout`. **[2026-12-22]** ~~The parsers run inside the daemon.~~ Every format but plain text is parsed in a separate reader process (ADR-42): a crash or a hang stops the reader, not the daemon. It is not a sandbox: the reader has the rights of the user and no memory limit. | `telcontar/core/extraction/text.py`, `telcontar/core/extraction/process.py` |
| S6 | Medium | Prompt injection through profile and memory text. | **Partially remediated**: no profile name reaches a path; profile and memory free text still reach the runtime as resources. | `telcontar/core/profiles/loader.py:234-242`, `telcontar/core/commands/profile.py:103`, `telcontar/mcp/server.py:1566-1583` |
| S7 | Medium | A real deletion with no approval. | **Remediated**: no `compress_quarantine`; the one deletion is the user's purge. | `telcontar/core/commands/trash.py:175`, `telcontar/core/views.py:126-134`, `tests/core/test_no_delete.py:16-17` |
| S8 | Low | Trust in the model endpoint and storage of its key. | **Partially remediated**: no `.env` read, keyring fail-closed, https-or-loopback `base_url`, provider-host allowlist. Still open: the runtime's own provider is outside telcontar, and the egress log misses search snippets, graph rows and resources (section 8). | `telcontar/core/safety/keystore.py`, `telcontar/agent/model.py:119`, `telcontar/agent/providers.py:39-47`, `telcontar/core/machinepolicy.py:251` |
| S9 | Medium | The local web server had no authentication for each request. | **Mitigated**; the cookie residual is closed. The new residual is that link and app tokens act as the user. | `telcontar/web/server.py:40`, `:69-70`, `:90-99`; `telcontar/core/views.py:24-26`, `:153` |

---

*Revisit this page whenever a tool is added to the MCP server, the approval flow changes, or a new
surface that the local network can reach is introduced.*
