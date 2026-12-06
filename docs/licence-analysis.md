# Licence Analysis and Dependency Licence Audit

Status: draft for product-owner and legal review. Research date: 2026-12-06.

> **This document is not legal advice.** Every recommendation here, and in particular the draft licence wording in
> section 6, must be reviewed by qualified counsel (software licensing, and UK/EU/US competition and consumer law as
> relevant) before anything is published. Points that particularly need professional review are marked
> **[needs professional review]**. Anything that could not be verified from a primary source is marked `[UNVERIFIED]`.

How licence facts were verified: licence texts were read from their canonical sources (linked inline). Dependency
licences were read on 2026-12-06 from each project's GitHub licence file (via the GitHub API) and, for Python
packages, from PyPI metadata. Where the licence file is a composite ("open core"), the file itself was read.

## Contents

1. [Summary and recommendation](#1-summary-and-recommendation)
2. [The intent, restated as testable requirements](#2-the-intent-restated-as-testable-requirements)
3. [What "sell" should mean](#3-what-sell-should-mean)
4. [Candidate licences compared](#4-candidate-licences-compared)
5. [Honest labelling: this is not open source](#5-honest-labelling-this-is-not-open-source)
6. [Recommended licence and draft wording](#6-recommended-licence-and-draft-wording)
7. [Fallback option](#7-fallback-option)
8. [Contributions, inbound rights and trademark](#8-contributions-inbound-rights-and-trademark)
9. [What is licensed how: core, SDK, content, docs](#9-what-is-licensed-how-core-sdk-content-docs)
10. [Dependency licence audit](#10-dependency-licence-audit)
11. [Local model weights](#11-local-model-weights)
12. [Data licences (watchlists, basemaps, synthetic data)](#12-data-licences-watchlists-basemaps-synthetic-data)
13. [Licence compliance controls in the build](#13-licence-compliance-controls-in-the-build)
14. [Challenge to baseline decision](#14-challenge-to-baseline-decision)
15. [Decisions needed from the product owner](#15-decisions-needed-from-the-product-owner)
16. [Sources](#16-sources)

---

## 1. Summary and recommendation

**The intent** is: any organisation may use and modify the software for anything, including internal commercial
use; nobody has to publish modifications; nobody may sell it or offer it as a paid product or paid hosted service.

**Findings (facts, cited in the sections below):**

- No licence approved by the Open Source Initiative can express "nobody may sell it". A restriction on selling
  conflicts with the Open Source Definition's requirement that a licence "shall not restrict any party from selling
  or giving away the software" ([OSD, criterion 1](https://opensource.org/osd)). The project is therefore
  **source-available**, not open source, and must say so.
- No widely used off-the-shelf source-available licence matches the intent exactly. Each misses in a specific way:
  Elastic License 2.0 blocks only hosted/managed services and leaves resale open; FSL, Fair Core and BSL convert to
  a permissive or GPL-compatible licence after two to four years, after which anyone may sell; PolyForm Internal Use
  forbids all distribution; PolyForm Noncommercial and Prosperity forbid internal commercial use; the Commons Clause
  names paid consulting and support as "selling"; the n8n Sustainable Use License comes closest but confines use to
  "internal business purposes" and distribution to "free of charge for non-commercial purposes".

**Recommendation (judgement):**

1. **Adopt a short, purpose-written "no-sale" licence** built on the plain-language structure of the Elastic
   License 2.0 and Sustainable Use License family: a broad grant (use, copy, modify, distribute, make available),
   one substantive limitation ("you may not Sell the software"), a precise definition of "Sell", and an explicit
   safe harbour for professional services. Draft wording is in section 6. Working title: *ELLA No-Sale License
   1.0* (SPDX expression `LicenseRef-ELLA-NoSale-1.0`).
2. **Fallback: Apache-2.0 with the Commons Clause, plus a published written "Professional Services Permission"**
   (section 7). This is better known to bank legal teams and licence scanners, at the price of clumsier wording.
3. **License the connector SDK, protocol definitions and manifest schemas under Apache-2.0**, so that vendors and
   firms can write (and, if they wish, sell) connectors without touching the no-sale terms (section 9).
4. **Use a contributor licence agreement (licence grant, not assignment) plus DCO sign-off** (section 8). A
   commercially restricted licence needs clean inbound rights, otherwise the steward itself cannot grant exceptions
   or ever relicense.
5. **Describe the project as "source-available, free to use, not for resale"**. Do not call it "open source" and do
   not call it "Fair Source" (it does not meet that definition either, see section 5).

This model has costs. Some corporate open-source policies approve only OSI or SPDX-listed
licences; a custom licence will need a one-off legal review at each adopting firm; the project cannot join a
foundation that requires OSI licences; and some contributors will stay away. The dependency audit (section 10)
found the baseline stack is compatible with this model, with five items needing attention: `psycopg` (LGPL, a
transitive dependency of the LangGraph Postgres checkpointer), `langgraph-api` (Elastic License 2.0, must not be
used), Kuzu (archived), MinIO (AGPL and archived), and OpenSanctions data (non-commercial data licence).

---

## 2. The intent, restated as testable requirements

| # | Requirement | Test |
|---|---|---|
| R1 | Anyone may use the software for any purpose, including internal commercial use | A bank may run it in production to support its investigators, at no charge, with no registration |
| R2 | Anyone may modify it | A firm may change prompts, indicator packs, code and UI |
| R3 | No obligation to publish or share modifications | No copyleft, no network-use disclosure, no "contribute back" duty |
| R4 | Nobody may sell the software | No resale of copies or licences |
| R5 | Nobody may offer it as a paid product | No embedding it as the substance of something that is sold |
| R6 | Nobody may offer it as a paid hosted service | No SaaS or managed hosting for a fee |
| R7 (implied) | Free redistribution is allowed | A firm may pass a copy, modified or not, to another firm at no charge |
| R8 (implied, judgement) | The restriction is permanent | It does not lapse after a number of years |

R8 is our reading of "nobody may sell it". It is the requirement that rules out the whole
delayed-open-source family (FSL, Fair Core, BSL). If the product owner would accept that each release becomes
permissively licensed after some years, the analysis changes materially: see decision D2 in section 15.

---

## 3. What "sell" should mean

"Sell" is the only word in the licence that matters commercially, and vague definitions are where existing licences
have run into trouble. The Commons Clause, for instance, defines "Sell" to include "fees for hosting or
consulting/support services related to the Software" where the product or service's value "derives, entirely or
substantially, from the functionality of the Software" ([Commons Clause text](https://commonsclause.com/)), and
then its own FAQ says consulting remains permitted. That gap between text and FAQ is the problem to avoid.

**Recommended position (judgement; needs professional review):**

| Activity | Position | Reasoning |
|---|---|---|
| Resale: charging for a copy of, or a licence to, the software (modified or not) | **Prohibited** | Core of the intent (R4) |
| Paid SaaS or hosting: running it on infrastructure the provider controls and charging others for access | **Prohibited** | Core of the intent (R6). Applies to multi-tenant and to dedicated single-tenant hosting alike |
| Bundling in a paid product: shipping it inside, or as a required component of, a product, appliance or subscription that is charged for | **Prohibited** where the software supplies a substantial part of the value | Core of the intent (R5). Without this, a reseller simply wraps it |
| "Free" offering paid for indirectly: bundled with a paid tier, paid for by data, advertising or a mandatory paid add-on | **Prohibited** | Otherwise the fee is simply moved. Hence "fee or other consideration, direct or indirect" |
| Paid consulting, implementation, integration, customisation, training, validation and support | **Allowed** | Banks will need integrators and model validators. The fee is for labour; the customer receives the software free under this licence. Recommended explicitly because the Commons Clause's ambiguity here is its best-known defect |
| Managed operation for one customer **inside that customer's environment** (customer's data centre, or cloud accounts the customer owns or controls) | **Allowed**, as professional services | The customer is the licensee and holds the copy; the provider sells labour. This is how banks actually outsource operations |
| Managed operation on the **provider's** infrastructure for a fee | **Prohibited** | This is hosting. The bright line is who controls the environment, which is easy to evidence |
| Intra-group use, including shared-service centres and internal cost recharges between affiliates | **Allowed** | A group is one licensee ("your company" includes entities under common control). An internal recharge is not a sale |
| Free hosting with no consideration of any kind (for example a university or an industry body running a demo) | **Allowed** | The intent is "may not sell", not "may not share" |
| Selling independently developed connectors, indicator packs, dashboards, model-validation reports or training material | **Allowed** | These are separate works. Section 9 puts the SDK under Apache-2.0 to remove doubt |
| Cost-recovery by a shared industry utility or consortium charging members | **Prohibited by default**; the steward may grant a written exception | It is hosting for a fee. A written exception route keeps the door open, and is one reason the steward needs clean inbound rights (section 8) |
| Transfer of a copy as part of a merger, acquisition or outsourcing transfer | **Allowed** | Not a sale of the software |
| Cloud marketplace listing with a software fee | **Prohibited**; a listing where the only charge is the cloud provider's own infrastructure fee is a grey area | Recommend the steward publishes any official images itself and prohibits third-party paid listings |

Two choices in this table need explaining:

- **The test is "who is paid for what", not "who competes with whom".** Non-compete licences (PolyForm Shield and
  Perimeter, FSL) define the prohibited act relative to the licensor's products. This project's steward does not
  sell anything, so a non-compete test is awkward, and Perimeter even treats a competing product "provided free of
  charge" as prohibited ([PolyForm Perimeter 1.0.1](https://polyformproject.org/licenses/perimeter/1.0.1)), which is
  stricter than the intent.
- **The environment-control line for managed services.** It is objective, auditable, and matches the security
  model in the rest of the plan (data never leaves the firm's perimeter unless the firm chooses).

---

## 4. Candidate licences compared

### 4.1 Scorecard

Legend: Y = meets, N = fails, P = partly or ambiguous.

| Licence | R1 internal commercial use | R2 modify | R3 no publish duty | R4 no resale | R5 no paid product | R6 no paid hosting | R7 free redistribution | R8 permanent | Consulting clearly allowed | OSI approved |
|---|---|---|---|---|---|---|---|---|---|---|
| Apache-2.0 + Commons Clause 1.0 | Y | Y | Y | Y | Y | Y | Y | Y | **P** (text says no, FAQ says yes) | N |
| Elastic License 2.0 | Y | Y | Y | **N** | **N** | Y | Y | Y | Y | N |
| n8n Sustainable Use License 1.0 | Y | Y | Y | Y | Y | Y | **P** ("free of charge for non-commercial purposes") | Y | P (by vendor FAQ, not text) | N |
| PolyForm Internal Use 1.0.0 | Y | Y | Y | Y | Y | Y | **N** (no distribution at all) | Y | P | N |
| PolyForm Noncommercial 1.0.0 | **N** | Y | Y | Y | Y | Y | Y | Y | N | N |
| PolyForm Shield 1.0.0 | Y | Y | Y | P (only if "competing") | P | P | Y | Y | Y | N |
| PolyForm Perimeter 1.0.1 | Y | Y | Y | P | P | P | P (free competing products also barred) | Y | Y | N |
| PolyForm Small Business 1.0.0 | **N** (large firms excluded) | Y | Y | N | N | N | Y | Y | n/a | N |
| BSL 1.1 with tailored Additional Use Grant | Y (via grant) | Y | Y | Y | Y | Y | Y | **N** (max 4 years, then GPL-compatible) | depends on grant | N until change date |
| FSL-1.1 (ALv2 or MIT future licence) | Y | Y | Y | P (competing use only) | P | Y | Y | **N** (2 years) | Y (express) | N until 2 years |
| Fair Core License 1.0 | Y | Y | Y | P | P | Y | Y | **N** (2 years) | Y (express) | N until 2 years |
| O'Saasy (2025) | Y | Y | Y | **N** (grant expressly includes "sell copies") | N | Y (competing SaaS only) | Y | Y | Y | N |
| Prosperity 3.0.0 | **N** (30-day commercial trial) | Y | Y | Y | Y | Y | Y | Y | N | N |
| Big Time 2.0.2 | **N** (large firms need paid licence) | Y | Y | n/a | n/a | n/a | Y | Y | n/a | N |
| AGPL-3.0 / GPL-3.0 (for contrast) | Y | Y | **N** | N | N | N | Y | Y | Y | Y |
| **Recommended tailored no-sale licence** (section 6) | Y | Y | Y | Y | Y | Y | Y | Y | Y (express) | N |

### 4.2 Notes on each candidate (facts from the licence texts)

**Commons Clause 1.0 on Apache-2.0.** A rider that removes "the right to Sell the Software" from an underlying
open-source licence. "Sell" means "practicing any or all of the rights granted to you under the License to provide
to third parties, for a fee or other consideration (including without limitation fees for hosting or consulting/
support services related to the Software), a product or service whose value derives, entirely or substantially,
from the functionality of the Software" ([text](https://commonsclause.com/)). *Judgement:* in spirit this is the
closest named instrument to the intent, and it leaves the whole Apache grant (including the patent licence) intact
for use, modification and free redistribution. Its defects: (a) the consulting/support parenthesis contradicts the
recommended position; (b) "value derives ... substantially" is untested; (c) the combination is routinely
misdescribed as "Apache-licensed", which it is not, and the resulting confusion is a known reputational issue;
(d) it has had no maintenance since 2018 and few prominent current users `[UNVERIFIED: no authoritative adoption
census found]`.

**Elastic License 2.0.** Grant: "use, copy, distribute, make available, and prepare derivative works". Three
limitations: no providing the software "to third parties as a hosted or managed service, where the service
provides users with access to any substantial set of the features or functionality of the software"; no
circumventing licence keys; no removing notices ([text](https://www.elastic.co/licensing/elastic-license)).
*Judgement:* clear, short, well understood by enterprise legal teams, and used by building blocks in this very
space (Marble and Arize Phoenix both ship under it, see section 10). But it does not prohibit resale or bundling in
a paid on-premises product, so it fails R4 and R5.

**n8n Sustainable Use License 1.0.** Structurally an Elastic-style licence with a different limitation: "You may
use or modify the software only for your own internal business purposes or for non-commercial or personal use. You
may distribute the software or provide it to others only if you do so free of charge for non-commercial purposes"
([text in the n8n repository](https://github.com/n8n-io/n8n/blob/master/LICENSE.md)). *Judgement:* the nearest
off-the-shelf fit. Two problems against the intent: "only for your own internal business purposes" narrows R1
(is a consultancy configuring it for a client using it for its *own internal* purposes?), and "free of charge for
non-commercial purposes" is a double condition that makes bank-to-bank sharing uncertain (R7). n8n resolves such
questions through its own documentation rather than the licence text, which works for a vendor with a sales team
but is weaker for a project with no commercial entity behind it. The licence has been adopted beyond n8n (for
example NocoDB, per a secondary source `[UNVERIFIED]`).

**PolyForm family.** Professionally drafted, plain-language, standardised licences.
- *Internal Use 1.0.0*: permitted purpose is "the internal business operations of you and your company", and "you
  may not distribute the software" ([text](https://polyformproject.org/licenses/internal-use/1.0.0)). Fails R7:
  firms could not share a patched copy with each other, nor could a consultant hand one over.
- *Noncommercial 1.0.0*: "Any noncommercial purpose is a permitted purpose" ([text](https://polyformproject.org/licenses/noncommercial/1.0.0)).
  Fails R1.
- *Shield 1.0.0*: any purpose "except for providing any product that competes with the software or any product the
  licensor or any of its affiliates provides using the software" ([text](https://polyformproject.org/licenses/shield/1.0.0)).
  A non-compete, not a no-sale rule; a non-competing paid product that embeds the software is allowed.
- *Perimeter 1.0.1*: any purpose "except for providing to others any product that competes with the software",
  including "even if it is provided free of charge" ([text](https://polyformproject.org/licenses/perimeter/1.0.1)).
  Blocks free forks, which the intent does not ask for, and still permits embedding in a non-substitute paid product.
- *Small Business 1.0.0*: free only below 100 people and USD 1m revenue ([text](https://polyformproject.org/licenses/small-business/1.0.0)).
  Irrelevant: the target users are banks.

**Business Source License 1.1.** Non-production use is granted; production use is whatever the licensor's
"Additional Use Grant" allows; each version converts to the "Change License" on the "Change Date" or the fourth
anniversary of first public distribution, whichever is first. The licensor covenants to specify a Change License
that is GPL 2.0-or-later or compatible, and "not to modify this License in any other way"
([MariaDB BSL 1.1](https://mariadb.com/bsl11/)). *Judgement:* a tailored Additional Use Grant could express the
no-sale rule exactly, and banks know the BSL (HashiCorp Vault uses it, see section 10). But the conversion is
mandatory and cannot be drafted out, so after at most four years every release may be sold by anyone. Fails R8.

**Functional Source License 1.1 and Fair Core License 1.0.** Permitted purpose is anything other than a "Competing
Use", defined as "making the Software available to others in a commercial product or service that: substitutes for
the Software; substitutes for any other product or service we offer using the Software ...; or offers the same or
substantially similar functionality as the Software". Permitted purposes expressly include internal use and
"professional services that you provide to a licensee". Each version converts irrevocably to Apache-2.0 or MIT on
its second anniversary ([FSL template](https://github.com/getsentry/fsl.software/blob/main/FSL-1.1-ALv2.template.md),
[fsl.software](https://fsl.software/)). Fair Core is FSL plus a licence-key protection clause
([fcl.dev](https://fcl.dev/)). *Judgement:* the best-drafted definitions in the field, and the professional-services
carve-out is exactly right; the draft in section 6 borrows that idea. But two-year conversion fails R8, and the
licence-key clause is irrelevant to a project with no paid tier.

**O'Saasy (37signals, 2025).** The MIT licence plus one sentence: no licensee "may use the Software ... to directly
compete with the original Licensor by offering it to third parties as a hosted, managed, or Software-as-a-Service
(SaaS) product or cloud service where the primary value of the service is the functionality of the Software
itself" ([osaasy.dev](https://osaasy.dev/)). *Judgement:* the grant still expressly includes the right to "sell
copies", so resale is permitted. Fails R4 and R5. Its launch also re-ignited the argument about calling such
licences "open source" ([commentary](https://ma.tt/2025/12/dhh-open-source/)), a useful warning for section 5.

**Prosperity 3.0.0 and Big Time 2.0.2.** Prosperity allows non-commercial use plus a thirty-day commercial trial
([text](https://prosperitylicense.com/versions/3.0.0)). Big Time is free for non-commercial use and small
businesses, with a duty on the licensor to offer larger firms a paid licence on fair, reasonable and
non-discriminatory terms ([text](https://bigtimelicense.com/versions/2.0.2)). Both are designed to make large
commercial users pay. That is the opposite of the intent.

**Copyleft (AGPL/GPL), for completeness.** These permit selling and require source disclosure of modifications
(on distribution, or on network use for AGPL). They fail R3 and R4 to R6 and are excluded by the brief.

### 4.3 Conclusion on candidates

The intent has three parts that no standard licence combines: *permanent*, *no sale in any form*, and *everything
else free including professional services*. The realistic choice is between (a) a clean tailored text and (b) the
Commons Clause with a written clarification. Section 6 recommends (a); section 7 keeps (b) as the fallback.

---

## 5. Honest labelling: this is not open source

**Fact.** The Open Source Definition requires free redistribution including the right to sell, and forbids
discrimination against fields of endeavour ([OSD criteria 1 and 6](https://opensource.org/osd)). A no-sale licence
fails criterion 1 by design. The OSI has not approved any of the licences in section 4 other than the copyleft
ones; the 2026 commentary surveyed reports that the OSI's position on delayed-open and source-available licences is
unchanged ([overview](https://try.direct/blog/open-source-or-source-available-in-2026), secondary source).

**Fact.** "Fair Source" is also a defined term. Fair Source software "is publicly available to read; allows use,
modification, and redistribution with minimal restrictions to protect the producer's business model; and undergoes
delayed Open Source publication" ([fair.io/about](https://fair.io/about/)). The licences fair.io currently lists
are FSL, Fair Core and BSL ([fair.io/licenses](https://fair.io/licenses/)). A permanent no-sale licence has no
delayed open-source publication, so the project is **not Fair Source** either. The Fair Source label has itself
drawn criticism as "source-available software with a better name"
([critical essay, November 2026](https://gaggl.com/blogs/2026-11-13-enclosure-on-a-timer/)).

**Consequences and how to handle them (judgement):**

| Area | Consequence | Recommended handling |
|---|---|---|
| Naming | Calling it "open source" will draw justified criticism and damage trust with exactly the engineers a bank asks for an opinion | Use **"source-available"** everywhere. Tagline: "Source-available. Free to use and modify. Not for resale." State on the README's first screen that it is not OSI open source and why |
| Corporate adoption | Many banks' open-source policies pre-approve OSI/SPDX licences and route everything else to legal. A custom licence means a one-off legal review per adopter | Keep the licence under two pages, in plain language, with a published FAQ and a comparison to Elastic License 2.0 (which most bank legal teams have already reviewed). Provide a "licence pack" for procurement |
| Scanners and SBOMs | No SPDX identifier exists for a custom text; tools will flag "unknown licence" | Declare `LicenseRef-ELLA-NoSale-1.0` in SPDX headers, package metadata and the SBOM; ship the licence text in every artefact |
| Foundations | Foundations that host open-source projects generally require OSI-approved licences `[UNVERIFIED for each foundation]`. The project cannot realistically be donated to one under this licence | Steward it independently. Publish a governance document and the relicensing covenant in section 8 |
| Distribution channels | Linux distributions' main archives will not carry it. PyPI, npm, GitHub and container registries accept non-OSI licences `[UNVERIFIED: check each registry's current terms before first publish]` | Distribute via GitHub releases, a container registry and the package indexes with the correct "Other/Proprietary" metadata |
| Community | Fewer casual contributors; some will refuse on principle. Contributors give their work to a project whose licence restricts them | Be explicit about what contributors get in return (a guarantee that nobody, including vendors, can monetise their work), and adopt the self-binding covenant in section 8 |
| Ecosystem | Vendors cannot build paid distributions, so there is no commercial ecosystem selling the product itself. Services are the only revenue route for third parties | This is the intended trade-off. The Apache-2.0 SDK (section 9) leaves a healthy space for commercial connectors and services |
| Regulatory exemptions tied to "free and open-source" | The EU Cyber Resilience Act ([Regulation (EU) 2024/2847](https://eur-lex.europa.eu/eli/reg/2024/2847/oj)) and the EU AI Act contain carve-outs that refer to free and open-source software or licences. Whether a no-sale source-available licence qualifies is doubtful | **[needs professional review]**. Do not assume any open-source exemption applies. The regulatory map document deals with the substance |

---

## 6. Recommended licence and draft wording

### 6.1 Why a tailored text rather than a named licence

*Judgement.* A custom licence is normally bad practice: it is unfamiliar, untested and unscanned. It is recommended
here only because every named alternative contradicts a stated intent, and the two closest ones (Commons Clause and
Sustainable Use License) are ambiguous precisely on the points banks will ask about first: "may our integrator
charge us to deploy it?" and "may we share our patched copy with our subsidiary or a peer bank?". A short text that
answers those in its own words costs less legal time per adopter than a named licence plus an FAQ that contradicts
it.

To keep it as familiar as possible, the draft keeps the section order and wording style of the Elastic License 2.0
(grant, limitations, patents, notices, no other rights, termination, no liability, definitions), which the
Sustainable Use License also follows. Whether the Elastic License text may itself be adapted is a copyright
question for counsel `[UNVERIFIED: Elastic's permission for derivative licence texts not confirmed]`; the draft
below is written in fresh words for that reason, and counsel should finalise it.

### 6.2 Draft text

> **DRAFT. Not for use until reviewed by legal counsel. [needs professional review]**

```text
ELLA No-Sale License, Version 1.0 (DRAFT)

Acceptance
By using the software, you agree to all of the terms below.

Copyright licence
The licensor grants you a non-exclusive, royalty-free, worldwide, perpetual
licence to use, copy, modify, prepare derivative works of, distribute and make
available the software, for any purpose, subject to the limitation and
conditions below. Internal commercial use is expressly permitted. You are not
required to publish, disclose or contribute any modification you make.

Limitation: no sale
You may not Sell the software.

"Sell" means to provide the software, or any modified version or substantial
portion of it, to a third party in return for a fee or other consideration,
whether direct or indirect, in any of the following ways:
  (a) selling, licensing, renting or leasing copies of it;
  (b) providing access to its functionality as a hosted, managed or
      software-as-a-service offering operated on infrastructure that you or
      your suppliers control; or
  (c) including it in, or supplying it with, a product, appliance,
      subscription or service that is charged for, where the software provides
      a substantial part of the value of what is charged for.

The following are not Selling, and are permitted:
  (1) Professional services. Charging for your time and expertise to install,
      configure, integrate, customise, extend, validate, audit, operate,
      support or train people on the software for a customer, provided that
      the customer receives the software itself under these terms at no
      charge, and that any instance you operate for the customer runs in an
      environment the customer owns or controls.
  (2) Group use. Use within your company, including the allocation or
      recharge of costs between entities of your company.
  (3) Free provision. Distributing the software, or making it available as a
      hosted service, with no fee or other consideration of any kind.
  (4) Separate works. Charging for software, content or data that you
      developed independently and that works with the software only through
      its published interfaces, such as connectors, plug-ins, indicator packs,
      reports and training material.
  (5) Business transfers. Transferring a copy as part of a merger, an
      acquisition, or the outsourcing or insourcing of a business function.

The licensor may grant additional written permissions.

Patents
The licensor grants you a licence, under any patent claims the licensor can
license or becomes able to license, to make, have made, use, import and have
imported the software, in each case subject to the limitation and conditions
in these terms. This licence does not cover patent claims that you cause to be
infringed by your modifications. If you or your company make any written claim
that the software infringes or contributes to infringement of any patent, your
patent licence for the software ends immediately.

Notices
You must ensure that anyone who gets a copy of any part of the software from
you also gets a copy of these terms. You may not alter, remove or obscure any
licensing, copyright or other notices of the licensor in the software. If you
distribute a modified version, you must include a prominent notice stating
that you have modified it.

Trade marks
These terms do not grant any right to use the licensor's names, logos or trade
marks, except as needed to describe the origin of the software truthfully.

No other rights
These terms do not imply any licences other than those expressly granted.

Termination
If you use the software in violation of these terms, your licence ends
automatically. If the licensor notifies you of the violation and you cease it
within 30 days of receiving the notice, your licence is reinstated
retroactively. A further violation after reinstatement ends your licence
permanently.

No liability
As far as the law allows, the software comes as is, without any warranty or
condition, and the licensor will not be liable to you for any damages arising
out of these terms or the use or nature of the software, under any kind of
legal claim.

Definitions
The "licensor" is the entity offering these terms.
The "software" is the software the licensor makes available under these
terms, including any portion of it.
"You" refers to the individual or entity agreeing to these terms.
"Your company" is any legal entity, sole proprietorship or other organisation
that you work for, plus all organisations that control it, are controlled by
it, or are under common control with it. Control means ownership of
substantially all the assets of an entity, or the power to direct its
management and policies by vote, contract or otherwise.
"Third party" means anyone other than you and your company.
```

### 6.3 Drafting notes for counsel

1. **Irrevocability and versioning.** The draft says "perpetual" but not "irrevocable". Adopters will want
   assurance that a released version's terms cannot be withdrawn; counsel should decide how to express this with
   the termination clause. Consider an "or any later version published by the licensor" mechanism only if later
   versions can never be more restrictive.
2. **"Substantial part of the value"** in limb (c) is the vaguest phrase. Alternatives: "a material part of the
   functionality" or a list of indicative factors. The Commons Clause's equivalent ("value derives, entirely or
   substantially, from the functionality") has the same weakness.
3. **The environment-control test** in safe harbour (1) is the line between permitted managed operation and
   prohibited hosting. Counsel should test it against common outsourcing structures (customer-owned cloud
   subscription administered by the provider; provider-owned landing zone dedicated to one customer; sovereign
   cloud operators).
4. **Sale by the licensor.** As drafted, the licensor is not bound (a licensor does not need its own licence).
   If "nobody" is meant to include the steward, that is achieved through the contributor agreement and a public
   covenant, not through this text (section 8).
5. **Patent clause.** Narrower than Apache-2.0's (no express contributor patent grant, because contributions come
   in under the CLA). Counsel should confirm the patent position is acceptable to bank adopters, some of whom
   treat an Apache-style patent grant as a baseline requirement.
6. **Governing law and jurisdiction** are deliberately omitted, as in most public licences. Counsel may prefer to
   add them given the steward's location.
7. **Competition and unfair-terms law.** A restriction on resale in a free licence is a different thing from a
   restriction in a distribution agreement, but counsel should confirm there is no issue under UK/EU competition
   law, and that the liability exclusion is effective to the extent the law allows in the main target
   jurisdictions. **[needs professional review]**
8. **Name of the licence.** If the product name changes, rename the licence. Avoid any name containing "Open",
   "Public", "Apache" or "Fair".

---

## 7. Fallback option

**Apache License 2.0 with the Commons Clause License Condition v1.0, plus a published "Professional Services and
Free Provision Permission".**

Use this if counsel or early adopter feedback says a custom licence is a bigger obstacle than awkward wording.
The form is the standard one: the Apache-2.0 text, followed by the Commons Clause notice naming the software, the
licence ("Apache 2.0") and the licensor ([form](https://commonsclause.com/)), followed by an additional permission.

Suggested additional permission (draft, **[needs professional review]**):

```text
Additional permission from the Licensor

Notwithstanding the Commons Clause License Condition above, the Licensor
permits you to charge fees for professional services relating to the Software
(installation, configuration, integration, customisation, validation, audit,
operation, support and training), provided that (a) the recipient of those
services receives the Software itself at no charge under this License and
Condition, and (b) any instance of the Software that you operate for the
recipient runs in an environment the recipient owns or controls. Providing
access to the Software as a hosted or managed service on infrastructure that
you or your suppliers control, for a fee or other consideration, remains
"Selling" and is not permitted.
```

Trade-offs against the recommended option (judgement):

| | Tailored no-sale licence | Apache-2.0 + Commons Clause + permission |
|---|---|---|
| Familiarity to bank legal and scanners | Low (new text) | Medium (both parts known; combination known to scanners such as ScanCode `[UNVERIFIED]`) |
| Clarity on consulting, MSPs, free sharing | High (in the text) | Medium (rider on a rider) |
| Patent grant | Licensor-only, simple | Full Apache-2.0 contributor patent grant |
| Risk of being called "Apache-licensed" by mistake | None | High; must be policed in all communications |
| Length | About 1.5 pages | About 5 pages |

If neither is acceptable and the product owner will accept eventual conversion to open source (decision D2), the
third choice is **FSL-1.1-ALv2 unmodified**: well drafted, professional services expressly allowed, recognised as
Fair Source, and it would entitle the project to that label. It does not prohibit non-competing bundling, and each
release becomes Apache-2.0 after two years.

---

## 8. Contributions, inbound rights and trademark

### 8.1 Why inbound rights matter more under a restricted licence

Under a permissive licence, "inbound = outbound" (contributors license their work to everyone on the project
licence, evidenced by a DCO sign-off) is sufficient. Under a no-sale licence it has side effects that must be
chosen deliberately:

- If contributions arrive only under the no-sale licence, **the steward is bound by it too** for those
  contributions. The steward could then never grant a written exception (for example to a non-profit industry
  utility), never fix a drafting defect by issuing version 1.1, and never move the project to a true open-source
  licence later, without tracing and obtaining consent from every contributor.
- Conversely, a CLA that gives the steward unlimited rights lets the steward take the community's work
  proprietary or sell it. That is the pattern that has made CLAs unpopular, and it would contradict the "nobody may
  sell" promise.

### 8.2 Recommendation (judgement; needs professional review)

1. **DCO sign-off on every commit** ([Developer Certificate of Origin 1.1](https://developercertificate.org/)) to
   certify provenance. This is cheap and expected.
2. **A contributor licence agreement that is a licence grant, not a copyright assignment**, modelled on the Apache
   Individual/Corporate CLA ([Apache CLAs](https://www.apache.org/licenses/contributor-agreements.html)):
   contributors keep their copyright and grant the steward a perpetual, irrevocable copyright and patent licence
   with the right to sublicense. Corporate CLA for employer-owned contributions; bank contributors will need one.
3. **A public, irrevocable steward covenant**, incorporated into the CLA so that contributors can enforce it,
   stating that the steward will only ever distribute contributions under: (a) the project's no-sale licence or a
   later version that is no more restrictive for users; or (b) an OSI-approved licence. And that the steward will
   **not itself Sell** the software as defined in the licence. This is what makes "nobody may sell" true of the
   steward as well, and it is the main thing contributors receive in exchange for signing.
4. **Written exceptions are published.** Any additional permission the steward grants (section 3, consortium
   utilities) is listed in a public file in the repository.
5. **Automate it**: a CLA bot on pull requests, DCO check in CI, and a contributors' register.

Open point for the product owner: who is the licensor? An individual is a weak licensor (succession, enforcement,
liability). A small non-profit or company limited by guarantee holding the copyright and trade marks is the usual
answer. See decision D4.

### 8.3 Trademark policy

The licence grants no trade mark rights. A short trade mark policy should say:

- Anyone may use the name to refer truthfully to the project ("built on", "compatible with", "connector for").
- Unmodified redistributions may keep the name. **Modified distributions made available outside the modifier's own
  company must use a different name** or a clear "modified by" qualifier, so that a bank's model-risk function can
  rely on the name meaning the validated upstream release.
- Nobody may use the name or logo in a way that suggests endorsement, certification, or an official hosted
  offering.
- "Certified connector" or similar marks, if ever introduced, are separate and controlled by the steward.

The working name still needs trade mark clearance in classes 9 and 42 before launch (see the naming section of the
main plan). Register the chosen mark in the UK, EU and US once the name is final **[needs professional review]**.

---

## 9. What is licensed how: core, SDK, content, docs

*Judgement.* One licence for everything is simplest, but it would place connector authors under the no-sale terms
merely for importing the SDK, which would deter exactly the vendors whose systems the product needs to read.

| Component | Recommended licence | Why |
|---|---|---|
| Core platform (backend, agent graphs, UI, PII vault, evaluation harness) | No-sale licence | The asset the intent protects |
| Connector SDK, gRPC/protobuf definitions, manifest JSON Schemas, connector test kit, MCP bridge interface definitions | **Apache-2.0** | Lets any vendor or firm build closed or commercial connectors with no licence question. The SDK contains no write verbs, so opening it does not weaken the read-only guarantee |
| Reference connectors (search-index, SQL, file drop, mock TM, mock case manager) | Apache-2.0 | They are examples to copy |
| Indicator packs, typology library, adjudication rubrics, model card and governance templates | No-sale licence (same as core) | Prevents the content being repackaged and sold; firms may still modify freely. An alternative is CC BY 4.0 if maximum reuse of the governance templates is wanted (decision D5) |
| Documentation | CC BY 4.0 | Conventional; allows quoting in internal bank documents without doubt |
| Synthetic data generator | No-sale licence | Part of the core |
| Generated synthetic demo datasets | CC0 or CC BY 4.0 | So evaluation results can be shared freely. Depends on the licences of any seed datasets used, see the synthetic-data document |

A plain statement in the README should say that software which communicates with the platform only across the
connector boundary (gRPC or MCP) is a separate work and is not subject to the no-sale licence. Safe harbour (4) in
the draft licence says the same thing.

---

## 10. Dependency licence audit

### 10.1 Rules applied

The project's own licence is more restrictive than its dependencies', which is the easy direction: MIT, BSD, ISC
and Apache-2.0 components can be incorporated into a work distributed under other terms provided their notices are
preserved (Apache-2.0 also requires the NOTICE file and a statement of changes to modified files). Copyleft
components cannot be incorporated without imposing their terms on the combined work, and source-available
components carry their own field-of-use restrictions.

Categories used below:

- **BUNDLE**: permissive; may be a linked dependency or shipped in project images.
- **BUNDLE-CARE**: usable, with a stated condition.
- **EXTERNAL**: may only be an optional system the customer runs, reached over the network by a connector or a
  standard protocol. Never linked, never in the project's images or Helm chart defaults.
- **AVOID**: do not use; permissive alternative given.

All licence identifiers below were read on 2026-12-06 from the linked repository's licence file or from PyPI
metadata unless marked otherwise.

### 10.2 Agent framework and backend

| Component | Licence (verified) | Category | Notes |
|---|---|---|---|
| [LangChain](https://github.com/langchain-ai/langchain) (`langchain`, `langchain-core`) | MIT | BUNDLE | Use thinly, per baseline |
| [LangGraph](https://github.com/langchain-ai/langgraph) (`langgraph` 1.2.x) | MIT | BUNDLE | The library only |
| `langgraph-checkpoint-postgres` 3.2.1 | MIT ([PyPI](https://pypi.org/project/langgraph-checkpoint-postgres/)) | BUNDLE-CARE | Depends on `psycopg`, which is **LGPL-3.0-only** ([PyPI](https://pypi.org/project/psycopg/)). See section 14 |
| **`langgraph-api`** (the LangGraph Server / platform runtime) | **Elastic-2.0** ([PyPI](https://pypi.org/project/langgraph-api/)) | **AVOID** | Trap. `langgraph-cli` and `langgraph-sdk` are MIT, but the server they launch is not. Build the API layer on FastAPI and the MIT library only. Do not use `langgraph dev`/`langgraph up` images in anything shipped |
| [FastAPI](https://github.com/fastapi/fastapi) | MIT | BUNDLE | |
| [Pydantic](https://github.com/pydantic/pydantic) | MIT | BUNDLE | |
| [asyncpg](https://pypi.org/project/asyncpg/) | Apache-2.0 | BUNDLE | Permissive Postgres driver for the platform's own data access |
| [PostgreSQL](https://www.postgresql.org/about/licence/) | PostgreSQL Licence (permissive, BSD-like) | BUNDLE (as a service) | |
| [pgvector](https://github.com/pgvector/pgvector) | PostgreSQL Licence (licence file carries the PostgreSQL notice) | BUNDLE | |
| [DuckDB](https://github.com/duckdb/duckdb) | MIT | BUNDLE | Core extensions are MIT; check each community extension before enabling `[UNVERIFIED per extension]` |
| [DuckDB-WASM](https://github.com/duckdb/duckdb-wasm) | MIT | BUNDLE | |
| [OpenTelemetry (Python)](https://github.com/open-telemetry/opentelemetry-python) | Apache-2.0 | BUNDLE | |

### 10.3 Graph analytics and graph stores

| Component | Licence (verified) | Category | Notes |
|---|---|---|---|
| [NetworkX](https://github.com/networkx/networkx) | BSD-3-Clause | BUNDLE | |
| [rustworkx](https://github.com/Qiskit/rustworkx) | Apache-2.0 | BUNDLE | |
| [python-igraph](https://github.com/igraph/python-igraph) | **GPL-2.0** (PyPI: "GNU General Public License") | **AVOID** | Importing it would put GPL terms on the backend. The related `leidenalg` community-detection package is also GPL `[UNVERIFIED]`. Use NetworkX/rustworkx Louvain or label propagation, or implement Leiden over rustworkx |
| [Kuzu](https://github.com/kuzudb/kuzu) | MIT, **repository archived** (last push 2025-10-10) | **AVOID** for new work | Archived after acquisition by Apple ([report](https://macdailynews.com/2026/02/12/apple-acquires-graph-database-maker-kuzu)). Licence is fine; maintenance is not |
| [LadybugDB](https://github.com/LadybugDB/ladybug) (community fork of Kuzu) | MIT, active | BUNDLE-CARE | Young fork with a small maintainer base ([background](https://dbdb.io/db/ladybugdb)). Another fork, [Bighorn](https://github.com/Kineviz/bighorn), is itself archived. Do not make an embedded graph database a hard dependency |
| [Apache AGE](https://github.com/apache/age) (graph extension for PostgreSQL) | Apache-2.0 | BUNDLE | The permissive option if a persistent graph store inside the platform is ever needed |
| [Neo4j Community](https://github.com/neo4j/neo4j) | **GPL-3.0** | EXTERNAL | Enterprise edition is commercial. Never embed or ship |
| [Neo4j Python driver](https://github.com/neo4j/neo4j-python-driver) | Apache-2.0 (with PSF-licensed parts) | BUNDLE | A Bolt connector to a customer's existing Neo4j is fine |
| [Memgraph](https://github.com/memgraph/memgraph) | **BSL 1.1** and Memgraph Enterprise License | EXTERNAL | |
| [FalkorDB](https://github.com/FalkorDB/FalkorDB) | **SSPL-1.0 or AGPL-3.0** | EXTERNAL | |

*Judgement:* in-process NetworkX/rustworkx over data pulled into the per-investigation DuckDB workspace is enough
for the investigation-scale graphs in scope. Large-scale network analytics belongs to the customer's
entity-resolution/network-analytics platform, reached through its connector.

### 10.4 Search, screening, monitoring engines and entity resolution

| Component | Licence (verified) | Category | Notes |
|---|---|---|---|
| [OpenSearch](https://github.com/opensearch-project/OpenSearch) | Apache-2.0 | BUNDLE (in the evaluation stack) / customer system | |
| [opensearch-py](https://github.com/opensearch-project/opensearch-py) | Apache-2.0 | BUNDLE | |
| [Elasticsearch](https://github.com/elastic/elasticsearch) | Triple: **AGPL-3.0 / SSPL-1.0 / Elastic-2.0**; `x-pack` Elastic-2.0 only | EXTERNAL | Customer system only |
| [elasticsearch-py](https://pypi.org/project/elasticsearch/) | Apache-2.0 | BUNDLE | Client only |
| [yente](https://github.com/opensanctions/yente) (matching API) | MIT | BUNDLE-CARE | Software is free to bundle. **The OpenSanctions data is not**, see section 12 |
| [Marble](https://github.com/checkmarble/marble) (decision engine, case manager) | **Elastic-2.0** | EXTERNAL | Useful as a mock/target TM and case manager in demos run by the user; do not ship it in project images |
| [Jube](https://github.com/jube-home/aml-fraud-transaction-monitoring) | **AGPL-3.0** | EXTERNAL | |
| [Tazama](https://github.com/tazama-lf) | Apache-2.0 ([rule-executer repo](https://github.com/tazama-lf/rule-executer); [DPG listing](https://www.digitalpublicgoods.net/r/tazama)) | BUNDLE / EXTERNAL | The only permissively licensed open TM engine found; good candidate for the mock TM in the evaluation stack. Check each repository in the organisation individually `[UNVERIFIED across all repos]` |
| [Splink](https://github.com/moj-analytical-services/splink) | MIT | BUNDLE | Recommended entity-resolution library; runs on DuckDB |
| [Zingg](https://github.com/zinggAI/zingg) | **AGPL-3.0** | EXTERNAL / AVOID | Use Splink |
| Senzing | Proprietary commercial SDK with record-limited evaluation modes ([pricing page](https://senzing.com/pricing/senzing-api/)); exact free tier `[UNVERIFIED: sources conflict]` | EXTERNAL | Connector to a customer-licensed instance only |

### 10.5 Privacy, policy, identity and secrets

| Component | Licence (verified) | Category | Notes |
|---|---|---|---|
| [Microsoft Presidio](https://github.com/microsoft/presidio) | MIT | BUNDLE | |
| [spaCy](https://github.com/explosion/spaCy) | MIT | BUNDLE | Library is MIT. **Pretrained pipelines have their own licences**, which vary by model and language; check the model card of each one shipped `[UNVERIFIED per model]` |
| [GLiNER](https://github.com/urchade/GLiNER) | Apache-2.0 (code) | BUNDLE-CARE | Model checkpoints on Hugging Face carry separate licences, and some are non-commercial `[UNVERIFIED per checkpoint]`. Pin only checkpoints whose card states Apache-2.0 or MIT |
| [Open Policy Agent](https://github.com/open-policy-agent/opa) | Apache-2.0 | BUNDLE | |
| [Cedar](https://github.com/cedar-policy/cedar) | Apache-2.0 | BUNDLE | |
| [Keycloak](https://github.com/keycloak/keycloak) | Apache-2.0 | BUNDLE (evaluation stack) | |
| [Zitadel](https://github.com/zitadel/zitadel) | **AGPL-3.0** | EXTERNAL | Mentioned only because it is a common Keycloak alternative. [Authelia](https://github.com/authelia/authelia) is Apache-2.0 |
| [OpenBao](https://github.com/openbao/openbao) | MPL-2.0 | BUNDLE (as a separate service, unmodified) | File-level copyleft: if the project ever modified OpenBao source files it would have to publish those files. Running it unmodified as a service creates no obligation on the platform |
| [HashiCorp Vault](https://github.com/hashicorp/vault) | **BSL 1.1** (licensor shown as IBM; Additional Use Grant bars offering it "on a hosted or embedded basis" to compete) | EXTERNAL | Customers' existing Vault is fine. Do not ship it. The client library [`hvac`](https://pypi.org/project/hvac/) is Apache-2.0 and works with both Vault and OpenBao |
| [External Secrets Operator](https://github.com/external-secrets/external-secrets) | Apache-2.0 | BUNDLE | |

### 10.6 LLM gateways, serving and observability

| Component | Licence (verified) | Category | Notes |
|---|---|---|---|
| [LiteLLM](https://github.com/BerriAI/litellm) | MIT, **except** everything under the `enterprise/` directory, which has its own commercial licence | BUNDLE-CARE | Depend on the SDK or proxy only; exclude enterprise code paths and features; add a CI check that no `enterprise` module is imported |
| [Portkey gateway](https://github.com/Portkey-AI/gateway) | MIT | BUNDLE (optional) | |
| [Langfuse](https://github.com/langfuse/langfuse) | MIT core; `ee/` directories under a commercial Enterprise licence (copyright line now reads ClickHouse, Inc.) | BUNDLE-CARE (optional) | Self-hosting the MIT core is permitted. Avoid `ee` features. It is an operationally heavy optional add-on |
| [Arize Phoenix](https://github.com/Arize-ai/phoenix) | **Elastic-2.0** | EXTERNAL (optional) | A firm may self-host it internally under ELv2. Per the baseline rule it is not shipped in project images |
| [Ollama](https://github.com/ollama/ollama) | MIT | BUNDLE (evaluation stack) | Model weights are licensed separately, section 11 |
| [vLLM](https://github.com/vllm-project/vllm) | Apache-2.0 | BUNDLE | |
| [llama.cpp](https://github.com/ggml-org/llama.cpp) | MIT | BUNDLE | |

*Judgement:* make OpenTelemetry the only mandatory observability dependency, emit LLM spans using open semantic
conventions, and let firms point them at Langfuse, Phoenix or their existing APM.

### 10.7 Frontend

| Component | Licence (verified) | Category | Notes |
|---|---|---|---|
| [React](https://github.com/facebook/react) | MIT | BUNDLE | |
| [Vite](https://github.com/vitejs/vite) | MIT | BUNDLE | |
| TanStack [Router](https://github.com/TanStack/router), [Query](https://github.com/TanStack/query), [Table](https://github.com/TanStack/table) | MIT | BUNDLE | |
| [shadcn/ui](https://github.com/shadcn-ui/ui) | MIT | BUNDLE | Code is copied into the repository; keep the notice |
| [Radix Primitives](https://github.com/radix-ui/primitives) | MIT | BUNDLE | |
| [React Aria / React Spectrum](https://github.com/adobe/react-spectrum) | Apache-2.0 | BUNDLE | |
| [Tailwind CSS](https://github.com/tailwindlabs/tailwindcss) | MIT | BUNDLE | Paid Tailwind template products are separately licensed; do not copy from them |
| [Cytoscape.js](https://github.com/cytoscape/cytoscape.js) | MIT | BUNDLE | |
| Cytoscape layouts: [fcose](https://github.com/iVis-at-Bilkent/cytoscape.js-fcose), [cose-bilkent](https://github.com/cytoscape/cytoscape.js-cose-bilkent), [cise](https://github.com/iVis-at-Bilkent/cytoscape.js-cise), [dagre](https://github.com/cytoscape/cytoscape.js-dagre), [cola](https://github.com/cytoscape/cytoscape.js-cola) | MIT (wrappers) | BUNDLE | [dagre](https://github.com/dagrejs/dagre) itself is MIT |
| [cytoscape.js-elk](https://github.com/cytoscape/cytoscape.js-elk) | MIT wrapper around [elkjs](https://github.com/kieler/elkjs), which is **EPL-2.0** | **AVOID** | EPL-2.0 is weak copyleft; outside the permissive-only rule. Use fcose or dagre |
| [Sigma.js](https://github.com/jacomyal/sigma.js) | MIT | BUNDLE | |
| [graphology](https://github.com/graphology/graphology) | MIT | BUNDLE | |
| [vis-network](https://github.com/visjs/vis-network) | Apache-2.0 OR MIT (dual; GitHub reports the Apache file) | BUNDLE | |
| [vis-timeline](https://github.com/visjs/vis-timeline) | Apache-2.0 OR MIT | BUNDLE | |
| [Apache ECharts](https://github.com/apache/echarts) | Apache-2.0 | BUNDLE | |
| [Plotly.js](https://github.com/plotly/plotly.js) | MIT | BUNDLE | |
| [Highcharts](https://github.com/highcharts/highcharts) | **Proprietary commercial**; source is public but a paid licence is required for commercial use ([shop](https://shop.highcharts.com/)) | **AVOID** | Classic trap: it is on npm and installs without complaint. Use ECharts |
| [AG Grid](https://github.com/ag-grid/ag-grid) Community (`ag-grid-community`, `ag-grid-react`) | MIT | BUNDLE | |
| AG Grid Enterprise (`ag-grid-enterprise`) | **Commercial** | **AVOID** | Trap: row grouping, pivoting, aggregation, integrated charts, master/detail, Excel export and the server-side row model are Enterprise features `[UNVERIFIED: confirm the current feature split]`. Use Perspective for pivots and TanStack Table for anything Community lacks. Add a lint rule banning the enterprise package |
| [Perspective](https://github.com/finos/perspective) | Apache-2.0 | BUNDLE | |
| [MapLibre GL JS](https://github.com/maplibre/maplibre-gl-js) | BSD-3-Clause | BUNDLE | Mapbox GL JS v2 and later are proprietary `[UNVERIFIED: from general knowledge]`; do not substitute it |
| [deck.gl](https://github.com/visgl/deck.gl) | MIT | BUNDLE | |
| [CopilotKit](https://github.com/CopilotKit/CopilotKit) | MIT | BUNDLE-CARE | Open-core project; use only what is in the MIT repository, no cloud features |
| [AG-UI protocol](https://github.com/ag-ui-protocol/ag-ui) | MIT | BUNDLE | |
| [assistant-ui](https://github.com/assistant-ui/assistant-ui) | MIT | BUNDLE | |
| [Vercel AI SDK](https://github.com/vercel/ai) | Apache-2.0 | BUNDLE | |

### 10.8 Dashboards, infrastructure and jobs

| Component | Licence (verified) | Category | Notes |
|---|---|---|---|
| [Apache Superset](https://github.com/apache/superset) | Apache-2.0 | BUNDLE (optional) | The only permissive BI tool of the three |
| [Metabase](https://github.com/metabase/metabase) | **AGPL-3.0**; `enterprise/` under the Metabase Commercial License | EXTERNAL | |
| [Grafana](https://github.com/grafana/grafana) | **AGPL-3.0** | EXTERNAL | A firm running unmodified Grafana against the platform's metrics is unaffected. Do not embed Grafana panels in the product UI and do not ship it; publish dashboards as JSON files instead |
| [Redis](https://github.com/redis/redis) 8 and later | **RSALv2 / SSPL-1.0 / AGPL-3.0** (tri-licence); 7.2 and earlier BSD-3 | **AVOID** | |
| [Valkey](https://github.com/valkey-io/valkey) | BSD-3-Clause | BUNDLE | Drop-in for cache, queues and streams |
| [MinIO](https://github.com/minio/minio) | **AGPL-3.0, repository archived** | **AVOID** | Community edition was wound down and the repository archived in 2026 ([report](https://linuxiac.com/minio-ends-active-development/)) |
| [SeaweedFS](https://github.com/seaweedfs/seaweedfs) | Apache-2.0 | BUNDLE (evaluation stack) | Recommended S3-compatible store for Docker Compose |
| [RustFS](https://github.com/rustfs/rustfs) | Apache-2.0 | BUNDLE-CARE | Young project; evaluate maturity before relying on it |
| [Garage](https://git.deuxfleurs.fr/Deuxfleurs/garage) | **AGPL-3.0** | EXTERNAL | |
| [Temporal](https://github.com/temporalio/temporal) server and [Python SDK](https://pypi.org/project/temporalio/) | MIT | BUNDLE | Heavy for the MVP |
| [Celery](https://github.com/celery/celery) | BSD-3-Clause | BUNDLE | |
| [arq](https://github.com/python-arq/arq) | MIT | BUNDLE-CARE | Last push April 2026; check maintenance status before adopting |
| [Dramatiq](https://github.com/Bogdanp/dramatiq) | **LGPL-3.0-or-later** | **AVOID** | Outside the permissive-only rule and easily replaced |

*Judgement:* in production the object store and cache are the customer's own (any S3-compatible service; any
Redis-protocol service). The platform should depend on the S3 API and the Redis protocol, never on a product.

### 10.9 Trap list (one page for reviewers)

| Trap | Why it bites | Permissive route |
|---|---|---|
| `langgraph-api` / LangGraph Server | Elastic-2.0, and the MIT-licensed CLI pulls it in for local development | FastAPI plus the MIT `langgraph` library |
| `psycopg` under `langgraph-checkpoint-postgres` | LGPL-3.0 | Accept as a documented exception or write a checkpointer on asyncpg (section 14) |
| python-igraph, leidenalg | GPL | NetworkX, rustworkx |
| Neo4j Community | GPL-3.0 | Connector only; Apache AGE if a bundled graph store is needed |
| Memgraph, HashiCorp Vault | BSL 1.1 | Connector/reference only; OpenBao |
| Elasticsearch, Redis 8, FalkorDB | AGPL/SSPL/source-available | OpenSearch, Valkey |
| MinIO, Garage | AGPL (MinIO also archived) | SeaweedFS; customer's S3 |
| Grafana, Metabase, Zingg, Jube, Zitadel | AGPL | Superset, Splink, Tazama, Keycloak; or external use only |
| Marble, Arize Phoenix | Elastic-2.0 | External only; OpenTelemetry plus Langfuse MIT core |
| Highcharts, AG Grid Enterprise, Senzing | Commercial | ECharts, AG Grid Community plus Perspective, Splink |
| elkjs | EPL-2.0 | fcose, dagre |
| Dramatiq | LGPL | Celery, arq, Temporal |
| Open-core `enterprise/` or `ee/` directories (LiteLLM, Langfuse, Metabase, CopilotKit cloud features) | Commercial terms inside an otherwise MIT repository | Import-ban lint rules; use only core packages |
| OpenSanctions data | CC BY-NC 4.0; commercial use needs a paid data licence | Synthetic watchlist in the demo; customer brings a data licence |
| NER and LLM model weights | Each checkpoint has its own terms; some are non-commercial | Admission checklist includes a licence check (section 11) |
| Map tiles | OpenStreetMap data is ODbL with attribution and share-alike duties | Natural Earth for bundled offline maps (section 12) |

---

## 11. Local model weights

The platform does not distribute model weights. Firms pull them. Even so, the documentation, the evaluation stack
and the model-admission process will name models, so the licence position must be part of admission.

**Caution on sources:** the secondary sources found for 2026 model licences disagree with each other on several
model lines. Everything in this table is `[UNVERIFIED]` against the primary licence file unless stated, and must be
checked per checkpoint on the publisher's model card at admission time.

| Family | Reported licence position (secondary sources) | Implication |
|---|---|---|
| Meta Llama | Custom "Llama Community License" with an acceptable-use policy and a very large monthly-active-user threshold; not an open-source licence; some multimodal versions reported as excluding EU-domiciled users ([overview](https://www.secondtalent.com/resources/open-weight-llms/)) | Usable internally by most firms, but legal must read the acceptable-use policy and the EU clause. Not a default recommendation |
| Mistral | Varies by line: smaller models reported as Apache-2.0; larger ones under modified or research/non-production licences in some versions ([overview](https://www.secondtalent.com/resources/open-weight-llms/)) | Admit only the specific Apache-2.0 checkpoints unless the firm holds a commercial licence |
| Qwen (Alibaba) | Most releases reported as Apache-2.0; some flagship or "Max" variants under custom licences ([timeline](https://hidekazu-konishi.com/entry/open_weights_llm_release_history_and_timeline.html)) | Licence is usually fine; firms will separately apply their own third-party and jurisdictional risk policy to the model's origin |
| Google Gemma | Earlier generations under the custom "Gemma Terms of Use"; the latest generation reported by some sources as Apache-2.0, with sources conflicting | Check the card of the exact version |
| Microsoft Phi | Reported consistently as MIT | Low licence risk |
| OpenAI gpt-oss | Reported as Apache-2.0 | Low licence risk |

**Rules (judgement):**

1. The model-admission record (see the model-risk governance document) has a mandatory field for the weight
   licence, its acceptable-use policy, and a link to the exact licence file and checkpoint hash.
2. Project defaults and documentation examples reference only checkpoints under Apache-2.0 or MIT.
3. The same rule applies to NER models used by the PII vault (spaCy pipelines, GLiNER checkpoints) and to any
   embedding model.
4. Project container images never contain weights.

---

## 12. Data licences (watchlists, basemaps, synthetic data)

**Sanctions and PEP data.** yente's code is MIT, but "the OpenSanctions database is licensed under" CC BY-NC 4.0,
and OpenSanctions states that use inside a for-profit business requires a data licence
([OpenSanctions on non-commercial use](https://www.opensanctions.org/docs/commercial/exemption/),
[commercial FAQ](https://www.opensanctions.org/docs/commercial/faq)). Consequences: the project must not ship
OpenSanctions data in images, fixtures or demo datasets; the evaluation stack uses a small **synthetic watchlist**
loaded into yente or the mock screening connector; and documentation tells firms that pointing the screening
connector at real OpenSanctions data requires their own licence. Primary-source lists (for example published
government sanctions lists) have their own terms and should be fetched by the firm, not redistributed by the
project **[needs professional review for any list the project would redistribute]**.

**Basemaps.** MapLibre GL JS is only a renderer. Tile data is the issue. OpenStreetMap data is under the Open
Database License, which requires attribution and has share-alike terms for derived databases
([OSM copyright](https://www.openstreetmap.org/copyright)). The [Protomaps basemaps](https://github.com/protomaps/basemaps)
code is BSD-3-Clause, while tiles built from OSM carry the ODbL. *Recommendation:* bundle a low-zoom,
country-and-city-level basemap built from **Natural Earth**, which is public domain
([terms](https://www.naturalearthdata.com/about/terms-of-use/)); this is what jurisdiction-level financial-crime
analysis needs and it works air-gapped. Offer OSM-derived PMTiles as an optional download with the attribution
control switched on. Never default to a third-party tile server: it would leak which locations an investigator is
looking at.

**Fonts and icons.** Use only SIL Open Font License fonts and MIT/ISC icon sets; record them in the third-party
notices `[UNVERIFIED until the final set is chosen]`.

**Synthetic data seeds.** The licences of AMLSim, the IBM AML dataset, PaySim, SAML-D and similar are assessed in
the synthetic-data document. The rule from this document: nothing under a non-commercial or share-alike data
licence may be shipped inside the repository or images; generated data should be the project's own output.

---

## 13. Licence compliance controls in the build

These are requirements for the architecture and CI/CD documents; listed here so the licence model is enforceable.

1. **Allow-list policy in CI.** A licence scanner over Python and JavaScript lockfiles and container layers with
   an explicit allow-list (MIT, BSD-2/3-Clause, ISC, Apache-2.0, PostgreSQL, Python-2.0, 0BSD, Unlicense/CC0 for
   data, MPL-2.0 only for separately running services) and a hard fail on anything else. Exceptions (such as
   `psycopg`, if accepted) live in a reviewed file with owner, rationale and date.
2. **Deny-list by package name** for known traps regardless of declared licence: `langgraph-api`,
   `ag-grid-enterprise`, `highcharts`, `igraph`, `python-igraph`, `leidenalg`, `dramatiq`, `elkjs`,
   `mapbox-gl` (v2 and later), `redis` server images of version 8 and later.
3. **Import-ban lint rules** for open-core commercial directories (for example LiteLLM's enterprise modules).
4. **SBOM** (CycloneDX or SPDX) generated per release with licence fields populated, published with the release.
5. **Third-party notices**: a generated `THIRD_PARTY_NOTICES` file and preserved Apache `NOTICE` content in every
   image and in the UI's "About" screen.
6. **SPDX headers** in every source file: `SPDX-License-Identifier: LicenseRef-ELLA-NoSale-1.0` for core,
   `Apache-2.0` for SDK code. A REUSE-style check in CI keeps the split in section 9 honest.
7. **Helm chart and Compose defaults contain only BUNDLE-category components.** EXTERNAL components appear only as
   documented, opt-in connection settings.
8. **Quarterly licence re-verification.** Several of the projects audited here changed licence or status within the
   last three years (Redis, Elasticsearch, Vault, MinIO, Kuzu). Re-run this audit each quarter and before each
   release; record the date.

---

## 14. Challenge to baseline decision

> **Challenge to baseline decision 3 and 14 (PostgreSQL checkpointing via `langgraph-checkpoint-postgres`, and
> "all bundled dependencies must be permissive, MPL-2.0-as-library at most").**
>
> **Fact.** `langgraph-checkpoint-postgres` is MIT but depends on `psycopg` version 3, which is LGPL-3.0-only
> ([PyPI metadata](https://pypi.org/project/psycopg/)). LGPL is weak copyleft and is stricter than the baseline's
> stated ceiling.
>
> **Options.**
> (a) Accept a single documented exception. `psycopg` is used unmodified and dynamically imported; the LGPL's
> conditions (the user can replace the library; the library's licence and source availability are preserved) are
> met by an ordinary Python deployment, and the LGPL does not extend to the importing application. It is the
> standard PostgreSQL driver in the Python ecosystem and is accepted by most corporate policies.
> (b) Write a project-owned checkpointer against LangGraph's checkpoint-saver interface using `asyncpg`
> (Apache-2.0). This removes the exception and gives full control of the checkpoint schema (useful for the
> tamper-evident audit design), at the cost of owning and testing persistence code that tracks LangGraph releases.
>
> **Recommendation (judgement).** Take (a) for Phase 0 and the MVP, recorded as the only copyleft exception, with
> counsel confirming that shipping `psycopg` (and the `psycopg-binary` wheel with its bundled client libraries) in
> project container images is compatible with the no-sale licence **[needs professional review]**. Keep (b) as a
> backlog item to pick up if any adopter's policy rejects LGPL or if the audit design needs a custom schema anyway.
>
> **Second, smaller challenge.** The baseline names Arize Phoenix as an optional tracing back end "(check
> licences)". It is Elastic-2.0, so under rule 14 it can be documented as an external option but not shipped.
> Langfuse's MIT core is the only one of the two that could be bundled.
>
> **Third.** Kuzu, listed in the product brief as a candidate, is archived. The baseline's choice of in-process
> NetworkX/rustworkx already avoids it; this just confirms that choice.

---

## 15. Decisions needed from the product owner

| # | Decision | Recommended default |
|---|---|---|
| D1 | Tailored no-sale licence (section 6) or Apache-2.0 + Commons Clause + permission (section 7)? | Tailored licence, subject to counsel |
| D2 | Is the no-sale restriction permanent, or may each release convert to Apache-2.0 after a fixed period (which would allow FSL and the "Fair Source" label)? | Permanent, as the brief states |
| D3 | Confirm the "sell" positions in section 3, especially: paid professional services allowed; managed operation allowed only in the customer's environment; free hosting allowed; consortium cost-recovery by written exception only | As tabled |
| D4 | Who is the licensor and trade mark owner (individual, company, or a small non-profit)? Does "nobody may sell" bind the steward as well? | A dedicated legal entity; yes, via the covenant in section 8 |
| D5 | Split licensing: SDK and reference connectors under Apache-2.0; docs under CC BY 4.0; indicator packs under the core licence? | Yes |
| D6 | CLA (licence grant with steward covenant) plus DCO? | Yes |
| D7 | Accept `psycopg` (LGPL-3.0) as the single documented copyleft exception? | Yes for MVP |
| D8 | Budget for a one-off legal review of the licence text, CLA and trade mark filing before the first public release | Required |

---

## 16. Sources

Licence texts and definitions:

- Open Source Definition: https://opensource.org/osd
- Commons Clause: https://commonsclause.com/
- Elastic License 2.0: https://www.elastic.co/licensing/elastic-license
- n8n Sustainable Use License 1.0: https://github.com/n8n-io/n8n/blob/master/LICENSE.md
- PolyForm licences: https://polyformproject.org/licenses/ and https://github.com/polyformproject/polyform-licenses
- Business Source License 1.1: https://mariadb.com/bsl11/
- Functional Source License 1.1: https://fsl.software/ and https://github.com/getsentry/fsl.software
- Fair Core License 1.0: https://fcl.dev/
- Fair Source definition and licence list: https://fair.io/about/ and https://fair.io/licenses/
- O'Saasy License: https://osaasy.dev/
- Prosperity Public License 3.0.0: https://prosperitylicense.com/versions/3.0.0
- Big Time Public License 2.0.2: https://bigtimelicense.com/versions/2.0.2
- Developer Certificate of Origin: https://developercertificate.org/
- Apache contributor agreements: https://www.apache.org/licenses/contributor-agreements.html
- EU Cyber Resilience Act: https://eur-lex.europa.eu/eli/reg/2024/2847/oj

Commentary (secondary):

- https://ma.tt/2025/12/dhh-open-source/
- https://gaggl.com/blogs/2026-11-13-enclosure-on-a-timer/
- https://try.direct/blog/open-source-or-source-available-in-2026

Project status and data licences:

- Kuzu acquisition and archive: https://macdailynews.com/2026/02/12/apple-acquires-graph-database-maker-kuzu ;
  LadybugDB: https://dbdb.io/db/ladybugdb
- MinIO wind-down: https://linuxiac.com/minio-ends-active-development/
- OpenSanctions licensing: https://www.opensanctions.org/docs/commercial/exemption/ and
  https://www.opensanctions.org/docs/commercial/faq
- Tazama: https://www.digitalpublicgoods.net/r/tazama
- Senzing pricing: https://senzing.com/pricing/senzing-api/
- OpenStreetMap licence: https://www.openstreetmap.org/copyright ; Natural Earth terms:
  https://www.naturalearthdata.com/about/terms-of-use/
- Open-weight model licence overviews (secondary, conflicting):
  https://www.secondtalent.com/resources/open-weight-llms/ and
  https://hidekazu-konishi.com/entry/open_weights_llm_release_history_and_timeline.html

Dependency licences: each repository linked in section 10, licence file read via the GitHub API on 2026-12-06;
Python package metadata from https://pypi.org on the same date.

Not verified from a primary source in this pass (all marked inline): AG Grid's current Community/Enterprise feature
split; Mapbox GL JS licence; `leidenalg` licence; licences of individual spaCy pipelines, GLiNER checkpoints and
LLM weights; registry and foundation policies on non-OSI licences; whether the Elastic License text may be adapted;
the OSM, Natural Earth, DCO, Apache CLA, OSD and EUR-Lex pages were cited from prior knowledge of their content and
not re-fetched today.
