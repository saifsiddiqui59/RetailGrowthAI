# Issue #249 — consolidated Task 3 and Task 4 gate (2026-11-29)

Source proposal, not live acceptance. The seven-item issue tracker stays at 2/7.

One manually dispatched main-only workflow: `.github/workflows/p0249-task3-task4-completion.yml`.
Exact reviewed main SHA and an explicit DEV retained-fixture consent are required.
Offline tests run before any protected environment credentials. The two protected
jobs can run in parallel, with existing live-canary and Y1 release concurrency
groups respectively. The consolidated readback runner rotates only the marked pair once, reuses their signed sessions for all checks, and logs out locally. No account creation, deploy,
queue writes, API valid writes, paid model, GPU, PROD or WineShopPOS.

| Job | Live evidence currently executed | Remaining required evidence |
|---|---|---|
| Task 3 | Retained signed auth parity, invalid writes, private PNG ownership / foreign denial, positive saved campaign parity | Revoked membership, valid POST/PATCH, private signed API downloads, status and job/quota/billing/queue/outbox parity |
| Task 4 | Read-only worker registrations and planning queue inventory | Exclusive eight short Y1 consumers, proven old listener drain, distinct CPU render worker with exclusive queue/lease/poison/rollback and private MP4 proof |

The explicit red completion steps are deliberate until the actual protected full
acceptance runners are implemented and reviewed. Replace each blocked step only
with its corresponding real live verification; never remove it to manufacture
green. Worker inventory success alone cannot prove drain or ownership transfer.
The final job requires all three prerequisite jobs to report success, including
preflight; failure, cancellation or skip cannot mark the gate green. Keep the
original Flex, frontend and retirement unchanged. PR #1197 owns inert 46-function
staging; this workflow does not duplicate it or authorize activation.

When both complete jobs pass on reviewed main, record the exact run and full
hosted evidence on issue #249 before marking tasks 3 and 4 DONE. This source PR
does not close either task and does not dispatch a protected workflow.

## 2026-11-29 follow-up: real hosted failure and guarded repair

Protected #46244544143: both logins and signed fixture scope, private PNG
storage and all 8 invalid writes passed. Signed render status/download
passed for A; poster status failed 503 POSTER_RENDER_NOT_CONFIGURED.
The new config job can explicitly stage ONLY missing CPU poster flags if
the real Flex service is already enabled, exact shared connection and
exclusive potential Flex poster ownership are proven and no conflicting
target settings exist. It does not activate an AI provider, queue consumer,
GPU, new resource or alter Flex. A failed configuration readback or health
attempt restores only the same-run-owned missing settings when safe;
uncertain state blocks and preserves the owner marker. The marker is retained
after success for provenance; a complete prior stage is read-only idempotent,
while a partial or ambiguous stage requires reconciliation.
The separate read-only consent performs no config writes. The release
concurrency group now spans the full workflow; config precedes independent
Task 3 and Task 4 checks. Full acceptance remains intentionally blocked.

