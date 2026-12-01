# Isolated Nonpayment Publisher — source proposal only

This owner-only manual enrollment workflow is not a routine owner signing workflow.
It enables one independently adopted run only; it does not grant a reusable dispatch
capability. The existing signing workflow and its normal owner route remain unchanged.

**Do not merge/enable or enter any PEM until the exact reviewed private Control
launcher dependencies, independently verified Environment protection, one-repo
read-only App enrollment, budget, compatible signed baseline and actual owner
acceptance are established.** Do not use ordinary repository secrets.

## Protected enrollment boundary

- POS public repository, standard GitHub-hosted runner, fixed main-only
  workflow and owner identity. Establish Environment
  `pos-nonpayment-publisher`, main-only deployments, required owner review,
  no admin bypass; confirm the owner can approve the single pre-enrolled job.
  Owner must independently verify actual settings, not infer protection from YAML.
- Only after approved real enrollment, set Environment variable
  `RCAT_NONPAYMENT_PUBLISHER_ARMED=one-shot-v1` and Environment secrets
  `RCAT_PUBLISHER_CONFIG`, `RCAT_PUBLISHER_PEM`, `RCAT_CONTROL_READER_PEM`.
  Privileged PEMs never go in the POS repository, issue, chat or general Stage host.
- Configuration is owner-protected and not derived from the current Issue/run.
  It contains exact reviewed private Control main SHA; distinct read App
  ID/installation/slug/bot ID; actual Issue number; adopted policy/identity/
  hosted-run objects and independently enrolled canonical SHA-256 pins.
  It also carries an actual independently checked quota observation scoped to
  the one hosted run. See the accompanying private Control policy source for
  authorization schemas; do not fill the values with invented fixtures.
- The reader must be a separate private one-repo App with Contents read,
  Issues read and Metadata read only; verify actual underlying selected repo
  and identity before enrollment. Launcher verifies the permission set and
  restricted token recipient, then revokes it. The existing publisher App
  receives no additional capability. The job's own POS token is read-only.
- Standard public runner compute is free per GitHub's billing documentation.
  Artifact storage and signing inputs must fit genuinely available included
  quota; actual owner evidence of a zero-overage hard stop and headroom is
  required. The launcher checks freshness and scope twice, not a live billing
  API. No billing credentials are granted. No real run without verified cap.
- A single successful publication produces one signed original-byte receipt
  artifact, retained one day; it contains only scoped hashes, IDs and signature,
  never the private Issue body, PEM, private repo files or token. An independent
  Stage intake must verify these exact bytes and the enrolled public key;
  artifact publication alone is NOT a deployment or runtime acceptance.
- Absent, expired, mismatched or uncertain enrollment/dispatch refuses. Never
  rotate the hosted run pin to retry. No additional server, payment, production,
  general API proxy, schedule or automatic retry.

The tests exercise refusal and exact context in ordinary PR CI, not a trial
publication. Actual Environment settings, credentials, quota and compatible
baseline are deliberately not provisioned by this source.
