// The sentences the engine sends in English, and the string that says each in the user's language.
// A sentence no pattern knows is shown as the engine wrote it.
// shortcut: patterns on English text, give these sentences codes if the engine gains more of them
// The first pattern that fits wins: the widest ones are last.
const PHRASES = {
  plan_place: /^Place documents in the taxonomy, version (?<version>\d+)$/,
  plan_rename: /^Rename documents by the naming convention$/,
  plan_capitalise: /^Capitalisation: archive (?<archived>\d+), trash (?<trashed>\d+)$/,
  plan_export: /^Export registers into (?<folder>.+)$/,
  plan_quarantine: /^Move the 1\.x _quarantine\/ files into the trash$/,
  policy_default: /^The default policy, put in force when taxonomy v(?<version>\d+) was validated\.$/,
  language: /^set language = (?<lang>\w+) in (?<file>.+)$/,
  entry: /^(?<runtime>[^:]+): write the \S+ server entry in (?<file>.+)$/,
  skill_new: /^(?<runtime>[^:]+): copy the skill to (?<file>.+)$/,
  skill_update: /^(?<runtime>[^:]+): update the skill (?<file>.+)$/,
  alone_differs: /^(?<runtime>[^:]+): (?<file>.+) exists and differs: left alone$/,
  alone_unread: /^(?<runtime>[^:]+): (?<file>.+) could not be read as UTF-8 text: left alone$/,
  explorer: /^add the Telcontar menu to the right-click of folders \((?<key>.+)\)$/,
  provider_write: /^write \[providers\.(?<id>.+)\] in (?<file>.+)$/,
  provider_use: /^use provider (?<id>.+) for the embedded runtime$/,
  provider_key: /^store the key of provider (?<id>.+) in the OS keyring$/,
  key_1x: /^copy the telcontar 1\.x key to provider (?<id>.+) in the OS keyring$/,
  provider_no_key: /^no key given for (?<id>.+): a key stored before stays in use$/,
  provider_answers: /^provider (?<id>[^:]+): (?!PROBLEM)(?<model>.+) answers$/,
  provider_problem: /^provider (?<id>[^:]+): PROBLEM (?:\w+: )?(?<problem>.+)$/,
  download: /^download (?<size>[\d.]+) MB of (?<model>\S+) from (?<source>.+) to (?<folder>.+)$/,
  base: /^create a base in (?<folder>.+) \(its state goes in (?<state>.+)\), scan it$/,
  base_1x: /^migrate the telcontar 1\.x base in (?<folder>.+) to version 2, scan it$/,
  found: /^found, not connected: (?<names>.+)$/,
  deny: /^(?<runtime>[^:]+): telcontar never deletes, but a shell can\. To block it, add deny rules \((?<key>.+) in (?<file>\S+)\): (?<rules>.+)$/,
  machine: /^this machine: (?<arch>\S+), (?<ram>\d+) MB RAM, AVX2 \w+, (?<free>\d+) MB free$/,
  model:
    /^(?<model>[^:]+): [^;]+; (?<size>[\d.]+) MB; (?<speed>[\d.]+) documents\/s at 1,000 tokens on a 2 vCPU host; quality: (?<quality>.+); licence (?<licence>[^;]+); (?<origin>[^;]+)$/,
  model_ocr:
    /^(?<model>[^:]+): [^;]+; (?<size>[\d.]+) MB; (?<speed>[\d.]+) pages\/s on a 2 vCPU host; quality: (?<quality>.+); licence (?<licence>[^;]+); (?<origin>[^;]+)$/,
  model_short: /^(?<model>[^:]+): this machine is short for it \(needs (?<ram>\d+) MB RAM, AVX2\)$/,
  model_intact: /^(?<model>[^:]+): intact$/,
  local_missing: /^the local extra is not installed \(missing: (?<names>.+)\): reinstall with (?<command>.+)$/,
  discovery_price:
    /^a first discovery reads about (?<read>\d+) of its (?<documents>\d+) documents: about (?<tokens>\d+) tokens, about (?<price>[\d.]+) USD at your price$/,
  discovery: /^a first discovery reads about (?<read>\d+) of its (?<documents>\d+) documents: about (?<tokens>\d+) tokens$/,
  quality_entities:
    /^entity micro-F1 (?<fr>[\d.]+) \(French\), (?<en>[\d.]+ to [\d.]+) \(English\), (?<de>[\d.]+) \(German\) on synthetic corpora \(POC-3\)$/,
  quality_ocr:
    /^wrong characters: (?<clean>[\d.]+) % on clean pages, (?<poor>[\d.]+) % on poor ones \(French, English, German\) on synthetic scans \(ADR-45\)$/,
  quality_types:
    /^document type macro-F1 (?<de>[\d.]+) \(German labels\), (?<en>[\d.]+ and [\d.]+) \(English labels\) on synthetic corpora \(POC-3\): weak on types that differ by function$/,
  range: /^(?<low>[\d.]+) to (?<high>[\d.]+)$/,
  pair: /^(?<one>[\d.]+) and (?<other>[\d.]+)$/,
  entry_there: /^(?<runtime>[^:]+): the telcontar entry is in place$/,
  no_folder: /^(?<folder>.+) is not (?:a|an existing) folder$/,
  no_full_path: /^(?<folder>.+) is not a full path$/,
  no_profile: /^unknown profile '?(?<name>.+?)'?$/,
  base_open: /^this base is open$/,
  url_none: /^(?:provider [^:]+: )?no base_url is set$/,
  url_unsafe: /^(?:provider [^:]+: )?the base_url must be https \(http only to this machine\)$/,
  provider_id: /^not a provider id: '?(?<id>.+?)'?$/,
  taxonomy_newer: /^the taxonomy was written since you read it$/,
  taxonomy_old: /^version (?<version>\d+) is not the latest one$/,
  plan_changed: /^plan \S+ changed since it was shown$/,
  plan_has_errors: /^plan \S+ has errors: it cannot be approved$/,
  not_undoable: /^plan \S+ is \w+: only an applied plan can be undone$/,
  provider_bad_key: /^provider (?<id>\S+) did not answer: ModelAuthenticationError$/,
  provider_bad_model: /^provider (?<id>\S+) did not answer: ModelNotFoundError$/,
  provider_unreached: /^provider (?<id>\S+) did not answer: ModelConnectionError$/,
  provider_refused: /^provider (?<id>\S+) did not answer: \w+$/,
  provider_none: /^no provider is set for the embedded runtime$/,
  provider_unknown: /^there is no \[providers\.(?<id>.+)\] entry$/,
  provider_modelless: /^provider (?<id>\S+) names no model$/,
  provider_keyless: /^no key is stored for provider (?<id>.+)$/,
  key_empty: /^the key is empty$/,
  gone: /^(?:there is no bundle|no concept has the id|no contradiction has the id) .+$/,
  doc_gone: /^no document has the id or the path .+$/,
  scan_left: /^(?<file>.+) is a scan: (?<count>\d+) pages are still to be read$/,
  file_gone: /^(?<file>.+) is missing from the folder$/,
  file_no_text: /^(?<file>.+) has no text: it changed since the last scan, or it cannot be read$/,
  file_changed: /^(?<file>.+) changed since the last scan$/,
  file_taken: /^(?<file>.+) is (?:taken|a file)$/,
  file_nowhere: /^nothing is at (?<file>.+)$/,
  doc_changed: /^this cursor does not belong to this document, or the document changed$/,
  question_over: /^no question \S+ waits for an answer$/,
  winner_needed: /^outcome `winner` needs `winner` to be one of the two units$/,
  not_a_move: /^operation (?<line>\d+) is not a move: remove it$/,
  not_a_name: /^'?(?<name>.+?)'? is not a bare name$/,
  not_saved: /^(?<count>\d+) (?:problem\(s\) found; nothing was written|operation\(s\) are not valid; none was added)$/,
  newer:
    /^(?:plan \S+ was written by a newer telcontar|the index of this base \(state\.db\) has schema \d+; this telcontar knows \d+)$/,
  taxonomy_draft: /^taxonomy v(?<version>\d+) is a draft$/,
  policy_decided: /^policy v\d+ is \w+$/,
  policy_changed: /^the policy changed since it was shown$/,
  profile_changed: /^the profile file changed since it was shown$/,
  profile_none: /^the base has no local profile \(.+\)$/,
  profile_required: /^'?\w+'? is required$/,
  profile_parent: /^cannot extend '?(?<name>.+?)'? here$/,
  profile_no_type: /^a profile needs at least one type$/,
  profile_order: /^(?:Value error, )?dispositions are reference >= useful >= contextual$/,
  profile_share: /^(?:Value error, )?a threshold is between 0 and 1$/,
  profile_twice: /^(?:Value error, )?document type ids must be unique$/,
  policy_forbids: /^the machine policy does not allow the (?:provider host|model) '?(?<name>.+?)'?$/,
  policy_profile: /^profile '?(?<name>.+?)'? is not allowed by the machine policy$/,
  policy_no_local: /^the machine policy does not allow local inference$/,
  policy_invalid: /^the machine policy in .+ is invalid: .+$/,
  trash_no_list: /^trash batch \S+ has no manifest to restore from$/,
  base_refused: /^refusing to create a base in [^:]+: (?<folder>.+)$/,
  base_file: /^(?<file>\S+) is not a valid base file: .+$/,
  ignore_file: /^\.tctignore could not be read \(.+\)$/,
  config_value: /^config\.toml is invalid: (?<key>[^:]+): .+$/,
  index_damaged: /^the index of this base (?:\(state\.db\) is damaged|could not be opened)$/,
  index_failed: /^the index of this base (?:\(state\.db\) failed|is damaged and could not be set aside): .+$/,
  updating: /^the daemon is draining for an upgrade$/,
  too_large: /^the result is larger than 16 MiB$/,
  path_absolute: /^`path` must be absolute, got '?(?<folder>.+?)'?$/,
  egress_allowed: /^egress mode: allowed$/,
  egress_local: /^egress mode: local_only$/,
  provider_config: /^provider (?<id>[^: ]+): .+$/,
  model_damaged: /^(?<model>[^: ]+): PROBLEM .+$/,
};

export const known = (text) => Object.values(PHRASES).some((pattern) => pattern.test(text || ""));

export function said(t, text) {
  for (const [key, pattern] of Object.entries(PHRASES)) {
    const found = pattern.exec(text || "");
    if (!found) continue;
    const values = Object.entries(found.groups || {}).map(([name, value]) => [name, said(t, value)]);
    return t(`said.${key}`, Object.fromEntries(values));
  }
  return text;
}
