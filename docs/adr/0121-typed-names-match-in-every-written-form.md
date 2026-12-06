# 0121. Names the user typed are matched in every written form, in both the scrub and the scan

Status: accepted, 2026-12-06

## Context

A name typed into a question or into teach text becomes a registered value: the strict scrub
finds the capitalised pair, mints a token, and from then on the vault knows it. The vault the
case graphs use (`CaseVault`) already matched known values on folded words. The vaults the ask
path actually runs on did not. `PersistentTokenVault` (ask) and `TokenVault` (triage) replaced a
registered value as an exact, case-sensitive substring, and their `assert_clean` looked for the
same exact substring. So once "Jane Smith" was registered, "jane smith", "JANE SMITH", "Jane
Smith's" (that one matched), "jane-smith", "Jané Smith" and "smith" all went to the model.

A second hole was ordering. `scrub` walked the payload in key order and registered names as it
met them, so a lowercase copy in `history` that came before the capitalised name in `question`
was read first and passed. The detectors also stopped at accented letters: "Zoë-Marie O'Brien"
was found as "Marie O'Brien", the tail was registered, and "zoe" stayed in clear.

Measured on 149 registered names with 13 written forms each (`python -m ella_vault.typed_eval`),
the stand-in vaults caught 2 of the 13 forms (as registered, and the possessive) and the other
11 passed. Of 154 cases in `tests/test_typed_name_variants.py`, 56 failed on the old code.

## Decision

1. All three vaults match registered values through one `KnownMatcher`, which compares folded
   words: case, accents, zero-width characters, spacing and punctuation are ignored. The two
   stand-ins hold a matcher next to their exact map and fill it on every `token` call and on
   load. The exact-substring check stays as well, so nothing that was caught before is lost.
2. A name is matched in the forms a person writes it. For a person (kind `PERSON` or `NAME`,
   no digits, no company suffix) that is the full name, the other order, first and last with the
   middle names dropped, the first name alone, the last name alone, first initial and surname
   in either order, and the two initials. A hyphen or apostrophe inside a name is read both ways
   ("O'Brien" is `o brien` and `obrien`; "Zoë-Marie" is `zoe marie` and `zoemarie`), because
   people type both and the text side always splits.
3. A single word taken out of a longer name is matched only where the text capitalises it when
   the word is also an ordinary word (`names.DUAL_USE`: mark, will, grant, rose, page, ...).
   Lowercase "mark the alert" is left alone; "Mark" is replaced. This is a trade made for the
   question text; a name registered as exactly that word is matched in any case.
4. `register_typed` runs at the start of every `scrub`. It registers the names and identifiers
   in everything the person typed anywhere in the payload (`question`, `utterance`, `message`,
   `teach_text`) before any string is replaced, so order in the payload no longer matters.
   Notes and comments are not primed: they go through the free-text gate, and the strict name
   heuristic over longer prose would register organisations and places as people.
5. The detectors treat accented Latin letters as letters, so a name with them is one span.
6. The outbound check uses the same normalisation, because it uses the same matcher. It fails
   closed: if the matcher raises, `OutboundScanner` records a `SCAN_ERROR` finding and the
   request is blocked, and the stand-ins' `assert_clean` raises `LeakBlocked`.

## Measured

On the same 149 names, one seed, synthetic. The names come from the detector name pools, so
this is a regression signal and not a claim about real people. Caught means the name part is
gone from what the model would see.

| form | stand-ins before | now |
|---|---|---|
| as registered, possessive | 100% | 100% |
| lowercase, upper case, extra spaces, hyphen for space, accent added, possessive in lowercase, surname first, last name only, first name only, initial and surname, inside quotes | 0% | 100% |

Over-redaction, which is what this costs:

- 400 clean sentences about payments, with 149 names registered: 0 changed.
- 400 documents of corpus prose with every labelled personal span taken out (organisations and
  places left in): 0 documents matched a registered name, two seeds, 149 and 400 names.
- Ten sentences that use words that are also given names, with all ten registered as the first
  name of someone: 4 changed. The four are sentences that start with the word ("Grant access",
  "Page two", "Chase the", "Young customers"), where the capital letter is only the start of
  the sentence. This is the known cost of rule 3.
- The strict question scrub also tokenises any two capitalised words that are not on the allow
  list (docs/adr/0033). That is unchanged by this decision, and on the corpus prose it changes
  157 of 400 documents. It applies to the question and teach text only.

The free-text detector table in the vault README was rerun before and after the accent change
(800 documents, same seed): one more name span is found in the dev split (960 against 959 of
1,475 for the strict pattern pipeline) and the base-install row is the same, 0.799. The table
stands.

## Consequences

- A name that nobody capitalised and nobody registered is still not found: "show payments for
  jane smith" as the first mention of an unknown person has no signal for the scrub, and the
  free-text pipeline (NER) is the only thing that can see it. This decision removes the leak of
  names the vault knows, not the leak of names it has never seen.
- Short surnames (under four letters) are matched only as part of the full name or with an
  initial, because a three-letter word on its own is too often something else. "Li" alone
  passes.
- The matcher holds about eight variants per two-word name. Registering 1,000 names takes
  0.06 seconds and a scrub of a sentence about 0.06 ms on this machine; a very large case would
  want an automaton, as `known.py` says.
- Replacing a partial form leaves the rest of the original text, so "Smith's" becomes
  "PERSON_12's". That is intended and readable.
