# 0178. Short vault values are matched as whole words and numbers

Status: proposed, 2026-12-07

## Context

The outbound scan compared every registered value of three characters or more as a substring, and the
scrub replaced values of any length the same way. On a source nobody has modelled, the explorer
registers whatever it tokenises, including short codes and single digits. In recorded runs with a real
model this blocked requests and rewrote ordinary text: a registered "0" turned "30 customers" into
"3VAL_32 customers", and the initials form of a name matched two letters either side of a bracket in a
line of code.

## Decision

- A registered value of eight characters or more is matched anywhere, as before.
- A shorter value is matched where it stands on its own: not glued to a letter or digit on either side,
  and for a number not as the whole or fraction part of a decimal. A comma is not read as a thousands
  separator, because a list of values looks the same.
- The scrub uses the same rule, so the scan and the scrub agree. Values of one or two digits are not
  scrubbed; the scan never covered them.
- Bare initials ("J. S.") match only when spaces, full stops or hyphens sit between the two letters.

## Consequences

The scan still fails closed on a registered value written out, in any of the forms the matcher knows. It
no longer finds a short value buried inside a longer word or number, which is a different word or number.
A count that happens to equal a registered three digit identifier is still blocked.
