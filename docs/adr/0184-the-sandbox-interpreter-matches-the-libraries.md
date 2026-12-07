# 0184. The sandbox interpreter matches the version of the analysis libraries

Date: 2026-12-07. Status: accepted.

## Context

The sandbox started `/usr/bin/python3` and gave it the analysis libraries of the running project. On a
host whose system Python is a newer version, the compiled parts of numpy do not load. The preload failed
without saying so, user code imported numpy a second time under the audit guard, and the guard refused
the environment variable numpy sets on import. The error named the guard, not the cause.

## Decision

Use the system Python only when it has the same major and minor version as the project. Otherwise use
the base interpreter of the running process. If that interpreter is outside `/usr`, bind its binary, its
standard library and its `libpython` read-only, and nothing else from where it is installed.

A library that fails to preload is marked unimportable. It is never imported under the guards.

The guard itself and the list of refused events are unchanged.

## Consequences

On such a host the child can read the standard library of one more interpreter. It holds no host data.
