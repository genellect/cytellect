# Git-driven publication

The normal release path is feature branch → pull request → required CI → merge into main → Vercel automatic production deployment. The staging environment of the web application will also follow the merge automatically, and its production environment has manual steps ([implementation plan](drafts/cloud-migration/plan.md), Japanese); neither exists yet. Permission to merge into `main` is also permission for every production deployment and distribution of the merged content, so no deployment asks for another approval after the merge ([team rules, section 7](team-development.md#7-production-release-and-distribution)). Never use an uncommitted working directory as the production source. A successful merge, Vercel build, hosted browser check, analysis-server acceptance and scientific validation are distinct states.

Vercel project cytellect is connected to genellect/cytellect with apps/web as root, Node 24, pnpm frozen install and pnpm build. The production branch is main. Preview deployments are built for `feat/**`, `fix/**` and other review branches; `apps/web/vercel.json` turns them off for `claude/**`, `codex/**`, `chore/**`, `docs/**` and `test/**` so agent and documentation branches do not use up the daily deployment limit. Use Git integration rather than copying a local CLI token into CI secrets. The GitHub App is authorized only for this repository.

The initial bootstrap deployed a clean archive of f172afbf4396a8a4fb6be839435af375fc9f03bf via CLI to establish the account/project connection. Vercel assigned that first deployment to production automatically. Record this one-time bootstrap separately; subsequent production publication must follow main. Public URL: https://cytellect.vercel.app/demo . At bootstrap it serves only cleared published microscopy and recorded results. It does not expose a public analysis API or accept private images.

CI checks Python lint/types/numerical/API/security tests, generated contracts, Web checks/build, real pinned Fiji on Linux, browser workflow and Compose configuration. A Compose configuration check is not a container startup test. No research images or credentials enter CI logs/artifacts. Synthetic inputs are confined to deterministic/internal workflow tests; public viewer uses registered published images.

After merge, verify the deployment commit SHA equals main, build state is READY, then run hosted public Desktop/Mobile tests. When an analysis host exists, repeat the private access/upload/edit/statistics/export/expiry checks on that host before inviting researchers. Roll back by reverting the release commit through the same Git workflow. Emergency alias rollback must be recorded and followed by a matching Git revert.

## Where the analysis runs

The PC editions (Windows and Docker) run the API and the Fiji worker on the researcher's computer. The web application follows the [cloud migration plan](drafts/cloud-migration/plan.md) (Japanese); its environments do not exist yet. `compose.yaml` is for a laboratory that runs Cytellect on its own server; [security](security.md#public-host) describes the settings and the checks. The comparison of always-on hosts from October 2026, and the provisioning steps written for one, are kept in the [archive](archive/hosting-comparison-2026-10-03.md).

## Research-workflow publication checkpoints

PR #10 published the revised landing page and no-upload planning guide as main
0a2d6ff1ea263b3980a9288f6e08eba3a185a918. PR #11 published the guided generic
region and descriptive-output source as main dd64f26db0e4ea15970828aaa6dbcae3f9365696.
For PR #11, required CI run 37132236632 passed Python, Web, Linux Fiji/browser
and Windows checks. Vercel Git integration produced READY production deployment
`dpl_ECpWNqM2x2DEUkWSAQWPYCEGjhk9` from that exact merge SHA.

Canonical `https://cytellect.vercel.app/` browser verification covered the public
landing/planning interaction, saved planning JSON, 1440/390 px layout, console
errors and unexpected API/origin requests. This public-page evidence is separate
from the production-build private API/worker workflows: nine cases, followed by
two generic reruns after the scoped mobile control fix. The distributed local.10
package and hosted private-analysis status were unchanged by these releases.

## Planning and local.11 delivery checkpoint

PR #13 merged as `c21f9057dd130b87ba55b113d40a0396dcb79e74`; its exact-main
[required CI](https://github.com/genellect/cytellect/actions/runs/37140066549)
passed. Vercel automatically published that source as
`dpl_BQMM7JgbSCFKaf6CTfj36ydzrL6S`. Separate canonical LP/planning checks at
1440px and 390px passed, with four reviewed screenshots and no browser errors.

The [local.11 release](archive/local-release-0.1.0.md) was separately built, installed,
accepted and published from that source. Its six public assets were retrieved
without authentication and byte-compared to the reviewed files. Updating the
site's download metadata and guide links follows another normal PR/CI/main
deployment; verify the actual canonical button's downloaded bytes against the
published SHA after that deployment. Package acceptance, public-page behavior,
researcher usability and private scientific validation remain separate evidence.
