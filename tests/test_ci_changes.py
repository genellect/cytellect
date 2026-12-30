import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from ci_changes import (  # noqa: E402
    ALL,
    IMPORT,
    areas_for,
    landing_only,
    normalize,
    registry_change_areas,
    select,
    select_changes,
    web_sources,
)


def test_documentation_selects_no_heavy_area():
    for path in ["docs/methods.md", "docs/sub/a.png", "README.md", "README.en.md", "AGENTS.md", "LICENSE", "NOTICE",
                 ".github/pull_request_template.md", ".claude/skills/cytellect-verify/SKILL.md"]:
        assert areas_for(path) == frozenset(), path
    for path in [".claude/settings.json", ".claude/hooks/session-start.sh", ".claude/cloud-setup.sh"]:
        assert areas_for(path) == ALL, path
    # A document that a test reads runs that test before the merge.
    assert areas_for("docs/drafts/cloud-migration/contracts.md") == {"web"}


def test_each_area_follows_what_its_jobs_build_or_run():
    assert areas_for("services/proposal-worker/src/index.ts") == {"web"}
    assert areas_for("apps/web/src/app/page.site.tsx") == {"web", "fiji"}
    assert areas_for("apps/web/scripts/finalize-local-export.mjs") == {"web", "fiji", "windows"}
    assert areas_for("packages/analysis/src/cytellect_analysis/statistics.py") == ALL
    assert areas_for("services/api/src/cytellect_api/app.py") == ALL
    assert areas_for("scripts/local_setup.ps1") == {"python", "windows"}
    assert areas_for("packaging/windows/cytellect.iss") == {"python", "windows"}
    assert areas_for("engines/fiji/runtime.lock.json") == {"python", "fiji", "windows"}
    assert areas_for("infra/Dockerfile.python") == {"python", "fiji"}
    assert areas_for("tests/test_statistics.py") == {"python", "fiji", "windows"}
    assert areas_for("services/proposal-worker/migrations/0006_web_access.sql") == {"python", "web"}
    for name in ("join", "leave"):
        assert areas_for(f"services/proposal-worker/scripts/{name}-lab.sql") == {"python", "web"}
    assert areas_for("services/app-worker/src/index.ts") == {"web"}


def test_the_local_web_boundary_check_runs_when_the_packager_changes():
    # The web job checks the compiled local UI against the packager's boundary.
    assert areas_for("scripts/build_local_bundle.py") == ALL
    assert areas_for("scripts/check_local_web_bundle.py") == ALL


def test_the_web_container_context_check_runs_when_the_container_or_the_check_changes():
    # The web job checks web imports against infra/Dockerfile.web, which fiji-browser builds after merge.
    assert areas_for("infra/Dockerfile.web") == {"python", "web", "fiji"}
    assert areas_for("scripts/check_web_container_context.py") == ALL


def test_the_web_services_browser_tests_run_when_they_or_what_they_run_on_change():
    # Only the web job runs apps/web/cloud-tests, on the screens, the entry, the relay and the API of scripts/cloud_stack.py.
    assert areas_for("apps/web/cloud-tests/login.spec.ts") == {"web"}
    for path in ["scripts/cloud_stack.py", "tests/fake_s3.py", "apps/web/playwright.cloud.config.ts", "services/app-worker/src/index.ts",
                 "services/proposal-worker/src/web-sessions.ts", "services/api/src/cytellect_api/principal.py"]:
        assert "web" in areas_for(path), path


def test_what_places_the_web_service_selects_the_python_suite_alone():
    for path in ["scripts/cloud_place.sh", "scripts/cloud_release.py", "infra/cloud/run/api.json"]:
        assert areas_for(path) == {"python"}, path
    # The API of the Web service is the code of the API: it can change every version.
    assert areas_for("services/api/src/cytellect_api/cloud/app.py") == ALL


