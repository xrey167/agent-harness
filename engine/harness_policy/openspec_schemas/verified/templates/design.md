# Design

## Context

<!-- Current state and constraints that shape the approach. See proposal.md for motivation - don't restate it -->

## Goals / Non-Goals

**Goals:**
<!-- What this design aims to achieve -->

**Non-Goals:**
<!-- What is explicitly out of scope -->

## Decisions

<!-- Key design decisions with rationale and alternatives considered -->

## Risks / Trade-offs

<!-- Known risks and trade-offs -->

#if diagrams
## Diagrams

### Code map

```mermaid
flowchart TB
  %% modules, files and services touched, and their dependencies
  a[module] --> b[module]
```

### Data flow

```mermaid
flowchart LR
  %% sources → transformations → sinks, contract types on the edges
  src[(source)] -->|type| sink[sink]
```

### Process flow

```mermaid
sequenceDiagram
  %% run-time steps between user, surfaces, services and agents
  actor User
  User->>Service: request
```

#endif
## Test strategy

<!-- Per requirement: level (unit, integration, e2e, live), test file, gates ({{gate}}); checks against the real system marked with one of: {{live_markers}} -->
