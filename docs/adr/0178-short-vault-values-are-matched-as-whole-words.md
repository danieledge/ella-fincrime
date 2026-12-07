# 0178. Short vault values are matched as whole words

Status: proposed, 2026-12-07

## Context

The outbound scan compared every registered value of three characters or more as a substring, and the
scrub replaced values of any length the same way. On a source nobody has modelled, the explorer
registers whatever it tokenises, including short codes and single digits. In recorded runs with a real
model this blocked requests and rewrote ordinary text: a registered "0" turned "30 customers" into
"3VAL_32 customers", and the initials form of a name matched a quoted one-letter key and the letter
after the closing bracket in a line of code.

## Decision

- Plain substring matching stays the rule. It applies to every value of four or more characters that
  holds a digit or punctuation, and to every value of eight or more characters.
- The one relaxation is for values of one to three characters and for purely alphabetic values of fewer
  than eight. These match where they stand on their own, not glued to a letter or digit on either side.
  A decimal point or a comma beside a number does not exempt it: "104.5" contains 104.
- The scrub uses the same rule, so the scan and the scrub agree. Values of one or two digits are not
  scrubbed; the scan never covered them.
- Bare initials are matched across any separator. The exception is a quoted one-letter key closed by a
  bracket, as in `row['t'])`, which is code and not a pair of initials.

## Consequences

The scan fails closed on a registered identifier written anywhere. It no longer finds a short
alphabetic value buried inside a longer word. Text that trips the scan on a legitimate run should be
reworded or restructured before it is sent; the scan is not to be relaxed further to let it through.