def test_landing_page_changes_select_only_the_landing_page_checks():
    for path in ["apps/web/src/components/PublicLanding.tsx", "apps/web/src/components/LandingFeatures.tsx",
                 "apps/web/src/components/HeroFilm.tsx", "apps/web/src/components/optical-landing.module.css",
                 "apps/web/src/components/HeroSpace.tsx", "apps/web/src/components/hero-space-engine.ts",
                 "apps/web/public/lp-metrics.js", "apps/web/tests/marketing.spec.ts", "apps/web/tests/lp-analytics.spec.ts"]:
        assert areas_for(path) == {"lp"}, path
    assert areas_for("apps/web/public/marketing/hero-film.webm") == {"python", "lp"}
    assert areas_for("fixtures/public/allowlist.json") == {"python", "lp"}
    assert select(["apps/web/src/components/PublicLanding.tsx", "docs/lp-art-direction.md"]) == {"lp"}
    assert areas_for("scripts/lp_film/build_film.py") == frozenset()
    # Other web components still run the real-API browser workflow.
    assert areas_for("apps/web/src/components/WorkspaceApp.tsx") == {"web", "fiji"}


def test_unlisted_paths_and_shared_configuration_select_everything():
    for path in [".github/workflows/ci.yml", "pyproject.toml", "uv.lock", "pnpm-lock.yaml", "package.json",
                 "fixtures/public/bbbc007/README.md", "apps-new/x.ts"]:
        assert areas_for(path) == ALL, path
    assert select([]) == ALL
    assert select(["README.md", "services/proposal-worker/src/a.ts"]) == {"web"}


def test_the_full_web_job_replaces_the_landing_page_job():
    # The web job runs the landing-page tests too, so lp never runs beside it (every main push included).
    assert "lp" not in ALL and normalize(ALL) == ALL
    assert select(["apps/web/src/components/PublicLanding.tsx", "apps/web/src/app/page.site.tsx"]) == {"web", "fiji"}
    assert select(["apps/web/src/components/PublicLanding.tsx", "services/proposal-worker/src/a.ts"]) == {"web"}


def test_registering_a_documentation_image_is_a_documentation_change():
    old = {"docs/images/a.webp": {"sha256": "1"}, "apps/web/public/marketing/b.webp": {"sha256": "2"}}
    assert registry_change_areas(old, {**old, "docs/images/c.webp": {"sha256": "3"}}) == frozenset()
    assert registry_change_areas(old, {**old, "docs/images/a.webp": {"sha256": "9"}}) == frozenset()
    assert registry_change_areas(old, {**old, "apps/web/public/marketing/b.webp": {"sha256": "9"}}) == {"python", "lp"}
    # The demo scenes are read by the Python suite (test_showcase_*), so their registration selects python too.
    assert registry_change_areas({}, {"apps/web/public/showcase/scene.json": {"sha256": "1"}}) == {"python", "web", "fiji"}
    assert registry_change_areas(old, {**old, "docs/images/c.webp": {}, "fixtures/public/x.tif": {}}) == ALL
    assert registry_change_areas(old, dict(old)) is None


def test_a_registry_change_selects_what_its_entries_select():
    registry = "fixtures/public/allowlist.json"
    assert select_changes([registry], frozenset()) == frozenset()
    assert select_changes([registry, "README.md", "docs/images/a.webp"], frozenset()) == frozenset()
    assert select_changes([registry, "services/proposal-worker/src/a.ts"], frozenset()) == {"web"}
    # Regenerating the UI typeface registers only the font: the landing-page checks, not the full suite.
    fonts = registry_change_areas({"apps/web/public/fonts/NotoSansJPVariable.woff2": {"sha256": "1"}},
                                  {"apps/web/public/fonts/NotoSansJPVariable.woff2": {"sha256": "2"}})
    assert select_changes([registry, "apps/web/public/fonts/NotoSansJPVariable.woff2"], fonts) == {"lp"}
    # An unreadable registry falls back to the path rule.
    assert select_changes([registry]) == {"python", "lp"}


def test_the_scanner_lock_and_the_typeface_select_no_full_suite():
    # The secret scan and its boundary tests, and the typeface coverage test, run on every change.
    assert areas_for("scripts/security-tools.lock.json") == frozenset()
    assert areas_for("apps/web/public/fonts/NotoSansJPVariable.woff2") == {"lp"}
    assert areas_for("apps/web/public/fonts/subset-manifest.json") == {"lp"}


LANDING = "apps/web/src/components/PublicLanding.tsx"


