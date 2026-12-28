"""Names the tests that CI runs with bundles alone (bundle_plugin.py), for its command."""

# The tests that CI runs so (.github/workflows/ci.yml, job `bundle`): those in which jobs are done to their end.
FILES = (
    "test_api_worker", "test_any_image_worker", "test_automatic_background_statistics", "test_capacity", "test_channel_gate_api",
    "test_common_statistics_api", "test_compartment_missing_api", "test_compartment_observations", "test_descriptive_pages_api",
    "test_descriptive_summary_seed", "test_experiment_layout", "test_experiment_strata", "test_field_display_names", "test_figure_render",
    "test_gfp_gate_api", "test_gfp_gated_statistics_api", "test_installed_region_acceptance", "test_lifecycle", "test_live_comparison",
    "test_many_fields", "test_mask_corrections", "test_nuclear_features", "test_numeric_export", "test_outcomes", "test_planning_api",
    "test_preview_display", "test_primary_outcome", "test_region_api", "test_region_area_api", "test_region_area_exports",
    "test_region_area_worker", "test_region_cohorts", "test_region_comparison_api", "test_region_compartment_worker",
    "test_region_dependent_exports", "test_region_export", "test_region_metadata", "test_region_nuclear_worker", "test_region_ome",
    "test_region_raw_exports", "test_region_raw_measurement", "test_region_rgb_input", "test_region_scaled_nuclear",
    "test_region_sensitivity", "test_region_signal_worker", "test_region_worker", "test_resegment_consistency", "test_trial_batch",
)

if __name__ == "__main__":
    print(*(f"tests/{name}.py" for name in FILES))
