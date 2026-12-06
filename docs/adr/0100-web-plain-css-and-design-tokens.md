# 0100. Plain CSS with design tokens instead of Tailwind

Status: accepted, 2026-12-06

## Context

docs/ui-ux.md section 3 names Tailwind v4 with shadcn-style copied components. The "working paper"
look is a small, strict set of tokens: a paper colour, an ink, one teal, hairlines, 2px corners,
no shadows. Dark and high-contrast themes swap the same tokens.

## Decision

The web app uses plain CSS with custom properties, in `web/packages/ui/src/styles/`. Behaviour and
accessibility come from React Aria Components, as the doc says. There is no utility-class layer.

## Consequences

- Themes are one attribute on the root element and a block of variables each.
- Fewer build-time dependencies and nothing to keep in step with Tailwind releases.
- Contributors who expect Tailwind will not find it. If the component set grows a lot, this can
  be revisited without touching behaviour, since components only use class names.