Dependency ordering: inert Y1 package (#1197) -> exclusive planner handoff
and deterministic fixture flags -> signed campaign submission by the F2-F4
workstream -> positive signed readback; no circular requirement that full
Task 3 pass before planner activation. Planner activation is not performed
by this poster flag change. Worker and CPU handoff still need implementation.
Original Flex host.json = 20 minutes; classic Y1 short-worker host = 9
minutes (platform cap 10). The existing separate CPU job candidate remains
1380 seconds with 1500-second DB lease and 2100-second queue invisibility.
No timeout change or paid resource has been provisioned.

## Planner handoff lane — protected deployment candidate

The same workflow offers a distinct explicit HANDOFF-PLANNER consent and a
successful inert-46 stage run ID. The planner job does not require successful
poster parity or completed Task 3. It downloads the exact protected stage
receipt and compares actual active private ZIP bytes to its digest, verifies
the current reviewed planner/API source members and exact 9-minute host,
the two retained shops and idle durable queues/jobs, disables only the two
old planning listeners, waits a conservative 1800-second drain window,
then enables only the corresponding Y1 pair and deterministic DEV flags.
Paid Foundry configuration blocks activation. Flex retains the other seven
workers. This is a partial handoff, not full Task 4; no valid campaign POST
is sent by this lane. The F2-F4 owner can use the live receipt to proceed
with its separate single-submission acceptance, provided readiness remains
current. Conditional rollback first pauses the target and waits its 540s
ceiling; any new work, uncertainty, cancellation or setting drift requires
reviewed reconciliation of owned markers. No automated repeat handoff.
An explicit live runtime timeout override beyond the drain bound blocks. Absence of an override is not independent proof of the original deployed host.json; the longer window is a conservative safeguard rather than complete live drain acceptance. No host timeout is changed.
The stage artifact expires after one day; missing artifact or blob access
blocks before any write. The workflow still fails full Task 3/4 acceptance.

## Saved-write and planning reservation/outbox acceptance
Exact retained saved drafts are now checked against signed and service-only
quota reservations, current subscription period, SENT outbox, cleared fenced
claim, no matching poison and reciprocal foreign ledger denial. Explicit
VERIFY-SAVED-WRITES consent also performs a no-op PATCH on each own saved
day after both foreign PATCH denials, then verifies the same campaign and
unchanged ledger. No duplicate campaign POST, membership mutation, rendering,
paid calls or source-based hosted claim. The full gate remains blocked pending
real POST receipt, revoked membership, signed rendered output, remaining workers
and CPU handoff. Prior exact-head #46248319410 and artifact #46248319403 passed;
new source requires fresh exact-head CI.

## Private rendered output readback
The same Task 3 retained sessions now verify real legacy MP4 and poster PNG
status and short-lived signed download URLs against exact fenced output paths
for each saved fixture day. Both shops must have exactly one successful job
of each type; byte digest/length must agree with the direct JWT-authenticated
private object read. No URL, JWT, output bytes or identifier is emitted.
Reciprocal foreign and missing/modified JWT denials apply to both status and
download. No rendering or job submission occurs; format-header checks do
not replace full Task 4 FFprobe/decode and actual worker acceptance. Missing
rendered fixtures fail closed. Source-only; no new hosted run.

## Task 4 protected runtime configuration acceptance
Prior #1198 head 200955f5 passed exact four-job #46249498567 and source
artifact #46249498703. The new read-only gate independently checks exact
38+8 registrations, eight Y1 flags active and corresponding Flex flags
explicitly disabled, legacy long renderer disabled on Flex and absent on
Y1, no duplicate potential consumers, shared exact planning storage. The
separate CPU job is checked by exact DEV ARM identity and reviewed event
configuration: immutable image reference, 1380s timeout, 0 replica retries,
0–1 executions, 1 CPU/2 GiB, exact single queue rule and secret references.
This reports configuration only, never execution, secret-value equality or
drain. A separate protected activation/rollback and live render receipt must
establish active image provenance, actual queue/lease/poison safety and MP4
codec acceptance. No resource creation, key retrieval, paid call or GPU.

Corrected a circular completion prerequisite: the poster parity preflight now
also accepts read-only verification after both poster workers exclusively move
to Y1, but only when both Y1 producer flags already match. It still refuses
missing flags after ownership transfer, split ownership or duplicate consumers.
No new mutation path is authorized by post-handoff readback.

## Revoked membership protected acceptance
Previous exact head 1db27b2b passed 4/4 CI #46250321507 and offline package
#46250321490. A separate explicit VERIFY-REVOKED-VIEWER mode tests ordinary
signed owner invitation of B as a temporary VIEWER of A's synthetic shop,
positive saved campaign/private PNG access, signed revocation and immediate
denial with the same still-valid JWT. It removes the exact observed temporary
row using its creation timestamp and restores the original two-shop isolation.
No service-role membership writes, OWNER/EDITOR grant, customer data, paid
inference or blind grant retry. Lost grant acknowledgement or cancellation
may require reviewed reconciliation; existing relations are never overwritten
or deleted on a later run. Full gate still requires the exact signed campaign
POST receipt from #1193 and combined hosted evidence. No live mutation here.

## Workflow registration blocker repaired
GitHub recorded zero-job failures #46252186360 and #46250317417 for this
manual workflow definition even though separate Part 1 CI and source package
checks passed. GitHub's contexts reference excludes runner from jobs.<id>.env;
move the stage artifact directory to the specific executing step's env.
A regression test checks that no job-level env uses runner/steps/job and
keeps protected manual-only execution. The F2-F4 #1193 consumer has the same
job-env runner scope issue; coordinate its repair with that workstream.
This is a source registration fix, not proof of a deployed worker or successful
dispatch. Do not merge/release based on the old four-job CI alone.

## Critical path: planner-only run releases Feature 2→4
HANDOFF-PLANNER now executes only preflight and the protected planner job.
It does not start poster parity or the two downstream acceptance jobs that
necessarily require campaigns yet to be submitted. The final job checks a
real planner success and both downstream jobs skipped, and explicitly labels
this a partial handoff, Tasks 3/4 OPEN. The F2-F4 consumer already checks the
exact protected preflight and planner job, so it can proceed immediately after
that completed run. All full-gate modes still require both actual Task 3/4
jobs to pass, and their remaining explicit blockers are preserved. No hosted
execution or approval change. Earlier source tests were green; the new head
needs exact CI and successful workflow registration.

## Owner-requested dispatch form defaults
Protected inert stage #46254795341 succeeded at 11443ec9, with both package and
release jobs passing; fresh main #46254641439 passed 4/4. Default the manual
completion workflow to the planner-only handoff and this specific stage ID so
the owner needs to enter only the reviewed current main SHA. The manual action,
protected DEV environment, exact run/digest/source checks, disable/drain and
rollback gates are unchanged. No automatic execution or permission change.
The stage artifact expires; a stale/missing receipt must still fail closed.
This source-only form change requires fresh main CI and does not change the
hosted worker package. Tracker remains 2/7.

## Live planner failure and fixture-only repair
#46256178713 preflight, artifact retrieval, Azure identity and exact active ZIP
verification passed. The planner failed before any settings mutation at the
idle-database gate. Read-only DEV SQL confirmed four shops, only two marked
retained fixture owners; one additional shop has active OWNER membership. All
four durable active-job/outbox counts were zero. No shop deletion, membership
change or global mock enable is acceptable. Repair the retained fixture flag to
authorize the deterministic provider only after the exact existing worker-side
fixture checks, independently of the global mock flag. Require both Flex and
Y1 ordinary mock/Foundry/real-AI configuration OFF before handoff, preserve
normal nonfixture provider behavior, and keep all DEV job/queue idle checks.
The two verified fixture shop rows are selected individually; no customer data
is modified. Existing active ZIP cannot pass revised source verification until
an authorized inert package refresh and fresh successful stage receipt. F2-F4
consumer must require global mock OFF and retained fixture flag ON. No live
activation or rerun in this source patch; do not trigger old default stage ID.

## Protected inert refresh
Prior successful inert stage #46254795341 is still deployed. The refresh
first verifies that exact owner, all nine disable flags, 46 index, no handoff
markers, exclusive Flex listeners and empty planning queues. It then uses the
existing rollback to restore the original 38 HTTP package, followed by the
normal same-run protected 46 build/release and rollback path. Unexpected
ownership or partial activation blocks before mutation. The stage confirmation
is prefilled; only reviewed SHA must be entered. Retain the private release
artifact for three days for the dependent planner receipt. No live operation
in this source change.

## Owner-delegated planner dispatch after successful refresh
Protected inert refresh #46258630570 and fresh main #46258501094 passed.
Owner explicitly requested assistant dispatch. The one-shot source workflow
uses GitHub Actions write permission only, no cloud secrets; pins reviewed
source, waits exact main 4/4, verifies fresh unexpired stage artifact and
latest prior failed dispatch, and issues only the existing protected workflow
with the reviewed SHA and exact new stage. No automatic retries. DEV approval,
active ZIP, drain, single-owner and rollback guards remain in target workflow.
Default stage is refreshed to #46258630570. Dispatch is not activation proof.

## Second planner activation failure: existing provider configuration
Delegated #46261520745 and fresh main #46261520722 passed; actual protected
planner #46261883104 failed before stage digest or any settings mutation with
PAID_OR_INVALID_PLANNER_CONFIGURATION. Historical project-state #72 records
existing Flex-only Foundry configuration and mock=false; current exact setting
presence has not been proven by the sanitized receipt. Do not remove/copy
provider credentials, disable a serving ordinary provider, or activate global
mock just to pass this gate. Add allowlisted per-host configuration categories
(ABSENT/PARTIAL/COMPLETE and flag ON/OFF/INVALID), equality boolean only; no
secret values. The guard remains fail-closed. If existing ordinary provider
is configured, full shared-queue cutover must preserve normal tenant behavior
with an explicitly reviewed cost-controlled provider migration, or use a
separate fixture-only queue with Flex unchanged. Two additional DEV shops are
not test fixtures. No automatic retry, paid calls, GPU or cloud mutations.

### Non-mutating provider inspection
The protected completion gate now also accepts YES-P0249-DEV-TASK3-TASK4-READ-PLANNER-PROFILE.
It retains the exact repository/main/SHA, DEV environment and ARM identity/core
connection checks, returns only a fixed configuration category matrix, skips
package download and all listener/config/database/tenant writes, and explicitly
reports that both tasks remain open. This permits diagnosis without a third
activation attempt. It does not copy or enable a provider. The ordinary provider
must be preserved by the eventual migration; any added paid inference capability
needs separate explicit review and a proven cost guard. No paid test calls.

### Owner-delegated diagnostic dispatch
The default completion-gate mode is now READ-PLANNER-PROFILE, not worker activation. Reuse the existing one-shot bridge with exact new source pins, exact main 4/4, successful stage #46258630570 and latest prior failure #46261883104. Its only dispatch is the protected read-only profile. No activation retry, config change, paid inference, tenant write, or new infrastructure. Existing DEV approval remains intact; tasks 3/4 stay open. Source CI and actual profile receipt are separate evidence.

## Live provider profile confirmed and consolidated migration prerequisite
Protected read-only #46266006114 passed: Flex Foundry COMPLETE, global mock OFF,
Feature2 real AI flag ABSENT, retained flag ABSENT; Y1 all ABSENT, no provider
value match. No live mutation. The existing legacy campaign worker selected a
configured Azure provider without the newer Feature2 spend reservation. Do not
copy credentials and enable that unmetered path on Y1. Source candidate adds a
separate OFF-by-default metered legacy planner flag, existing per-shop budget
RPC, reviewed bounded prices, stable campaign-ID reservation, one network call,
validated usage and settlement; uncertain outcomes keep the reservation and
never retry the paid request. Exact retained fixtures still take their verified
mock-only path before provider construction. No new model/resource, no paid test,
no provider copy, no worker activation. Before actual shared-queue cutover,
consolidate existing-resource credential staging (protected, missing-only,
exact source scope), reviewed cost configuration and live budget capability,
updated inert package, exclusive drain/handoff and all remaining Task3/4 tests.
Do not change Flex until its replacement is safe; Task3/4 remain OPEN.

Offline source artifact #46266551012 correctly rejected an extra bundled module (121 vs maximum 120). Consolidate the transport into the existing Feature2 budget module; no packaging guard relaxation. Tests stay separate, no runtime member added.


### 2026-11-29 — Metered worker failure and deployed-source fence
PR #1218 now handles invalid provider URL as a fenced configuration failure
rather than leaving a claimed job stranded. Metered provider failures are
terminal, retaining any uncertain reservation and preventing a subsequent
queue delivery from attempting the paid call. Injected/offline provider and
existing DB failure handling are otherwise unchanged. Added worker-level
synthetic regressions for invalid origin, uncertain response, and duplicate
delivery. The active ZIP verification also compares the exact budget module,
Foundry provider and pricing helper bytes to reviewed source, with stale-member
negative tests. Previous 8cb33ea offline artifact #46266702285 succeeded; new
exact-head tests and artifact must pass before integration. No provider copy,
rate assumption, protected dispatch, live model call or worker activation.
The current activation guard still deliberately rejects the observed configured
Flex provider. Remaining: verify authoritative existing deployment pricing,
hosted budget RPC capability and shop budgets; guarded protected missing-only
provider staging with exact DEV resource parity and reviewed cost guard;
refresh inert ZIP, exclusive handoff and actual signed saved/write/revocation
and private render proof. Tasks 3/4 and Issue #249 remain open.


## 2026-11-29 — Reconcile main and stage only the existing provider
Previous exact head 77fb534e passed Part 1 CI #46267409857 (4/4) and
offline artifact #46267409885. Main advanced to 4901e0b6 on non-overlapping
Feature3/7 changes. Read-only hosted DB confirms both exact service-only
budget RPCs, zero current approved positive budgets among four DEV shops
and three missing budget rows; no spending or SQL mutation was performed.
The existing completion workflow now has an explicit STAGE-PROVIDER choice,
not a new workflow or automatic release. It requires exact protected scope,
all nine Y1 worker flags disabled, no active paid/global mock flags, exact
successful inert ZIP including metering/activation source, idle durable work,
and the existing exact South India OpenAI S0 account and Standard
GPT-4.1-mini deployment. Reuses the Microsoft public-meter reader; a price
increase or ambiguous meter blocks before mutation. Copies only missing
existing provider settings in a private temporary file with exact readback,
same-run owner marker and conditional rollback; no key retrieval,
new resource, price/cap setting, budget approval or activation. No raw secret
or baseline containing secrets enters argv, logs, artifact or marker.
Existing configured values must be identical; unexpected partial write
requires reconciliation. Provider stage is not a successful worker handoff,
and the fixture-only handoff still rejects configured providers. Real
metered handoff remains gated by an explicitly reviewed price/cap and
authorized budget(s) for ordinary eligible shops. This source patch neither
runs the stage nor changes Flex. Tasks 3/4 stay OPEN.


## 2026-11-29 — Retained-only DEV handoff, no ordinary migration claim
Read-only aggregate SQL (exact DEV project) established four shops, two
verified retained fixtures with current subscriptions, zero other current
subscriptions, and zero approved budgets. The existing Flex provider remains
configured and unchanged; do not stage its credentials before the fixture
handoff. This candidate permits the protected two-listener handoff only with
the exact known Flex provider (or entirely absent), Y1 provider settings and
stage marker absent, and the exact two current subscriptions confirmed
directly by service-role read before writes, repeatedly during the existing
full drain, and after activation. Any additional, missing, ambiguous or
malformed subscription blocks the operation. Existing idle, package, exact
identity, exclusive ownership, rollback and fixture authorization guards
remain. No paid call, new account, subscription, budget, or global mock flag.
Only a temporary retained-fixture integration lane; do not admit ordinary
DEV subscriptions or switch frontend traffic while this lane is active.
If eligibility changes, reconcile and restore Flex or complete separately
authorized metered migration. This cannot certify ordinary planner parity,
full Tasks 3/4, cutover or retirement. The exact activation-only step name
is restored for the F2→F4 receipt consumer; read-only/staging runs cannot
satisfy its activation step. F2→F4 owner must also recheck subscription scope
before test writes. Source-only until CI, main and protected live receipts.



## 2026-11-29 — Failed refresh #46272652720
#1218 merged 5d6cc8c4; exact main Part 1 #46272398097 passed 4/4.
Protected refresh #46272652720 built and verified the package, but prepare
failed before publish; both rollback jobs failed. Root code defect: prior
stage owner was hard-coded to 46254795341, although 46258630570 is a newer
verified successful protected main stage (b5414620, attempt 1). The failure
logs omit the exact internal exception, so actual live owner/readback is
still required. Fix recognizes these two independently verified prior stage
IDs only (never the failed run), reuses all exact inert index, nine disable
flags, shared queue idle, Flex ownership and health checks before restoring
the original 38 baseline. A failed new prepare must not write/remove the
previous stage's markers: rollback can confirm an intact verified prior
inert state without mutation. Unknown/partially active owners remain blocked.
Add fixed allowlisted failure codes, never log credentials or package URLs.
No additional workflow, deployment, worker activation, paid call or Flex
mutation. Re-run the existing protected staging only after exact source CI
and main acceptance; planner handoff still separate.


## 2026-11-29 — Owner-requested simplified handoff
Protected stage #46275139568 passed, exact main 4d04b149 passed 4/4. Handoff #46282704867 used the obsolete default 46258630570 and stopped before mutation; no activation receipt. Owner explicitly requested correct defaults and automatic dispatch. Update the existing manual workflow's default mode and stage ID, and reuse the existing pinned one-shot dispatch bridge with the exact stage and previous failed run. Bridge waits for exact main four-job CI, checks stage artifact/provenance and absence of duplicate dispatch, then submits the protected workflow with current reviewed SHA. Existing DEV environment, tenant scope, idle queues, active ZIP and drain guards remain mandatory. No new workflow or hosted acceptance claim.


## Consolidated remaining acceptance batch (owner-requested)
Reuse the existing Task3/4 workflow. The new default is CONSOLIDATED-READBACK, not another handoff replay. After exact source preflight it stages only verified missing existing CPU poster flags, then independently runs signed two-shop auth/media/negative API/saved campaign/ledger/PATCH/revoked viewer/private download readback and worker/CPU configuration checks. No further individual diagnostic workflows. Both signed mutations require successful config and security/tenant prechecks and attempt 1; missing later render outputs no longer suppress an earlier safe revoked-viewer test. The existing planner handoff run remains untouched. Do not dispatch this final batch until the F2-F4 Task5 signed POST and Task6 native CPU output prerequisites and worker handoff receipts are ready. Preserve explicit full-acceptance failure gates until real POST, worker drain, active CPU execution and MP4 acceptance evidence is implemented. No duplicate F2-F4 source, no GPU, ordinary traffic, Flex retirement, or false green. This is a source consolidation, not completed Task3/4.


## Handoff failure #46284484705 — recovery in the same consolidated PR
Exact stage receipt, current fixture-only subscriptions and all durable idle checks passed; the protected run disabled the Flex pair and repeatedly confirmed idle through 16:43:56Z, then failed before the full 1800-second drain. A subsequent idle check omitted the fixture scope, consistent with rollback, but no exact rollback or error receipt was emitted. Actual live ownership remains unverified. Add bounded read-only retries for transient inventory/network failures only; never retry a mutation, drift, nonempty queue or scope violation. Emit fixed failure and exact rollback receipts. If the exact failed run left Flex-only pause markers, the same protected handoff can restore only that known run's saved pair flags after independent run provenance, exact inert Y1, queue/ownership, active ZIP and idle checks; ambiguous/active Y1 state is blocked. Fresh full drain required after restoration. No new workflow or automatic replay of the failed attempt; no full task acceptance claim.


## 2026-11-30 — successful protected planner and remaining six-worker batch
Protected #46311874968 passed: 1800s drain, exclusive two planning listeners, exact retained subscription scope and no paid provider activation. Preserve this receipt and do not restage or replay the planner. New source lane HANDOFF-REMAINING-SHORT in the same completion workflow verifies that exact successful planner step and latest successful actual F2-F4 Task5 protected step before mutation; no fallback to old green runs. Checks stage #46275139568 exact active ZIP digest, exact current six-worker source members, all queues (planning, legacy reel and poison, poster) idle, durable fixture scope, existing poster flags, all eight short and long ownership. Main has newer metering source not in deployed ZIP: this lane verifies the historical exact stage and current six-worker sources; existing planner verifier remains unchanged for other callers. Optional notification and trend collection must be OFF on both hosts; no copying provider secrets or activating paid/externally enabled collection. Missing-only poster parity can stage in same job; old six disabled in one write, full 1800s drain then new six enabled together; exact readback and bounded rollback, preserve the two planner markers and long renderer on Flex. Ambiguous state blocks, no mutation replay. Private poster outbox and timer execution are not independently proven by idle public jobs; this is partial worker ownership proof, not full Task4. No CPU image/resource activation, hosted Task3/4 acceptance, frontend switch or retirement. Legacy separate CPU candidate still needs actual digest-pinned published image, scoped existing Container Apps environment, secret provenance and protected exclusive long-worker handoff/execution; do not conflate with F4 native render worker. Current source CI pending.

The existing protected Task5 consumer can use the explicit Y1 `verify_retained_fixture_stage_receipt` helper for the exact known stage and active fixture-only owner. It binds the two older credit-related members to their reviewed stage Git blob identities and all remaining planner members to current source, in addition to the whole active ZIP digest. The default verifier still requires exact current source. This helper is not permission for paid inference or an alternate stage, and the F2-F4 lead must independently verify exclusive worker ownership/current fixture subscriptions before any POST. The config job also shares the existing DEV live-canary lock so fixture/worker writes cannot overlap another protected test. No separate workflow.


## 2026-11-30 — Remaining-short migration failure and approved free RSS parity
Protected run #46373958116 failed before any settings mutation: successful planner/Task5 receipts, exact live Y1 identity and active ZIP were verified, then SHORT_PROVIDER_OR_TIMER_MODE_UNVERIFIED. PROJECT_STATE documents existing DEV daily free Google RSS collection, YouTube and SMTP OFF. The previous guard wrongly required even this existing collector to be off. The correction emits only fixed per-host timer categories, requires notification and YouTube OFF and no target YouTube credential, rejects unexpected/noncanonical configuration, and permits the existing exact enabled free RSS collector only. Existing Y1 flags can be enabled in the same post-drain write as its listener, never before. No credentials copied, no new paid source, no SMTP, no change to old flags; exact target baseline includes both free flags for guarded restoration. If live flags differ from this documented profile the workflow remains blocked. Existing protected workflow, stage and Task5 receipt unchanged. No hosted migration claimed.


## 2026-11-30 — Exact deployed member reconciliation
Protected #46379857201 failed at SHORT_ACTIVE_SOURCE_DRIFT before mutations. Planner/Task5 receipts and Y1 resource verification passed. Compared stage 4d04b1497c77d44089181a24f539cca4a5e68684 with failing main b482f286cf6f9e3fa4f7ae303f702c085cf5bfa7 and current main: among the six-worker checked members, only admin_store.py differs (stage blob 61de1a8f77e89d1447bf16be75054fc9914c06d1 versus current e8b5148cc327c4d5cc9b3e5e39ab738d4945fa78; two later F3 VTON RPC allowlist additions). Pin only that exact reviewed historical blob within the existing fixed stage SHA, protected receipt and full ZIP SHA256 verification. Other checked members still require exact current bytes; mismatch emits only fixed member name. No arbitrary source exception, paid feature activation, package replacement, or Task5/planner replay. Tests cover exact historical member, tampering and unrelated member drift. Hosted free RSS profile, remaining short handoff and CPU release remain unverified.


## 2026-11-30 — Parallel CPU image evidence and private output acceptance
While the protected remaining-short handoff #46389977083 runs, extend the existing credential-free CPU image smoke (no new workflow, registry publishing or Azure mutation) to retain the exact tested local image archive with source SHA, base digest, local image ID, Debian/Python package inventories and archive SHA256 for one day. Local image ID/archive SHA are not a deployable registry manifest digest; a later protected publication must revalidate exact source and archive and read the registry digest. No new registry or environment authorized. Extend the existing legacy Task3 private readback to probe actual bounded signed/authenticated MP4 bytes in temporary private storage with FFprobe restricted to local MOV/MP4; require precisely one 1080x1920 H264 stream, one AAC stream and 30s duration within existing tolerance. Same SHA byte parity, tenant denials, no retained customer media, and full acceptance fail-closed remain. Stream metadata is not full decode or hosted proof. Dedicated Central India environment/registry, digest publication, inert job provisioning and exclusive long renderer handoff remain pending. No live changes during short-worker migration.


## 2026-11-30 — Consolidated dedicated long CPU release candidate
Hosted #46389977083 passed at ac2bfda26a6aa152a5e0e06bf2b23e0eb9ed2140: exact stage, completed full 1800s drain, zero queues, free RSS and poster parity, all eight short exclusive; long remains Flex. Do not replay. Extend existing Task3/4 workflow with explicit HANDOFF-LONG-CPU mode: same-run unprivileged fixed-base/date-snapshot image build and offline smoke, SHA-verified archive, protected existing dedicated Central India Consumption-only environment, existing ACR and user-assigned identity with exact preexisting AcrPull (tags app=RetailGrowthAI, environment=dev, purpose=p0249-cpu-render), verify exact retained DEV credentials and exclusive short receipt, publish unique tag once and pull by returned digest to verify same image ID, create only exact inert manual job, verify config/secret values and no executions, disable only Flex long listener, 1800s drain with exact settings and queue/lease checks, then activate same job with one execution maximum, 1380s timeout, zero replica retries. Unknown event mutation leaves Flex disabled and requires read-only reconciliation, never blind replay. No registry/environment/role creation, no GPU, no new workflow, no source or infrastructure claim from offline CI. Current existing infrastructure is not yet verified; missing tagged resources or RBAC block before mutation. Full Task3/4 remains open until actual signed private render/poster outputs and remaining hosted acceptance receipts. Official Azure REST Jobs 2026-01-01 and ACR managed identity documentation underpin the job and pull configuration. Snapshot date is a release candidate and must pass actual image CI; no mutable fallback.

## 2026-11-30 — Actual-image legacy CPU worker acceptance, offline
Existing #1238 now requires the real 30-second 1080x1920 H.264/AAC renderer and real private-media upload/checksum readback adapter inside the nonroot, network-disabled image, with 1 CPU/2 GiB and synthetic in-memory queue, claims and object transport. Verify exact upload→readback→fenced completion→ACK order and output codecs. This is offline only; does not create fixture media in DEV or reserve quota, and does not replace protected CPU handoff, actual signed hosted POST/PATCH, private download or Task 6 native-F4 proof. No new workflow; current CI is pending for this candidate.

## 2026-11-30 — Single consolidated release sheet (Tasks 3 and 4)
One existing PR #1238, one existing protected workflow, no extra PR or workflow. Do not replay completed stage/planner/short-worker/Task5 steps. This candidate requires source CI and image smoke green before protected dispatch.

| Sequence | Work item and acceptance | Evidence/status at this checkpoint |
|---|---|---|
| 1 | 38 HTTP, secure connections, planner and six remaining short workers | Existing live receipts #46234022837, #46311874968, #46389977083; preserve all eight workers. |
| 2 | Exact-head four jobs, source archive, actual nonroot 30s CPU image smoke under 1 CPU/2 GiB | Previous head smoke #46445185860 passed; rerun all on final combined head. |
| 3 | Dedicated tagged DEV Central India Consumption environment, existing ACR and pull identity/RBAC, exact secrets, digest publish | Protected preflight; stop before cloud writes if any required resource absent. No resource provisioning by this lane. |
| 4 | Inert exact job, Flex disable, 1800s drain, zero queues/leases, single event consumer | Existing release code; same-run guarded activation and rollback before uncertain event write; never replay uncertain mutation. |
| 5 | Signed two-shop auth, private source PNG, positive saved campaign, same-day PATCH, reciprocal denials and temporary viewer revoke | Existing Task3 runner invoked once inside same protected config job, after CPU activation. |
| 6 | Valid signed legacy render, CPU poster draft and poster job per shop; foreign POST denial; durable job IDs | New bounded one-shot retained-pair acceptance. Create-only private permits, no duplicate attempts, no preexisting render reservation; preserve second render unit for native F4. |
| 7 | Actual two MP4 and two PNG outputs, status, private signed vs authenticated byte digest, codec/size/tenant checks | Same protected job, bounded GET polling; no public media. |
| 8 | Legacy render single quota, exact SENT outbox, cleared claim, one attempt/no poison, exact CPU execution digest and end state, final queue/ownership/credential readbacks | Same protected job. Execution inventory checked against Microsoft ARM Jobs Executions List 2026-01-01; correlation by newly activated exclusive worker and exact retained scope, not a per-message ARM log. |
| 9 | Full closure evidence | Still require actual protected run, private poster outbox/credit evidence and explicit final review of safe rollback/poison controls (offline negative tests, not deliberately injecting live failures). Native F4 release/Task6 and frontend cutover are separate from legacy Task4. |
| 10 | Azure handoff | Only after fresh final-head CI and protected DEV approval; existing HANDOFF-LONG-CPU mode carries build, deployment and signed acceptance in one run. If stage or post-activation acceptance fails, retain exact owner markers and reconcile read-only before any retry. |

No automatic reactivation of Flex after a possible event write. No hosted task completion claimed by source tests, no GPU, paid models, PROD or WineShopPOS. No new workflow. 

## 2026-11-30 — final consolidated poster accounting and private outbox gate
Live connector read-only inspection: credit_controls/credit_reservations are not installed; poster_jobs, poster_outbox and render_jobs are all empty. Existing service role has private schema USAGE and poster_outbox SELECT; authenticated does not. Existing poster request RPC enforces active subscription and one job per revision. Do not activate the separate credit pilot. The existing protected workflow now defaults to HANDOFF-LONG-CPU, uses the existing scoped RETAIL_SUPABASE_ACCESS_TOKEN only with the official project-specific read-only management endpoint if present, verifies private outbox access/idle profile before Azure writes and terminal exact one SENT event, cleared lease, exact one successful job/revision and signed subscription after completion. If credit is installed by the separate owner, verify stable profile and enabled exact charged reservation or disabled no charge. Missing protected PAT leaves explicit independent connector readback required, not a fake success or new public RPC; no secret escalation, no deployment of credit candidate, no new workflow. Use the already-connected DEV read-only SQL after hosted run to independently verify both retained fixture poster outboxes and credit profile. Final issue closure requires actual run receipts. Task5 Y1 frontend switch stays separate and must wait for confirmed Tasks3/4.

## 2026-11-30 — protected CPU release prewrite failure and scoped discovery repair
Protected #46464893999 (config job #142011718351) failed at CPU_EXISTING_ENVIRONMENT_NOT_UNIQUE before image publish or any Azure mutation, after exact site, eight-short receipt, retained fixtures, subscription scope and zero queues. Preflight and same-run CPU image passed. Main #46452739109 4/4 passed. The old selection stopped at the first resource category, preventing visibility into registry/identity. This source batch distinguishes missing/ambiguous resources, normalizes case-insensitive Azure tag keys with collision rejection, validates exact RG/subscription IDs before output, and reports all three classes with only scoped names and predicates. It does not adopt untagged, wrong-region or foreign resources. Existing protected read-only inventory workflow gains a single main-push audit path restricted to its own changed file and merge title prefix `audit(dev): #249 CPU infrastructure`; this reads only, retains DEV environment/OIDC, and never invokes release/publish/activation. Manual dispatch remains supported. Subsequent HANDOFF-LONG-CPU uses the same complete inventory before writes. No new Azure resources or IAM rights, no GPU, no paid ACR approval assumed. If no suitable resources exist, determine exact missing components and obtain scoped cost approval for new billed infrastructure rather than pretending existing resources are present. #1238 is merged; this is one follow-up batch, not a new workflow. Tasks3/4 remain OPEN until actual hosted receipts; do not replay eight short handoff.

### CI repair — protected target remains manual-only
CI #46483842580: 3278 passed, one failed: existing `InventoryRefreshContract.test_protected_target_unmodified` prohibits push on the protected inventory target. Restore manual-only trigger and exact dispatch SHA in source and tests (including rejecting push in the inventory entry point). Reuse existing previously authorized one-shot owner-delegated inventory bridge; retain no-cloud-credentials boundary, pin the actual updated inventory/CPU source and test blobs, verify exact main four-job CI and both historical successful dispatches #46237445568 and #46244543579, check current main, then request the protected read-only target only once. No deploy workflow dispatch, no approval bypass, and no new workflow. This supersedes the direct main-push inventory description above. No cloud resources have been created; GPU off.

Pre-merge #1246 review: exact head b612135c 4/4 #46488455152, CPU #46488455343 and HTTP #46488455103 passed. Detected stale ownership helper pin (old 2071f200, current ef8a9795); inspected historical vs current diff: adds exact three migration queues to existing allowlist and fixture-only planner flag evidence, no write code. Updated bridge pin and its contract; new regression checks every pinned Git blob SHA against actual checkout bytes before protected dispatch. Fresh exact-head CI required; no live inventory yet.

## 2026-12-01 — actual inventory and consolidated provisioning candidate
Protected read-only #46501659830 at 133a03ce passed: eight short owners exclusive, long still Flex, planning queues zero, no unknown Y1 index. Only environment is F5 East US GPU quota probe (not eligible); zero registries and identities. No resource writes. Proposed dedicated Central India Consumption environment (logs none), Basic ACR, dedicated managed identity, registry-scoped AcrPull and exact existing OIDC publisher AcrPush only. The same protected HANDOFF-LONG-CPU lane can provision only with explicit cost checkbox (default false), verify historical inventory receipt, live zero eligible and no other registry/identity, exact ARM five-create what-if, exact subscription/RG and safe global name, no partial replay. Then discover, publish, inert job, drain, exclusive activation, signed two-shop output checks. Basic ACR is recurring cost; Container Apps usage may exceed monthly grant. No GPU, no PROD, no WineShopPOS. ARM validation/permissions can block; partial mutation requires read-only reconciliation. Frontend remains gated on complete hosted acceptance and a reviewed rollback candidate.

Same workflow now builds and retains verified Y1 and Flex rollback frontend artifacts in parallel with CPU build (reuses #1177 local verifier; no separate offline workflow). No customer switch from build alone. Task 5 live upload and rollback gate require actual full hosted output/accounting proof and protected exact existing SWA checks; do not silently mark complete or enable F4 submissions pending its distinct native worker acceptance.

Task 5 same-run source now includes protected SWA exact site/free tier and same-run private outbox/billing proof gate, source/digest checked Y1/Flex artifact, latest-main check, owner/queue/connection/flag readbacks, upload pinned action with build skipped, exact served JS/HTML artifact verification, bounded one-time same-source Flex origin rollback only after confirmed upload and failed served check (uncertain upload is read-only reconcile, never replay). Not byte-identical historical rollback; no Flex retirement. Reuses existing RETAIL_SUPABASE_DB_URL if present with exact project-specific direct/session pooler, verified TLS, allowlisted SELECTs only, canonical UUID parameters, read-only transaction and rollback; no new public RPC or secret provisioning, existing protected PAT fallback. No DB migration or write by private billing verifier. If neither credential is accessible, preserve CPU output receipts for independent connector readback; Task5 remains blocked and CPU handoff must not repeat. Both actual rendered job and frontend receipts required before closure.

Post-merge #1248 at 88f5e328: GitHub workflow definition run #46512279557 failed before any jobs were created. Source review found the unquoted YAML step name `Task 5 gate: recheck ...` (colon-space mapping separator). Correct the scalar and add a regression; no runtime or cloud attempt occurred. Fresh exact-head and main CI plus GitHub workflow registration required before protected dispatch. Tasks 3/4/5 remain OPEN.

## 2026-12-01 — owner cost correction: private GHCR, no paid ACR
GHCR image storage/bandwidth currently free per GitHub billing docs; Azure Consumption usage may still incur charges. Supersedes ACR design. No ACR, managed identity or role assignment creation. Exact one-create Central India Consumption environment (logs none) after CPU consent; protected workflow uses repo GITHUB_TOKEN packages:write only for reviewed same-run image publish, separate persistent owner classic read:packages-only PAT in dev secret RGAI_GHCR_PULL_TOKEN, exact private package and independent immutable pull verification. Azure stores registry token as passwordSecretRef, never in runtime env or argv. Missing/expired token blocks before publish and provisioning. Existing 8+1 ownership, signed two-shop and SWA acceptance unchanged; no replay, no GPU. Hosted deployment still unverified.


## 2026-12-01 — Mobile dispatch form
Owner requested removal of the long Task 5 checkbox to allow SHA entry on iOS. SHA is first; the long CPU consolidated mode always requires same-run private acceptance and served Y1 verification for Task 5. Other modes remain unchanged. Explicit DEV Consumption cost consent remains unchecked by default; protected environment, exact main SHA, rollback and no-replay safeguards remain. No deployment triggered by this source change.


## 2026-12-01 — Actual consolidated run frontend dependency failure
Run #46521469453 on 70598273 passed preflight but frontend build failed npm EUSAGE: frontend/package-lock.json does not exist on main. No protected config can run with failed frontend build. Correct by resolving one run-local lock when missing, npm ci from that lock, retain lock with both verified origin artifacts and require no lock drift; this is same-run dependency consistency, not a committed reproducibility lock. Reuse the consolidated workflow on PRs for the credential-free actual dual build only; all protected and CPU release jobs remain dispatch-only. This closes the missing real-build CI gap previously identified by open #1177; do not merge its stale duplicate workflow. No changes to cost consent, mobile form, acceptance, rollback or GHCR.

Offline PR run #46521865935: both real Vite builds completed; the Y1 graph verifier failed without a specific reason. Retain all checks and add allowlisted failure codes, never raw bundle bytes, arbitrary errors or secrets. Mandatory CI #46521865768 passed 4/4. Original protected run #46521469453 completed failed with config skipped and CPU build successful; no Azure release or token validation occurred.

Latest offline run #46523236898 reported PRIVILEGED_FRONTEND_SETTING. Inspected two actual browser clients: they explicitly reject project API key prefixes as bearer JWTs, but the literal secret prefix triggers the intentionally strict bundle scanner. Express the identical anchored prefix rejection as a regex in both clients; existing browser tests prove secret and publishable keys never reach HTTP. No scanner relaxation, no secret value added, no change to access control. Mandatory CI #46523236852 4/4 passed before this update. Actual artifact verification must still pass before protected dispatch.


## 2026-12-01 — protected prerequisites failure and independent DEV profile
Run #46525550011 at 999850c0 passed preflight, real dual frontend, and CPU image; protected config failed immediately after Y1 ARM scope proof, before the infrastructure/publish steps. Log shows RGAI_GHCR_PULL_TOKEN empty and existing RETAIL_SUPABASE_DB_URL populated (masked), management PAT absent. Exact preflight billing failure category was previously swallowed. Independent read-only Supabase query on project jeearzffnjbvghwjjjrf confirmed credit_installed=false, browser_read=false, anon_read=false, service_read=true, pending=0; this does NOT prove runner connectivity. No schema changes. Report both read-only prerequisite outcomes with fixed codes before any publish/infra/handoff; consolidated frontend now requires a configured full private profile before ownership changes. Permit only optional sslmode=require/verify-full URI forms while forcing verify-full and exact DEV session host/port (no proof that SSL query caused prior failure). No token, credential scope or host verification relaxed. Missing GHCR read:packages secret must be restored in protected dev environment by owner; no bypass. Fresh main CI #46525311563 4/4 verified. No task boxes checked.

Owner corrected the protected workflow reference to the actual existing `RGAI_GHCR_TOKEN` secret in commit 27d85499. Exact CI #46527596143 Python failures are the old regression assertion and two stale inventory bridge blob pins. Refresh exact source-byte pins and matching assertions, without altering the bridge trigger, historical-run checks, target, permissions or protected environment. Other offline runs #46527596216, #46527596160 and #46527596205 succeeded. No protected retry authorized from this patch alone.


## 2026-12-01 — credential format investigation, not password reset
Protected #46583919421 at 35441e89: both builds and preflight passed; GHCR API owner/scope combined check and DB URI scope check failed before publish/provision. The password was never tested. Owner reports existing credentials are correct. Official Supabase connection docs support aws-[INDEX]-[REGION] shared pooler hostnames and 5432 session/6543 transaction ports; existing code hardcoded index 0 and session only. The fixed allowlisted SELECTs use a single explicit read-only transaction, no prepared statements. Accept the documented indexed shared DEV-region pooler variants with exact project username, approved ports and verify-full TLS; keep foreign host/project and unsafe URI options denied. Separate fixed reason codes for host/user/port/options/password format and GHCR owner/missing/extra scope. No relaxation of long-lived token least privilege, no secret reset, no DB write or cloud mutation. Actual URI format and actual token scopes still unknown until protected run. Docs: https://supabase.com/docs/guides/database/connecting-to-postgres and https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry.


## 2026-12-01 — reuse legacy protected connection normalization
Protected #46589406956 on 44daa174 passed preflight and both builds; blocked before publishing with CPU_GHCR_READ_PACKAGES_SCOPE_MISSING and POSTER_PRIVATE_DB_HOST_INVALID. Owner confirmed the actual DEV shared pooler host, user, and port 6543, and corrected PAT scopes in GitHub UI (live scope verification pending). Existing DB secret is unchanged and owner no longer has the password. Reuse the established exact-prefix/exact-suffix password normalization from dev-supabase-db-connect-dryrun-once.yml for the documented exact shared endpoint and both already accepted ports; retain project-bound username, host, TLS, query allowlist, read-only SQL and no credential logging. Restore actual NUL rejection. Add synthetic raw/encoded reserved-character, whitespace and negative cases. This is a compatibility hypothesis; existing encrypted value cannot be read and hosted auth is unproven. No database or Azure changes, no secret reset, no GPU. Next verify exact-head and main CI before a single manually authorized protected run.


## 2026-12-01 — automatic public Supabase CA and sanitized SQL diagnostics
Protected #46598154117 on edace50c: preflight and CPU/frontend builds passed, GHCR preflight PASS after owner scope correction; DB URI now parses but read-only psql failed. No Azure publish/provision/handoff occurred. Supabase documentation requires provider CA for verify-full (https://supabase.com/docs/guides/platform/ssl-enforcement); certificate source https://supabase-downloads.s3-ap-southeast-1.amazonaws.com/prod/ssl/prod-ca-2021.crt and published DER SHA256 807025ad50d4ed219d2c9c7d299c004f824eb00cf7f65afef607d07b72e6cafa. Fetch over HTTPS without redirects, bound bytes, verify exact root fingerprint, write only disposable CA file and preserve verify-full. No secret sent to certificate endpoint. Add fixed psql failure categories, no raw stderr or arbitrary SQL, preserve explicit read-only and startup defense. Public CA URL availability and actual TLS/DB authentication are unverified in the protected runner; previous error is not proven to be TLS. No password reset, infrastructure change, paid call, GPU or WineShopPOS. One source batch and CI before protected retry.


## 2026-12-01 — existing management read-only lane preferred
Protected #46606244475: GHCR PASS, certificate download and fingerprint passed, PostgreSQL authentication failed. No infrastructure change. Owner reports existing RETAIL_SUPABASE_ACCESS_TOKEN added with read/write access; actual encrypted token and scope are not visible. Prefer existing configured Management API credential for the already implemented exact DEV /database/query/read-only endpoint; keep fixed query/parameter allowlist, no redirects, no fallback on denial, unchanged existing database secret. The official endpoint runs as supabase_read_only_user and needs database_read only (https://supabase.com/docs/reference/api/v1-read-only-query); recommend narrower DEV-only read credential because broader owner permissions are unnecessary. Connected DEV read-only catalog query confirmed reader role exists and has private schema USAGE and poster_outbox SELECT; credit tables not installed at observation. This is not proof of the saved GitHub token or hosted endpoint. Add regression for preference, parameterization, denial without fallback and no raw error logging. No DB grants, schema changes, GPU, Azure or WineShopPOS changes. Protected authentication and billing profile remain required.