def test_a_component_only_the_landing_page_imports_is_part_of_the_landing_page():
    sources = {
        LANDING: 'import { Trophy } from "./Trophy";\nimport { lib } from "@/lib/lp-only";\nimport { Shared } from "./Shared";',
        "apps/web/src/components/Trophy.tsx": 'import styles from "./trophy.module.css";',
        "apps/web/src/components/trophy.module.css": ".a{}",
        "apps/web/src/components/Trophy.test.ts": 'import { Trophy } from "./Trophy";',
        "apps/web/src/lib/lp-only.ts": "export const lib = 1;",
        "apps/web/src/components/Shared.tsx": "export const Shared = 1;",
        "apps/web/src/components/Workspace.tsx": 'import { Shared } from "./Shared";',
        "apps/web/src/components/Unused.tsx": "export const Unused = 1;",
        "apps/web/src/components/E2eOnly.tsx": "export const E2e = 1;",
        "apps/web/src/components/LandingUsesE2e.tsx": 'import { E2e } from "./E2eOnly";',
        "apps/web/tests/showcase.spec.ts": 'import { E2e } from "../src/components/E2eOnly";',
    }
    # Whatever its name: directly, through another landing-only file, a CSS module, and with its own unit test.
    for path in ["apps/web/src/components/Trophy.tsx", "apps/web/src/components/trophy.module.css",
                 "apps/web/src/lib/lp-only.ts"]:
        assert select([path], sources) == {"lp"}, path
    # Shared with another page, imported by a browser test the lp job does not run, or imported by nothing.
    for path in ["apps/web/src/components/Shared.tsx", "apps/web/src/components/E2eOnly.tsx",
                 "apps/web/src/components/Unused.tsx", "apps/web/src/components/Trophy.test.ts"]:
        assert select([path], sources) == {"web", "fiji"}, path


def test_landing_only_refuses_cycles_and_paths_outside_the_web_sources():
    graph = {"apps/web/src/a.ts": {"apps/web/src/b.ts"}, "apps/web/src/b.ts": {"apps/web/src/a.ts"}}
    assert not landing_only("apps/web/src/a.ts", graph)
    assert not landing_only("apps/web/tests/marketing.spec.ts", {"apps/web/tests/marketing.spec.ts": {LANDING}})


def test_the_real_landing_page_components_are_selected_by_their_imports():
    sources = web_sources(str(Path(__file__).resolve().parents[1]))
    assert select(["apps/web/src/components/AwardTrophy.tsx"], sources) == {"lp"}
    assert select(["apps/web/src/components/workspace/WorkspaceScreen.tsx"], sources) == {"web", "fiji"}


def test_web_sources_are_reached_only_by_the_import_forms_the_graph_reads():
    # landing_only trusts the import graph: a source reached any other way could look landing-only.
    import re

    root = Path(__file__).resolve().parents[1]
    web = root / "apps/web"
    sources = web_sources(str(root))
    unread = re.compile(r"""\brequire\s*\(|\bimport\s*\(\s*`|@import\b""")
    # Outside the graph's directories (configuration files), an import or URL of a source file.
    outside_reference = re.compile(r"""(?:\bfrom\s*|\bimport\s*\(?\s*|\brequire\s*\(\s*|\bURL\s*\(\s*)["'`](?:@/|(?:\./)?src/[^"'`]+\.(?:tsx?|css|m?js)["'`])""")
    problems = []
    for path in web.rglob("*"):
        relative = path.relative_to(root).as_posix()
        if (not path.is_file() or not path.name.endswith((".ts", ".tsx", ".css", ".js", ".mjs", ".cjs"))
                or "/node_modules/" in relative or "/.next" in relative or relative.endswith(".d.ts")):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if relative in sources:
            if unread.search(text):
                problems.append(f"{relative}: require(), a template import() or @import")
            # A ".js" specifier for a TypeScript file does not resolve in the graph.
            problems += [f"{relative}: {specifier}" for specifier in IMPORT.findall(text)
                         if specifier.endswith(".js") and specifier.startswith((".", "@/"))]
        elif outside_reference.search(text):
            problems.append(f"{relative}: references apps/web/src from outside the graph's directories")
    assert not problems, problems
