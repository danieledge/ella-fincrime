# 0161. Code runs in a bubblewrap sandbox, on masked rows only

Status: proposed, 2026-12-07

## Context

Open exploration needs more than SQL: joins across handles, graph measures, clustering, date arithmetic.
A model that can write Python can do that, and also can write code that reads files, opens sockets or
loops forever. The code is written by a model that has read untrusted data.

## Decision

1. `run_code` runs Python in bubblewrap with all namespaces unshared, capabilities dropped, an empty root
   with the interpreter and libraries mounted read-only, a size-capped tmpfs scratch, a scrubbed
   environment and the process tied to its parent. Resource limits (CPU, address space, file size,
   process count) are set inside, an import allow-list and an audit hook are installed as a second layer,
   output is capped, and the parent kills the process group on the wall-clock limit.
2. The code receives masked rows only, taken from handles the run created. It has no source access and no
   raw values to leak. A result that creates a handle creates an exploratory one.
3. Output is masked and scanned like any tool result.
4. Without bubblewrap the sandbox refuses to start and the tool is not offered. A plain subprocess
   fallback exists for development and must be asked for by name.

## Consequences

- The isolation is namespaces and limits. There is no seccomp filter and no cgroup memory limit, and the
  code shares the host kernel. The docs say so. A deployment that needs more can implement `CodeRunner`
  over a container or a microVM; the interface is one method and the toolbox does not change.
- The import allow-list is not the boundary and can be walked around through a library, as a test shows.
  The tests judge escapes by effect (files, connections, secrets, leftover processes), which is the
  property that matters.
- pandas, numpy and networkx are installed as an optional extra (`analysis`). bubblewrap is a host tool.
