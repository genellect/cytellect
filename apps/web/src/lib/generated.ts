export interface paths {
    "/v1/health": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Health */
        get: operations["health_v1_health_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/invitations/redeem": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Redeem */
        post: operations["redeem_v1_invitations_redeem_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/session": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Session */
        get: operations["session_v1_session_get"];
        put?: never;
        post?: never;
        /** Logout */
        delete: operations["logout_v1_session_delete"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Workspaces */
        get: operations["list_workspaces_v1_workspaces_get"];
        put?: never;
        /** New Workspace */
        post: operations["new_workspace_v1_workspaces_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Workspace */
        get: operations["get_workspace_v1_workspaces__wid__get"];
        put?: never;
        post?: never;
        /** Delete Workspace */
        delete: operations["delete_workspace_v1_workspaces__wid__delete"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/touch": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Keep Alive */
        post: operations["keep_alive_v1_workspaces__wid__touch_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/engine/warm": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Warm Engine
         * @description Ask the worker to start this workspace's analysis engine before a run (#317, requirement SP-10).
         *
         *     Only records the request: a worker with two or more slots may start the engine on an idle slot; nothing is
         *     read from the workspace and nothing is computed or saved. Without Fiji there is no engine to start.
         */
        post: operations["warm_engine_v1_workspaces__wid__engine_warm_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/fields": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Fields */
        get: operations["list_fields_v1_workspaces__wid__fields_get"];
        put?: never;
        /** Upload Field */
        post: operations["upload_field_v1_workspaces__wid__fields_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/fields/{fid}/preview": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Preview */
        get: operations["preview_v1_fields__fid__preview_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/analyses": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Start Analysis */
        post: operations["start_analysis_v1_workspaces__wid__analyses_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/revisions": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Revisions */
        get: operations["list_revisions_v1_workspaces__wid__revisions_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/revisions/{rid}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Revision */
        get: operations["get_revision_v1_revisions__rid__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/revisions/{rid}/measurements": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Measurements */
        get: operations["measurements_v1_revisions__rid__measurements_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/revisions/{rid}/fields/{fid}/masks": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Masks */
        get: operations["get_masks_v1_revisions__rid__fields__fid__masks_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/revisions/{rid}/edits": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Edit */
        post: operations["edit_v1_revisions__rid__edits_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/current": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Choose Revision */
        post: operations["choose_revision_v1_workspaces__wid__current_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/revisions/{rid}/compartment-ledger": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Compartment Ledger View
         * @description Per field: all nuclei, those with an established nucleolus, the missing ones by reason and the
         *     explicitly excluded ones, for the confirmation before statistics (Q-05). A state that cannot be
         *     kept as missing is refused with its reason.
         */
        get: operations["compartment_ledger_view_v1_revisions__rid__compartment_ledger_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/revisions/{rid}/review": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Review */
        post: operations["review_v1_revisions__rid__review_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/revisions/{rid}/statistics": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Statistics */
        post: operations["statistics_v1_revisions__rid__statistics_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/revisions/{rid}/export": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Export */
        post: operations["export_v1_revisions__rid__export_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/revisions/{rid}/reconfigure": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Reconfigure */
        post: operations["reconfigure_v1_revisions__rid__reconfigure_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/revisions/{rid}/resegment": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Resegment */
        post: operations["resegment_v1_revisions__rid__resegment_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/jobs/{jid}/retry": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Retry */
        post: operations["retry_v1_jobs__jid__retry_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/tables": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Tables */
        get: operations["list_tables_v1_workspaces__wid__tables_get"];
        put?: never;
        /** Import Table */
        post: operations["import_table_v1_workspaces__wid__tables_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/tables/{tid}/statistics": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Table Statistics */
        post: operations["table_statistics_v1_tables__tid__statistics_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/tables/{tid}/descriptive": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Table Descriptive */
        post: operations["table_descriptive_v1_tables__tid__descriptive_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/jobs": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Jobs */
        get: operations["list_jobs_v1_workspaces__wid__jobs_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/jobs/{jid}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Job */
        get: operations["get_job_v1_jobs__jid__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/jobs/{jid}/cancel": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Cancel */
        post: operations["cancel_v1_jobs__jid__cancel_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/jobs/{jid}/result": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Job Result
         * @description The saved result. `observations=false`: without the rows of single regions (`observations` of the answer says
         *     how many there are; `/observations` returns them).
         */
        get: operations["job_result_v1_jobs__jid__result_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/jobs/{jid}/observations": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Job Observations
         * @description The rows a saved figure is drawn from, all or those of one run (`RUN_KEYS`).
         */
        get: operations["job_observations_v1_jobs__jid__observations_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/jobs/{jid}/files/{name}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Job File */
        get: operations["job_file_v1_jobs__jid__files__name__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/acquisition": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Acquisition
         * @description What the workspace's files record, compared by the shared implementation the statistics use: the settings of
         *     every channel together, as comparisons 2.x weigh them, and of each channel, the pixel sizes, and each field's acquisition date.
         */
        get: operations["acquisition_v1_workspaces__wid__acquisition_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/region-fields/{fid}/calibration": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /**
         * Field Calibration
         * @description The researcher corrects one field's pixel size, before or after it is measured (requirement M-02).
         */
        put: operations["field_calibration_v1_workspaces__wid__region_fields__fid__calibration_put"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/calibration": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /**
         * Workspace Calibration
         * @description The same correction for several fields at once: all of them change, or none.
         */
        put: operations["workspace_calibration_v1_workspaces__wid__calibration_put"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/region-fields/ome": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Upload Ome */
        post: operations["upload_ome_v1_workspaces__wid__region_fields_ome_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/region-fields": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Region Fields */
        get: operations["list_region_fields_v1_workspaces__wid__region_fields_get"];
        put?: never;
        /** Upload Region Field */
        post: operations["upload_region_field_v1_workspaces__wid__region_fields_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/region-fields/{fid}/preview": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Preview
         * @description A colour of a field. `plane=outline` shows the plane that outlines are detected on (the largest value of a stack);
         *     it is the measured one where there is no other.
         */
        get: operations["preview_v1_region_fields__fid__preview_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/region-analyses": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Start */
        post: operations["start_v1_workspaces__wid__region_analyses_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/revisions/{rid}/region-compartment-status": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Compartment Status */
        get: operations["compartment_status_v1_revisions__rid__region_compartment_status_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/gfp-gate": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Gfp Gate
         * @description Classify saved nuclei by mean GFP intensity; no new pixel masks are created.
         */
        post: operations["gfp_gate_v1_workspaces__wid__gfp_gate_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/revisions/{rid}/compartment-summary": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Compartment Summary
         * @description Per-nucleus nucleolar/nucleoplasmic summary computed by the worker (never in the browser).
         */
        get: operations["compartment_summary_v1_revisions__rid__compartment_summary_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/revisions/{rid}/region-measurements": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Measurements */
        get: operations["measurements_v1_revisions__rid__region_measurements_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/revisions/{rid}/region-masks": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Masks */
        get: operations["masks_v1_revisions__rid__region_masks_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/revisions/{rid}/region-result": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Region Result
         * @description One field of a revision in one request (#317 A4): its validated report, as `region-measurements`
         *     returns it, the field's contours, as `region-masks` returns them, and the measurement settings the
         *     revision recorded. A failed field has its failure in the report and no contours. The screen asks for it in
         *     columns (columns.py), with the table and the mask of this field alone.
         */
        get: operations["region_result_v1_revisions__rid__region_result_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/revisions/{rid}/region-edits": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Edit
         * @description `adopt`: the field uses the corrected outlines as soon as they are measured, also when the screen that asked for them
         *     is closed by then, unless it uses other ones than those of this revision.
         */
        post: operations["edit_v1_revisions__rid__region_edits_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/revisions/{rid}/region-reconfigure": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Reconfigure
         * @description `adopt`: as for `region-edits`, of a revision of one field.
         */
        post: operations["reconfigure_v1_revisions__rid__region_reconfigure_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/waiting-edits": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Waiting Edits
         * @description The corrections asked for with `adopt` that are not measured yet, or were kept and can still be adopted, oldest first.
         */
        get: operations["waiting_edits_v1_workspaces__wid__waiting_edits_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/revisions/{rid}/region-metadata": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Metadata */
        post: operations["metadata_v1_revisions__rid__region_metadata_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/revisions/{rid}/region-corrections": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Correct Regions
         * @description Correct the adopted regions of one image, measure what that touches and adopt the result, all in this request. The same
         *     request sent again, as when the answer was lost, changes nothing more and is answered as the first one was. The screen asks for
         *     the tables in columns (columns.py).
         */
        post: operations["correct_regions_v1_revisions__rid__region_corrections_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/revisions/{rid}/descriptive-preview": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Descriptive Preview */
        post: operations["descriptive_preview_v1_revisions__rid__descriptive_preview_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/revisions/{rid}/descriptive": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Descriptive */
        post: operations["descriptive_v1_revisions__rid__descriptive_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/revisions/{rid}/region-comparisons": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Compare */
        post: operations["compare_v1_revisions__rid__region_comparisons_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/jobs/{jid}/region-comparison": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Result */
        get: operations["result_v1_jobs__jid__region_comparison_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/revisions/{rid}/nucleus-table": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Nucleus Table
         * @description One row per nucleus of a nuclear revision; with `nucleolar_revision_id`, the
         *     nucleolar revision built on it adds each nucleus's confirmed nucleoli. The screen asks for it in columns (columns.py).
         */
        get: operations["get_nucleus_table_v1_revisions__rid__nucleus_table_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/revisions/{rid}/nucleus-table.zip": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Download Nucleus Table
         * @description The same table as `nucleus-table.csv`, `columns.csv` (units and definitions) and JSON.
         */
        get: operations["download_nucleus_table_v1_revisions__rid__nucleus_table_zip_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/revisions/{rid}/region-partition": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Region Partition */
        get: operations["get_region_partition_v1_revisions__rid__region_partition_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/revisions/{rid}/region-partition.csv": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Region Partition Csv */
        get: operations["get_region_partition_csv_v1_revisions__rid__region_partition_csv_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/channel-gate": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Classify */
        post: operations["classify_v1_workspaces__wid__channel_gate_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/revisions/{rid}/common-statistics": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Calculate
         * @description ``figure=screen``: draw only the SVG the workspace shows first; the PDF and PNG are drawn when the figure is
         *     saved (``figure-render``), from the same saved result (genellect/cytellect#317 SP-08). The statistics and the
         *     saved request are the same either way.
         */
        post: operations["calculate_v1_revisions__rid__common_statistics_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/jobs/{jid}/common-statistics": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Result */
        get: operations["result_v1_jobs__jid__common_statistics_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/live-comparison": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Compare */
        post: operations["compare_v1_workspaces__wid__live_comparison_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/plans/preview": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Preview Plan */
        post: operations["preview_plan_v1_plans_preview_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/ai/status": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Ai Status */
        get: operations["ai_status_v1_ai_status_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/ai/check": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Ai Check
         * @description An explicit, protocol-only check. Never accept a URL/token or send an idempotency key.
         */
        post: operations["ai_check_v1_ai_check_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/assistant-messages": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Messages */
        get: operations["list_messages_v1_workspaces__wid__assistant_messages_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/assistant-messages/{mid}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        /**
         * Record Effect
         * @description What the researcher did with an answer (applied its settings, ran it). The answer never does it.
         */
        patch: operations["record_effect_v1_workspaces__wid__assistant_messages__mid__patch"];
        trace?: never;
    };
    "/v1/workspaces/{wid}/proposal-drafts": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Draft Proposal */
        post: operations["draft_proposal_v1_workspaces__wid__proposal_drafts_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/jobs/{jid}/discussion": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Saved Discussion
         * @description The latest stored discussion of this result, or null: a recalculated result has its own job and none
         *     yet. "None yet" is an answer, not an error, so the page reads it without a failed request.
         */
        get: operations["saved_discussion_v1_jobs__jid__discussion_get"];
        put?: never;
        /** Draft Discussion */
        post: operations["draft_discussion_v1_jobs__jid__discussion_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/jobs/{jid}/discussion-history": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Discussion History */
        get: operations["discussion_history_v1_jobs__jid__discussion_history_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/selection": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Selection */
        get: operations["get_selection_v1_workspaces__wid__selection_get"];
        put?: never;
        /** Save Selection */
        post: operations["save_selection_v1_workspaces__wid__selection_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/channel-assignments": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Assignments */
        get: operations["get_assignments_v1_workspaces__wid__channel_assignments_get"];
        /** Save Assignments */
        put: operations["save_assignments_v1_workspaces__wid__channel_assignments_put"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/colours": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Colours
         * @description The colours of all images together, as the results tell them apart (one_colour.py): what 統計 and グラフ can ask for.
         */
        get: operations["get_colours_v1_workspaces__wid__colours_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/analysis-spec": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Spec */
        get: operations["get_spec_v1_workspaces__wid__analysis_spec_get"];
        /** Save Spec */
        put: operations["save_spec_v1_workspaces__wid__analysis_spec_put"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/runs/current": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Current Run
         * @description The newest run that answers the saved specification and the stains of its fields as they are now (`spec_current` of
         *     the list), with the results of its finished steps; null when there is none.
         */
        get: operations["current_run_v1_workspaces__wid__runs_current_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/runs": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Runs */
        get: operations["list_runs_v1_workspaces__wid__runs_get"];
        put?: never;
        /** Start Run */
        post: operations["start_run_v1_workspaces__wid__runs_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/runs/{run_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Run
         * @description `since`: the `sequence` the caller has read the run to; only the steps that changed after it are returned.
         *     `results`: with what each finished step measured, without its regions.
         */
        get: operations["get_run_v1_workspaces__wid__runs__run_id__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/runs/{run_id}/accept": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Accept Run */
        post: operations["accept_run_v1_workspaces__wid__runs__run_id__accept_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/runs/{run_id}/cancel": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Cancel Run */
        post: operations["cancel_run_v1_workspaces__wid__runs__run_id__cancel_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspace-cards": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Workspace Cards
         * @description Of the analyses with these numbers, else of the `newest` last used. One that is gone or another's is left out, as if there were
         *     none; where none of them is there, the answer is that for a single one.
         */
        get: operations["workspace_cards_v1_workspace_cards_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/field-links": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Links */
        get: operations["get_links_v1_workspaces__wid__field_links_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/field-links/{fid}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Save Link */
        put: operations["save_link_v1_workspaces__wid__field_links__fid__put"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/adopted-results": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Adopted Results
         * @description The results the workspace's fields use (every region of every field), without their regions.
         */
        get: operations["adopted_results_v1_workspaces__wid__adopted_results_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/jobs/{jid}/publication-package": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Publication Package */
        post: operations["publication_package_v1_jobs__jid__publication_package_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/jobs/{jid}/figure-render": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Rendered */
        get: operations["rendered_v1_jobs__jid__figure_render_get"];
        put?: never;
        /** Render */
        post: operations["render_v1_jobs__jid__figure_render_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/revisions/{rid}/workspace-selection": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Saved Selection */
        get: operations["saved_selection_v1_revisions__rid__workspace_selection_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/region-cohorts": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Assemble */
        post: operations["assemble_v1_workspaces__wid__region_cohorts_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/intake/inspect": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Inspect Intake */
        post: operations["inspect_intake_v1_intake_inspect_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/imports": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Imports */
        get: operations["list_imports_v1_workspaces__wid__imports_get"];
        put?: never;
        /**
         * Add Import
         * @description Announce the files that were chosen. The same `client_import_id` with the same files gives the same import.
         */
        post: operations["add_import_v1_workspaces__wid__imports_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/imports/{iid}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Import */
        get: operations["get_import_v1_workspaces__wid__imports__iid__get"];
        put?: never;
        post?: never;
        /**
         * Delete Import
         * @description Forget an import that gave no field, with its files: chosen by mistake, or stopped.
         */
        delete: operations["delete_import_v1_workspaces__wid__imports__iid__delete"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/imports/{iid}/files": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List Import Files
         * @description How much of each file has arrived, to go on after a break.
         */
        get: operations["list_import_files_v1_workspaces__wid__imports__iid__files_get"];
        put?: never;
        /**
         * Add Import Files
         * @description Add files to an import, such as a folder that one of them needs. A file that is there already (the same path, bytes
         *     and time of change) keeps its number; one without a time of change is always another file. One that gave no picture is
         *     taken once more: it has its number, and 0 bytes of it have arrived. Answers the asked files in their order; start the reading
         *     again when they have been sent.
         */
        post: operations["add_import_files_v1_workspaces__wid__imports__iid__files_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/imports/{iid}/files/known": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Find Known Files
         * @description Which of the files that were chosen again have arrived already: for each, the numbers of those in the import that hold the same,
         *     whatever they are called (at most 1,000). Of one that is there as it was chosen before (`number`), that number alone.
         */
        post: operations["find_known_files_v1_workspaces__wid__imports__iid__files_known_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/imports/{iid}/files/{number}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /**
         * Receive File
         * @description The bytes of a file from `offset` on, at most `piece_bytes` in one request. The answer says how much has arrived;
         *     a piece that is sent twice changes nothing.
         */
        put: operations["receive_file_v1_workspaces__wid__imports__iid__files__number__put"];
        post?: never;
        /**
         * Take Out File
         * @description Take a file out of an import: one that is too large, or that nobody can read. The others stay as they are, and keep their
         *     numbers. A reading that has it open goes on with the others.
         */
        delete: operations["take_out_file_v1_workspaces__wid__imports__iid__files__number__delete"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/imports/{iid}/start": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Start Import
         * @description Read what has arrived. A file that has not arrived whole is listed as such, and read after the next start. Starting
         *     again reads what is new, tries again what failed, and keeps what was read.
         */
        post: operations["start_import_v1_workspaces__wid__imports__iid__start_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/imports/{iid}/arrangement": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /**
         * Change Arrangement
         * @description Put files together or apart, or use a picture that was set aside. Fields that are no longer made leave the list when
         *     the new ones are there, all in one step; results that were saved with them stay. A field that is wanted again is the same
         *     one, with all that was said of it. 409 `import_arrangement_changed` when the import has another `version` by now.
         */
        put: operations["change_arrangement_v1_workspaces__wid__imports__iid__arrangement_put"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/workspaces/{wid}/reading": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /**
         * Change Reading
         * @description Read fields in another way. New fields take the place of the old ones when all of them are read; until then, and in
         *     the results that were saved with them, the old ones stay. Answers the imports that are read again.
         */
        put: operations["change_reading_v1_workspaces__wid__reading_put"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
}
export type webhooks = Record<string, never>;
export interface components {
    schemas: {
        /**
         * AcquisitionRecord
         * @description What one file records. Every value may be missing; a file without a record has all of them missing.
         */
        AcquisitionRecord: {
            /**
             * Version
             * @default acquisition-record/1.0.0
             * @constant
             */
            version: "acquisition-record/1.0.0";
            /** Acquired On */
            acquired_on?: string | null;
            /** Objective Na */
            objective_na?: number | null;
            /** Objective Magnification */
            objective_magnification?: number | null;
            /** Channels */
            channels?: {
                [key: string]: components["schemas"]["ChannelAcquisition"];
            };
        };
        /**
         * AcquisitionRecords
         * @description The acquisition settings are compared from the records of the files, not stated by the researcher
         *     (acquisition-record/1.0.0). What was found is in the result's ``acquisition``.
         */
        AcquisitionRecords: {
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            basis: "file-records";
            /**
             * Version
             * @default acquisition-record/1.0.0
             * @constant
             */
            version: "acquisition-record/1.0.0";
        };
        /** AcquisitionReview */
        AcquisitionReview: {
            /**
             * Confirmed
             * @constant
             */
            confirmed: true;
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            basis: "calibrated-area" | "same-settings";
            /** Field Batches */
            field_batches?: {
                [key: string]: string;
            };
            /**
             * Spatial Sampling Confirmed
             * @default false
             */
            spatial_sampling_confirmed: boolean;
        };
        /** AdoptedNuclearRecipe */
        AdoptedNuclearRecipe: {
            /**
             * Id
             * @default region-2d
             * @constant
             */
            id: "region-2d";
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            version: "1.2.0";
            /** Region Set Id */
            region_set_id: string;
            /** Label */
            label: string;
            /**
             * Source
             * @default stardist_nuclear
             * @constant
             */
            source: "stardist_nuclear";
            /** Defining Channel Id */
            defining_channel_id: string;
            /**
             * Nuclear Role Source
             * @enum {string}
             */
            nuclear_role_source: "recorded_stain" | "user_selected_role";
            detector?: components["schemas"]["NuclearDetectorSpec"];
        };
        /** AdoptedPlan */
        AdoptedPlan: {
            input: components["schemas"]["PlanInput"];
            decision: components["schemas"]["PlanDecision"];
            /** Sha256 */
            sha256: string;
            /**
             * Adoption Version
             * @default 1.0.0
             * @constant
             */
            adoption_version: "1.0.0";
            /**
             * Selected Candidate Id
             * @enum {string}
             */
            selected_candidate_id: "regions-manual" | "regions-imported" | "regions-nuclei" | "legacy-gfp-nuclear" | "legacy-ncl";
            /** Accepted At */
            accepted_at: number;
            /**
             * Scope
             * @default planning-intent-only
             * @constant
             */
            scope: "planning-intent-only";
        };
        /** AiCompatibility */
        AiCompatibility: {
            /**
             * State
             * @enum {string}
             */
            state: "compatible" | "unconfigured" | "misconfigured" | "unavailable" | "unauthorized" | "incompatible";
        };
        /**
         * AiStatus
         * @description Local configuration only: no provider call, credential, service URL or research data.
         */
        AiStatus: {
            /**
             * State
             * @enum {string}
             */
            state: "available" | "sign_in_required" | "unconfigured" | "misconfigured";
            /**
             * Source
             * @enum {string}
             */
            source: "operator" | "account" | "none";
        };
        /** AnalysisRequest */
        AnalysisRequest: {
            /** Field Ids */
            field_ids?: string[] | null;
            /** Reuse Revision */
            reuse_revision?: string | null;
            recipe?: components["schemas"]["Recipe"];
            /** Backgrounds */
            backgrounds?: {
                [key: string]: components["schemas"]["Background"];
            };
            /** Exclusions */
            exclusions?: components["schemas"]["Exclusion"][];
            plan_resolution?: components["schemas"]["PlanResolution"] | null;
        };
        /** AnalysisSelectionDraft */
        AnalysisSelectionDraft: {
            /** Field Ids */
            field_ids?: string[];
            /** Gfp */
            gfp?: components["schemas"]["GfpGateFilter"] | components["schemas"]["ExploratoryGfpGateFilter"] | null;
            channel_gate?: components["schemas"]["ChannelGateFilter"] | null;
        };
        /** AnalysisSpec */
        AnalysisSpec: {
            /**
             * Schema Version
             * @default 1.0.0
             * @constant
             */
            schema_version: "1.0.0";
            /** Channel Assignment Version */
            channel_assignment_version: number;
            /**
             * Target
             * @default nuclei
             * @enum {string}
             */
            target: "nuclei" | "nucleoli" | "nucleoplasm" | "cell";
            settings?: components["schemas"]["RuntimeSettingsDraft"];
            processing?: components["schemas"]["SavedProcessing"] | null;
            /** Measurement */
            measurement?: components["schemas"]["RawIntensityPolicy"] | components["schemas"]["AutomaticBackgroundPolicy"] | null;
            /** Backgrounds */
            backgrounds?: {
                [key: string]: {
                    [key: string]: components["schemas"]["RegionBackground"];
                };
            };
            /** Confirmed Channel Ids */
            confirmed_channel_ids?: string[];
            /** Metrics */
            metrics?: components["schemas"]["SavedDraftMetric"][];
            selection?: components["schemas"]["AnalysisSelectionDraft"];
            statistics?: components["schemas"]["StatisticsDraft"] | null;
            /** Additional Analyses */
            additional_analyses?: components["schemas"]["SavedDraftStatistics"][];
            /** Figure Proposals */
            figure_proposals?: components["schemas"]["SavedDraftFigure"][];
            figure?: components["schemas"]["FigureDraft"] | null;
            figure_presentation?: components["schemas"]["DraftFigurePresentation"] | null;
            /** Experiment */
            experiment?: (components["schemas"]["ExperimentDesign"] | components["schemas"]["StratifiedExperimentDesign"] | components["schemas"]["ExperimentLayout"]) | null;
            primary_outcome?: components["schemas"]["PrimaryOutcome"] | null;
            requested_metric?: components["schemas"]["RequestedMetric"] | null;
            /** Threshold Reset */
            threshold_reset?: "values_not_comparable" | null;
        };
        /** AnalysisSpecView */
        AnalysisSpecView: {
            /** Version */
            version: number;
            spec: components["schemas"]["AnalysisSpec"] | null;
            /** Experiment Sha256 */
            experiment_sha256?: string | null;
            /** Threshold Note */
            threshold_note?: string | null;
        };
        /** AnalysisSpecWrite */
        AnalysisSpecWrite: {
            /** Version */
            version: number;
            spec: components["schemas"]["AnalysisSpec"];
        };
        /** AreaBackgroundProvenance */
        AreaBackgroundProvenance: {
            /**
             * Status
             * @default not_measured
             * @constant
             */
            status: "not_measured";
            /**
             * Reason
             * @default not_required_for_area
             * @constant
             */
            reason: "not_required_for_area";
        };
        /** AssistantEffect */
        AssistantEffect: {
            /**
             * Effect
             * @enum {string}
             */
            effect: "none" | "settings" | "run";
        };
        /**
         * AssistantMessage
         * @description One message of the researcher to the AI and what came back (#284 W2). `applicable` is true when the
         *     answer carries settings the researcher may apply, false when its settings were refused (`reasons` and `stage`
         *     say why), and null when there is nothing to apply: a question's answer (#284 W7), an answer without an analysis
         *     (it only names a stain or a role), or a message still pending or failed. `restorable` is true when the answer recorded for the message holds items to confirm (`choices`) or
         *     run and group suggestions (`assignments`): the listing carries the text only, so after a reload the workspace
         *     offers the message's 「再送」 to read them again, which the record answers without a model call while the context
         *     is unchanged. `suggests_assignments` names the second kind apart: the experiment table shows the suggestions
         *     whichever message is the latest, while items to confirm are offered under the latest message only. Nothing here
         *     changes settings.
         */
        AssistantMessage: {
            /** Id */
            id: string;
            /** Field Id */
            field_id: string | null;
            /** Created */
            created: number;
            /** Text */
            text: string;
            /**
             * State
             * @enum {string}
             */
            state: "pending" | "answered" | "failed";
            /** Reply */
            reply: string | null;
            /** Applicable */
            applicable: boolean | null;
            /** Reasons */
            reasons: string[];
            /** Stage */
            stage: ("context" | "service" | "validation") | null;
            /**
             * Effect
             * @enum {string}
             */
            effect: "none" | "settings" | "run";
            /** Restorable */
            restorable: boolean;
            /**
             * Suggests Assignments
             * @default false
             */
            suggests_assignments: boolean;
            /** Model */
            model?: string | null;
        };
        /** AssistantMessages */
        AssistantMessages: {
            /** Messages */
            messages: components["schemas"]["AssistantMessage"][];
        };
        /** AssociationPlot */
        AssociationPlot: {
            style?: components["schemas"]["FigureStyle"] | null;
            axes?: components["schemas"]["FigureAxes"] | null;
            /**
             * Preset
             * @default nature-single
             * @enum {string}
             */
            preset: "custom" | "nature-single" | "nature-double";
            /**
             * Kind
             * @default scatter
             * @constant
             */
            kind: "scatter";
            /**
             * Language
             * @default en
             * @enum {string}
             */
            language: "en" | "ja";
            /**
             * Width Inches
             * @default 7
             */
            width_inches: number;
            /**
             * Height Inches
             * @default 3
             */
            height_inches: number;
            /**
             * Font Size
             * @default 7
             */
            font_size: number;
            /**
             * X Label
             * @default
             */
            x_label: string;
            /**
             * Y Label
             * @default
             */
            y_label: string;
            /** Group Order */
            group_order?: string[];
            /** Y Min */
            y_min?: number | null;
            /** Y Max */
            y_max?: number | null;
            /** Y Tick Step */
            y_tick_step?: number | null;
            /** Point Size */
            point_size?: number | null;
            presentation?: components["schemas"]["FigurePresentation"] | null;
        };
        /** AssociationView */
        AssociationView: {
            /**
             * Analysis Kind
             * @default region-association
             * @constant
             */
            analysis_kind: "region-association";
            /**
             * Source Kind
             * @default region-2d
             * @constant
             */
            source_kind: "region-2d";
            /**
             * Region Association Version
             * @default 1.0.0
             * @enum {string}
             */
            region_association_version: "1.0.0" | "1.1.0" | "1.2.0";
            /** Inference Version */
            inference_version: string;
            /** Revision Id */
            revision_id: string;
            /** Source Fingerprint */
            source_fingerprint: string;
            spec: components["schemas"]["RegionAssociationRequest"];
            /** X Source */
            x_source: {
                [key: string]: unknown;
            };
            /** Y Source */
            y_source: {
                [key: string]: unknown;
            };
            /** Unit Summary */
            unit_summary: {
                [key: string]: unknown;
            }[];
            /** Unit Ledger */
            unit_ledger: {
                [key: string]: unknown;
            }[];
            /** Associations */
            associations: {
                [key: string]: unknown;
            }[];
            /** Counts */
            counts: {
                [key: string]: unknown;
            }[];
            /** Missingness */
            missingness: {
                [key: string]: unknown;
            }[];
            /** Warnings */
            warnings: string[];
            /** Other Stains */
            other_stains?: components["schemas"]["OtherStain"][];
            stratum?: components["schemas"]["StratumRecord"] | null;
            /** Figure */
            figure: {
                [key: string]: unknown;
            };
        };
        /**
         * AutoScaledNuclearRecipe
         * @description Nuclei with a detection copy sized from one estimate of the nucleus diameter (nuclear-size/1.0.0 and 1.1.0).
         */
        AutoScaledNuclearRecipe: {
            /**
             * Id
             * @default region-2d
             * @constant
             */
            id: "region-2d";
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            version: "1.7.0";
            /** Region Set Id */
            region_set_id: string;
            /** Label */
            label: string;
            /**
             * Source
             * @default stardist_nuclear
             * @constant
             */
            source: "stardist_nuclear";
            /** Defining Channel Id */
            defining_channel_id: string;
            /**
             * Nuclear Role Source
             * @enum {string}
             */
            nuclear_role_source: "recorded_stain" | "user_selected_role";
            /**
             * Detection Scale
             * @default nuclear-size/1.1.0
             * @enum {string}
             */
            detection_scale: "nuclear-size/1.0.0" | "nuclear-size/1.1.0";
            detector?: components["schemas"]["NuclearDetectorSpec"];
        };
        /** AutomaticBackgroundConstants */
        AutomaticBackgroundConstants: {
            /** Tile Size Px */
            tile_size_px: number;
            /** Perinuclear Margin Px */
            perinuclear_margin_px: number;
            /** Margin Metric */
            margin_metric: string;
            /** Min Unexcluded Fraction */
            min_unexcluded_fraction: number;
            /** Bright Rule */
            bright_rule: string;
            /** Bright K */
            bright_k: number;
            /** Bright Mad Floor */
            bright_mad_floor: number;
            /** Mad Scale */
            mad_scale: number;
            /** Tile Median K */
            tile_median_k: number;
            /** Tile Dispersion K */
            tile_dispersion_k: number;
            /** Rejection Passes */
            rejection_passes: number;
            /** Min Tiles */
            min_tiles: number;
            /** Min Quadrants */
            min_quadrants: number;
            /** Quadrant Rule */
            quadrant_rule: string;
        };
        /**
         * AutomaticBackgroundPolicy
         * @description Raw values plus corrections from an automatic, unconfirmed background candidate.
         */
        AutomaticBackgroundPolicy: {
            /**
             * Version
             * @constant
             */
            version: "1.2.0";
            /**
             * Mode
             * @constant
             */
            mode: "automatic_background";
        };
        /** AutomaticBackgroundProvenance */
        AutomaticBackgroundProvenance: {
            /**
             * Status
             * @enum {string}
             */
            status: "established" | "not_established";
            /**
             * Background Source
             * @default automatic_candidate
             * @constant
             */
            background_source: "automatic_candidate";
            /**
             * Confirmed
             * @default false
             * @constant
             */
            confirmed: false;
            /**
             * Algorithm
             * @constant
             */
            algorithm: "cytellect-automatic-background";
            /**
             * Algorithm Version
             * @constant
             */
            algorithm_version: "1.0.0";
            constants: components["schemas"]["AutomaticBackgroundConstants"];
            /** Exclusion Mask Sha256 */
            exclusion_mask_sha256: string;
            /** Additional Exclusion */
            additional_exclusion: boolean;
            /** Bright Threshold */
            bright_threshold: number | null;
            /** Value Step */
            value_step?: number | null;
            /** Excluded Pixel Count */
            excluded_pixel_count: number;
            /** Eligible Tile Count */
            eligible_tile_count: number;
            /** Median Rejected Tile Count */
            median_rejected_tile_count: number;
            /** Dispersion Rejected Tile Count */
            dispersion_rejected_tile_count: number;
            /** Retained Tile Count */
            retained_tile_count: number;
            /** Quadrants */
            quadrants: number[];
            /** Retained Tile Median Min */
            retained_tile_median_min: number | null;
            /** Retained Tile Median Max */
            retained_tile_median_max: number | null;
            /** Background Mask Sha256 */
            background_mask_sha256: string | null;
            /** Background Pixel Count */
            background_pixel_count: number | null;
            /** Background Median */
            background_median: number | null;
            /** Reason */
            reason: ("automatic_background_insufficient_tiles" | "automatic_background_insufficient_coverage") | null;
        };
        /** AxisTick */
        AxisTick: {
            /** Value */
            value: number;
            /** At */
            at: number;
        };
        /** Background */
        Background: {
            /** Polygon */
            polygon: [
                number,
                number
            ][];
            /**
             * Confirmed
             * @default false
             */
            confirmed: boolean;
        };
        /** BackgroundLevelConstants */
        BackgroundLevelConstants: {
            /** Block Px */
            block_px: number;
            /** Perinuclear Margin Px */
            perinuclear_margin_px: number;
            /** Margin Metric */
            margin_metric: string;
            /** Min Free Fraction */
            min_free_fraction: number;
            /** Level Of Block */
            level_of_block: string;
            /** Quantile Of Levels */
            quantile_of_levels: number;
            /** Quantile Method */
            quantile_method: string;
        };
        /**
         * BackgroundLevelProvenance
         * @description The level of the background of one colour (background_level.py), found in ``blocks_used`` of the blocks of the image.
         */
        BackgroundLevelProvenance: {
            /**
             * Status
             * @enum {string}
             */
            status: "established" | "not_established";
            /**
             * Background Source
             * @default automatic_level
             * @constant
             */
            background_source: "automatic_level";
            /**
             * Confirmed
             * @default false
             * @constant
             */
            confirmed: false;
            /**
             * Algorithm
             * @default cytellect-background-level
             * @constant
             */
            algorithm: "cytellect-background-level";
            /**
             * Algorithm Version
             * @default 2.0.0
             * @constant
             */
            algorithm_version: "2.0.0";
            constants: components["schemas"]["BackgroundLevelConstants"];
            /** Exclusion Mask Sha256 */
            exclusion_mask_sha256: string;
            /** Additional Exclusion */
            additional_exclusion: boolean;
            /** Block Count */
            block_count: number;
            /** Blocks Used */
            blocks_used: number;
            /** Uniform Block Count */
            uniform_block_count: number;
            /** Level */
            level: number | null;
            /** Reason */
            reason: ("background_level_no_free_block" | "background_level_saturated") | null;
        };
        /** Body_import_table_v1_workspaces__wid__tables_post */
        Body_import_table_v1_workspaces__wid__tables_post: {
            /** File */
            file: string;
            /**
             * Mode
             * @default experimental-unit
             * @enum {string}
             */
            mode: "experimental-unit" | "descriptive";
        };
        /** Body_inspect_intake_v1_intake_inspect_post */
        Body_inspect_intake_v1_intake_inspect_post: {
            /** File */
            file: string;
            /**
             * Kind
             * @enum {string}
             */
            kind: "native" | "display-rgb" | "ome";
        };
        /** Body_upload_field_v1_workspaces__wid__fields_post */
        Body_upload_field_v1_workspaces__wid__fields_post: {
            /** Metadata */
            metadata: string;
            /**
             * Legacy
             * @default false
             */
            legacy: boolean;
            /** Dapi */
            dapi?: string | null;
            /** Ncl */
            ncl?: string | null;
            /** Gfp */
            gfp?: string | null;
            /** Ome */
            ome?: string | null;
            /**
             * Mapping
             * @default [0,1,2]
             */
            mapping: string;
            /**
             * Channel Roles
             * @default ["dapi","ncl","gfp"]
             */
            channel_roles: string;
        };
        /** Body_upload_ome_v1_workspaces__wid__region_fields_ome_post */
        Body_upload_ome_v1_workspaces__wid__region_fields_ome_post: {
            /** Ome */
            ome: string;
            /** Client Upload Id */
            client_upload_id?: string | null;
            /** Display Name */
            display_name?: string | null;
        };
        /** Body_upload_region_field_v1_workspaces__wid__region_fields_post */
        Body_upload_region_field_v1_workspaces__wid__region_fields_post: {
            /** Specification */
            specification: string;
            /** Ch0 */
            ch0: string;
            /** Ch1 */
            ch1?: string | null;
            /** Ch2 */
            ch2?: string | null;
            /** Ch3 */
            ch3?: string | null;
            /** Labels */
            labels?: string | null;
        };
        /**
         * BrightnessAxis
         * @description The common axis of the histograms: ``edges`` are the brightnesses at the ends of its bins, which are drawn equally wide.
         */
        BrightnessAxis: {
            /** Edges */
            edges: number[];
            /** Ticks */
            ticks: components["schemas"]["AxisTick"][];
        };
        /** BrightnessDecision */
        BrightnessDecision: {
            /**
             * Version
             * @default brightness/1.0.0
             * @constant
             */
            version: "brightness/1.0.0";
            /**
             * Basis
             * @enum {string}
             */
            basis: "above_background" | "as_recorded";
            /** Without Background */
            without_background: string[];
            /** Crowded */
            crowded?: string[];
            /** Exposures */
            exposures: components["schemas"]["ExposureTaken"][];
            /** Exposure Ms */
            exposure_ms: number | null;
            /** Exported */
            exported: string[];
            stacks: components["schemas"]["StacksTaken"] | null;
            /** Images */
            images: {
                [key: string]: components["schemas"]["ImageBrightness"];
            };
            /** Settings Left */
            settings_left: components["schemas"]["SettingLeft"][];
            /** Comparable */
            comparable: boolean;
        };
        /**
         * Calibration2D
         * @description The pixel size areas in µm² use. ``source`` says where it came from: the image file, or the researcher's entry.
         *     A size saved before the source was recorded (2026-12) carries ``confirmed`` instead and keeps its bytes.
         */
        Calibration2D: {
            /** Pixel Size X Um */
            pixel_size_x_um: number;
            /** Pixel Size Y Um */
            pixel_size_y_um: number;
            /** Confirmed */
            confirmed?: true | null;
            /** Source */
            source?: ("file" | "entered") | null;
        };
        /**
         * CalibrationEntry
         * @description The pixel size the researcher entered for registered fields (µm per pixel along X and Y).
         */
        CalibrationEntry: {
            /** Pixel Size X Um */
            pixel_size_x_um: number;
            /** Pixel Size Y Um */
            pixel_size_y_um: number;
        };
        /**
         * CalibrationProposal
         * @description The pixel size the file records (pixel_size.py). It is the field's Calibration2D (source ``file``) unless
         *     the researcher enters another; it is kept so that the file's own value stays known.
         */
        CalibrationProposal: {
            /** Pixel Size X Um */
            pixel_size_x_um: number;
            /** Pixel Size Y Um */
            pixel_size_y_um: number;
            /**
             * Source
             * @default ome_metadata
             * @enum {string}
             */
            source: "ome_metadata" | "imagej_metadata" | "metamorph_metadata";
        };
        /** CardJob */
        CardJob: {
            /** Id */
            id: string;
            /** Kind */
            kind: string;
            /** State */
            state: string;
            /** Created */
            created: number;
        };
        /** CardRun */
        CardRun: {
            /** State */
            state: string;
            /** Steps */
            steps: components["schemas"]["CardStep"][];
        };
        /** CardStep */
        CardStep: {
            /** Field Id */
            field_id: string;
            /** Target */
            target: string;
            /** State */
            state: string;
            /** Waiting */
            waiting?: string | null;
        };
        /** CellDefinitionDraft */
        CellDefinitionDraft: {
            /**
             * Source
             * @default manual
             * @enum {string}
             */
            source: "manual" | "cellpose";
            /**
             * Channel
             * @default
             */
            channel: string;
        };
        /** CellposeDetectorSpec */
        CellposeDetectorSpec: {
            /**
             * Model
             * @default cpsam_v2
             * @constant
             */
            model: "cpsam_v2";
            /**
             * Model Sha256
             * @default 0f1cc3f7ecdd8a037a57c6c48d9d8921391be4cbce3fa9f13c3e3a2e1253c667
             * @constant
             */
            model_sha256: "0f1cc3f7ecdd8a037a57c6c48d9d8921391be4cbce3fa9f13c3e3a2e1253c667";
            /** Diameter Px */
            diameter_px?: number | null;
            /**
             * Normalization Percentile Low
             * @default 1
             */
            normalization_percentile_low: number;
            /**
             * Normalization Percentile High
             * @default 99
             */
            normalization_percentile_high: number;
            /**
             * Flow Threshold
             * @default 0.4
             */
            flow_threshold: number;
            /**
             * Cellprob Threshold
             * @default 0
             */
            cellprob_threshold: number;
            /**
             * Minimum Area Px
             * @default 15
             */
            minimum_area_px: number;
            /**
             * Maximum Size Fraction
             * @default 1
             */
            maximum_size_fraction: number;
            /** Iterations */
            iterations?: number | null;
            /**
             * Batch Size
             * @default 1
             */
            batch_size: number;
            /**
             * Compute Device
             * @default cpu
             * @enum {string}
             */
            compute_device: "cpu" | "auto" | "cuda";
            /**
             * Engine
             * @default cellpose-sam
             * @constant
             */
            engine: "cellpose-sam";
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            protocol_version: "4.0.0";
        };
        /**
         * ChangeSize
         * @description The size of a difference as it is read: in ``percent`` of the second group, as how many ``times`` the second group (from
         *     twofold on), in percentage ``points`` of a proportion, or ``plain`` in the unit of the values, where the second group is near
         *     zero. ``low`` to ``high`` is its 95% interval, not adjusted for the number of comparisons: it leaves out "no change" exactly
         *     when P < 0.05 before the adjustment. None without a P value, and for tests of ranks.
         */
        ChangeSize: {
            /**
             * Kind
             * @enum {string}
             */
            kind: "percent" | "times" | "points" | "plain";
            /** Value */
            value: number;
            /** Low */
            low?: number | null;
            /** High */
            high?: number | null;
        };
        /** ChannelAcquisition */
        ChannelAcquisition: {
            /** Exposure Ms */
            exposure_ms?: number | null;
            /** Gain */
            gain?: number | null;
            /** Binning */
            binning?: string | null;
            /** Detector */
            detector?: string | null;
            /** Digital Gain */
            digital_gain?: number | null;
            /** Light Power */
            light_power?: number | null;
            /** Pinhole Um */
            pinhole_um?: number | null;
            /** Scanned */
            scanned?: boolean | null;
            before?: components["schemas"]["SettingsBefore"] | null;
        };
        /** ChannelAssignment */
        ChannelAssignment: {
            /** Channel Id */
            channel_id: string;
            /** Stain */
            stain: string | null;
            /**
             * Role
             * @enum {string}
             */
            role: "nuclear" | "measure" | "unused";
        };
        /** ChannelAssignmentGroup */
        ChannelAssignmentGroup: {
            /** Id */
            id: string;
            /** Field Ids */
            field_ids: string[];
            /** Channel Ids */
            channel_ids: string[];
            /** Assignments */
            assignments: components["schemas"]["ChannelAssignment"][];
            /** Decided */
            decided?: ("name" | "image" | "as_person" | "as_name") | null;
        };
        /** ChannelAssignments */
        ChannelAssignments: {
            /** Version */
            version: number;
            /** Assignments */
            assignments: components["schemas"]["ChannelAssignment"][];
            /** Global Field Ids */
            global_field_ids?: string[];
            /** Groups */
            groups?: components["schemas"]["ChannelAssignmentGroup"][];
        };
        /** ChannelAssignmentsWrite */
        ChannelAssignmentsWrite: {
            /** Version */
            version: number;
            /** Assignments */
            assignments: components["schemas"]["ChannelAssignment"][];
            /** Field Ids */
            field_ids?: string[] | null;
            /** Decided */
            decided?: ("name" | "image" | "as_person" | "as_name") | null;
        };
        /**
         * ChannelBackground
         * @description Where a channel's corrected values come from: a confirmed ROI, an unconfirmed automatic
         *     candidate (protocol 4.0.0), or no background (raw or area-only protocols).
         */
        ChannelBackground: {
            /** Channel Id */
            channel_id: string;
            /**
             * Source
             * @enum {string}
             */
            source: "confirmed_roi" | "automatic_candidate" | "not_established";
            /** Confirmed By Researcher */
            confirmed_by_researcher: boolean;
            /** Median */
            median: number | null;
        };
        /** ChannelGateCounts */
        ChannelGateCounts: {
            /**
             * Status
             * @enum {string}
             */
            status: "measured" | "no_regions" | "excluded" | "failed";
            /** Nuclei */
            nuclei: number | null;
            /** Positive */
            positive: number;
            /** Negative */
            negative: number;
            /** Unclassified */
            unclassified: number;
            /** Control */
            control: number;
            /** Excluded */
            excluded: number;
            /** Evaluable */
            evaluable: number;
        };
        /** ChannelGateField */
        ChannelGateField: {
            /** Field Id */
            field_id: string;
            /** Revision Id */
            revision_id: string;
        };
        /** ChannelGateFilter */
        ChannelGateFilter: {
            /**
             * Version
             * @constant
             */
            version: "1.0.0";
            /**
             * Gate Protocol
             * @constant
             */
            gate_protocol: "channel-gate/1.0.0";
            /** Channel Id */
            channel_id: string;
            /**
             * Method
             * @enum {string}
             */
            method: "negative_control" | "manual" | "batch_otsu";
            /**
             * Values
             * @default raw
             * @enum {string}
             */
            values: "raw" | "corrected";
            /**
             * Keep
             * @enum {string}
             */
            keep: "positive" | "negative";
            /**
             * Percentile
             * @default 99
             */
            percentile: number;
            /**
             * Threshold
             * @default null
             */
            threshold: number | null;
            /** Control Field Ids */
            control_field_ids?: string[];
            /** Reference Sha256 */
            reference_sha256?: string | null;
        };
        /** ChannelGateNucleus */
        ChannelGateNucleus: {
            /** Field Id */
            field_id: string;
            /** Region Id */
            region_id: number;
            /** Acquisition Date */
            acquisition_date: string | null;
            /** Channel Mean */
            channel_mean: number | null;
            /** Positive */
            positive: boolean | null;
            /**
             * Status
             * @enum {string}
             */
            status: "positive" | "negative" | "unclassified" | "control" | "excluded";
            /** Reason */
            reason: string;
            /** Threshold */
            threshold: number | null;
            /** Exclusion Reason */
            exclusion_reason: string | null;
        };
        /**
         * ChannelGateRequest
         * @description Classify saved nuclear measurements; this endpoint does not adopt or review them.
         */
        ChannelGateRequest: {
            filter: components["schemas"]["ChannelGateFilter"];
            /** Fields */
            fields: components["schemas"]["ChannelGateField"][];
        };
        /** ChannelGateResult */
        ChannelGateResult: {
            /**
             * Protocol
             * @default channel-gate/1.0.0
             * @constant
             */
            protocol: "channel-gate/1.0.0";
            filter: components["schemas"]["ChannelGateFilter"];
            /** Channel */
            channel: {
                [key: string]: unknown;
            };
            /** Dates */
            dates: {
                [key: string]: unknown;
            };
            /** Nuclei */
            nuclei: components["schemas"]["ChannelGateNucleus"][];
            /** Field Counts */
            field_counts: {
                [key: string]: components["schemas"]["ChannelGateCounts"];
            };
            /** Record */
            record: {
                [key: string]: unknown;
            };
        };
        /** ChannelProvenance */
        ChannelProvenance: {
            channel: components["schemas"]["ChannelSpec"];
            /**
             * Dtype
             * @enum {string}
             */
            dtype: "uint8" | "uint16" | "int8" | "int16" | "int32" | "uint32" | "int64" | "uint64" | "float16" | "float32" | "float64";
            /** Pixel Sha256 */
            pixel_sha256: string;
            /** Background Mask Sha256 */
            background_mask_sha256: string;
            /** Background Revision Id */
            background_revision_id: string;
            /** Background Pixel Count */
            background_pixel_count: number;
            /** Background Median */
            background_median: number;
            /** Storage Maximum */
            storage_maximum: number;
            saturation?: components["schemas"]["SaturationRecord"] | null;
            /** Missing Pixels */
            missing_pixels?: number | null;
        };
        /** ChannelProvenanceV2 */
        ChannelProvenanceV2: {
            /** Channel */
            channel: components["schemas"]["ChannelSpec"] | components["schemas"]["ObservedChannelSpec"];
            /**
             * Dtype
             * @enum {string}
             */
            dtype: "uint8" | "uint16" | "int8" | "int16" | "int32" | "uint32" | "int64" | "uint64" | "float16" | "float32" | "float64";
            /** Pixel Sha256 */
            pixel_sha256: string;
            /** Storage Maximum */
            storage_maximum: number;
            saturation?: components["schemas"]["SaturationRecord"] | null;
            /** Missing Pixels */
            missing_pixels?: number | null;
            background: components["schemas"]["AreaBackgroundProvenance"];
        };
        /** ChannelProvenanceV3 */
        ChannelProvenanceV3: {
            /** Channel */
            channel: components["schemas"]["ChannelSpec"] | components["schemas"]["ObservedChannelSpec"];
            /**
             * Dtype
             * @enum {string}
             */
            dtype: "uint8" | "uint16" | "int8" | "int16" | "int32" | "uint32" | "int64" | "uint64" | "float16" | "float32" | "float64";
            /** Pixel Sha256 */
            pixel_sha256: string;
            /** Storage Maximum */
            storage_maximum: number;
            saturation?: components["schemas"]["SaturationRecord"] | null;
            /** Missing Pixels */
            missing_pixels?: number | null;
            /** Background */
            background: components["schemas"]["RawBackgroundProvenance"] | components["schemas"]["BackgroundLevelProvenance"];
        };
        /** ChannelProvenanceV4 */
        ChannelProvenanceV4: {
            /** Channel */
            channel: components["schemas"]["ChannelSpec"] | components["schemas"]["ObservedChannelSpec"];
            /**
             * Dtype
             * @enum {string}
             */
            dtype: "uint8" | "uint16" | "int8" | "int16" | "int32" | "uint32" | "int64" | "uint64" | "float16" | "float32" | "float64";
            /** Pixel Sha256 */
            pixel_sha256: string;
            /** Storage Maximum */
            storage_maximum: number;
            saturation?: components["schemas"]["SaturationRecord"] | null;
            /** Missing Pixels */
            missing_pixels?: number | null;
            background: components["schemas"]["AutomaticBackgroundProvenance"];
        };
        /** ChannelSpec */
        ChannelSpec: {
            /** Channel Id */
            channel_id: string;
            /** Label */
            label: string;
            /** Stain */
            stain?: string | null;
            /**
             * Identity Confirmed
             * @constant
             */
            identity_confirmed: true;
            /** Acquisition Saturation Value */
            acquisition_saturation_value?: (number) | null;
            /**
             * Acquisition Saturation Confirmed
             * @default false
             */
            acquisition_saturation_confirmed: boolean;
        };
        /** CohortSource */
        CohortSource: {
            /** Field Id */
            field_id: string;
            /** Revision Id */
            revision_id: string;
        };
        /**
         * CohortStratum
         * @description The stratum a cohort request selects, bound to the saved design it was read from.
         */
        CohortStratum: {
            /**
             * Design Version
             * @default 1.1.0
             * @constant
             */
            design_version: "1.1.0";
            /** Design Sha256 */
            design_sha256: string;
            /** Stratum Id */
            stratum_id: string;
        };
        /**
         * ColourRead
         * @description A colour of the field, as its file names it.
         */
        ColourRead: {
            /** Channel Id */
            channel_id: string;
            /** Number */
            number: number;
            /** Name */
            name?: string | null;
            /** Dye */
            dye?: string | null;
            /** Excitation Nm */
            excitation_nm?: number | null;
            /** Emission Nm */
            emission_nm?: number | null;
            /**
             * Transmitted
             * @default false
             */
            transmitted: boolean;
            /**
             * Matched
             * @default new
             * @enum {string}
             */
            matched: "new" | "name" | "nuclear" | "shade" | "wavelength" | "number" | "position";
            /** Of File */
            of_file?: string | null;
            /**
             * Apart
             * @default false
             */
            apart: boolean;
        };
        /** CommonComparisonPlot */
        CommonComparisonPlot: {
            style?: components["schemas"]["FigureStyle"] | null;
            axes?: components["schemas"]["FigureAxes"] | null;
            /**
             * Preset
             * @default nature-single
             * @enum {string}
             */
            preset: "custom" | "nature-single" | "nature-double";
            /**
             * Kind
             * @default distribution
             * @enum {string}
             */
            kind: "distribution" | "paired" | "histogram" | "box" | "violin" | "superplot" | "unit-mean-bar";
            /**
             * Language
             * @default en
             * @enum {string}
             */
            language: "en" | "ja";
            /**
             * Width Inches
             * @default 7
             */
            width_inches: number;
            /**
             * Height Inches
             * @default 3
             */
            height_inches: number;
            /**
             * Font Size
             * @default 7
             */
            font_size: number;
            /**
             * X Label
             * @default
             */
            x_label: string;
            /**
             * Y Label
             * @default
             */
            y_label: string;
            /** Group Order */
            group_order?: string[];
            /** Y Min */
            y_min?: number | null;
            /** Y Max */
            y_max?: number | null;
            /** Y Tick Step */
            y_tick_step?: number | null;
            /** Point Size */
            point_size?: number | null;
            /**
             * Histogram Bins
             * @default 10
             */
            histogram_bins: number;
            presentation?: components["schemas"]["FigurePresentation"] | null;
        };
        /** CommonComparisonView */
        CommonComparisonView: {
            /**
             * Analysis Kind
             * @default region-comparison
             * @constant
             */
            analysis_kind: "region-comparison";
            /**
             * Source Kind
             * @default region-2d
             * @constant
             */
            source_kind: "region-2d";
            /**
             * Region Comparison Version
             * @default 2.0.0
             * @constant
             */
            region_comparison_version: "2.0.0";
            /** Inference Version */
            inference_version: string;
            /** Revision Id */
            revision_id: string;
            /** Source Fingerprint */
            source_fingerprint: string;
            spec: components["schemas"]["RegionComparisonRequestV2"];
            /** Metric */
            metric: string;
            /** Unit */
            unit: string;
            /** Region */
            region: {
                [key: string]: unknown;
            };
            /** Channel */
            channel: {
                [key: string]: unknown;
            } | null;
            /** Source Fields */
            source_fields: {
                [key: string]: unknown;
            }[];
            /** Source Field Ledger */
            source_field_ledger: {
                [key: string]: unknown;
            }[];
            /** Observation Ledger */
            observation_ledger: {
                [key: string]: unknown;
            }[];
            /** Plot Data */
            plot_data: {
                [key: string]: unknown;
            }[];
            /** Field Summary */
            field_summary: {
                [key: string]: unknown;
            }[];
            /** Sample Summary */
            sample_summary: {
                [key: string]: unknown;
            }[];
            /** Unit Summary */
            unit_summary: {
                [key: string]: unknown;
            }[];
            /** Unit Ledger */
            unit_ledger: {
                [key: string]: unknown;
            }[];
            /** Pair Ledger */
            pair_ledger: {
                [key: string]: unknown;
            }[];
            /** Counts */
            counts: {
                [key: string]: unknown;
            }[];
            /** Selection */
            selection: {
                [key: string]: unknown;
            };
            /** Missingness */
            missingness: {
                [key: string]: unknown;
            }[];
            /** Excluded Failed Fields */
            excluded_failed_fields: {
                [key: string]: unknown;
            }[];
            /** Acquisition */
            acquisition: {
                [key: string]: unknown;
            };
            /** Comparisons */
            comparisons: {
                [key: string]: unknown;
            }[];
            /** Means */
            means: {
                [key: string]: unknown;
            }[];
            /** Warnings */
            warnings: string[];
            /** Other Stains */
            other_stains?: components["schemas"]["OtherStain"][];
            /** Omnibus */
            omnibus: {
                [key: string]: unknown;
            } | null;
            /** Method Settings */
            method_settings: {
                [key: string]: unknown;
            };
            estimates?: components["schemas"]["ComparisonEstimates"] | null;
            compartment_missing?: components["schemas"]["CompartmentMissingSummary"] | null;
            stratum?: components["schemas"]["StratumRecord"] | null;
            /** Figure */
            figure: {
                [key: string]: unknown;
            };
        };
        /**
         * ComparedChange
         * @description What changes from group b to group a, whether or not it is tested, over the values that are compared: ``mean_a`` and
         *     ``mean_b`` are their plain means. The figure can show others: a group can have further experiments.
         */
        ComparedChange: {
            /** Group A */
            group_a: string;
            /** Group B */
            group_b: string;
            /** Mean A */
            mean_a: number | null;
            /** Mean B */
            mean_b: number | null;
            /** Mean Missing Reason */
            mean_missing_reason?: "values_on_different_scales" | null;
            change: components["schemas"]["ChangeSize"] | null;
            /** Through */
            through?: string[];
        };
        /**
         * ComparedDesign
         * @description How the units of a request 3.0.0 stand to each other, as the calculation found it in the saved experiment.
         */
        ComparedDesign: {
            /**
             * Kind
             * @enum {string}
             */
            kind: "independent" | "paired";
            /**
             * Units
             * @enum {string}
             */
            units: "run" | "animal";
            /** Unit Definition */
            unit_definition: string;
            /** Pairing Basis */
            pairing_basis?: string | null;
            /**
             * Runs
             * @default separate
             * @constant
             */
            runs: "separate";
        };
        /**
         * ComparedGroup
         * @description One group of the figure: a group, in one level when there is a further difference. A level alone while no image has a
         *     group, and all images while no image has either.
         */
        ComparedGroup: {
            /** Group Id */
            group_id?: string | null;
            /** Level Id */
            level_id?: string | null;
        };
        /** ComparisonDesign */
        ComparisonDesign: {
            /**
             * Kind
             * @enum {string}
             */
            kind: "independent" | "paired";
            /**
             * Confirmed
             * @constant
             */
            confirmed: true;
            /** Unit Definition */
            unit_definition: string;
            /** Pairing Basis */
            pairing_basis?: string | null;
        };
        /** ComparisonEstimates */
        ComparisonEstimates: {
            /**
             * Protocol
             * @default comparison-estimates/1.0.0
             * @constant
             */
            protocol: "comparison-estimates/1.0.0";
            /**
             * Direction
             * @default treatment_minus_control
             * @constant
             */
            direction: "treatment_minus_control";
            /** Control */
            control: string;
            /** Treatment */
            treatment: string;
            /**
             * Design
             * @enum {string}
             */
            design: "independent" | "paired";
            /**
             * Test
             * @enum {string}
             */
            test: "welch-t" | "paired-t" | "mann-whitney-u" | "wilcoxon" | "none";
            /** Metric */
            metric: string;
            /**
             * Scale
             * @enum {string}
             */
            scale: "ratio" | "difference" | "fraction" | "log2";
            /** N Control */
            n_control: number;
            /** N Treatment */
            n_treatment: number;
            /** N Pairs */
            n_pairs: number | null;
            difference: components["schemas"]["EstimateInterval"];
            ratio: components["schemas"]["EstimateInterval"];
            /** Groups */
            groups: components["schemas"]["GroupEstimate"][];
            /** Runs */
            runs: components["schemas"]["RunEstimate"][];
        };
        /** ComparisonFamily */
        ComparisonFamily: {
            /** Family Id */
            family_id: string;
            /**
             * Kind
             * @enum {string}
             */
            kind: "control" | "planned";
            /** Control */
            control?: string | null;
            /** Contrasts */
            contrasts: string[][];
        };
        /**
         * ComparisonNote
         * @description One line beside the figure. The screen writes the words; the facts are here.
         *
         *     ``groups_not_tested``: the ``conditions`` have too few experiments or animals, whatever else withholds their p value.
         *     ``threshold_types_differ``: images that share the threshold of a gate hold different types of numbers, so that nothing is compared.
         *     ``storage_differs`` (the images hold other types of numbers, such as 8 and 16 bits, or fractions), ``nuclear_stains_differ`` (the brightness of the nuclei is that of
         *     different stains), ``settings_differ``, ``pixel_sizes_differ``: the ``conditions`` were taken in another way than
         *     the control, or than other groups, and no p value compares them with these (``acquisition.differences`` has the pairs).
         *     ``settings_differ_in_units`` (within the ``units``), ``settings_differ_in_part`` and ``pixel_sizes_differ_in_part``: only a
         *     part differs, and they are compared.
         *     ``not_recorded``: the files of the ``conditions`` do not say how they were taken, those of other groups do.
         *     ``units_not_compared``: these experiments hold no value of a group that they are compared with; n and the mean are without
         *     them (``compared`` of their unit is false).
         *     ``one_population``: the nuclei of the ``units`` (without them: of every experiment) do not divide into positive and
         *     negative ones, and ``limit_from`` says where their limit is from ("undivided": the researcher set it).
         *     ``control_without_nuclei``: the group that was named as the control without the first antibody (``conditions``) holds no nucleus
         *     with this stain, and says nothing. ``limit_unconfirmed``: the limits between positive and negative nuclei were found in one experiment alone, or in experiments
         *     whose brightness cannot be compared: dark nuclei can have been divided among themselves, and the histogram shows it. ``few_positive``: only this ``share`` of the nuclei of the ``units`` (without them: of all, which
         *     have one limit) is positive, or none (0); they lie in these ``images``, those with the most first. ``exported_pictures``: so many ``fields`` are pictures
         *     made for looking at, whose brightness may have been changed. ``exposure_differs``: the ``units`` were taken with another
         *     exposure than the others; what the brightness does about it is in ``BrightnessDecision``.
         */
        ComparisonNote: {
            /**
             * Code
             * @enum {string}
             */
            code: "one_unit" | "units_needed" | "groups_not_tested" | "no_variation" | "units_not_compared" | "units_without_value" | "images_without_unit" | "one_population" | "control_without_nuclei" | "limit_unconfirmed" | "few_positive" | "threshold_types_differ" | "storage_differs" | "nuclear_stains_differ" | "settings_differ" | "settings_differ_in_units" | "settings_differ_in_part" | "exported_pictures" | "exposure_differs" | "pixel_sizes_differ" | "pixel_sizes_differ_in_part" | "days_differ" | "not_recorded" | "without_pixel_size";
            /** Conditions */
            conditions?: string[];
            /** Units */
            units?: string[];
            /** Needed */
            needed?: number | null;
            /** Fields */
            fields?: number | null;
            /** Limit From */
            limit_from?: ("control" | "undivided") | null;
            /** Share */
            share?: number | null;
            /** Images */
            images?: string[];
        };
        /**
         * ComparisonRecord
         * @description What the saved analysis knows about how the compared values came about, for the legend and Methods.
         */
        ComparisonRecord: {
            /** Left Out */
            left_out: components["schemas"]["LeftOutUnit"][];
            /** Left Out Complete */
            left_out_complete?: boolean | null;
            /** Corrected */
            corrected: number | null;
            /** Images */
            images: number;
            detector: components["schemas"]["NucleusDetector"] | null;
        };
        /**
         * CompartmentMissingConfirmation
         * @description The researcher's confirmation of the unresolved-nucleoli list (policy 1.0.0, requirements Q-05):
         *     per field, the number of nuclei kept as missing by reason, exactly as the revision records them.
         */
        CompartmentMissingConfirmation: {
            /**
             * Policy
             * @constant
             */
            policy: "unresolved-as-missing/1.0.0";
            /** Confirmed */
            confirmed: {
                [key: string]: {
                    [key: string]: number;
                };
            };
        };
        /**
         * CompartmentMissingRow
         * @description One condition × experimental unit of the confirmed unresolved-nucleoli ledger (Q-05):
         *     nuclei = resolved + missing; excluded is part of resolved; the denominator is all nuclei.
         */
        CompartmentMissingRow: {
            /** Condition */
            condition: string | null;
            /** Experimental Unit */
            experimental_unit: string | null;
            /** Run */
            run: string | null;
            /** Fields */
            fields: number;
            /** Nuclei */
            nuclei: number;
            /** Resolved */
            resolved: number;
            /** Missing */
            missing: number;
            /** Excluded */
            excluded: number;
            /** Reasons */
            reasons: {
                [key: string]: number;
            };
        };
        /**
         * CompartmentMissingSummary
         * @description Unresolved-nucleoli policy 1.0.0: values describe the nuclei whose nucleolus was established.
         */
        CompartmentMissingSummary: {
            /**
             * Policy
             * @constant
             */
            policy: "unresolved-as-missing/1.0.0";
            /** Warning Points */
            warning_points: number;
            /** Rows */
            rows: components["schemas"]["CompartmentMissingRow"][];
            /** Warnings */
            warnings: components["schemas"]["CompartmentMissingWarning"][];
        };
        /** CompartmentMissingWarning */
        CompartmentMissingWarning: {
            /** Run */
            run: string | null;
            /** Difference Points */
            difference_points: number;
            /** Fractions */
            fractions: {
                [key: string]: number;
            };
        };
        /**
         * CompartmentSummarySelection
         * @description Per-nucleus values from a nucleoplasm revision's compartment-summary.json.
         *
         *     Separately versioned observation source (compartment-summary selection 1.0.0);
         *     the descriptive and inferential protocols that consume it are unchanged.
         *     The log2 ratio is per channel; area fraction and count are channel-neutral.
         */
        CompartmentSummarySelection: {
            /**
             * Source
             * @constant
             */
            source: "compartment-summary";
            /**
             * Version
             * @default 1.0.0
             * @constant
             */
            version: "1.0.0";
            /** Region Set Id */
            region_set_id: string;
            /**
             * Channel Id
             * @default null
             */
            channel_id: string | null;
            /**
             * Metric
             * @enum {string}
             */
            metric: "log2_nucleoplasm_over_nucleolus" | "nucleolar_area_fraction" | "nucleolar_count";
            /** Gfp Gate */
            gfp_gate?: components["schemas"]["GfpGateFilter"] | components["schemas"]["ExploratoryGfpGateFilter"] | null;
            channel_gate?: components["schemas"]["ChannelGateFilter"] | null;
        };
        /**
         * CompartmentSummarySelectionV11
         * @description Compartment-summary selection 1.1.0: 1.0.0 metrics plus nucleolar total area and shape.
         *
         *     Like 1.0.0, values describe nuclei with at least one adopted nucleolus; a
         *     candidate-free nucleus is missing (no_nucleolus), never zero.
         */
        CompartmentSummarySelectionV11: {
            /**
             * Source
             * @constant
             */
            source: "compartment-summary";
            /**
             * Version
             * @constant
             */
            version: "1.1.0";
            /** Region Set Id */
            region_set_id: string;
            /** Channel Id */
            channel_id?: string | null;
            /** Metric */
            metric: ("log2_nucleoplasm_over_nucleolus" | "nucleolar_area_fraction" | "nucleolar_count") | ("nucleolar_area_px" | "nucleolar_area_um2" | "nucleolar_eccentricity" | "largest_nucleolus_fraction" | "nucleolar_circularity");
            /** Gfp Gate */
            gfp_gate?: components["schemas"]["GfpGateFilter"] | components["schemas"]["ExploratoryGfpGateFilter"] | null;
            channel_gate?: components["schemas"]["ChannelGateFilter"] | null;
        };
        /** ContourView */
        ContourView: {
            /** Id */
            id: number;
            /** Points */
            points: [
                number,
                number
            ][];
        };
        /** CorrectedOutlines */
        CorrectedOutlines: {
            /**
             * Changed
             * @description The outlines of the regions that are new or have other pixels
             */
            changed: components["schemas"]["ContourView"][];
            /** Removed Ids */
            removed_ids: number[];
            /** Metadata */
            metadata: {
                [key: string]: unknown;
            };
        };
        /** CorrectedRegions */
        CorrectedRegions: {
            /** Target */
            target: ("nuclei" | "gfp" | "ncl" | "nucleoli" | "nucleoplasm" | "cell") | null;
            /** Revision Id */
            revision_id: string;
            /** Report */
            report: components["schemas"]["RegionReport"] | components["schemas"]["RegionReportV2"] | components["schemas"]["RegionReportV3"] | components["schemas"]["RegionReportV4"];
            /** Config */
            config: {
                [key: string]: unknown;
            };
            masks: components["schemas"]["CorrectedOutlines"];
        };
        /** DescriptiveFigurePolicy */
        DescriptiveFigurePolicy: {
            /**
             * Version
             * @constant
             */
            version: "2.0.0";
            /**
             * Layout
             * @constant
             */
            layout: "field-pages";
        };
        /** DescriptivePlot */
        DescriptivePlot: {
            /** @default null */
            style: components["schemas"]["FigureStyle"] | null;
            /** @default null */
            axes: components["schemas"]["FigureAxes"] | null;
            /**
             * Preset
             * @default nature-single
             * @enum {string}
             */
            preset: "custom" | "nature-single" | "nature-double";
            /**
             * Kind
             * @default distribution
             * @constant
             */
            kind: "distribution";
            /**
             * Language
             * @default en
             * @enum {string}
             */
            language: "en" | "ja";
            /**
             * Width Inches
             * @default 7
             */
            width_inches: number;
            /**
             * Height Inches
             * @default 3
             */
            height_inches: number;
            /**
             * Font Size
             * @default 7
             */
            font_size: number;
            /**
             * X Label
             * @default
             */
            x_label: string;
            /**
             * Y Label
             * @default
             */
            y_label: string;
            /** Group Order */
            group_order?: string[];
            /**
             * Y Min
             * @default null
             */
            y_min: number | null;
            /**
             * Y Max
             * @default null
             */
            y_max: number | null;
            /**
             * Y Tick Step
             * @default null
             */
            y_tick_step: number | null;
            /**
             * Point Size
             * @default null
             */
            point_size: number | null;
        };
        /** DescriptiveRequest */
        DescriptiveRequest: {
            /**
             * Mode
             * @constant
             */
            mode: "descriptive";
            /** Selection */
            selection: components["schemas"]["LegacySelection"] | components["schemas"]["RegionSelection"] | components["schemas"]["NumericalSelection"] | components["schemas"]["CompartmentSummarySelection"] | components["schemas"]["CompartmentSummarySelectionV11"] | components["schemas"]["FieldSummarySelection"];
            /**
             * Group By
             * @default field
             * @constant
             */
            group_by: "field";
            plot?: components["schemas"]["DescriptivePlot"];
        };
        /**
         * DiscussionDraft
         * @description The three headings of the discussion (AC-04). How many points and how long are asked for by the prompt and the
         *     proposal service (protocol 1.2.0) and never checked here; a draft with no interpretation at all is not a
         *     discussion.
         */
        DiscussionDraft: {
            /**
             * Protocol
             * @default result-discussion/1.2.0
             * @enum {string}
             */
            protocol: "result-discussion/1.0.0" | "result-discussion/1.1.0" | "result-discussion/1.2.0";
            /** Implications */
            implications: string[];
            /** Alternatives */
            alternatives?: string[];
            /** Next Steps */
            next_steps?: string[];
        };
        /** DiscussionHistory */
        DiscussionHistory: {
            current?: components["schemas"]["DiscussionView"] | null;
            previous?: components["schemas"]["DiscussionView"] | null;
        };
        /**
         * DiscussionRequest
         * @description `transmission_confirmed` records that the researcher chose to send this result to the AI (L03).
         *     `summary` is what the screen shows above the result, so that the discussion reads it the same way.
         */
        DiscussionRequest: {
            /**
             * @default {
             *       "stains": []
             *     }
             */
            experiment: components["schemas"]["ExperimentNote"];
            summary?: components["schemas"]["ShownSummary"] | null;
            /**
             * Transmission Confirmed
             * @default false
             */
            transmission_confirmed: boolean;
            /**
             * Retry Failed
             * @default false
             */
            retry_failed: boolean;
        };
        /** DiscussionView */
        DiscussionView: {
            /** Job Id */
            job_id: string;
            /** Created */
            created: number;
            discussion: components["schemas"]["ValidatedDiscussion"];
        };
        /**
         * DraftAssignment
         * @description A run and group suggestion for one field (`field` is a context field identifier). Shown in the experiment
         *     table and saved only by the researcher's 「案を適用」; checked against the fields and the design by validation.
         */
        DraftAssignment: {
            /** Field */
            field: string;
            /** Run */
            run: string;
            /** Group */
            group: string;
        };
        /** DraftBackground */
        DraftBackground: {
            /**
             * Mode
             * @enum {string}
             */
            mode: "raw" | "automatic" | "confirmed_roi";
        };
        /** DraftCellProcessing */
        DraftCellProcessing: {
            /** Channel */
            channel: string;
            detector?: components["schemas"]["CellposeDetectorSpec"];
        };
        /** DraftChannel */
        DraftChannel: {
            /** Token */
            token: string;
            /** Stain */
            stain: string | null;
            /**
             * Role
             * @enum {string}
             */
            role: "nuclear" | "measure" | "unused";
            /** Reason */
            reason: string;
        };
        /**
         * DraftChoice
         * @description An item the researcher decides and the images and records do not (which channel is the nuclear stain, which
         *     group a field belongs to): a short question and options, each written as the researcher's next message. Lengths
         *     and counts are checked by validation, so a long option refuses the settings but keeps the answer's text.
         */
        DraftChoice: {
            /** Question */
            question: string;
            /** Options */
            options: string[];
        };
        /** DraftFigure */
        DraftFigure: {
            /**
             * Kind
             * @enum {string}
             */
            kind: "field-distribution" | "unit-comparison" | "paired" | "association-scatter";
            /**
             * Metric
             * @enum {string}
             */
            metric: "area" | "mean_raw" | "integral_raw" | "mean_corrected" | "integral_corrected" | "ncl_log2_nucleoplasm_over_nucleoli" | "nucleolar_area_fraction" | "nucleolar_count";
            /** Channel */
            channel: string | null;
            /** Region */
            region?: ("nucleus" | "nucleoli" | "nucleoplasm" | "supplied") | null;
            /**
             * Analysis Index
             * @default 0
             */
            analysis_index: number;
        };
        /**
         * DraftFigurePresentation
         * @description How the main figure is composed (common-statistics figure 2.0.0); the researcher adopts it.
         */
        DraftFigurePresentation: {
            /**
             * Composition
             * @enum {string}
             */
            composition: "quantification" | "images-quantification";
            legend_terms: components["schemas"]["DraftLegendTerms"] | null;
        };
        /** DraftGfpSelection */
        DraftGfpSelection: {
            /** Channel */
            channel: string;
            /**
             * Unit
             * @default nucleus
             * @enum {string}
             */
            unit: "nucleus" | "cell_roi";
            /**
             * Method
             * @enum {string}
             */
            method: "manual" | "batch_otsu" | "negative_control";
            /** Threshold */
            threshold?: number | null;
            /**
             * Values
             * @default raw
             * @enum {string}
             */
            values: "raw" | "corrected";
            /**
             * Keep
             * @default positive
             * @enum {string}
             */
            keep: "positive" | "negative";
            /**
             * Percentile
             * @default 99
             */
            percentile: number;
        };
        /**
         * DraftLegendTerms
         * @description Facts of the figure legend the workspace does not record, as the researcher stated them.
         *     Never values, effects or conclusions (publication figures plan.md FM-01, FL-05).
         */
        DraftLegendTerms: {
            /** Cell Line */
            cell_line: string | null;
            /** Treatment */
            treatment: string | null;
            /** Stains */
            stains: string | null;
        };
        /** DraftMetric */
        DraftMetric: {
            /**
             * Metric
             * @enum {string}
             */
            metric: "area" | "mean_raw" | "integral_raw" | "mean_corrected" | "integral_corrected" | "ncl_log2_nucleoplasm_over_nucleoli" | "nucleolar_area_fraction" | "nucleolar_count";
            /** Channel */
            channel: string | null;
            /** Region */
            region?: ("nucleus" | "nucleoli" | "nucleoplasm" | "supplied") | null;
        };
        /** DraftNuclearProcessing */
        DraftNuclearProcessing: {
            /** Channel */
            channel: string;
            /** Detection Max Side Px */
            detection_max_side_px?: number | null;
            detector?: components["schemas"]["NuclearDetectorSpec"];
        };
        /** DraftNucleolarProcessing */
        DraftNucleolarProcessing: {
            /** Channel */
            channel: string;
            /** Detector */
            detector: components["schemas"]["NucleolarDetectorV11"] | components["schemas"]["NucleolarDetectorV20"] | components["schemas"]["NucleolarDetectorV21"] | components["schemas"]["NclObjectDetector"] | components["schemas"]["CellposeDetectorSpec"] | components["schemas"]["NclCellposeDetectorSpec"] | components["schemas"]["NclParentCellposeDetectorSpec"];
        };
        /**
         * DraftProcessing
         * @description Registered execution settings only; not code, masks or biological confirmations.
         */
        DraftProcessing: {
            /**
             * Version
             * @default 1.0.0
             * @constant
             */
            version: "1.0.0";
            nuclei: components["schemas"]["DraftNuclearProcessing"] | null;
            nucleoli: components["schemas"]["DraftNucleolarProcessing"] | null;
            signal: components["schemas"]["DraftSignalProcessing"] | null;
            cells?: components["schemas"]["DraftCellProcessing"] | null;
        };
        /** DraftSignalProcessing */
        DraftSignalProcessing: {
            /** Channel */
            channel: string;
            detector: components["schemas"]["SignalDetectorSpec"];
        };
        /** DraftStatistics */
        DraftStatistics: {
            /**
             * Kind
             * @enum {string}
             */
            kind: "descriptive" | "comparison" | "association";
            /** Test */
            test: ("welch-t" | "paired-t" | "mann-whitney-u" | "wilcoxon") | null;
            /** Omnibus */
            omnibus: ("welch-anova" | "kruskal-wallis") | null;
            /** Association */
            association: ("pearson" | "spearman") | null;
            x?: components["schemas"]["DraftMetric"] | null;
            y?: components["schemas"]["DraftMetric"] | null;
        };
        /** DroppedResult */
        DroppedResult: {
            /**
             * Target
             * @enum {string}
             */
            target: "nuclei" | "gfp" | "ncl" | "nucleoli" | "nucleoplasm" | "cell";
            /** Revision Id */
            revision_id: string;
        };
        /** EstimateInterval */
        EstimateInterval: {
            /** Estimate */
            estimate: number | null;
            /** Ci Low */
            ci_low: number | null;
            /** Ci High */
            ci_high: number | null;
            /**
             * Confidence Level
             * @default 0.95
             */
            confidence_level: number;
            /** Basis */
            basis: string | null;
            /** Unavailable Reason */
            unavailable_reason: string | null;
        };
        /** ExcludedStratumField */
        ExcludedStratumField: {
            /** Field Id */
            field_id: string;
            /** Reason */
            reason: string | null;
        };
        /** Exclusion */
        Exclusion: {
            /** Field Id */
            field_id: string;
            /** Nucleus Id */
            nucleus_id?: number | null;
            /** Reason */
            reason: string;
        };
        /** ExperimentComparisonView */
        ExperimentComparisonView: {
            /**
             * Analysis Kind
             * @default region-comparison
             * @constant
             */
            analysis_kind: "region-comparison";
            /**
             * Source Kind
             * @default region-2d
             * @constant
             */
            source_kind: "region-2d";
            /**
             * Region Comparison Version
             * @default 3.0.0
             * @constant
             */
            region_comparison_version: "3.0.0";
            /** Inference Version */
            inference_version: string;
            /** Revision Id */
            revision_id: string;
            /** Source Fingerprint */
            source_fingerprint: string;
            spec: components["schemas"]["RegionComparisonRequestV3"];
            /** Metric */
            metric: string;
            /** Unit */
            unit: string;
            /** Region */
            region: {
                [key: string]: unknown;
            };
            /** Channel */
            channel: {
                [key: string]: unknown;
            } | null;
            /** Source Fields */
            source_fields: {
                [key: string]: unknown;
            }[];
            /** Source Field Ledger */
            source_field_ledger: {
                [key: string]: unknown;
            }[];
            /** Observation Ledger */
            observation_ledger: {
                [key: string]: unknown;
            }[];
            /** Plot Data */
            plot_data: {
                [key: string]: unknown;
            }[];
            /** Field Summary */
            field_summary: {
                [key: string]: unknown;
            }[];
            /** Sample Summary */
            sample_summary: {
                [key: string]: unknown;
            }[];
            /** Unit Summary */
            unit_summary: {
                [key: string]: unknown;
            }[];
            /** Unit Ledger */
            unit_ledger: {
                [key: string]: unknown;
            }[];
            /** Pair Ledger */
            pair_ledger: {
                [key: string]: unknown;
            }[];
            /** Counts */
            counts: {
                [key: string]: unknown;
            }[];
            /** Selection */
            selection: {
                [key: string]: unknown;
            };
            /** Missingness */
            missingness: {
                [key: string]: unknown;
            }[];
            /** Excluded Failed Fields */
            excluded_failed_fields: {
                [key: string]: unknown;
            }[];
            /** Acquisition */
            acquisition: {
                [key: string]: unknown;
            };
            /** Comparisons */
            comparisons: {
                [key: string]: unknown;
            }[];
            /** Means */
            means: {
                [key: string]: unknown;
            }[];
            /** Warnings */
            warnings: string[];
            /** Other Stains */
            other_stains?: components["schemas"]["OtherStain"][];
            /** Omnibus */
            omnibus: {
                [key: string]: unknown;
            } | null;
            /** Method Settings */
            method_settings: {
                [key: string]: unknown;
            };
            estimates?: components["schemas"]["ComparisonEstimates"] | null;
            compartment_missing?: components["schemas"]["CompartmentMissingSummary"] | null;
            stratum?: components["schemas"]["StratumRecord"] | null;
            brightness?: components["schemas"]["BrightnessDecision"] | null;
            positive?: components["schemas"]["PositiveDecision"] | null;
            /** Nucleus Ledger */
            nucleus_ledger?: {
                [key: string]: unknown;
            }[];
            /** Changes */
            changes: components["schemas"]["ComparedChange"][];
            without_other_settings?: components["schemas"]["WithoutOtherSettings"] | null;
            record?: components["schemas"]["ComparisonRecord"] | null;
            p_value: components["schemas"]["PValueState"];
            /** Notes */
            notes: components["schemas"]["ComparisonNote"][];
            /** Figure */
            figure: {
                [key: string]: unknown;
            };
        };
        /** ExperimentDesign */
        ExperimentDesign: {
            /**
             * Version
             * @default 1.0.0
             * @constant
             */
            version: "1.0.0";
            /**
             * Layout
             * @enum {string}
             */
            layout: "single" | "pair";
            /** Groups */
            groups: components["schemas"]["ExperimentGroup"][];
            /** Control Group Id */
            control_group_id?: string | null;
            /** Runs */
            runs?: components["schemas"]["ExperimentRun"][];
            /**
             * Independence Confirmed
             * @default false
             */
            independence_confirmed: boolean;
            /**
             * Acquisition Confirmed
             * @default false
             */
            acquisition_confirmed: boolean;
            /** Run Preparation */
            run_preparation?: ("separate" | "shared" | "unknown") | null;
            /** Fields */
            fields?: {
                [key: string]: components["schemas"]["FieldAssignment"];
            };
        };
        /** ExperimentGroup */
        ExperimentGroup: {
            /** Id */
            id: string;
            /** Label */
            label: string;
        };
        /**
         * ExperimentLabel
         * @description A group, a level of the further difference, a run or an animal.
         */
        ExperimentLabel: {
            /** Id */
            id: string;
            /** Label */
            label: string;
            read_from?: components["schemas"]["LabelSource"] | null;
        };
        /** ExperimentLayout */
        ExperimentLayout: {
            /**
             * Version
             * @constant
             */
            version: "2.0.0";
            /** Groups */
            groups: components["schemas"]["ExperimentLabel"][];
            /** Control Group Id */
            control_group_id?: string | null;
            second?: components["schemas"]["FurtherDifference"] | null;
            /**
             * Unit
             * @default run
             * @enum {string}
             */
            unit: "run" | "animal";
            /** Units */
            units?: components["schemas"]["ExperimentLabel"][];
            /** Fields */
            fields?: {
                [key: string]: components["schemas"]["ImagePlace"];
            };
        };
        /**
         * ExperimentNote
         * @description What the researcher wrote about the experiment (by default, the goal of the analysis proposal).
         */
        ExperimentNote: {
            /** Purpose */
            purpose?: string | null;
            /** Cells */
            cells?: string | null;
            /** Stains */
            stains?: string[];
        };
        /**
         * ExperimentRun
         * @description One independently performed experiment (seeded, treated and stained separately).
         */
        ExperimentRun: {
            /** Id */
            id: string;
            /** Label */
            label: string;
            /** Performed On */
            performed_on?: string | null;
            /** Acquired On */
            acquired_on?: string | null;
        };
        /**
         * ExploratoryGfpGateFilter
         * @description Nuclear-object mean gate; thresholds never classify individual image pixels.
         */
        ExploratoryGfpGateFilter: {
            /**
             * Version
             * @constant
             */
            version: "1.1.0";
            /**
             * Gate Protocol
             * @constant
             */
            gate_protocol: "gfp-gate/3.0.0";
            /** Gfp Channel Id */
            gfp_channel_id: string;
            /**
             * Method
             * @enum {string}
             */
            method: "manual" | "batch_otsu";
            /**
             * Threshold
             * @default null
             */
            threshold: number | null;
            /**
             * Values
             * @default raw
             * @enum {string}
             */
            values: "raw" | "corrected";
            /**
             * Unit
             * @default nucleus
             * @enum {string}
             */
            unit: "nucleus" | "cell_roi";
            /**
             * Keep
             * @enum {string}
             */
            keep: "positive" | "negative";
        };
        /** ExposureTaken */
        ExposureTaken: {
            /** Exposure Ms */
            exposure_ms: number;
            /** Field Ids */
            field_ids: string[];
        };
        /** FieldAssignment */
        FieldAssignment: {
            /** Group Id */
            group_id: string;
            /** Run Id */
            run_id: string;
            /** Sample */
            sample?: string | null;
            /** Acquired On */
            acquired_on?: string | null;
        };
        /** FieldLinkWrite */
        FieldLinkWrite: {
            /** Version */
            version: number;
            /** Selection Version */
            selection_version: number;
            /**
             * Kind
             * @enum {string}
             */
            kind: "analysis" | "reference";
            /** Reference For Field Id */
            reference_for_field_id?: string | null;
        };
        /** FieldMetadata */
        FieldMetadata: {
            /** Condition */
            condition: string;
            /** Experimental Unit */
            experimental_unit: string;
            /** Sample */
            sample: string;
            /** Acquisition Date */
            acquisition_date: string;
            /** Pair */
            pair?: string | null;
            /** Repeat Length */
            repeat_length?: number | null;
            /** Pixel Size Um */
            pixel_size_um?: number | null;
        };
        /** FieldReading */
        FieldReading: {
            /**
             * Version
             * @default field-reading/1.0.0
             * @constant
             */
            version: "field-reading/1.0.0";
            /** Import Id */
            import_id: string;
            /** Sources */
            sources: components["schemas"]["ReadingSource"][];
            /** Format */
            format: string;
            /** Reader */
            reader: string;
            /** Reader Version */
            reader_version?: string | null;
            /** Position */
            position?: string | null;
            /**
             * Number
             * @default 0
             */
            number: number;
            /**
             * Of
             * @default 1
             */
            of: number;
            /** Place Um */
            place_um?: number[] | null;
            /** Form */
            form: string;
            /** Colours */
            colours: components["schemas"]["ColourRead"][];
            resolution?: components["schemas"]["ResolutionRead"] | null;
            heights?: components["schemas"]["HeightsRead"] | null;
            times?: components["schemas"]["TimesRead"] | null;
            /**
             * Axis
             * @default recorded
             * @enum {string}
             */
            axis: "recorded" | "not_recorded" | "chosen";
            /** Exported */
            exported?: ("three" | "equal" | "one_hue" | "largest") | null;
            /**
             * Bright Ground
             * @default false
             */
            bright_ground: boolean;
            /**
             * Inverted
             * @default false
             */
            inverted: boolean;
            /**
             * Lines Over Time
             * @default false
             */
            lines_over_time: boolean;
            /**
             * Upright
             * @default false
             */
            upright: boolean;
            /**
             * Cut Off
             * @default false
             */
            cut_off: boolean;
            /** Not Read */
            not_read?: components["schemas"]["PlanesNotRead"][];
            /** Absent */
            absent?: string[];
            /** Same Place */
            same_place?: string[];
            /** Other Size */
            other_size?: string[];
            /** How */
            how?: ("one_place" | "several_places" | "undecided") | null;
            /** Nuclei */
            nuclei?: string | null;
            /** Nuclei Likely */
            nuclei_likely?: string | null;
        };
        /**
         * FieldResult
         * @description The result a finished analysis holds for one field. `failure`: why it has none; its counts are then 0.
         */
        FieldResult: {
            /** Field Id */
            field_id: string;
            /** Revision Id */
            revision_id: string;
            /** Recipe */
            recipe: {
                [key: string]: unknown;
            };
            /** Measurement */
            measurement: {
                [key: string]: unknown;
            } | null;
            /** Protocol Version */
            protocol_version: string;
            /** Exclusions */
            exclusions: {
                [key: string]: unknown;
            }[];
            /** Backgrounds */
            backgrounds: {
                [key: string]: unknown;
            };
            /** Confirmed Channel Ids */
            confirmed_channel_ids: string[];
            /** Mask Revision Id */
            mask_revision_id: string | null;
            /**
             * Regions
             * @description The outlined regions, excluded ones included
             */
            regions: number;
            /**
             * Channels
             * @description The channels measured
             */
            channels: string[];
            /**
             * Saturated
             * @description The channels with a saturated pixel in a region that is not excluded
             */
            saturated: string[];
            /**
             * Saturated Regions
             * @description How many regions those are, by channel; empty where an earlier version saved the result
             */
            saturated_regions?: {
                [key: string]: number;
            };
            /**
             * Saturation Unknown Regions
             * @description Of how many others nobody can know whether they have such a pixel, by channel
             */
            saturation_unknown_regions?: {
                [key: string]: number;
            };
            /**
             * Channel Provenance
             * @description What each channel, named by its ID, was measured from
             */
            channel_provenance: {
                [key: string]: unknown;
            }[];
            /**
             * Stains
             * @description Each channel's stain as the analysis recorded it
             */
            stains: {
                [key: string]: string | null;
            };
            /** Failure */
            failure: string | null;
        };
        /**
         * FieldSummarySelection
         * @description One observation per field: nucleus counts and positivity among adopted nuclei.
         *
         *     Positivity reuses the recorded nucleus gates (negative-control gfp-gate/2.0.0
         *     or exploratory gfp-gate/3.0.0) with keep="positive"; the gate channel is the
         *     channel that is judged, whatever its stain. In a comparison 3.0.0 the limits can
         *     follow from the brightness of the compared nuclei (positive-nuclei/1.0.0).
         */
        FieldSummarySelection: {
            /**
             * Source
             * @constant
             */
            source: "field-summary";
            /**
             * Version
             * @default 1.0.0
             * @constant
             */
            version: "1.0.0";
            /** Region Set Id */
            region_set_id: string;
            /**
             * Metric
             * @enum {string}
             */
            metric: "nucleus_count" | "nucleus_density_per_mm2" | "positive_count" | "positive_fraction";
            /** Positivity */
            positivity?: components["schemas"]["GfpGateFilter"] | components["schemas"]["ExploratoryGfpGateFilter"] | components["schemas"]["ChannelGateFilter"] | components["schemas"]["PositiveNucleiFilter"] | null;
        };
        /** FieldView */
        FieldView: {
            /** Id */
            id: string;
            /** Workspace Id */
            workspace_id: string;
            metadata: components["schemas"]["FieldMetadata"];
            image_info: components["schemas"]["ImageInfo"];
            /** Synthetic */
            synthetic: boolean;
        };
        /**
         * FigureAxes
         * @description Versioned display scales and scatter X bounds; never transform source values.
         */
        FigureAxes: {
            /**
             * Version
             * @constant
             */
            version: "1.0.0";
            /**
             * X Scale
             * @default linear
             * @enum {string}
             */
            x_scale: "linear" | "log10" | "log2";
            /**
             * Y Scale
             * @default linear
             * @enum {string}
             */
            y_scale: "linear" | "log10" | "log2";
            /**
             * X Min
             * @default null
             */
            x_min: number | null;
            /**
             * X Max
             * @default null
             */
            x_max: number | null;
            /**
             * X Tick Step
             * @default null
             */
            x_tick_step: number | null;
        };
        /** FigureDraft */
        FigureDraft: {
            /**
             * Metric
             * @default area_px
             */
            metric: ("area_px" | "area_um2" | "mean" | "median" | "integrated" | "mean_corrected" | "median_corrected" | "integrated_corrected" | "solidity" | "axis_ratio" | "eccentricity" | "circularity") | ("ncl_nucleus_mean" | "ncl_nucleus_median" | "ncl_nucleus_integrated" | "ncl_nucleus_mean_corrected" | "ncl_nucleus_median_corrected" | "ncl_nucleus_integrated_corrected" | "ncl_nucleoli_mean" | "ncl_nucleoli_median" | "ncl_nucleoli_integrated" | "ncl_nucleoli_mean_corrected" | "ncl_nucleoli_median_corrected" | "ncl_nucleoli_integrated_corrected" | "ncl_nucleoplasm_mean" | "ncl_nucleoplasm_median" | "ncl_nucleoplasm_integrated" | "ncl_nucleoplasm_mean_corrected" | "ncl_nucleoplasm_median_corrected" | "ncl_nucleoplasm_integrated_corrected" | "gfp_mean" | "gfp_median" | "gfp_integrated" | "gfp_mean_corrected" | "gfp_median_corrected" | "gfp_integrated_corrected" | "nucleus_area_px" | "nucleus_area_um2" | "nucleolar_area_px" | "nucleolar_area_um2" | "nucleoplasm_area_px" | "nucleoplasm_area_um2" | "nucleolar_count" | "nucleolar_area_fraction" | "ncl_nucleoplasm_over_nucleoli" | "ncl_log2_nucleoplasm_over_nucleoli" | "ncl_legacy_release") | ("nucleus_count" | "nucleus_density_per_mm2" | "positive_count" | "positive_fraction") | ("nucleolar_area_px" | "nucleolar_area_um2" | "nucleolar_eccentricity" | "largest_nucleolus_fraction" | "nucleolar_circularity");
            /** Channel Id */
            channel_id?: string | null;
            /** Plot */
            plot?: components["schemas"]["CommonComparisonPlot"] | components["schemas"]["AssociationPlot"] | null;
            /** Composition By */
            composition_by?: ("researcher" | "proposal") | null;
        };
        /**
         * FigurePresentation
         * @description Presentation of a publication figure (common-statistics figure 2.0.0). Never changes a value.
         *
         *     An omitted field is chosen from the saved result (docs/drafts/publication-figures/plan.md §4.3).
         */
        FigurePresentation: {
            /**
             * Version
             * @constant
             */
            version: "1.0.0";
            /** Observations */
            observations?: ("points" | "violin" | "box" | "none") | null;
            /** Color By */
            color_by?: ("run" | "group") | null;
            /**
             * Annotation
             * @default value
             * @enum {string}
             */
            annotation: "value" | "stars" | "none";
            /**
             * Size
             * @default panel
             * @enum {string}
             */
            size: "panel" | "single-column" | "double-column" | "custom";
            /**
             * Composition
             * @default quantification
             * @enum {string}
             */
            composition: "quantification" | "images-quantification";
            /** Image Fields */
            image_fields?: {
                [key: string]: string;
            };
            /**
             * Outlines
             * @default true
             */
            outlines: boolean;
        };
        /** FigureRenderRequest */
        FigureRenderRequest: {
            /** Plot */
            plot: {
                [key: string]: unknown;
            };
            /** Request Id */
            request_id: string;
        };
        /**
         * FigureStyle
         * @description Presentation-only extension; omitted style retains historical rendering.
         */
        FigureStyle: {
            /**
             * Version
             * @constant
             */
            version: "1.0.0";
            /** Series Colors */
            series_colors?: {
                [key: string]: string;
            };
            /**
             * Show Legend
             * @default true
             */
            show_legend: boolean;
        };
        /**
         * FurtherDifference
         * @description What differs between the images beside the groups (a cell line, a genotype, a time).
         */
        FurtherDifference: {
            /** Label */
            label?: string | null;
            /** Levels */
            levels: components["schemas"]["ExperimentLabel"][];
        };
        /** GfpGateField */
        GfpGateField: {
            /** Field Id */
            field_id: string;
            /** Revision Id */
            revision_id: string;
            /**
             * Control
             * @default false
             */
            control: boolean;
        };
        /**
         * GfpGateFilter
         * @description Optional nucleus filter 1.0.0: keep nuclei by the negative-control GFP gate (gfp-gate/2.0.0).
         *
         *     The percentile is the researcher's recorded choice (50 to <100); it is never
         *     searched or tuned by the software. Control fields supply the per-date
         *     threshold and are never compared observations.
         */
        GfpGateFilter: {
            /**
             * Version
             * @constant
             */
            version: "1.0.0";
            /**
             * Gate Protocol
             * @constant
             */
            gate_protocol: "gfp-gate/2.0.0";
            /** Gfp Channel Id */
            gfp_channel_id: string;
            /**
             * Percentile
             * @default 99
             */
            percentile: number;
            /** Control Field Ids */
            control_field_ids: string[];
            /**
             * Keep
             * @enum {string}
             */
            keep: "positive" | "negative";
        };
        /** GfpGateRequest */
        GfpGateRequest: {
            /** Gfp Channel Id */
            gfp_channel_id: string;
            /**
             * Percentile
             * @default 99
             */
            percentile: number;
            /** Fields */
            fields: components["schemas"]["GfpGateField"][];
            /**
             * Method
             * @default negative_control
             * @enum {string}
             */
            method: "negative_control" | "manual" | "batch_otsu";
            /** Threshold */
            threshold?: number | null;
            /**
             * Values
             * @default raw
             * @enum {string}
             */
            values: "raw" | "corrected";
            /**
             * Unit
             * @default nucleus
             * @enum {string}
             */
            unit: "nucleus" | "cell_roi";
        };
        /** GroupEstimate */
        GroupEstimate: {
            /** Condition */
            condition: string;
            /** N */
            n: number;
            /** Mean */
            mean: number | null;
            /** Sd */
            sd: number | null;
            /** Ci Low */
            ci_low: number | null;
            /** Ci High */
            ci_high: number | null;
            /** Unavailable Reason */
            unavailable_reason: string | null;
        };
        /** HTTPValidationError */
        HTTPValidationError: {
            /** Detail */
            detail?: components["schemas"]["ValidationError"][];
        };
        /**
         * HeightsChoice
         * @description ``projection`` puts planes together: all of them, or from ``first`` to ``last``. ``plane`` uses the one of ``first``. A
         *     file with fewer planes gives its nearest ones.
         */
        HeightsChoice: {
            /**
             * Mode
             * @default projection
             * @enum {string}
             */
            mode: "projection" | "plane";
            /** First */
            first?: number | null;
            /** Last */
            last?: number | null;
        };
        /**
         * HeightsRead
         * @description The planes along Z. In a projection the values are the sum of the planes used and the outlines come from their
         *     largest value; of one plane both are the same. ``middle``: the file does not say what its planes are, so the one in the
         *     middle is used and nothing is put together.
         */
        HeightsRead: {
            /** Count */
            count: number;
            /**
             * Mode
             * @enum {string}
             */
            mode: "projection" | "plane" | "middle";
            /** First */
            first: number;
            /** Last */
            last: number;
            /** Step Um */
            step_um?: number | null;
        };
        /**
         * ImageBrightness
         * @description What becomes of the measured values of one image: (value - background) * factor.
         */
        ImageBrightness: {
            /** Background */
            background: number | null;
            /** Background From */
            background_from: ("image" | "unit") | null;
            /** Factor */
            factor: number;
        };
        /** ImageInfo */
        ImageInfo: {
            /** Shape */
            shape: number[];
            /** Dtype */
            dtype: string;
            /** Legacy */
            legacy: boolean;
            /** Inputs */
            inputs: {
                [key: string]: {
                    [key: string]: unknown;
                };
            };
            /** Axes */
            axes: string;
            /** Channel Mapping */
            channel_mapping: (string | number)[];
            /** Channel Roles */
            channel_roles?: ("dapi" | "ncl" | "gfp")[];
            /** Channel Dtypes */
            channel_dtypes?: {
                [key: string]: string;
            };
        };
        /**
         * ImagePlace
         * @description What is known of an image; None where nothing says it.
         */
        ImagePlace: {
            /** Group Id */
            group_id?: string | null;
            /** Level Id */
            level_id?: string | null;
            /** Unit Id */
            unit_id?: string | null;
        };
        /**
         * ImportArrangement
         * @description Which files are one field, and what is used of the pictures that were set aside. What is not given stays.
         */
        ImportArrangement: {
            /**
             * Version
             * @description `version` of the import as the window has it: another one may have changed it meanwhile
             */
            version: number;
            /** @description Instead of the plan that was sent, for the files that are announced by now. It speaks of those that are no field yet, and of those of the fields in `change`: every other field stays as it is, whatever the plan says of its files. It may complete a field with new files */
            plan?: components["schemas"]["ImportPlan"] | null;
            /**
             * Use
             * @description The ids of all pictures that are used although they were set aside
             */
            use?: string[] | null;
            /**
             * Change
             * @description The fields whose files the plan puts together or takes apart
             */
            change?: string[];
            /**
             * Stopped
             * @description Takes a change back: the jobs that were to read it, stopped before they began. What nobody has read is not read once more
             */
            stopped?: string[];
        };
        /** ImportFile */
        ImportFile: {
            /**
             * Path
             * @description The name with the folders above it, as it was chosen (webkitRelativePath)
             */
            path: string;
            /** Bytes */
            bytes: number;
            /**
             * Modified
             * @description When it was last changed, in milliseconds (File.lastModified). Two files are one only when path, bytes and this agree: images of one camera have one size, and two folders one name
             */
            modified?: number | null;
        };
        /** ImportFileView */
        ImportFileView: {
            /** Number */
            number: number;
            /** Path */
            path: string;
            /** Bytes */
            bytes: number;
            /** Modified */
            modified?: number | null;
            /**
             * Received
             * @description Bytes that have arrived: the next piece begins there
             */
            received: number;
        };
        /**
         * ImportPlan
         * @description Which files are one field, read from their names. A file that is not named here, or that a file of the microscope
         *     names as its own, needs no plan. Where several files have one path, the first mention means the first of them.
         */
        ImportPlan: {
            /** Fields */
            fields?: components["schemas"]["PlannedField"][];
        };
        /**
         * ImportProblem
         * @description What stopped the whole reading. What was read before stays, and starting again goes on from there.
         */
        ImportProblem: {
            /** Code */
            code: string;
            /** Reason */
            reason: string;
            /** Next */
            next: string;
        };
        /** ImportProgress */
        ImportProgress: {
            /** Files */
            files: number;
            /** Bytes */
            bytes: number;
            /**
             * Read
             * @description Files that the reading is done with, whether they gave a picture or not
             */
            read: number;
            /**
             * Fields
             * @description Fields so far. Each is registered, and listed with the others of the workspace, as soon as it is read
             */
            fields: number;
            /**
             * Now
             * @description The file that is being read
             */
            now?: string | null;
        };
        /**
         * ImportRequest
         * @description What was chosen. The files themselves follow, each by its place in this list, counted from 0.
         */
        ImportRequest: {
            /** Client Import Id */
            client_import_id: string;
            /** Files */
            files: components["schemas"]["ImportFile"][];
            plan?: components["schemas"]["ImportPlan"] | null;
        };
        /** ImportView */
        ImportView: {
            /** Id */
            id: string;
            /** Client Import Id */
            client_import_id: string;
            /** Created */
            created: number;
            /**
             * State
             * @enum {string}
             */
            state: "receiving" | "queued" | "reading" | "done" | "failed" | "cancelled";
            /**
             * Version
             * @description Counts the changes of the plan and of the pictures that are used. Whoever changes them says which one it has seen
             */
            version: number;
            /**
             * Job Id
             * @description The job that reads it, for cancelling
             */
            job_id: string | null;
            /**
             * Piece Bytes
             * @description The most that one request carries of a file
             * @default 67108864
             */
            piece_bytes: number;
            progress: components["schemas"]["ImportProgress"];
            /** Fields */
            fields: components["schemas"]["ImportedField"][];
            /** Aside */
            aside: components["schemas"]["SetAside"][];
            /** Without Picture */
            without_picture: components["schemas"]["WithoutPicture"][];
            problem?: components["schemas"]["ImportProblem"] | null;
            /**
             * Waiting
             * @description In the Web service: why the reading waits for more than its turn, as of a job
             */
            waiting?: ("budget" | "paused" | "lab_images" | "large" | "workers" | "storage") | null;
        };
        /** ImportedField */
        ImportedField: {
            /** Field Id */
            field_id: string;
            /** Name */
            name: string | null;
            /**
             * Path
             * @description The first file that it was read from
             */
            path: string;
            /**
             * Form
             * @description Fields of one form are read in one way; see the scope of a change
             */
            form: string;
            /**
             * Replaces
             * @description Fields that this one took the place of when the reading was changed
             */
            replaces?: string[];
        };
        /**
         * IntakeInspection
         * @description What registration would make of one file. Nothing is stored; the file name is neither read nor returned.
         */
        IntakeInspection: {
            /**
             * Kind
             * @enum {string}
             */
            kind: "native" | "display-rgb" | "ome";
            /**
             * Role
             * @enum {string}
             */
            role: "image" | "label" | "unreadable";
            /**
             * Code
             * @description Registration's reason code for a label or unreadable file; null for an image
             */
            code: string | null;
            /**
             * Found
             * @description The file's own numbers a refusal is about: width and height, z and t, channels, pages or images
             */
            found: {
                [key: string]: number;
            } | null;
            /** Sha256 */
            sha256: string;
            /** Bytes */
            bytes: number;
            /**
             * Shape
             * @description [Y, X] of a decoded image, or a label image's shape as stored in the file
             */
            shape: number[] | null;
            /** Dtype */
            dtype: string | null;
            /**
             * Channel Names
             * @description OME channel names in order (null if unnamed); OME only
             */
            channel_names: (string | null)[] | null;
            /**
             * Thumbnail Png
             * @description Base64 PNG of at most 256 px per side, for display only (first channel of an OME file)
             */
            thumbnail_png: string | null;
        };
        /**
         * IntakeTarget
         * @description Where the researcher asked the images to go; applied once the field exists (#284 control C).
         */
        IntakeTarget: {
            /** Run Id */
            run_id: string;
            /** Group Id */
            group_id: string;
            /** Sample */
            sample?: string | null;
        };
        /** InviteInput */
        InviteInput: {
            /** Token */
            token: string;
        };
        /** JobView */
        JobView: {
            /** Id */
            id: string;
            /** Revision Id */
            revision_id: string;
            /**
             * Kind
             * @enum {string}
             */
            kind: "analysis" | "statistics" | "table-statistics" | "export" | "figure-render" | "publication-package" | "import";
            /**
             * State
             * @enum {string}
             */
            state: "queued" | "running" | "succeeded" | "failed" | "cancelled";
            /** Created */
            created: number;
            /** Error */
            error: string | null;
            /** Attempts */
            attempts: number;
            /** Analysis Mode */
            analysis_mode?: ("experimental-unit" | "exploratory" | "descriptive" | "region-experimental-unit" | "region-association") | null;
            /** Analysis Version */
            analysis_version?: string | null;
            /** Calculated At */
            calculated_at?: number | null;
            /** Source Job Id */
            source_job_id?: string | null;
            /** Waiting */
            waiting?: ("budget" | "paused" | "lab_images" | "large" | "workers" | "storage") | null;
        };
        /** KnownFile */
        KnownFile: {
            /** Bytes */
            bytes: number;
            /**
             * Content
             * @description What a file holds, whatever it is called: its SHA-256, and of one of more than 16 MiB the SHA-256 of the SHA-256s (32 bytes each) of its blocks of 16 MiB
             */
            content: string;
            /**
             * Number
             * @description The file of the import with its path, size and time of change: it is taken for this one where nobody has noted what that holds
             */
            number?: number | null;
        };
        /**
         * KnownFiles
         * @description Files that were chosen again.
         */
        KnownFiles: {
            /** Files */
            files: components["schemas"]["KnownFile"][];
        };
        /**
         * LabelSource
         * @description Where a name was read, as it is written there. The researcher's own words have none.
         */
        LabelSource: {
            /**
             * Place
             * @enum {string}
             */
            place: "folder" | "name" | "table";
            /** Text */
            text: string;
        };
        /**
         * LeftOutUnit
         * @description An experiment (or animal) of which the researcher left images out, and how many of its images are compared. It can hold
         *     several groups, so its group is not named. ``unit`` None: images of a group (``condition``) whose experiment is not known;
         *     without either, images of which nothing is known.
         */
        LeftOutUnit: {
            /** Unit */
            unit: string | null;
            /** Condition */
            condition?: string | null;
            /** Images */
            images: number;
            /** Kept */
            kept: number;
        };
        /** LegacyParameters */
        LegacyParameters: {
            /**
             * Version
             * @default 1.0.0
             * @constant
             */
            version: "1.0.0";
            /**
             * Target Long Dimension Px
             * @default 320
             */
            target_long_dimension_px: number;
            /**
             * Nucleus Area Min Scaled Px
             * @default 300
             */
            nucleus_area_min_scaled_px: number;
            /**
             * Nucleus Area Max Scaled Px
             * @default 6000
             */
            nucleus_area_max_scaled_px: number;
            /**
             * Dapi Snr Min
             * @default 2
             */
            dapi_snr_min: number;
            /**
             * Saturation Fraction Max
             * @default 0.25
             */
            saturation_fraction_max: number;
            /**
             * Apply Quality Exclusions
             * @default true
             */
            apply_quality_exclusions: boolean;
            /**
             * Gfp Mode
             * @default otsu-qc-batch
             * @enum {string}
             */
            gfp_mode: "otsu-qc-batch" | "recipe";
        };
        /** LegacySelection */
        LegacySelection: {
            /**
             * Source
             * @constant
             */
            source: "legacy-cell";
            /**
             * Metric
             * @enum {string}
             */
            metric: "ncl_nucleus_mean" | "ncl_nucleus_median" | "ncl_nucleus_integrated" | "ncl_nucleus_mean_corrected" | "ncl_nucleus_median_corrected" | "ncl_nucleus_integrated_corrected" | "ncl_nucleoli_mean" | "ncl_nucleoli_median" | "ncl_nucleoli_integrated" | "ncl_nucleoli_mean_corrected" | "ncl_nucleoli_median_corrected" | "ncl_nucleoli_integrated_corrected" | "ncl_nucleoplasm_mean" | "ncl_nucleoplasm_median" | "ncl_nucleoplasm_integrated" | "ncl_nucleoplasm_mean_corrected" | "ncl_nucleoplasm_median_corrected" | "ncl_nucleoplasm_integrated_corrected" | "gfp_mean" | "gfp_median" | "gfp_integrated" | "gfp_mean_corrected" | "gfp_median_corrected" | "gfp_integrated_corrected" | "nucleus_area_px" | "nucleus_area_um2" | "nucleolar_area_px" | "nucleolar_area_um2" | "nucleoplasm_area_px" | "nucleoplasm_area_um2" | "nucleolar_count" | "nucleolar_area_fraction" | "ncl_nucleoplasm_over_nucleoli" | "ncl_log2_nucleoplasm_over_nucleoli" | "ncl_legacy_release";
        };
        /**
         * LiveBrightness
         * @description How the brightness was compared, in short; what is said beside the figure stands in ``notes``.
         */
        LiveBrightness: {
            /**
             * Basis
             * @enum {string}
             */
            basis: "above_background" | "as_recorded";
            /** Without Background */
            without_background: string[];
            /** Crowded */
            crowded: string[] | null;
            /** Exposure Ms */
            exposure_ms: number | null;
        };
        /**
         * LiveChange
         * @description What changes from b to a, whether or not it is tested, with the means of both over the values that this difference
         *     compares. The lines of the figure (``means``) can be others: a group can have further units, which another difference
         *     compares or none, so a line can even stand below another one of which its group is higher in every experiment.
         */
        LiveChange: {
            /** Group A */
            group_a: string;
            /** Group B */
            group_b: string;
            /** Mean A */
            mean_a: number | null;
            /** Mean B */
            mean_b: number | null;
            /** Mean Missing Reason */
            mean_missing_reason: "values_on_different_scales" | null;
            change: components["schemas"]["ChangeSize"] | null;
            /** Through */
            through: string[];
        };
        /** LiveComparison */
        LiveComparison: {
            spec: components["schemas"]["RegionComparisonRequestV3"];
            /** Measured In */
            measured_in: string;
            /** Images */
            images: string[];
            /** Units */
            units: components["schemas"]["LiveUnit"][];
            points: components["schemas"]["LivePoints"];
            /** Means */
            means: components["schemas"]["LiveMean"][];
            /** Counts */
            counts: components["schemas"]["LiveCount"][];
            /** Changes */
            changes: components["schemas"]["LiveChange"][];
            /** Comparisons */
            comparisons: components["schemas"]["LiveDifference"][];
            omnibus: components["schemas"]["LiveOmnibus"] | null;
            /** Left Out */
            left_out: components["schemas"]["LiveLeftOut"][];
            /** Other Stains */
            other_stains: components["schemas"]["OtherStain"][];
            /** Saturated Observations */
            saturated_observations: number;
            /** Saturated Fields */
            saturated_fields: number;
            p_value: components["schemas"]["PValueState"];
            /** Notes */
            notes: components["schemas"]["ComparisonNote"][];
            /** Legend */
            legend: string[];
            brightness: components["schemas"]["LiveBrightness"] | null;
            without_other_settings: components["schemas"]["WithoutOtherSettings"] | null;
            positive: components["schemas"]["LivePositive"] | null;
        };
        /** LiveComparisonAnswer */
        LiveComparisonAnswer: {
            /** Experiment Sha256 */
            experiment_sha256: string;
            /** Groups */
            groups: components["schemas"]["LiveGroup"][];
            /** Comparisons */
            comparisons: (components["schemas"]["LiveComparison"] | components["schemas"]["LiveUndivided"] | string)[];
            /** Without Result */
            without_result: string[];
            /** Measured Otherwise */
            measured_otherwise: string[];
        };
        /** LiveComparisonRequest */
        LiveComparisonRequest: {
            experiment: components["schemas"]["ExperimentLayout"];
            /** Images */
            images: components["schemas"]["LiveImage"][];
            /** Left Out */
            left_out?: string[] | null;
            /** Measures */
            measures: components["schemas"]["LiveMeasure"][];
            /** Contrasts */
            contrasts?: components["schemas"]["ComparedGroup"][][] | null;
        };
        /**
         * LiveCount
         * @description What stands in one group of the figure.
         */
        LiveCount: {
            /** Condition */
            condition: string;
            /** Observations */
            observations: number;
            /** Selected Fields */
            selected_fields: number;
            /** Experimental Units */
            experimental_units: number;
            /** Cut Observations */
            cut_observations: number;
        };
        /**
         * LiveDifference
         * @description The difference a − b with its test.
         */
        LiveDifference: {
            /** Group A */
            group_a: string;
            /** Group B */
            group_b: string;
            /** Mean A */
            mean_a: number | null;
            /** Mean B */
            mean_b: number | null;
            /** Mean Missing Reason */
            mean_missing_reason: "values_on_different_scales" | null;
            change: components["schemas"]["ChangeSize"] | null;
            /** Through */
            through: string[];
            /** N A */
            n_a: number;
            /** N B */
            n_b: number;
            /** P Value */
            p_value: number;
            /** P Holm */
            p_holm: number;
        };
        /**
         * LiveGroup
         * @description A group of the figure with the name it has there.
         */
        LiveGroup: {
            /** Group Id */
            group_id?: string | null;
            /** Level Id */
            level_id?: string | null;
            /** Condition */
            condition: string;
        };
        /**
         * LiveImage
         * @description An image with the result to read.
         */
        LiveImage: {
            /** Field Id */
            field_id: string;
            /** Revision Id */
            revision_id: string;
        };
        /**
         * LiveLeftOut
         * @description A group that is drawn and not tested, and how many experiments or animals it lacks.
         */
        LiveLeftOut: {
            /** Condition */
            condition: string;
            /** Units */
            units: number;
            /** Needed */
            needed: number;
        };
        /**
         * LiveMean
         * @description The line of a group: the mean over the units that are ``compared``. A group whose values lie on different scales has none, and is
         *     drawn without a line.
         */
        LiveMean: {
            /** Condition */
            condition: string;
            /** Mean */
            mean: number | null;
            /** Mean Missing Reason */
            mean_missing_reason: "values_on_different_scales" | null;
        };
        /**
         * LiveMeasure
         * @description What is measured, and the choices a researcher can make about its test (RegionComparisonRequestV3).
         */
        LiveMeasure: {
            /** Selection */
            selection: components["schemas"]["RegionSelection"] | components["schemas"]["CompartmentSummarySelection"] | components["schemas"]["CompartmentSummarySelectionV11"] | components["schemas"]["FieldSummarySelection"];
            /**
             * Method
             * @default automatic
             * @enum {string}
             */
            method: "automatic" | "rank";
            /**
             * P From
             * @default 3
             * @enum {integer}
             */
            p_from: 2 | 3;
        };
        /**
         * LiveNuclei
         * @description Every nucleus that was judged, column by column: its image by its place in ``images``, its number there, and whether
         *     it is positive (None as long as that is not known). Only the last changes with the slider.
         */
        LiveNuclei: {
            /** Image */
            image: number[];
            /** Region */
            region: number[];
            /** Positive */
            positive: boolean[] | null;
        };
        /** LiveOmnibus */
        LiveOmnibus: {
            /** Method */
            method: string;
            /** P Value */
            p_value: number;
        };
        /**
         * LivePoints
         * @description Every value shown, column by column: the unit and the image by their place in ``units`` and ``images``.
         */
        LivePoints: {
            /** Unit */
            unit: number[];
            /** Image */
            image: number[];
            /** Region */
            region: (number | null)[];
            /** Value */
            value: number[];
        };
        /** LivePositive */
        LivePositive: {
            /** Shift */
            shift: number | null;
            axis: components["schemas"]["BrightnessAxis"];
            /** Units */
            units: components["schemas"]["LivePositiveUnit"][];
            nuclei: components["schemas"]["LiveNuclei"];
        };
        /**
         * LivePositiveUnit
         * @description The limit of one experiment (or animal), and the histogram of all its nuclei on the common axis.
         */
        LivePositiveUnit: {
            /** Unit */
            unit: string;
            /** Conditions */
            conditions: string[];
            /** Nuclei */
            nuclei: number;
            /** Positive */
            positive: number | null;
            /** Limit */
            limit: number;
            /** Limit At */
            limit_at: number;
            /** Counts */
            counts: number[];
            /** Divided */
            divided: boolean;
            /**
             * Found From
             * @enum {string}
             */
            found_from: "own" | "all_units" | "control" | "undivided";
        };
        /**
         * LiveUndivided
         * @description The answer about positive nuclei whose nuclei make one population in an experiment ("undivided" in ``positive.units``): whether
         *     all of them are positive or none is not known, so there is no share. The histogram and the limit where the slider starts are
         *     there; once the researcher sets the slider, also to 0, or names a control without the first antibody (``negative_control``), there is a ``LiveComparison``. The brightness is measured all the same.
         */
        LiveUndivided: {
            /**
             * Reason
             * @default positive_nuclei_not_divided
             * @constant
             */
            reason: "positive_nuclei_not_divided";
            /** Images */
            images: string[];
            positive: components["schemas"]["LivePositive"];
            /** Other Stains */
            other_stains: components["schemas"]["OtherStain"][];
            /** Notes */
            notes: components["schemas"]["ComparisonNote"][];
        };
        /** LiveUnit */
        LiveUnit: {
            /** Condition */
            condition: string;
            /** Unit */
            unit: string;
            /** Pair */
            pair: string | null;
            /** Value */
            value: number;
            /** Observations */
            observations: number;
            /** Images */
            images: number;
            /** Compared */
            compared: boolean;
            /** Other Settings */
            other_settings: boolean;
        };
        /** MaskEdit */
        MaskEdit: {
            /** Field Id */
            field_id: string;
            /**
             * Layer
             * @enum {string}
             */
            layer: "nuclei" | "nucleoli" | "manual";
            /**
             * Operation
             * @enum {string}
             */
            operation: "add" | "replace" | "delete" | "merge" | "split";
            /** Ids */
            ids?: number[];
            /** Polygon */
            polygon?: [
                number,
                number
            ][];
            /** Parent Id */
            parent_id?: number | null;
        };
        /** MasksView */
        MasksView: {
            /** Nuclei */
            nuclei: components["schemas"]["ContourView"][];
            /** Nucleoli */
            nucleoli: components["schemas"]["ContourView"][];
            /** Manual */
            manual: components["schemas"]["ContourView"][];
        };
        /**
         * MoreFiles
         * @description Files that are added to an import, such as the folder that belongs to one of its files.
         */
        MoreFiles: {
            /** Files */
            files: components["schemas"]["ImportFile"][];
        };
        /** NclCellposeDetectorSpec */
        NclCellposeDetectorSpec: {
            /**
             * Model
             * @default cpsam_v2
             * @constant
             */
            model: "cpsam_v2";
            /**
             * Model Sha256
             * @default 0f1cc3f7ecdd8a037a57c6c48d9d8921391be4cbce3fa9f13c3e3a2e1253c667
             * @constant
             */
            model_sha256: "0f1cc3f7ecdd8a037a57c6c48d9d8921391be4cbce3fa9f13c3e3a2e1253c667";
            /** Diameter Px */
            diameter_px?: number | null;
            /**
             * Normalization Percentile Low
             * @default 1
             */
            normalization_percentile_low: number;
            /**
             * Normalization Percentile High
             * @default 99
             */
            normalization_percentile_high: number;
            /**
             * Flow Threshold
             * @default 0.4
             */
            flow_threshold: number;
            /**
             * Cellprob Threshold
             * @default 0
             */
            cellprob_threshold: number;
            /**
             * Minimum Area Px
             * @default 15
             */
            minimum_area_px: number;
            /**
             * Maximum Size Fraction
             * @default 1
             */
            maximum_size_fraction: number;
            /** Iterations */
            iterations?: number | null;
            /**
             * Batch Size
             * @default 1
             */
            batch_size: number;
            /**
             * Compute Device
             * @default cpu
             * @enum {string}
             */
            compute_device: "cpu" | "auto" | "cuda";
            /**
             * Engine
             * @default cellpose-sam-ncl
             * @constant
             */
            engine: "cellpose-sam-ncl";
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            protocol_version: "4.1.0";
            /**
             * Smoothing Sigma Px
             * @default 0.9
             */
            smoothing_sigma_px: number;
            /**
             * Background Radius Px
             * @default 10
             */
            background_radius_px: number;
        };
        /** NclObjectDetector */
        NclObjectDetector: {
            /**
             * Engine
             * @default cytellect-ncl-objects
             * @constant
             */
            engine: "cytellect-ncl-objects";
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            protocol_version: "3.0.0";
            /**
             * Smoothing Sigma Px
             * @default 0.9
             */
            smoothing_sigma_px: number;
            /**
             * Background Radius Px
             * @default 10
             */
            background_radius_px: number;
            /**
             * Coarse Sigma Px
             * @default 1.5
             */
            coarse_sigma_px: number;
            /**
             * Core Contrast
             * @default 36
             */
            core_contrast: number;
            /**
             * Core Coarse Contrast
             * @default 27
             */
            core_coarse_contrast: number;
            /**
             * Minimum Core Area Px
             * @default 6
             */
            minimum_core_area_px: number;
            /**
             * Local Crop Radius Px
             * @default 24
             */
            local_crop_radius_px: number;
            /**
             * Background Inner Radius Px
             * @default 12
             */
            background_inner_radius_px: number;
            /**
             * Background Outer Radius Px
             * @default 22
             */
            background_outer_radius_px: number;
            /**
             * Background Signal Floor
             * @default 15
             */
            background_signal_floor: number;
            /**
             * Minimum Background Pixels
             * @default 40
             */
            minimum_background_pixels: number;
            /**
             * Peak Radius Px
             * @default 2
             */
            peak_radius_px: number;
            /**
             * Minimum Peak Difference
             * @default 30
             */
            minimum_peak_difference: number;
            /**
             * Minimum Peak Ratio
             * @default 1.6
             */
            minimum_peak_ratio: number;
            /**
             * Boundary Fraction
             * @default 0.5
             */
            boundary_fraction: number;
            /**
             * Minimum Area Px
             * @default 28
             */
            minimum_area_px: number;
            /**
             * Maximum Area Px
             * @default 800
             */
            maximum_area_px: number | null;
            /**
             * Minimum Solidity
             * @default 0.8
             */
            minimum_solidity: number;
            /**
             * Minimum Circularity
             * @default 0.5
             */
            minimum_circularity: number;
            /**
             * Hole Fill Max Px
             * @default 64
             */
            hole_fill_max_px: number;
            /**
             * Overlap Suppression Fraction
             * @default 0.5
             */
            overlap_suppression_fraction: number;
        };
        /**
         * NclParentCellposeDetectorSpec
         * @description Parent-conditioned NCL copy; 4.0/4.1 replay is deliberately unchanged.
         */
        NclParentCellposeDetectorSpec: {
            /**
             * Model
             * @default cpsam_v2
             * @enum {string}
             */
            model: "cpsam_v2" | "ncl-r1-step0375" | "ncl-r1-step0750";
            /**
             * Model Sha256
             * @default 0f1cc3f7ecdd8a037a57c6c48d9d8921391be4cbce3fa9f13c3e3a2e1253c667
             * @enum {string}
             */
            model_sha256: "0f1cc3f7ecdd8a037a57c6c48d9d8921391be4cbce3fa9f13c3e3a2e1253c667" | "bc5ea7f25ce9a9f96e9ff510cee20587e1328ac834a0f7f82aee0bc06156d906" | "9d2c2ec06aa1aa71f36695b49b0828f82fd3cb633da2832c99a9f194d0bd4099";
            /** Diameter Px */
            diameter_px?: number | null;
            /**
             * Normalization Percentile Low
             * @default 1
             */
            normalization_percentile_low: number;
            /**
             * Normalization Percentile High
             * @default 99
             */
            normalization_percentile_high: number;
            /**
             * Flow Threshold
             * @default 0.4
             */
            flow_threshold: number;
            /**
             * Cellprob Threshold
             * @default 0
             */
            cellprob_threshold: number;
            /**
             * Minimum Area Px
             * @default 15
             */
            minimum_area_px: number;
            /**
             * Maximum Size Fraction
             * @default 1
             */
            maximum_size_fraction: number;
            /** Iterations */
            iterations?: number | null;
            /**
             * Batch Size
             * @default 1
             */
            batch_size: number;
            /**
             * Compute Device
             * @default cpu
             * @enum {string}
             */
            compute_device: "cpu" | "auto" | "cuda";
            /**
             * Engine
             * @default cellpose-sam-ncl-parent
             * @constant
             */
            engine: "cellpose-sam-ncl-parent";
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            protocol_version: "4.2.0" | "4.2.1" | "4.3.0";
            /**
             * Smoothing Sigma Px
             * @default 0.9
             */
            smoothing_sigma_px: number;
            /**
             * Parent Background Percentile
             * @default 75
             */
            parent_background_percentile: number;
            /**
             * Nuclear Diameter Fraction
             * @default 0.25
             */
            nuclear_diameter_fraction: number;
            /**
             * Crop Padding Px
             * @default 32
             */
            crop_padding_px: number;
            /**
             * Minimum Contrast Snr
             * @default 5
             */
            minimum_contrast_snr: number;
            /**
             * Local Background Radius Px
             * @default 8
             */
            local_background_radius_px: number;
            /**
             * Maximum Nuclear Coverage
             * @default 0.5
             */
            maximum_nuclear_coverage: number;
        };
        /**
         * NuclearDetectorSpec
         * @description Allowlisted, offline nucleus model; never an arbitrary image classifier.
         */
        NuclearDetectorSpec: {
            /**
             * Engine
             * @default fiji-stardist-2d
             * @constant
             */
            engine: "fiji-stardist-2d";
            /**
             * Model
             * @default Versatile (fluorescent nuclei)
             * @constant
             */
            model: "Versatile (fluorescent nuclei)";
            /**
             * Probability
             * @default 0.5
             */
            probability: number;
            /**
             * Nms
             * @default 0.3
             */
            nms: number;
            /**
             * Percentile Low
             * @default 1
             */
            percentile_low: number;
            /**
             * Percentile High
             * @default 99.8
             */
            percentile_high: number;
        };
        /** NucleolarDefinitionDraft */
        NucleolarDefinitionDraft: {
            /**
             * Source
             * @default dapi_poor
             * @enum {string}
             */
            source: "dapi_poor" | "marker" | "ncl";
            /**
             * Marker
             * @default
             */
            marker: string;
            /** Pixelum */
            pixelUm?: number | null;
            /**
             * Relative
             * @default 0.7
             */
            relative: number;
            /** Algorithm */
            algorithm?: ("cellpose" | "objects" | "legacy") | null;
        };
        /** NucleolarDetectorSpec */
        NucleolarDetectorSpec: {
            /**
             * Engine
             * @default fiji-nucleolar-compartments
             * @constant
             */
            engine: "fiji-nucleolar-compartments";
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            protocol_version: "1.0.0";
            /**
             * Smoothing Sigma Px
             * @default 0
             */
            smoothing_sigma_px: number;
            /**
             * Minimum Area Px
             * @default 1
             */
            minimum_area_px: number;
            /**
             * Split Touching
             * @default false
             */
            split_touching: boolean;
        };
        /**
         * NucleolarDetectorV11
         * @description Opt-in threshold/area controls; the saved 1.0 detector remains unchanged.
         */
        NucleolarDetectorV11: {
            /**
             * Engine
             * @default fiji-nucleolar-compartments
             * @constant
             */
            engine: "fiji-nucleolar-compartments";
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            protocol_version: "1.1.0";
            /**
             * Threshold Method
             * @default otsu
             * @enum {string}
             */
            threshold_method: "otsu" | "manual";
            /** Threshold */
            threshold?: number | null;
            /**
             * Smoothing Sigma Px
             * @default 0
             */
            smoothing_sigma_px: number;
            /**
             * Minimum Area Px
             * @default 1
             */
            minimum_area_px: number;
            /** Maximum Area Px */
            maximum_area_px?: number | null;
            /**
             * Split Touching
             * @default false
             */
            split_touching: boolean;
        };
        /** NucleolarDetectorV20 */
        NucleolarDetectorV20: {
            /**
             * Engine
             * @default cytellect-nucleolar-v2
             * @constant
             */
            engine: "cytellect-nucleolar-v2";
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            protocol_version: "2.0.0";
            /**
             * Source
             * @default dapi_poor
             * @enum {string}
             */
            source: "dapi_poor" | "marker";
            /**
             * Smoothing Sigma Px
             * @default 2
             */
            smoothing_sigma_px: number;
            /**
             * Rim Exclusion Px
             * @default 4
             */
            rim_exclusion_px: number;
            /**
             * Relative Threshold
             * @default 0.7
             */
            relative_threshold: number;
            /**
             * Marker Fraction
             * @default 0.4
             */
            marker_fraction: number;
            /**
             * Background Radius Px
             * @default 10
             */
            background_radius_px: number;
            /**
             * Minimum Area Px
             * @default 4
             */
            minimum_area_px: number;
            /** Maximum Area Px */
            maximum_area_px?: number | null;
            /**
             * Minimum Solidity
             * @default 0.6
             */
            minimum_solidity: number;
        };
        /**
         * NucleolarDetectorV21
         * @description Marker-only revision: the recorded smoothing sigma is the effective value.
         */
        NucleolarDetectorV21: {
            /**
             * Engine
             * @default cytellect-nucleolar-v2
             * @constant
             */
            engine: "cytellect-nucleolar-v2";
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            protocol_version: "2.1.0";
            /**
             * Source
             * @default marker
             * @constant
             */
            source: "marker";
            /**
             * Smoothing Sigma Px
             * @default 0.7
             */
            smoothing_sigma_px: number;
            /**
             * Rim Exclusion Px
             * @default 4
             */
            rim_exclusion_px: number;
            /**
             * Relative Threshold
             * @default 0.7
             */
            relative_threshold: number;
            /**
             * Marker Fraction
             * @default 0.4
             */
            marker_fraction: number;
            /**
             * Background Radius Px
             * @default 10
             */
            background_radius_px: number;
            /**
             * Minimum Area Px
             * @default 4
             */
            minimum_area_px: number;
            /** Maximum Area Px */
            maximum_area_px?: number | null;
            /**
             * Minimum Solidity
             * @default 0.6
             */
            minimum_solidity: number;
        };
        /**
         * NucleolarDetectorV22
         * @description Marker revision with a noise-based contrast rule per parent and a physical minimum area.
         */
        NucleolarDetectorV22: {
            /**
             * Engine
             * @default cytellect-nucleolar-v2
             * @constant
             */
            engine: "cytellect-nucleolar-v2";
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            protocol_version: "2.2.0";
            /**
             * Source
             * @default marker
             * @constant
             */
            source: "marker";
            /**
             * Smoothing Sigma Px
             * @default 0.7
             */
            smoothing_sigma_px: number;
            /**
             * Rim Exclusion Px
             * @default 4
             */
            rim_exclusion_px: number;
            /**
             * Relative Threshold
             * @default 0.7
             */
            relative_threshold: number;
            /**
             * Marker Fraction
             * @default 0.4
             */
            marker_fraction: number;
            /**
             * Background Radius Px
             * @default 10
             */
            background_radius_px: number;
            /**
             * Minimum Area Px
             * @default 4
             */
            minimum_area_px: number;
            /** Maximum Area Px */
            maximum_area_px?: number | null;
            /**
             * Minimum Solidity
             * @default 0.6
             */
            minimum_solidity: number;
            /**
             * Minimum Contrast Snr
             * @default 5
             */
            minimum_contrast_snr: number;
            /**
             * Minimum Area Um2
             * @default 0.3
             */
            minimum_area_um2: number | null;
        };
        /** NucleolarMorphology */
        NucleolarMorphology: {
            /**
             * Status
             * @enum {string}
             */
            status: "measured" | "missing" | "not_measured";
            /** Reason */
            reason: string | null;
            /** Count */
            count: number | null;
            /** Union Area Px */
            union_area_px: number | null;
            /** Union Area Um2 */
            union_area_um2: number | null;
            /** Union Area Um2 Missing Reason */
            union_area_um2_missing_reason: ("calibration_unknown" | "calibration_mismatch") | null;
            /** Area Fraction */
            area_fraction: number | null;
            /** Largest Object Area Px */
            largest_object_area_px: number | null;
            /** Largest Object Fraction */
            largest_object_fraction: number | null;
            /** Eccentricity */
            eccentricity: number | null;
            /** Eccentricity Missing Reason */
            eccentricity_missing_reason: string | null;
            /** Excluded Objects */
            excluded_objects: number;
            /** Object Areas Px */
            object_areas_px?: number[] | null;
            /** Circularity */
            circularity?: number | null;
            /** Circularity Missing Reason */
            circularity_missing_reason?: string | null;
        };
        /** NucleolarSizes */
        NucleolarSizes: {
            /**
             * Unit
             * @enum {string}
             */
            unit: "um2" | "px2";
            /** Small Limit */
            small_limit: number;
            /** Small */
            small: number;
            /** Other */
            other: number;
        };
        /** NucleolarSource */
        NucleolarSource: {
            /** Revision Id */
            revision_id: string;
            /** Mask Revision Id */
            mask_revision_id: string;
            /** Mask Sha256 */
            mask_sha256: string;
            /** Adopted */
            adopted: boolean;
            /** Field Excluded */
            field_excluded: boolean;
        };
        /** NucleusChannelValues */
        NucleusChannelValues: {
            /** Channel Id */
            channel_id: string;
            /**
             * Role
             * @enum {string}
             */
            role: "nuclear_stain" | "measure";
            /** Mean */
            mean: number | null;
            /** Integrated */
            integrated: number | null;
            /** Mean Corrected */
            mean_corrected: number | null;
            /** Integrated Corrected */
            integrated_corrected: number | null;
            /** Intensity Missing Reason */
            intensity_missing_reason: string | null;
            /** Correction Missing Reason */
            correction_missing_reason: string | null;
            /** Storage Limit Fraction */
            storage_limit_fraction: number | null;
            /** Storage Limit Missing Reason */
            storage_limit_missing_reason?: string | null;
            /** Acquisition Saturation Fraction */
            acquisition_saturation_fraction: number | null;
            /** Acquisition Saturation Missing Reason */
            acquisition_saturation_missing_reason: string | null;
        };
        /**
         * NucleusDetector
         * @description How StarDist outlined the nuclei; ``diameter_px``: the width of a nucleus in the copies that it saw, where they were sized.
         */
        NucleusDetector: {
            /** Model */
            model: string;
            /** Versions */
            versions: string[];
            /** Stain */
            stain: string;
            /** Diameter Px */
            diameter_px: number | null;
        };
        /** NucleusRow */
        NucleusRow: {
            /** Nucleus Id */
            nucleus_id: number;
            /** Excluded */
            excluded: boolean;
            /** Exclusion Scope */
            exclusion_scope: ("field" | "nucleus") | null;
            /** Exclusion Reason */
            exclusion_reason: string | null;
            /** Touches Border */
            touches_border: boolean;
            /** Nucleus Area Px */
            nucleus_area_px: number;
            /** Nucleus Area Um2 */
            nucleus_area_um2: number | null;
            /** Area Missing Reason */
            area_missing_reason: "calibration_unknown" | null;
            /** Channels */
            channels: components["schemas"]["NucleusChannelValues"][];
            nucleoli: components["schemas"]["NucleolarMorphology"];
        };
        /** NucleusTable */
        NucleusTable: {
            /**
             * Protocol
             * @default nucleus-table/1.1.0
             * @constant
             */
            protocol: "nucleus-table/1.1.0";
            /** Field Id */
            field_id: string;
            /** Nuclear Revision Id */
            nuclear_revision_id: string;
            /** Nuclear Mask Revision Id */
            nuclear_mask_revision_id: string;
            /** Nuclear Mask Sha256 */
            nuclear_mask_sha256: string;
            /** Nuclear Adopted */
            nuclear_adopted: boolean;
            /**
             * Measurement Protocol Version
             * @enum {string}
             */
            measurement_protocol_version: "1.0.0" | "2.0.0" | "3.0.0" | "4.0.0";
            /** Nuclear Channel Id */
            nuclear_channel_id: string | null;
            nucleolar_source: components["schemas"]["NucleolarSource"] | null;
            calibration: components["schemas"]["Calibration2D"] | null;
            /** Field Excluded */
            field_excluded: boolean;
            /** Channels */
            channels: components["schemas"]["TableChannel"][];
            /** Backgrounds */
            backgrounds: components["schemas"]["ChannelBackground"][];
            /** Rows */
            rows: components["schemas"]["NucleusRow"][];
            nucleolar_sizes?: components["schemas"]["NucleolarSizes"] | null;
        };
        /** NumericalSelection */
        NumericalSelection: {
            /**
             * Source
             * @constant
             */
            source: "numerical";
            /**
             * Metric
             * @default value
             * @constant
             */
            metric: "value";
        };
        /**
         * ObservationRows
         * @description Observations of a saved result, in its order.
         */
        ObservationRows: {
            /**
             * Total
             * @description The rows that match, of which `rows` are a part
             */
            total: number;
            /** Rows */
            rows: {
                [key: string]: unknown;
            }[];
        };
        /**
         * ObservedChannelSpec
         * @description Recorded import evidence is not a human acquisition confirmation.
         */
        ObservedChannelSpec: {
            /** Channel Id */
            channel_id: string;
            /** Label */
            label: string;
            /** Stain */
            stain?: string | null;
            /** Acquisition Saturation Value */
            acquisition_saturation_value?: (number) | null;
            /**
             * Acquisition Saturation Confirmed
             * @default false
             */
            acquisition_saturation_confirmed: boolean;
            /**
             * Identity Source
             * @enum {string}
             */
            identity_source: "filename" | "ome_metadata" | "user_entered" | "unresolved";
        };
        /**
         * OtherStain
         * @description Images that a result does not hold, because the colour that it reads is another stain there, or missing (None).
         */
        OtherStain: {
            /** Channel Id */
            channel_id: string;
            /** Stain */
            stain: string | null;
            /**
             * Unnamed
             * @default false
             */
            unnamed: boolean;
            /**
             * Unpaired
             * @default false
             */
            unpaired: boolean;
            /** Field Ids */
            field_ids: string[];
        };
        /**
         * PValueState
         * @description Whether the comparison has a p value, and if not why.
         */
        PValueState: {
            /** Shown */
            shown: boolean;
            /** Reason */
            reason?: ("one_group" | "one_unit" | "units_needed" | "none_chosen" | "no_variation" | "settings_differ" | "storage_differs" | "nuclear_stains_differ" | "threshold_types_differ" | "pixel_sizes_differ") | null;
            /**
             * From Two
             * @default false
             */
            from_two: boolean;
        };
        /** PagedDescriptiveRequest */
        PagedDescriptiveRequest: {
            /**
             * Mode
             * @constant
             */
            mode: "descriptive";
            /** Selection */
            selection: components["schemas"]["LegacySelection"] | components["schemas"]["RegionSelection"] | components["schemas"]["NumericalSelection"] | components["schemas"]["CompartmentSummarySelection"] | components["schemas"]["CompartmentSummarySelectionV11"] | components["schemas"]["FieldSummarySelection"];
            /**
             * Group By
             * @default field
             * @constant
             */
            group_by: "field";
            plot?: components["schemas"]["DescriptivePlot"];
            figure_policy: components["schemas"]["DescriptiveFigurePolicy"];
        };
        /** PartitionBackground */
        PartitionBackground: {
            /**
             * Status
             * @enum {string}
             */
            status: "confirmed" | "missing";
            /** Reason */
            reason: "background_not_confirmed" | null;
            /** Source Revision Id */
            source_revision_id: string;
            /** Roi Revision Id */
            roi_revision_id: string | null;
            /** Mask Sha256 */
            mask_sha256: string | null;
            /** Pixel Count */
            pixel_count: number | null;
            /** Median */
            median: number | null;
            /** Polygon */
            polygon: [
                number,
                number
            ][] | null;
        };
        /** PartitionExclusion */
        PartitionExclusion: {
            /**
             * Source
             * @enum {string}
             */
            source: "nuclear" | "target" | "reference";
            /** Region Id */
            region_id: number | null;
            /** Reason */
            reason: string;
        };
        /** PartitionPixelSource */
        PartitionPixelSource: {
            /** Channel */
            channel: components["schemas"]["ChannelSpec"] | components["schemas"]["ObservedChannelSpec"];
            /**
             * Input Mode
             * @default native
             * @constant
             */
            input_mode: "native";
            /**
             * Dtype
             * @enum {string}
             */
            dtype: "uint8" | "uint16" | "int8" | "int16" | "int32" | "uint32" | "int64" | "uint64" | "float16" | "float32" | "float64";
            /** Pixel Sha256 */
            pixel_sha256: string;
            array_file: components["schemas"]["RegionStoredFile"];
            /** Original Files */
            original_files: {
                [key: string]: components["schemas"]["RegionStoredFile"];
            };
        };
        /** PartitionRatioMeasurement */
        PartitionRatioMeasurement: {
            /** K */
            k: number | null;
            /** Log2 K */
            log2_k: number | null;
            /** Missing Reasons */
            missing_reasons: string[];
        };
        /** PartitionRegionMeasurement */
        PartitionRegionMeasurement: {
            /** Area Px */
            area_px: number | null;
            /** Area Um2 */
            area_um2: number | null;
            /** Area Missing Reason */
            area_missing_reason: string | null;
            /** Raw Mean */
            raw_mean: number | null;
            /** Raw Integrated */
            raw_integrated: number | null;
            /** Corrected Mean */
            corrected_mean: number | null;
            /** Corrected Integrated */
            corrected_integrated: number | null;
            /** Raw Missing Reason */
            raw_missing_reason: string | null;
            /** Corrected Missing Reason */
            corrected_missing_reason: string | null;
            /** Missing Pixels */
            missing_pixels?: number | null;
        };
        /** PartitionSource */
        PartitionSource: {
            /** Revision Id */
            revision_id: string;
            /** Region Set Id */
            region_set_id: string;
            /** Label */
            label: string;
            /**
             * Source
             * @enum {string}
             */
            source: "stardist_nuclear" | "manual" | "imported" | "fiji_nuclear_compartment";
            /** Mask Revision Id */
            mask_revision_id: string;
            /** Mask Sha256 */
            mask_sha256: string;
            /** Effective Mask Sha256 */
            effective_mask_sha256: string;
            label_file: components["schemas"]["RegionStoredFile"];
            /** Report Sha256 */
            report_sha256: string;
            /** Provenance Sha256 */
            provenance_sha256: string;
            /** Reviewed */
            reviewed: boolean;
            /** Adopted */
            adopted: boolean;
        };
        /** PlanAnswers */
        PlanAnswers: {
            /**
             * Measurement
             * @default unknown
             * @enum {string}
             */
            measurement: "unknown" | "area" | "mean" | "integrated" | "ncl-ratio";
            /**
             * Region
             * @default unknown
             * @enum {string}
             */
            region: "unknown" | "nucleus" | "nucleolus" | "nucleoplasm" | "custom";
            /**
             * Definition
             * @default unknown
             * @enum {string}
             */
            definition: "unknown" | "manual" | "imported" | "nuclear-stain" | "ncl-enrichment";
            /**
             * Signal
             * @default unknown
             * @enum {string}
             */
            signal: "unknown" | "ncl" | "gfp" | "other";
            /**
             * Input
             * @default unknown
             * @enum {string}
             */
            input: "unknown" | "grayscale-2d" | "rgb" | "zt";
            /**
             * Nuclear Stain
             * @default unknown
             * @enum {string}
             */
            nuclear_stain: "unknown" | "yes" | "no";
            /**
             * Background
             * @default unknown
             * @enum {string}
             */
            background: "unknown" | "yes" | "no";
            /**
             * Acquisition
             * @default unknown
             * @enum {string}
             */
            acquisition: "unknown" | "matched" | "different";
            /**
             * Comparison
             * @default unknown
             * @enum {string}
             */
            comparison: "unknown" | "descriptive" | "independent" | "paired";
            /**
             * Allocation
             * @default unknown
             * @enum {string}
             */
            allocation: "unknown" | "biological" | "fields";
            /**
             * Gating
             * @default none
             * @enum {string}
             */
            gating: "none" | "negative-control" | "exploratory";
        };
        /** PlanCandidate */
        PlanCandidate: {
            /**
             * Id
             * @enum {string}
             */
            id: "regions-manual" | "regions-imported" | "regions-nuclei" | "legacy-gfp-nuclear" | "legacy-ncl";
            /** Label */
            label: string;
            /**
             * Workflow
             * @enum {string}
             */
            workflow: "regions" | "nuclear";
            /**
             * Recipe Id
             * @enum {string}
             */
            recipe_id: "region-2d" | "ncl-native-2d" | "gfp-nuclear-2d";
            /**
             * Recipe Version
             * @enum {string}
             */
            recipe_version: "1.0.0" | "1.1.0";
            /** Source */
            source: ("manual" | "imported" | "stardist_nuclear") | null;
            /**
             * Selection Source
             * @enum {string}
             */
            selection_source: "region" | "legacy-cell";
            /** Allowed Metrics */
            allowed_metrics: ("area_px" | "area_um2" | "mean" | "mean_corrected" | "integrated" | "integrated_corrected" | "gfp_mean" | "gfp_mean_corrected" | "gfp_integrated" | "gfp_integrated_corrected" | "ncl_nucleus_mean" | "ncl_nucleus_mean_corrected" | "ncl_nucleus_integrated" | "ncl_nucleus_integrated_corrected" | "ncl_nucleoli_mean" | "ncl_nucleoli_mean_corrected" | "ncl_nucleoli_integrated" | "ncl_nucleoli_integrated_corrected" | "ncl_nucleoplasm_mean" | "ncl_nucleoplasm_mean_corrected" | "ncl_nucleoplasm_integrated" | "ncl_nucleoplasm_integrated_corrected" | "nucleus_area_px" | "nucleus_area_um2" | "nucleolar_area_px" | "nucleolar_area_um2" | "nucleoplasm_area_px" | "nucleoplasm_area_um2" | "ncl_nucleoplasm_over_nucleoli" | "ncl_log2_nucleoplasm_over_nucleoli")[];
            /** Required Channel Roles */
            required_channel_roles: ("image" | "measurement" | "nuclear-stain" | "ncl" | "gfp")[];
            /** Actual Review Required */
            actual_review_required: ("native-input" | "channel-mapping" | "nuclear-stain" | "background-rois" | "region-definition" | "metric-selection" | "mask-quality" | "gfp-gate" | "calibration-for-physical-area")[];
            measurement?: components["schemas"]["RegionMeasurementPolicy"] | null;
        };
        /** PlanDecision */
        PlanDecision: {
            /**
             * Version
             * @default 2.0.0
             * @enum {string}
             */
            version: "2.0.0" | "2.1.0";
            /**
             * Status
             * @default planning-only-not-adopted
             * @constant
             */
            status: "planning-only-not-adopted";
            /** Candidates */
            candidates: components["schemas"]["PlanCandidate"][];
            /**
             * Comparison Intent
             * @enum {string}
             */
            comparison_intent: "undetermined" | "descriptive" | "independent-candidate" | "paired-candidate";
            /**
             * Descriptive Allowed
             * @default true
             * @constant
             */
            descriptive_allowed: true;
            /** Questions */
            questions: components["schemas"]["PlanFinding"][];
            /** Decisions */
            decisions: components["schemas"]["PlanFinding"][];
            /** Limits */
            limits: components["schemas"]["PlanFinding"][];
            /** References */
            references: components["schemas"]["PlanReference"][];
        };
        /** PlanFinding */
        PlanFinding: {
            /** Id */
            id: string;
            /** Title */
            title: string;
            /** Detail */
            detail: string;
            /**
             * Reference
             * @enum {string}
             */
            reference: "senft-2023" | "kodiha-2011" | "waters-2009" | "lazic-2018" | "lord-2020" | "schmied-2024";
        };
        /** PlanInput */
        PlanInput: {
            /**
             * Format
             * @default cytellect-analysis-plan
             * @constant
             */
            format: "cytellect-analysis-plan";
            /**
             * Version
             * @enum {string}
             */
            version: "2.0.0" | "2.1.0";
            answers: components["schemas"]["PlanAnswers"];
        };
        /** PlanReference */
        PlanReference: {
            /**
             * Id
             * @enum {string}
             */
            id: "senft-2023" | "kodiha-2011" | "waters-2009" | "lazic-2018" | "lord-2020" | "schmied-2024";
            /** Label */
            label: string;
            /** Url */
            url: string;
        };
        /** PlanResolution */
        PlanResolution: {
            /**
             * Version
             * @default 1.0.0
             * @enum {string}
             */
            version: "1.0.0" | "1.1.0";
            /** Plan Sha256 */
            plan_sha256: string;
            /**
             * Candidate Id
             * @enum {string}
             */
            candidate_id: "regions-manual" | "regions-imported" | "regions-nuclei" | "legacy-gfp-nuclear" | "legacy-ncl";
            /** Metric */
            metric: string;
            /** Channel Id */
            channel_id?: string | null;
            /**
             * Changes Acknowledged
             * @default false
             */
            changes_acknowledged: boolean;
            measurement?: components["schemas"]["RegionMeasurementPolicy"] | null;
        };
        /** PlanSnapshot */
        PlanSnapshot: {
            input: components["schemas"]["PlanInput"];
            decision: components["schemas"]["PlanDecision"];
            /** Sha256 */
            sha256: string;
        };
        /**
         * PlanesNotRead
         * @description Planes that the file names and does not hold, or that are damaged. They are left out, never filled in.
         */
        PlanesNotRead: {
            /** Colour */
            colour: string;
            /** Channel Id */
            channel_id?: string | null;
            /** Planes */
            planes: number[];
        };
        /** PlannedField */
        PlannedField: {
            /** Name */
            name?: string | null;
            /** Files */
            files: components["schemas"]["PlannedFile"][];
            /** Overlays */
            overlays?: string[];
            /** Sure */
            sure?: boolean;
        };
        /**
         * PlannedFile
         * @description One file of a field whose colours, heights or times lie in files of their own.
         */
        PlannedFile: {
            /** Path */
            path: string;
            /** Colour */
            colour?: string | null;
            /** Stain */
            stain?: string | null;
            /** Z */
            z?: number | null;
            /** T */
            t?: number | null;
        };
        /** PlotSpec */
        PlotSpec: {
            style?: components["schemas"]["FigureStyle"] | null;
            axes?: components["schemas"]["FigureAxes"] | null;
            /**
             * Preset
             * @default nature-single
             * @enum {string}
             */
            preset: "custom" | "nature-single" | "nature-double";
            /**
             * Kind
             * @default distribution
             * @enum {string}
             */
            kind: "distribution" | "scatter" | "paired";
            /**
             * Language
             * @default en
             * @enum {string}
             */
            language: "en" | "ja";
            /**
             * Width Inches
             * @default 7
             */
            width_inches: number;
            /**
             * Height Inches
             * @default 3
             */
            height_inches: number;
            /**
             * Font Size
             * @default 7
             */
            font_size: number;
            /**
             * X Label
             * @default
             */
            x_label: string;
            /**
             * Y Label
             * @default
             */
            y_label: string;
            /** Group Order */
            group_order?: string[];
            /** Y Min */
            y_min?: number | null;
            /** Y Max */
            y_max?: number | null;
            /** Y Tick Step */
            y_tick_step?: number | null;
            /** Point Size */
            point_size?: number | null;
        };
        /** PositiveDecision */
        PositiveDecision: {
            /**
             * Version
             * @default positive-nuclei/1.0.0
             * @constant
             */
            version: "positive-nuclei/1.0.0";
            /** Shift */
            shift: number | null;
            /** Measured */
            measured: boolean;
            /** One Limit */
            one_limit: boolean;
            /** Units */
            units: components["schemas"]["PositiveUnit"][];
            axis: components["schemas"]["BrightnessAxis"];
        };
        /**
         * PositiveNucleiFilter
         * @description The nuclei that are brighter in a colour than the limit of their experiment. The limits follow from all nuclei that are
         *     compared, so only a comparison 3.0.0 can ask for them.
         */
        PositiveNucleiFilter: {
            /**
             * Gate Protocol
             * @constant
             */
            gate_protocol: "positive-nuclei/1.0.0";
            /** Channel Id */
            channel_id: string;
            /**
             * Shift
             * @default null
             */
            shift: number | null;
            /**
             * Negative Control
             * @default null
             */
            negative_control: string | null;
        };
        /**
         * PositiveUnit
         * @description The limit of one experiment or animal, and its histogram on the axis that all of them share.
         */
        PositiveUnit: {
            /** Unit */
            unit: string;
            /** Conditions */
            conditions: string[];
            /** Nuclei */
            nuclei: number;
            /** Positive */
            positive: number | null;
            /** Limit */
            limit: number;
            /** Found */
            found: number;
            /** Zero */
            zero: number;
            /**
             * Found From
             * @enum {string}
             */
            found_from: "own" | "all_units" | "control" | "undivided";
            /** Divided */
            divided: boolean;
            /** Counts */
            counts: number[];
            /** Limit At */
            limit_at: number;
        };
        /**
         * PrimaryOutcome
         * @description The measure declared primary before results are read (genellect/cytellect#257 RP-04); any other measure is
         *     exploratory. The server sets `declared_at` when the declared measure changes, so it cannot be backdated.
         */
        PrimaryOutcome: {
            /**
             * Version
             * @default 1.0.0
             * @constant
             */
            version: "1.0.0";
            /** Metric */
            metric: ("area_px" | "area_um2" | "mean" | "median" | "integrated" | "mean_corrected" | "median_corrected" | "integrated_corrected" | "solidity" | "axis_ratio" | "eccentricity" | "circularity") | ("ncl_nucleus_mean" | "ncl_nucleus_median" | "ncl_nucleus_integrated" | "ncl_nucleus_mean_corrected" | "ncl_nucleus_median_corrected" | "ncl_nucleus_integrated_corrected" | "ncl_nucleoli_mean" | "ncl_nucleoli_median" | "ncl_nucleoli_integrated" | "ncl_nucleoli_mean_corrected" | "ncl_nucleoli_median_corrected" | "ncl_nucleoli_integrated_corrected" | "ncl_nucleoplasm_mean" | "ncl_nucleoplasm_median" | "ncl_nucleoplasm_integrated" | "ncl_nucleoplasm_mean_corrected" | "ncl_nucleoplasm_median_corrected" | "ncl_nucleoplasm_integrated_corrected" | "gfp_mean" | "gfp_median" | "gfp_integrated" | "gfp_mean_corrected" | "gfp_median_corrected" | "gfp_integrated_corrected" | "nucleus_area_px" | "nucleus_area_um2" | "nucleolar_area_px" | "nucleolar_area_um2" | "nucleoplasm_area_px" | "nucleoplasm_area_um2" | "nucleolar_count" | "nucleolar_area_fraction" | "ncl_nucleoplasm_over_nucleoli" | "ncl_log2_nucleoplasm_over_nucleoli" | "ncl_legacy_release") | ("nucleus_count" | "nucleus_density_per_mm2" | "positive_count" | "positive_fraction") | ("nucleolar_area_px" | "nucleolar_area_um2" | "nucleolar_eccentricity" | "largest_nucleolus_fraction" | "nucleolar_circularity");
            /**
             * Region Set Id
             * @enum {string}
             */
            region_set_id: "nuclei" | "nucleoli" | "nucleoplasm" | "cell";
            /** Channel Id */
            channel_id?: string | null;
            /** Declared At */
            declared_at?: number | null;
        };
        /** ProposalChannelLink */
        ProposalChannelLink: {
            /** Token */
            token: string;
            /** Channel Id */
            channel_id: string;
            /** Stain */
            stain: string | null;
        };
        /** ProposalDraft */
        ProposalDraft: {
            /**
             * Recipe
             * @enum {string}
             */
            recipe: "nuclear-intensity" | "nuclear-ncl" | "supplied-regions" | "measured-table" | "none";
            /** Channels */
            channels: components["schemas"]["DraftChannel"][];
            /** Metrics */
            metrics: components["schemas"]["DraftMetric"][];
            statistics: components["schemas"]["DraftStatistics"];
            /** Additional Analyses */
            additional_analyses?: components["schemas"]["DraftStatistics"][];
            /** Figures */
            figures: components["schemas"]["DraftFigure"][];
            /** Missing Information */
            missing_information: string[];
            /** Reference Ids */
            reference_ids: ("senft-2023" | "kodiha-2011" | "waters-2009" | "lazic-2018" | "lord-2020" | "schmied-2024")[];
            /** Rationale */
            rationale: string;
            processing?: components["schemas"]["DraftProcessing"] | null;
            background?: components["schemas"]["DraftBackground"] | null;
            gfp_selection?: components["schemas"]["DraftGfpSelection"] | null;
            figure_presentation?: components["schemas"]["DraftFigurePresentation"] | null;
            /** Intent */
            intent?: ("answer" | "settings" | "run") | null;
            /** Answer */
            answer?: string | null;
            /** Scope */
            scope?: ("selected" | "all") | null;
            /** Choices */
            choices?: components["schemas"]["DraftChoice"][];
            /** Assignments */
            assignments?: components["schemas"]["DraftAssignment"][];
        };
        /**
         * ProposalDraftRequest
         * @description The only researcher input: an optional goal in their own words.
         *
         *     `transmission_confirmed` records that the researcher sent this instruction to
         *     the AI (L03); the workspace sets it on that action. Without it nothing leaves
         *     the PC.
         */
        ProposalDraftRequest: {
            /**
             * Goal
             * @default
             */
            goal: string;
            /**
             * Transmission Confirmed
             * @default false
             */
            transmission_confirmed: boolean;
            /**
             * Include Previews
             * @default true
             */
            include_previews: boolean;
            /**
             * Retry Failed
             * @default false
             */
            retry_failed: boolean;
            /** Field Id */
            field_id?: string | null;
            /** Current Processing */
            current_processing?: {
                [key: string]: unknown;
            } | null;
            /**
             * Previous Goal
             * @default
             */
            previous_goal: string;
            /** Previous Proposal */
            previous_proposal?: {
                [key: string]: unknown;
            } | null;
            /** Message Id */
            message_id?: string | null;
        };
        /** ProposalDraftResponse */
        ProposalDraftResponse: {
            proposal: components["schemas"]["ValidatedProposal"] | null;
            /** Channels */
            channels: components["schemas"]["ProposalChannelLink"][];
            message?: components["schemas"]["AssistantMessage"] | null;
            /** Fields */
            fields?: components["schemas"]["ProposalFieldLink"][];
        };
        /**
         * ProposalFieldLink
         * @description The context's opaque field identifier (`f1`…) and the workspace field it names (context 1.3.0, #284 W7).
         */
        ProposalFieldLink: {
            /** Token */
            token: string;
            /** Field Id */
            field_id: string;
        };
        /** PublicationPackageRequest */
        PublicationPackageRequest: {
            /** Analysis Job Id */
            analysis_job_id: string;
            /** Request Id */
            request_id: string;
        };
        /** RawBackgroundProvenance */
        RawBackgroundProvenance: {
            /**
             * Status
             * @default not_established
             * @constant
             */
            status: "not_established";
            /**
             * Reason
             * @default raw_measurement_only
             * @constant
             */
            reason: "raw_measurement_only";
        };
        /**
         * RawIntensityPolicy
         * @description Raw values, the same in both versions. 1.3.0 also records the level of the background of every colour
         *     (background_level.py), which is subtracted from none of them: a comparison decides that for all its images.
         */
        RawIntensityPolicy: {
            /**
             * Version
             * @enum {string}
             */
            version: "1.1.0" | "1.3.0";
            /**
             * Mode
             * @constant
             */
            mode: "raw_intensity";
        };
        /** ReadingChange */
        ReadingChange: {
            /**
             * Field Id
             * @description The field that is looked at
             */
            field_id: string;
            /**
             * Scope
             * @description Every field of its form in this workspace, those that are added later too, or this one alone
             * @default form
             * @enum {string}
             */
            scope: "form" | "field";
            /** @description Null: back to the usual way (for one field: to that of its form) */
            reading: components["schemas"]["ReadingChoice"] | null;
            /**
             * Stopped
             * @description Takes a change back: the jobs that were to read it, stopped before they began. What nobody has read is not read once more
             */
            stopped?: string[];
        };
        /**
         * ReadingChoice
         * @description Another way to read than the usual one. What is None stays as usual, and so does what a file does not have.
         */
        ReadingChoice: {
            heights?: components["schemas"]["HeightsChoice"] | null;
            /** Time */
            time?: number | null;
            /** Axis */
            axis?: ("colours" | "heights" | "times") | null;
            /** Exported */
            exported?: ("three" | "largest") | null;
        };
        /** ReadingSource */
        ReadingSource: {
            /** Path */
            path: string;
            /** Sha256 */
            sha256: string;
            /** Bytes */
            bytes: number;
        };
        /** ReceivedView */
        ReceivedView: {
            /** Number */
            number: number;
            /** Received */
            received: number;
            /** Bytes */
            bytes: number;
        };
        /** Recipe */
        Recipe: {
            /**
             * Id
             * @default ncl-native-2d
             * @enum {string}
             */
            id: "ncl-native-2d" | "ncl-legacy-rgb" | "gfp-nuclear-2d";
            /**
             * Version
             * @default 1.0.0
             * @constant
             */
            version: "1.0.0";
            /**
             * Probability
             * @default 0.5
             */
            probability: number;
            /**
             * Nms
             * @default 0.3
             */
            nms: number;
            /**
             * Percentile Low
             * @default 1
             */
            percentile_low: number;
            /**
             * Percentile High
             * @default 99.8
             */
            percentile_high: number;
            /**
             * Nucleolar Method
             * @default ncl-otsu
             * @enum {string}
             */
            nucleolar_method: "ncl-otsu" | "dapi-low";
            /**
             * Smoothing Sigma Px
             * @default 0
             */
            smoothing_sigma_px: number;
            /**
             * Minimum Area Px
             * @default 1
             */
            minimum_area_px: number;
            /**
             * Split Touching
             * @default false
             */
            split_touching: boolean;
            /**
             * Dapi Low Percentile
             * @default 10
             */
            dapi_low_percentile: number;
            /**
             * Gfp Gate
             * @default none
             * @enum {string}
             */
            gfp_gate: "none" | "manual" | "otsu-batch" | "negative-control";
            /** Gfp Threshold */
            gfp_threshold?: number | null;
            /** Gfp Negative Control Fields */
            gfp_negative_control_fields?: string[];
            /**
             * Gfp Negative Control Confirmed
             * @default false
             */
            gfp_negative_control_confirmed: boolean;
            /** Gfp Maximum */
            gfp_maximum?: number | null;
            /** Native Signal Qc Minimum Ratio */
            native_signal_qc_minimum_ratio?: number | null;
            /**
             * Seed
             * @default 0
             */
            seed: number;
            legacy?: components["schemas"]["LegacyParameters"];
        };
        /**
         * RecordedDesign
         * @description A comparison design of request 2.1.0: it says how the runs were prepared and attests nothing else. ``confirmed``
         *     belongs to the earlier requests, whose saved bytes it keeps.
         */
        RecordedDesign: {
            /**
             * Kind
             * @enum {string}
             */
            kind: "independent" | "paired";
            /** Confirmed */
            confirmed?: true | null;
            /** Runs */
            runs?: ("separate" | "shared" | "unknown" | "not_stated") | null;
            /** Unit Definition */
            unit_definition: string;
            /** Pairing Basis */
            pairing_basis?: string | null;
        };
        /** RegionAnalysisRequest */
        RegionAnalysisRequest: {
            /** Field Ids */
            field_ids?: string[] | null;
            /** Reuse Revision */
            reuse_revision?: string | null;
            plan_resolution?: components["schemas"]["PlanResolution"] | null;
            /** Measurement */
            measurement?: components["schemas"]["RegionMeasurementPolicy"] | components["schemas"]["RawIntensityPolicy"] | components["schemas"]["AutomaticBackgroundPolicy"] | null;
            /** Recipe */
            recipe: components["schemas"]["RegionRecipe"] | components["schemas"]["RegionNuclearRecipe"] | components["schemas"]["AdoptedNuclearRecipe"] | components["schemas"]["ScaledNuclearRecipe"] | components["schemas"]["AutoScaledNuclearRecipe"] | components["schemas"]["SizedNuclearRecipe"] | components["schemas"]["RegionSignalRecipe"] | components["schemas"]["RegionCompartmentRecipe"] | components["schemas"]["RegionCellposeRecipe"];
            /** Backgrounds */
            backgrounds?: {
                [key: string]: {
                    [key: string]: components["schemas"]["RegionBackground"];
                };
            };
            /** Confirmed Channel Ids */
            confirmed_channel_ids?: string[];
            /** Exclusions */
            exclusions?: components["schemas"]["RegionExclusion"][];
        };
        /** RegionAssociationRequest */
        RegionAssociationRequest: {
            /**
             * Mode
             * @constant
             */
            mode: "region-association";
            /**
             * Version
             * @enum {string}
             */
            version: "1.0.0" | "1.1.0" | "1.2.0";
            x_selection: components["schemas"]["RegionSelection"];
            y_selection: components["schemas"]["RegionSelection"];
            design: components["schemas"]["RecordedDesign"];
            /** Conditions */
            conditions: string[];
            /** Acquisition Review */
            acquisition_review: components["schemas"]["AcquisitionReview"] | components["schemas"]["AcquisitionRecords"];
            /** Missingness Confirmed */
            missingness_confirmed?: true | null;
            /**
             * Method
             * @enum {string}
             */
            method: "pearson" | "spearman" | "none";
            /**
             * Scope
             * @default per-condition
             * @enum {string}
             */
            scope: "per-condition" | "pooled";
            /**
             * Pooling Confirmed
             * @default false
             */
            pooling_confirmed: boolean;
            /**
             * Aggregation
             * @default field-median_sample-mean_unit-mean-v1
             * @constant
             */
            aggregation: "field-median_sample-mean_unit-mean-v1";
            /**
             * Missingness Policy
             * @default require-matched-unexcluded-units-v1
             * @constant
             */
            missingness_policy: "require-matched-unexcluded-units-v1";
            plot?: components["schemas"]["AssociationPlot"];
        };
        /** RegionBackground */
        RegionBackground: {
            /** Polygon */
            polygon: number[][];
            /**
             * Confirmed
             * @constant
             */
            confirmed: true;
        };
        /** RegionCellposeRecipe */
        RegionCellposeRecipe: {
            /**
             * Id
             * @default region-2d
             * @constant
             */
            id: "region-2d";
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            version: "1.8.0";
            /**
             * Region Set Id
             * @default cell
             * @constant
             */
            region_set_id: "cell";
            /**
             * Label
             * @default 細胞
             */
            label: string;
            /**
             * Source
             * @default cellpose_cell
             * @constant
             */
            source: "cellpose_cell";
            /** Defining Channel Id */
            defining_channel_id: string;
            detector?: components["schemas"]["CellposeDetectorSpec"];
            /** Nuclear Revision Id */
            nuclear_revision_id?: string | null;
            /** Nuclear Channel Id */
            nuclear_channel_id?: string | null;
        };
        /** RegionCohortRequest */
        RegionCohortRequest: {
            /** Sources */
            sources: components["schemas"]["CohortSource"][];
            /** Metadata */
            metadata?: {
                [key: string]: components["schemas"]["RegionFieldMetadata"];
            } | null;
            /** Experiment Sha256 */
            experiment_sha256?: string | null;
            /** Expected Active Revision Id */
            expected_active_revision_id: string | null;
            workspace_selection?: components["schemas"]["WorkspaceSelection"] | null;
            /** Compartment Missing */
            compartment_missing?: "unresolved-as-missing/1.0.0" | null;
            stratum?: components["schemas"]["CohortStratum"] | null;
        };
        /** RegionComparisonPlot */
        RegionComparisonPlot: {
            style?: components["schemas"]["FigureStyle"] | null;
            axes?: components["schemas"]["FigureAxes"] | null;
            /**
             * Preset
             * @default nature-single
             * @enum {string}
             */
            preset: "custom" | "nature-single" | "nature-double";
            /**
             * Kind
             * @default distribution
             * @enum {string}
             */
            kind: "distribution" | "paired";
            /**
             * Language
             * @default en
             * @enum {string}
             */
            language: "en" | "ja";
            /**
             * Width Inches
             * @default 7
             */
            width_inches: number;
            /**
             * Height Inches
             * @default 3
             */
            height_inches: number;
            /**
             * Font Size
             * @default 7
             */
            font_size: number;
            /**
             * X Label
             * @default
             */
            x_label: string;
            /**
             * Y Label
             * @default
             */
            y_label: string;
            /** Group Order */
            group_order?: string[];
            /** Y Min */
            y_min?: number | null;
            /** Y Max */
            y_max?: number | null;
            /** Y Tick Step */
            y_tick_step?: number | null;
            /** Point Size */
            point_size?: number | null;
        };
        /** RegionComparisonRequest */
        RegionComparisonRequest: {
            /**
             * Mode
             * @constant
             */
            mode: "region-experimental-unit";
            /**
             * Version
             * @default 1.0.0
             * @constant
             */
            version: "1.0.0";
            selection: components["schemas"]["RegionSelection"];
            design: components["schemas"]["ComparisonDesign"];
            /** Conditions */
            conditions: string[];
            comparison_family: components["schemas"]["ComparisonFamily"];
            acquisition_review: components["schemas"]["AcquisitionReview"];
            /**
             * Missingness Confirmed
             * @constant
             */
            missingness_confirmed: true;
            /**
             * Aggregation
             * @default field-median_sample-mean_unit-mean-v1
             * @constant
             */
            aggregation: "field-median_sample-mean_unit-mean-v1";
            /**
             * Missingness Policy
             * @default available-observations_require-unexcluded-units-v1
             * @constant
             */
            missingness_policy: "available-observations_require-unexcluded-units-v1";
            plot?: components["schemas"]["RegionComparisonPlot"];
        };
        /** RegionComparisonRequestV2 */
        RegionComparisonRequestV2: {
            /**
             * Mode
             * @constant
             */
            mode: "region-experimental-unit";
            /**
             * Version
             * @enum {string}
             */
            version: "2.0.0" | "2.1.0";
            /** Selection */
            selection: components["schemas"]["RegionSelection"] | components["schemas"]["CompartmentSummarySelection"] | components["schemas"]["CompartmentSummarySelectionV11"] | components["schemas"]["FieldSummarySelection"];
            design: components["schemas"]["RecordedDesign"];
            /** Conditions */
            conditions: string[];
            comparison_family: components["schemas"]["ComparisonFamily"];
            /** Acquisition Review */
            acquisition_review: components["schemas"]["AcquisitionReview"] | components["schemas"]["AcquisitionRecords"];
            /** Missingness Confirmed */
            missingness_confirmed?: true | null;
            /**
             * Aggregation
             * @default field-median_sample-mean_unit-mean-v1
             * @constant
             */
            aggregation: "field-median_sample-mean_unit-mean-v1";
            /**
             * Missingness Policy
             * @default available-observations_require-unexcluded-units-v1
             * @constant
             */
            missingness_policy: "available-observations_require-unexcluded-units-v1";
            plot?: components["schemas"]["CommonComparisonPlot"];
            /**
             * Test
             * @enum {string}
             */
            test: "welch-t" | "paired-t" | "mann-whitney-u" | "wilcoxon" | "none";
            /** Omnibus */
            omnibus?: ("welch-anova" | "kruskal-wallis") | null;
            /** Estimates */
            estimates?: "comparison-estimates/1.0.0" | null;
        };
        /**
         * RegionComparisonRequestV3
         * @description What is compared; how follows from the experiment (docs/drafts/researcher-flow/plan.md §4.2).
         *
         *     Nothing is attested and no test is chosen: the groups and the independent experiments or animals come from the saved
         *     experiment, and the test from their shape (experiment_comparison.py). The fields after ``plot`` are filled in by the
         *     calculation and are what the result records; a request that holds them is calculated anew.
         */
        RegionComparisonRequestV3: {
            /**
             * Mode
             * @constant
             */
            mode: "region-experimental-unit";
            /**
             * Version
             * @constant
             */
            version: "3.0.0";
            /** Selection */
            selection: components["schemas"]["RegionSelection"] | components["schemas"]["CompartmentSummarySelection"] | components["schemas"]["CompartmentSummarySelectionV11"] | components["schemas"]["FieldSummarySelection"];
            /** Conditions */
            conditions: string[];
            /** Control */
            control?: string | null;
            /** Contrasts */
            contrasts?: string[][] | null;
            /**
             * Unit
             * @default run
             * @enum {string}
             */
            unit: "run" | "animal";
            /**
             * Method
             * @default automatic
             * @enum {string}
             */
            method: "automatic" | "rank";
            /**
             * P From
             * @default 3
             * @enum {integer}
             */
            p_from: 2 | 3;
            plot?: components["schemas"]["CommonComparisonPlot"];
            design?: components["schemas"]["ComparedDesign"] | null;
            comparison_family?: components["schemas"]["ComparisonFamily"] | null;
            /** Test */
            test?: ("welch-t" | "paired-t" | "joined-welch-t" | "mann-whitney-u" | "wilcoxon" | "none") | null;
            /** Omnibus */
            omnibus?: ("brown-forsythe" | "block-anova" | "kruskal-wallis" | "friedman") | null;
            /**
             * Aggregation
             * @default unit-mean-of-observations-v1
             * @constant
             */
            aggregation: "unit-mean-of-observations-v1";
        };
        /** RegionComparisonView */
        RegionComparisonView: {
            /**
             * Analysis Kind
             * @default region-comparison
             * @constant
             */
            analysis_kind: "region-comparison";
            /**
             * Source Kind
             * @default region-2d
             * @constant
             */
            source_kind: "region-2d";
            /**
             * Region Comparison Version
             * @default 1.0.0
             * @constant
             */
            region_comparison_version: "1.0.0";
            /** Inference Version */
            inference_version: string;
            /** Revision Id */
            revision_id: string;
            /** Source Fingerprint */
            source_fingerprint: string;
            spec: components["schemas"]["RegionComparisonRequest"];
            /** Metric */
            metric: string;
            /** Unit */
            unit: string;
            /** Region */
            region: {
                [key: string]: unknown;
            };
            /** Channel */
            channel: {
                [key: string]: unknown;
            } | null;
            /** Source Fields */
            source_fields: {
                [key: string]: unknown;
            }[];
            /** Source Field Ledger */
            source_field_ledger: {
                [key: string]: unknown;
            }[];
            /** Observation Ledger */
            observation_ledger: {
                [key: string]: unknown;
            }[];
            /** Plot Data */
            plot_data: {
                [key: string]: unknown;
            }[];
            /** Field Summary */
            field_summary: {
                [key: string]: unknown;
            }[];
            /** Sample Summary */
            sample_summary: {
                [key: string]: unknown;
            }[];
            /** Unit Summary */
            unit_summary: {
                [key: string]: unknown;
            }[];
            /** Unit Ledger */
            unit_ledger: {
                [key: string]: unknown;
            }[];
            /** Pair Ledger */
            pair_ledger: {
                [key: string]: unknown;
            }[];
            /** Counts */
            counts: {
                [key: string]: unknown;
            }[];
            /** Selection */
            selection: {
                [key: string]: unknown;
            };
            /** Missingness */
            missingness: {
                [key: string]: unknown;
            }[];
            /** Excluded Failed Fields */
            excluded_failed_fields: {
                [key: string]: unknown;
            }[];
            /** Acquisition */
            acquisition: {
                [key: string]: unknown;
            };
            /** Comparisons */
            comparisons: {
                [key: string]: unknown;
            }[];
            /** Means */
            means: {
                [key: string]: unknown;
            }[];
            /** Warnings */
            warnings: string[];
            /** Other Stains */
            other_stains?: components["schemas"]["OtherStain"][];
            /** Figure */
            figure: {
                [key: string]: unknown;
            };
        };
        /** RegionCompartmentRecipe */
        RegionCompartmentRecipe: {
            /**
             * Id
             * @default region-2d
             * @constant
             */
            id: "region-2d";
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            version: "1.4.0";
            /** Region Set Id */
            region_set_id: string;
            /** Label */
            label: string;
            /**
             * Source
             * @default fiji_nuclear_compartment
             * @constant
             */
            source: "fiji_nuclear_compartment";
            /**
             * Compartment
             * @enum {string}
             */
            compartment: "nucleoli" | "nucleoplasm";
            /** Nuclear Revision Id */
            nuclear_revision_id: string;
            /** Nuclear Channel Id */
            nuclear_channel_id: string;
            /** Defining Channel Id */
            defining_channel_id: string;
            /** Detector */
            detector?: components["schemas"]["NucleolarDetectorSpec"] | components["schemas"]["NucleolarDetectorV11"] | components["schemas"]["NucleolarDetectorV20"] | components["schemas"]["NucleolarDetectorV21"] | components["schemas"]["NucleolarDetectorV22"] | components["schemas"]["NclObjectDetector"] | components["schemas"]["CellposeDetectorSpec"] | components["schemas"]["NclCellposeDetectorSpec"] | components["schemas"]["NclParentCellposeDetectorSpec"];
            /** Nucleolar Revision Id */
            nucleolar_revision_id?: string | null;
        };
        /**
         * RegionCorrection
         * @description The change, and what the page showed when it was drawn.
         */
        RegionCorrection: {
            /** Field Id */
            field_id: string;
            /** Region Set Id */
            region_set_id: string;
            /**
             * Operation
             * @enum {string}
             */
            operation: "add" | "replace" | "split" | "merge" | "delete" | "exclude";
            /** Ids */
            ids?: number[];
            /** Polygon */
            polygon?: number[][];
            /**
             * Reason
             * @description Why the regions are left out (`exclude` only)
             */
            reason?: string | null;
            /** Expected Mask Revision Id */
            expected_mask_revision_id: string;
            /** Selection Version */
            selection_version: number;
            /** Channel Assignment Version */
            channel_assignment_version: number;
        };
        /**
         * RegionCorrectionView
         * @description What the page needs to show the correction without reading anything again.
         */
        RegionCorrectionView: {
            /**
             * Results
             * @description The corrected regions, then the nucleoplasm that was made again from them
             */
            results: components["schemas"]["CorrectedRegions"][];
            selection: components["schemas"]["WorkspaceSelection"];
            /**
             * Dropped
             * @description Results that were adopted and belong to the earlier outlines
             */
            dropped: components["schemas"]["DroppedResult"][];
        };
        /** RegionExcludedFailure */
        RegionExcludedFailure: {
            /** Field Id */
            field_id: string;
            /** Reason */
            reason: string;
            /** Error */
            error: string;
        };
        /** RegionExclusion */
        RegionExclusion: {
            /** Field Id */
            field_id: string;
            /** Region Id */
            region_id?: number | null;
            /** Reason */
            reason: string;
        };
        /** RegionFieldFailure */
        RegionFieldFailure: {
            /** Field Id */
            field_id: string;
            /** Reason */
            reason: string;
        };
        /** RegionFieldMask */
        RegionFieldMask: {
            /** Mask Revision Id */
            mask_revision_id: string;
            /** Mask Sha256 */
            mask_sha256: string;
            /** Region Set Id */
            region_set_id: string;
            /**
             * Source
             * @enum {string}
             */
            source: "manual" | "imported" | "stardist_nuclear" | "fiji_positive_regions" | "fiji_nuclear_compartment" | "cellpose_cell";
            /** Shape */
            shape: number[];
            file: components["schemas"]["RegionStoredFile"];
        };
        /** RegionFieldMetadata */
        RegionFieldMetadata: {
            /** Condition */
            condition?: string | null;
            /** Experimental Unit */
            experimental_unit?: string | null;
            /** Sample */
            sample?: string | null;
            /** Acquisition Date */
            acquisition_date?: string | null;
            /** Pair */
            pair?: string | null;
            /** Repeat Length */
            repeat_length?: number | null;
        };
        /** RegionFieldView */
        RegionFieldView: {
            /** Id */
            id: string;
            /** Workspace Id */
            workspace_id: string;
            metadata: components["schemas"]["RegionFieldMetadata"];
            image_info: components["schemas"]["RegionImageInfo"];
            /** Synthetic */
            synthetic: boolean;
            /** Display Name */
            display_name?: string | null;
            /**
             * Reading Lines
             * @description How an import read it, in words: one line for each thing that can be seen or changed
             */
            readonly reading_lines: string[];
            /**
             * Axis Note
             * @description What of the reading changes the values, for the axis of a figure of this field
             */
            readonly axis_note: string | null;
        };
        /** RegionImageInfo */
        RegionImageInfo: {
            /**
             * Input Mode
             * @default native
             * @enum {string}
             */
            input_mode: "native" | "display-rgb";
            /**
             * Kind
             * @default region-2d
             * @constant
             */
            kind: "region-2d";
            /** Shape */
            shape: number[];
            /**
             * Axes
             * @default YX
             * @constant
             */
            axes: "YX";
            /** Channels */
            channels: (components["schemas"]["ChannelSpec"] | components["schemas"]["ObservedChannelSpec"])[];
            /** Inputs */
            inputs: {
                [key: string]: components["schemas"]["RegionStoredFile"];
            };
            /** Channel Arrays */
            channel_arrays: {
                [key: string]: components["schemas"]["RegionStoredFile"];
            };
            labels_array?: components["schemas"]["RegionStoredFile"] | null;
            calibration?: components["schemas"]["Calibration2D"] | null;
            calibration_proposal?: components["schemas"]["CalibrationProposal"] | null;
            /** Calibration History */
            calibration_history?: (components["schemas"]["Calibration2D"] | null)[];
            acquisition?: components["schemas"]["AcquisitionRecord"] | null;
            /** Outline Arrays */
            outline_arrays?: {
                [key: string]: components["schemas"]["RegionStoredFile"];
            };
            /** Recorded Bits */
            recorded_bits?: {
                [key: string]: number;
            };
            /** Value Ranges */
            value_ranges?: {
                [key: string]: components["schemas"]["ValueRange"];
            };
            /** Plane Types */
            plane_types?: {
                [key: string]: "uint8" | "uint16" | "int8" | "int16" | "int32" | "uint32" | "int64" | "uint64" | "float16" | "float32" | "float64";
            };
            reading?: components["schemas"]["FieldReading"] | null;
        };
        /** RegionMaskEdit */
        RegionMaskEdit: {
            /** Field Id */
            field_id: string;
            /** Region Set Id */
            region_set_id: string;
            /**
             * Operation
             * @enum {string}
             */
            operation: "add" | "replace" | "delete" | "merge" | "split";
            /** Ids */
            ids?: number[];
            /** Polygon */
            polygon?: number[][];
            /** Expected Mask Revision Id */
            expected_mask_revision_id?: string | null;
        };
        /** RegionMeasurementPolicy */
        RegionMeasurementPolicy: {
            /**
             * Version
             * @constant
             */
            version: "1.0.0";
            /**
             * Mode
             * @constant
             */
            mode: "area_only";
        };
        /** RegionMeasurementRow */
        RegionMeasurementRow: {
            /** Field Id */
            field_id: string;
            /** Analysis Revision Id */
            analysis_revision_id: string;
            /** Region Set Id */
            region_set_id: string;
            /** Mask Revision Id */
            mask_revision_id: string;
            /** Region Id */
            region_id: number;
            /** Channel Id */
            channel_id: string;
            /** Area Px */
            area_px: number;
            /** Area Um2 */
            area_um2: number | null;
            /** Area Missing Reason */
            area_missing_reason: "calibration_unknown" | null;
            /** Mean */
            mean: number | null;
            /** Median */
            median: number | null;
            /** Integrated */
            integrated: number | null;
            /** Mean Corrected */
            mean_corrected: number | null;
            /** Median Corrected */
            median_corrected: number | null;
            /** Integrated Corrected */
            integrated_corrected: number | null;
            /** Intensity Missing Reason */
            intensity_missing_reason?: "no_pixel_with_a_number" | null;
            /** Missing Pixels */
            missing_pixels?: number | null;
            /** Storage Limit Fraction */
            storage_limit_fraction: number | null;
            /** Storage Limit Missing Reason */
            storage_limit_missing_reason?: "storage_limit_unknown" | null;
            /** Acquisition Saturation Fraction */
            acquisition_saturation_fraction: number | null;
            /** Acquisition Saturation Missing Reason */
            acquisition_saturation_missing_reason: "acquisition_limit_unknown" | null;
            /** Touches Border */
            touches_border: boolean;
        };
        /** RegionMeasurementRowV2 */
        RegionMeasurementRowV2: {
            /** Field Id */
            field_id: string;
            /** Analysis Revision Id */
            analysis_revision_id: string;
            /** Region Set Id */
            region_set_id: string;
            /** Mask Revision Id */
            mask_revision_id: string;
            /** Region Id */
            region_id: number;
            /** Channel Id */
            channel_id: string;
            /** Area Px */
            area_px: number;
            /** Area Um2 */
            area_um2: number | null;
            /** Area Missing Reason */
            area_missing_reason: "calibration_unknown" | null;
            /** Mean */
            mean: null;
            /** Median */
            median: null;
            /** Integrated */
            integrated: null;
            /** Mean Corrected */
            mean_corrected: null;
            /** Median Corrected */
            median_corrected: null;
            /** Integrated Corrected */
            integrated_corrected: null;
            /**
             * Intensity Missing Reason
             * @constant
             */
            intensity_missing_reason: "not_requested";
            /** Storage Limit Fraction */
            storage_limit_fraction: null;
            /**
             * Storage Limit Missing Reason
             * @constant
             */
            storage_limit_missing_reason: "not_requested";
            /** Acquisition Saturation Fraction */
            acquisition_saturation_fraction: null;
            /**
             * Acquisition Saturation Missing Reason
             * @constant
             */
            acquisition_saturation_missing_reason: "not_requested";
            /** Touches Border */
            touches_border: boolean;
        };
        /** RegionMeasurementRowV3 */
        RegionMeasurementRowV3: {
            /** Field Id */
            field_id: string;
            /** Analysis Revision Id */
            analysis_revision_id: string;
            /** Region Set Id */
            region_set_id: string;
            /** Mask Revision Id */
            mask_revision_id: string;
            /** Region Id */
            region_id: number;
            /** Channel Id */
            channel_id: string;
            /** Area Px */
            area_px: number;
            /** Area Um2 */
            area_um2: number | null;
            /** Area Missing Reason */
            area_missing_reason: "calibration_unknown" | null;
            /** Mean */
            mean: number | null;
            /** Median */
            median: number | null;
            /** Integrated */
            integrated: number | null;
            /** Mean Corrected */
            mean_corrected: null;
            /** Median Corrected */
            median_corrected: null;
            /** Integrated Corrected */
            integrated_corrected: null;
            /** Intensity Missing Reason */
            intensity_missing_reason?: "no_pixel_with_a_number" | null;
            /** Storage Limit Fraction */
            storage_limit_fraction: number | null;
            /** Storage Limit Missing Reason */
            storage_limit_missing_reason?: "storage_limit_unknown" | null;
            /** Acquisition Saturation Fraction */
            acquisition_saturation_fraction: number | null;
            /** Acquisition Saturation Missing Reason */
            acquisition_saturation_missing_reason: "acquisition_limit_unknown" | null;
            /** Touches Border */
            touches_border: boolean;
            /** Missing Pixels */
            missing_pixels?: number | null;
            /**
             * Correction Missing Reason
             * @default background_not_established
             * @constant
             */
            correction_missing_reason: "background_not_established";
        };
        /** RegionMeasurementRowV4 */
        RegionMeasurementRowV4: {
            /** Field Id */
            field_id: string;
            /** Analysis Revision Id */
            analysis_revision_id: string;
            /** Region Set Id */
            region_set_id: string;
            /** Mask Revision Id */
            mask_revision_id: string;
            /** Region Id */
            region_id: number;
            /** Channel Id */
            channel_id: string;
            /** Area Px */
            area_px: number;
            /** Area Um2 */
            area_um2: number | null;
            /** Area Missing Reason */
            area_missing_reason: "calibration_unknown" | null;
            /** Mean */
            mean: number | null;
            /** Median */
            median: number | null;
            /** Integrated */
            integrated: number | null;
            /** Mean Corrected */
            mean_corrected: number | null;
            /** Median Corrected */
            median_corrected: number | null;
            /** Integrated Corrected */
            integrated_corrected: number | null;
            /** Intensity Missing Reason */
            intensity_missing_reason?: "no_pixel_with_a_number" | null;
            /** Storage Limit Fraction */
            storage_limit_fraction: number | null;
            /** Storage Limit Missing Reason */
            storage_limit_missing_reason?: "storage_limit_unknown" | null;
            /** Acquisition Saturation Fraction */
            acquisition_saturation_fraction: number | null;
            /** Acquisition Saturation Missing Reason */
            acquisition_saturation_missing_reason: "acquisition_limit_unknown" | null;
            /** Touches Border */
            touches_border: boolean;
            /** Missing Pixels */
            missing_pixels?: number | null;
            /** Correction Missing Reason */
            correction_missing_reason: ("automatic_background_insufficient_tiles" | "automatic_background_insufficient_coverage") | "no_pixel_with_a_number" | null;
        };
        /** RegionMeasurementTable */
        RegionMeasurementTable: {
            /**
             * Protocol Version
             * @default 1.0.0
             * @constant
             */
            protocol_version: "1.0.0";
            /**
             * Status
             * @enum {string}
             */
            status: "measured" | "no_regions";
            /** Field Id */
            field_id: string;
            /** Analysis Revision Id */
            analysis_revision_id: string;
            region_set: components["schemas"]["RegionSetSpec"];
            /** Shape Yx */
            shape_yx: [
                number,
                number
            ];
            /** Mask Sha256 */
            mask_sha256: string;
            /**
             * Hash Format
             * @default cytellect-array-v1
             * @constant
             */
            hash_format: "cytellect-array-v1";
            calibration: components["schemas"]["Calibration2D"] | null;
            /** Channel Provenance */
            channel_provenance: components["schemas"]["ChannelProvenance"][];
            /** Rows */
            rows: components["schemas"]["RegionMeasurementRow"][];
        };
        /** RegionMeasurementTableV2 */
        RegionMeasurementTableV2: {
            /**
             * Protocol Version
             * @default 2.0.0
             * @constant
             */
            protocol_version: "2.0.0";
            measurement: components["schemas"]["RegionMeasurementPolicy"];
            /**
             * Status
             * @enum {string}
             */
            status: "measured" | "no_regions";
            /** Field Id */
            field_id: string;
            /** Analysis Revision Id */
            analysis_revision_id: string;
            region_set: components["schemas"]["RegionSetSpec"];
            /** Shape Yx */
            shape_yx: [
                number,
                number
            ];
            /** Mask Sha256 */
            mask_sha256: string;
            /**
             * Hash Format
             * @default cytellect-array-v1
             * @constant
             */
            hash_format: "cytellect-array-v1";
            calibration: components["schemas"]["Calibration2D"] | null;
            /** Channel Provenance */
            channel_provenance: components["schemas"]["ChannelProvenanceV2"][];
            /** Rows */
            rows: components["schemas"]["RegionMeasurementRowV2"][];
        };
        /** RegionMeasurementTableV3 */
        RegionMeasurementTableV3: {
            /**
             * Protocol Version
             * @default 3.0.0
             * @constant
             */
            protocol_version: "3.0.0";
            measurement: components["schemas"]["RawIntensityPolicy"];
            /**
             * Status
             * @enum {string}
             */
            status: "measured" | "no_regions";
            /** Field Id */
            field_id: string;
            /** Analysis Revision Id */
            analysis_revision_id: string;
            region_set: components["schemas"]["RegionSetSpec"];
            /** Shape Yx */
            shape_yx: [
                number,
                number
            ];
            /** Mask Sha256 */
            mask_sha256: string;
            /**
             * Hash Format
             * @default cytellect-array-v1
             * @constant
             */
            hash_format: "cytellect-array-v1";
            calibration: components["schemas"]["Calibration2D"] | null;
            /** Channel Provenance */
            channel_provenance: components["schemas"]["ChannelProvenanceV3"][];
            /** Rows */
            rows: components["schemas"]["RegionMeasurementRowV3"][];
        };
        /** RegionMeasurementTableV4 */
        RegionMeasurementTableV4: {
            /**
             * Protocol Version
             * @default 4.0.0
             * @constant
             */
            protocol_version: "4.0.0";
            measurement: components["schemas"]["AutomaticBackgroundPolicy"];
            /**
             * Status
             * @enum {string}
             */
            status: "measured" | "no_regions";
            /** Field Id */
            field_id: string;
            /** Analysis Revision Id */
            analysis_revision_id: string;
            region_set: components["schemas"]["RegionSetSpec"];
            /** Shape Yx */
            shape_yx: [
                number,
                number
            ];
            /** Mask Sha256 */
            mask_sha256: string;
            /**
             * Hash Format
             * @default cytellect-array-v1
             * @constant
             */
            hash_format: "cytellect-array-v1";
            calibration: components["schemas"]["Calibration2D"] | null;
            /** Channel Provenance */
            channel_provenance: components["schemas"]["ChannelProvenanceV4"][];
            /** Rows */
            rows: components["schemas"]["RegionMeasurementRowV4"][];
        };
        /** RegionMetadataEdit */
        RegionMetadataEdit: {
            /**
             * Version
             * @default 1.0.0
             * @constant
             */
            version: "1.0.0";
            /** Fields */
            fields: {
                [key: string]: components["schemas"]["RegionFieldMetadata"];
            };
        };
        /** RegionNuclearRecipe */
        RegionNuclearRecipe: {
            /**
             * Id
             * @default region-2d
             * @constant
             */
            id: "region-2d";
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            version: "1.1.0";
            /** Region Set Id */
            region_set_id: string;
            /** Label */
            label: string;
            /**
             * Source
             * @default stardist_nuclear
             * @constant
             */
            source: "stardist_nuclear";
            /** Defining Channel Id */
            defining_channel_id: string;
            /**
             * Nuclear Stain Confirmed
             * @constant
             */
            nuclear_stain_confirmed: true;
            detector?: components["schemas"]["NuclearDetectorSpec"];
        };
        /** RegionPartitionTable */
        RegionPartitionTable: {
            /**
             * Protocol
             * @default region-partition-table/1.0.0
             * @constant
             */
            protocol: "region-partition-table/1.0.0";
            /**
             * Calculation Protocol
             * @default region-partition/1.0.0
             * @constant
             */
            calculation_protocol: "region-partition/1.0.0";
            /**
             * Review Status
             * @enum {string}
             */
            review_status: "reviewed" | "preview";
            /** Workspace Id */
            workspace_id: string;
            /** Field Id */
            field_id: string;
            nuclear_source: components["schemas"]["PartitionSource"];
            target_source: components["schemas"]["PartitionSource"];
            reference_source: components["schemas"]["PartitionSource"];
            pixel_source: components["schemas"]["PartitionPixelSource"];
            background: components["schemas"]["PartitionBackground"];
            calibration: components["schemas"]["Calibration2D"] | null;
            /**
             * Area Unit
             * @default px
             * @constant
             */
            area_unit: "px";
            /**
             * Calibrated Area Unit
             * @default um2
             * @constant
             */
            calibrated_area_unit: "um2";
            /**
             * Mean Unit
             * @default native_intensity
             * @constant
             */
            mean_unit: "native_intensity";
            /**
             * Integrated Unit
             * @default native_intensity_px
             * @constant
             */
            integrated_unit: "native_intensity_px";
            /**
             * Ratio Unit
             * @default dimensionless
             * @constant
             */
            ratio_unit: "dimensionless";
            /**
             * Log2 Unit
             * @default log2
             * @constant
             */
            log2_unit: "log2";
            /** Methods */
            methods: string;
            /** Rows */
            rows: components["schemas"]["RegionPartitionTableRow"][];
        };
        /** RegionPartitionTableRow */
        RegionPartitionTableRow: {
            /** Nucleus Id */
            nucleus_id: number;
            /** Nucleus Area Px */
            nucleus_area_px: number;
            /** Nucleus Area Um2 */
            nucleus_area_um2: number | null;
            /** Excluded */
            excluded: boolean;
            /** Exclusions */
            exclusions: components["schemas"]["PartitionExclusion"][];
            /** Target State */
            target_state: string;
            /** Reference State */
            reference_state: string;
            target: components["schemas"]["PartitionRegionMeasurement"];
            reference: components["schemas"]["PartitionRegionMeasurement"];
            raw: components["schemas"]["PartitionRatioMeasurement"];
            corrected: components["schemas"]["PartitionRatioMeasurement"];
        };
        /** RegionRecipe */
        RegionRecipe: {
            /**
             * Id
             * @default region-2d
             * @constant
             */
            id: "region-2d";
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            version: "1.0.0";
            /** Region Set Id */
            region_set_id: string;
            /** Label */
            label: string;
            /**
             * Source
             * @enum {string}
             */
            source: "manual" | "imported";
            /** Defining Channel Id */
            defining_channel_id?: string | null;
        };
        /**
         * RegionReport
         * @description Validate persisted JSON with model_validate_json, preserving strict tuples.
         *
         *     FastAPI should return that validated instance, rather than asking its Python
         *     response validator to reinterpret tuple-valued science fields from JSON lists.
         */
        RegionReport: {
            /**
             * Analysis Kind
             * @default region-2d
             * @constant
             */
            analysis_kind: "region-2d";
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            protocol_version: "1.0.0";
            /** Revision Id */
            revision_id: string;
            /** Recipe */
            recipe: components["schemas"]["RegionRecipe"] | components["schemas"]["RegionNuclearRecipe"] | components["schemas"]["AdoptedNuclearRecipe"] | components["schemas"]["ScaledNuclearRecipe"] | components["schemas"]["AutoScaledNuclearRecipe"] | components["schemas"]["SizedNuclearRecipe"] | components["schemas"]["RegionSignalRecipe"] | components["schemas"]["RegionCompartmentRecipe"] | components["schemas"]["RegionCellposeRecipe"];
            /** Field Tables */
            field_tables: {
                [key: string]: components["schemas"]["RegionMeasurementTable"];
            };
            /** Field Masks */
            field_masks: {
                [key: string]: components["schemas"]["RegionFieldMask"];
            };
            /** Field Outcomes */
            field_outcomes: {
                [key: string]: "measured" | "no_regions" | "failed" | "excluded_failed";
            };
            /** Field Failures */
            field_failures: components["schemas"]["RegionFieldFailure"][];
            /** Excluded Failed Fields */
            excluded_failed_fields: components["schemas"]["RegionExcludedFailure"][];
            /** Exclusions */
            exclusions: components["schemas"]["RegionExclusion"][];
            /** Nuclear Channels */
            nuclear_channels?: {
                [key: string]: string;
            };
            /** Image Order */
            image_order?: string[];
        };
        /**
         * RegionReportV2
         * @description Explicit area-only report; v1 persisted data retains its original model.
         */
        RegionReportV2: {
            /**
             * Analysis Kind
             * @default region-2d
             * @constant
             */
            analysis_kind: "region-2d";
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            protocol_version: "2.0.0";
            measurement: components["schemas"]["RegionMeasurementPolicy"];
            /** Revision Id */
            revision_id: string;
            /** Recipe */
            recipe: components["schemas"]["RegionRecipe"] | components["schemas"]["RegionNuclearRecipe"] | components["schemas"]["AdoptedNuclearRecipe"] | components["schemas"]["ScaledNuclearRecipe"] | components["schemas"]["AutoScaledNuclearRecipe"] | components["schemas"]["SizedNuclearRecipe"] | components["schemas"]["RegionSignalRecipe"] | components["schemas"]["RegionCompartmentRecipe"] | components["schemas"]["RegionCellposeRecipe"];
            /** Field Tables */
            field_tables: {
                [key: string]: components["schemas"]["RegionMeasurementTableV2"];
            };
            /** Field Masks */
            field_masks: {
                [key: string]: components["schemas"]["RegionFieldMask"];
            };
            /** Field Outcomes */
            field_outcomes: {
                [key: string]: "measured" | "no_regions" | "failed" | "excluded_failed";
            };
            /** Field Failures */
            field_failures: components["schemas"]["RegionFieldFailure"][];
            /** Excluded Failed Fields */
            excluded_failed_fields: components["schemas"]["RegionExcludedFailure"][];
            /** Exclusions */
            exclusions: components["schemas"]["RegionExclusion"][];
            /** Nuclear Channels */
            nuclear_channels?: {
                [key: string]: string;
            };
            /** Image Order */
            image_order?: string[];
        };
        /** RegionReportV3 */
        RegionReportV3: {
            /**
             * Analysis Kind
             * @default region-2d
             * @constant
             */
            analysis_kind: "region-2d";
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            protocol_version: "3.0.0";
            measurement: components["schemas"]["RawIntensityPolicy"];
            /** Revision Id */
            revision_id: string;
            /** Recipe */
            recipe: components["schemas"]["RegionRecipe"] | components["schemas"]["RegionNuclearRecipe"] | components["schemas"]["AdoptedNuclearRecipe"] | components["schemas"]["ScaledNuclearRecipe"] | components["schemas"]["AutoScaledNuclearRecipe"] | components["schemas"]["SizedNuclearRecipe"] | components["schemas"]["RegionSignalRecipe"] | components["schemas"]["RegionCompartmentRecipe"] | components["schemas"]["RegionCellposeRecipe"];
            /** Field Tables */
            field_tables: {
                [key: string]: components["schemas"]["RegionMeasurementTableV3"];
            };
            /** Field Masks */
            field_masks: {
                [key: string]: components["schemas"]["RegionFieldMask"];
            };
            /** Field Outcomes */
            field_outcomes: {
                [key: string]: "measured" | "no_regions" | "failed" | "excluded_failed";
            };
            /** Field Failures */
            field_failures: components["schemas"]["RegionFieldFailure"][];
            /** Excluded Failed Fields */
            excluded_failed_fields: components["schemas"]["RegionExcludedFailure"][];
            /** Exclusions */
            exclusions: components["schemas"]["RegionExclusion"][];
            /** Nuclear Channels */
            nuclear_channels?: {
                [key: string]: string;
            };
            /** Image Order */
            image_order?: string[];
        };
        /**
         * RegionReportV4
         * @description Raw values plus corrections from automatic, unconfirmed background candidates.
         */
        RegionReportV4: {
            /**
             * Analysis Kind
             * @default region-2d
             * @constant
             */
            analysis_kind: "region-2d";
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            protocol_version: "4.0.0";
            measurement: components["schemas"]["AutomaticBackgroundPolicy"];
            /** Revision Id */
            revision_id: string;
            /** Recipe */
            recipe: components["schemas"]["RegionRecipe"] | components["schemas"]["RegionNuclearRecipe"] | components["schemas"]["AdoptedNuclearRecipe"] | components["schemas"]["ScaledNuclearRecipe"] | components["schemas"]["AutoScaledNuclearRecipe"] | components["schemas"]["SizedNuclearRecipe"] | components["schemas"]["RegionSignalRecipe"] | components["schemas"]["RegionCompartmentRecipe"] | components["schemas"]["RegionCellposeRecipe"];
            /** Field Tables */
            field_tables: {
                [key: string]: components["schemas"]["RegionMeasurementTableV4"];
            };
            /** Field Masks */
            field_masks: {
                [key: string]: components["schemas"]["RegionFieldMask"];
            };
            /** Field Outcomes */
            field_outcomes: {
                [key: string]: "measured" | "no_regions" | "failed" | "excluded_failed";
            };
            /** Field Failures */
            field_failures: components["schemas"]["RegionFieldFailure"][];
            /** Excluded Failed Fields */
            excluded_failed_fields: components["schemas"]["RegionExcludedFailure"][];
            /** Exclusions */
            exclusions: components["schemas"]["RegionExclusion"][];
            /** Nuclear Channels */
            nuclear_channels?: {
                [key: string]: string;
            };
            /** Image Order */
            image_order?: string[];
        };
        /** RegionSelection */
        RegionSelection: {
            /**
             * Source
             * @constant
             */
            source: "region";
            /** Region Set Id */
            region_set_id: string;
            /**
             * Channel Id
             * @default null
             */
            channel_id: string | null;
            /**
             * Metric
             * @enum {string}
             */
            metric: "area_px" | "area_um2" | "mean" | "median" | "integrated" | "mean_corrected" | "median_corrected" | "integrated_corrected" | "solidity" | "axis_ratio" | "eccentricity" | "circularity";
            /** Gfp Gate */
            gfp_gate?: components["schemas"]["GfpGateFilter"] | components["schemas"]["ExploratoryGfpGateFilter"] | null;
            channel_gate?: components["schemas"]["ChannelGateFilter"] | null;
        };
        /** RegionSetSpec */
        RegionSetSpec: {
            /** Region Set Id */
            region_set_id: string;
            /** Label */
            label: string;
            /** Mask Revision Id */
            mask_revision_id: string;
            /**
             * Source
             * @enum {string}
             */
            source: "manual" | "imported" | "stardist_nuclear" | "fiji_positive_regions" | "fiji_nuclear_compartment" | "cellpose_cell";
            /** Defining Channel Id */
            defining_channel_id?: string | null;
        };
        /**
         * RegionSignalRecipe
         * @description Exploratory signal-positive areas; never implicitly nuclei or nucleoli.
         */
        RegionSignalRecipe: {
            /**
             * Id
             * @default region-2d
             * @constant
             */
            id: "region-2d";
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            version: "1.3.0";
            /** Region Set Id */
            region_set_id: string;
            /** Label */
            label: string;
            /**
             * Source
             * @default fiji_positive_regions
             * @constant
             */
            source: "fiji_positive_regions";
            /** Defining Channel Id */
            defining_channel_id: string;
            detector?: components["schemas"]["SignalDetectorSpec"];
        };
        /** RegionStoredFile */
        RegionStoredFile: {
            /** Sha256 */
            sha256: string;
            /** Bytes */
            bytes: number;
        };
        /**
         * RequestedMetric
         * @description The measure the researcher asked for (an AI run proposal that was run, or a measure chosen), which the image
         *     screen shows per nucleus (genellect/cytellect#317 B6, GD-05). Display state only: it is not the primary-measure
         *     declaration, and it changes no detection or measurement, so saving it keeps a run's candidates adoptable.
         */
        RequestedMetric: {
            /**
             * Version
             * @default 1.0.0
             * @constant
             */
            version: "1.0.0";
            /** Metric */
            metric: ("area_px" | "area_um2" | "mean" | "median" | "integrated" | "mean_corrected" | "median_corrected" | "integrated_corrected" | "solidity" | "axis_ratio" | "eccentricity" | "circularity") | ("ncl_nucleus_mean" | "ncl_nucleus_median" | "ncl_nucleus_integrated" | "ncl_nucleus_mean_corrected" | "ncl_nucleus_median_corrected" | "ncl_nucleus_integrated_corrected" | "ncl_nucleoli_mean" | "ncl_nucleoli_median" | "ncl_nucleoli_integrated" | "ncl_nucleoli_mean_corrected" | "ncl_nucleoli_median_corrected" | "ncl_nucleoli_integrated_corrected" | "ncl_nucleoplasm_mean" | "ncl_nucleoplasm_median" | "ncl_nucleoplasm_integrated" | "ncl_nucleoplasm_mean_corrected" | "ncl_nucleoplasm_median_corrected" | "ncl_nucleoplasm_integrated_corrected" | "gfp_mean" | "gfp_median" | "gfp_integrated" | "gfp_mean_corrected" | "gfp_median_corrected" | "gfp_integrated_corrected" | "nucleus_area_px" | "nucleus_area_um2" | "nucleolar_area_px" | "nucleolar_area_um2" | "nucleoplasm_area_px" | "nucleoplasm_area_um2" | "nucleolar_count" | "nucleolar_area_fraction" | "ncl_nucleoplasm_over_nucleoli" | "ncl_log2_nucleoplasm_over_nucleoli" | "ncl_legacy_release") | ("nucleus_count" | "nucleus_density_per_mm2" | "positive_count" | "positive_fraction") | ("nucleolar_area_px" | "nucleolar_area_um2" | "nucleolar_eccentricity" | "largest_nucleolus_fraction" | "nucleolar_circularity");
            /**
             * Region Set Id
             * @enum {string}
             */
            region_set_id: "nuclei" | "nucleoli" | "nucleoplasm" | "cell";
            /** Channel Id */
            channel_id?: string | null;
        };
        /** ResegmentInput */
        ResegmentInput: {
            recipe?: components["schemas"]["Recipe"] | null;
            /** Field Ids */
            field_ids: string[];
            /** Backgrounds */
            backgrounds?: {
                [key: string]: components["schemas"]["Background"];
            } | null;
            /** Exclusions */
            exclusions?: components["schemas"]["Exclusion"][] | null;
            plan_resolution?: components["schemas"]["PlanResolution"] | null;
        };
        /**
         * ResolutionRead
         * @description What the resolution of a TIFF amounts to for one pixel, where the file does not say that this is its size. It is told and not used.
         */
        ResolutionRead: {
            /** Size */
            size: number;
            /** Unit */
            unit?: string | null;
        };
        /** ReviewInput */
        ReviewInput: {
            /** Accept Invalidated Fields */
            accept_invalidated_fields?: string[];
            compartment_missing?: components["schemas"]["CompartmentMissingConfirmation"] | null;
        };
        /** RevisionInput */
        RevisionInput: {
            /** Revision Id */
            revision_id: string;
        };
        /** RevisionView */
        RevisionView: {
            /** Id */
            id: string;
            /** Workspace Id */
            workspace_id: string;
            /** Parent Id */
            parent_id: string | null;
            /** Config */
            config: {
                [key: string]: unknown;
            };
            /**
             * State
             * @enum {string}
             */
            state: "queued" | "running" | "succeeded" | "failed" | "cancelled";
            /** Reviewed */
            reviewed: boolean;
            /** Created */
            created: number;
        };
        /**
         * RunEstimate
         * @description One independent run of a paired comparison, from the saved pair ledger.
         */
        RunEstimate: {
            /** Pair */
            pair: string;
            /** Control */
            control: number;
            /** Treatment */
            treatment: number;
            /** Difference */
            difference: number;
            /** Ratio */
            ratio: number | null;
        };
        /**
         * RuntimeSettingsDraft
         * @description Names deliberately match the workspace runtime; null keeps versioned detector defaults.
         */
        RuntimeSettingsDraft: {
            /** Nuclearmaxside */
            nuclearMaxSide?: number | null;
            /**
             * Nuclearprobability
             * @default 0.5
             */
            nuclearProbability: number;
            /**
             * Nuclearnms
             * @default 0.3
             */
            nuclearNms: number;
            nucleolarDefinition?: components["schemas"]["NucleolarDefinitionDraft"];
            cellDefinition?: components["schemas"]["CellDefinitionDraft"];
            /** Nucleolarsigma */
            nucleolarSigma?: number | null;
            /** Nucleolarrim */
            nucleolarRim?: number | null;
            /** Nucleolarminimumarea */
            nucleolarMinimumArea?: number | null;
            /** Nucleolarmaximumarea */
            nucleolarMaximumArea?: number | null;
            /**
             * Background
             * @default raw
             * @enum {string}
             */
            background: "raw" | "automatic" | "confirmed_roi";
        };
        /**
         * SaturationRecord
         * @description How it was found which pixels of a channel are saturated: those that ``storage_limit_fraction`` counts (saturation.py).
         *     A result names it only where they are not simply those at the end of the channel's type of 8 or 16 bits.
         */
        SaturationRecord: {
            /**
             * Rule
             * @default saturation/1.0.0
             * @constant
             */
            rule: "saturation/1.0.0";
            /** Limit */
            limit: number | null;
            /** Found By */
            found_by: ("type" | "recorded_bits" | "values") | null;
            /**
             * Of Added Planes
             * @default false
             */
            of_added_planes: boolean;
            /**
             * Elsewhere Unknown
             * @default false
             */
            elsewhere_unknown: boolean;
        };
        /** SavedCellProcessing */
        SavedCellProcessing: {
            /** Channel */
            channel: string;
            detector?: components["schemas"]["CellposeDetectorSpec"];
        };
        /** SavedDraftFigure */
        SavedDraftFigure: {
            /**
             * Kind
             * @enum {string}
             */
            kind: "field-distribution" | "unit-comparison" | "paired" | "association-scatter";
            /**
             * Metric
             * @enum {string}
             */
            metric: "area" | "mean_raw" | "integral_raw" | "mean_corrected" | "integral_corrected" | "ncl_log2_nucleoplasm_over_nucleoli" | "nucleolar_area_fraction" | "nucleolar_count";
            /** Channel */
            channel: string | null;
            /** Region */
            region?: ("nucleus" | "nucleoli" | "nucleoplasm" | "supplied") | null;
            /**
             * Analysis Index
             * @default 0
             */
            analysis_index: number;
        };
        /** SavedDraftMetric */
        SavedDraftMetric: {
            /** Metric */
            metric: ("area" | "mean_raw" | "integral_raw" | "mean_corrected" | "integral_corrected" | "ncl_log2_nucleoplasm_over_nucleoli" | "nucleolar_area_fraction" | "nucleolar_count") | ("area_px" | "area_um2" | "mean" | "median" | "integrated" | "mean_corrected" | "median_corrected" | "integrated_corrected" | "solidity" | "axis_ratio" | "eccentricity" | "circularity") | ("ncl_nucleus_mean" | "ncl_nucleus_median" | "ncl_nucleus_integrated" | "ncl_nucleus_mean_corrected" | "ncl_nucleus_median_corrected" | "ncl_nucleus_integrated_corrected" | "ncl_nucleoli_mean" | "ncl_nucleoli_median" | "ncl_nucleoli_integrated" | "ncl_nucleoli_mean_corrected" | "ncl_nucleoli_median_corrected" | "ncl_nucleoli_integrated_corrected" | "ncl_nucleoplasm_mean" | "ncl_nucleoplasm_median" | "ncl_nucleoplasm_integrated" | "ncl_nucleoplasm_mean_corrected" | "ncl_nucleoplasm_median_corrected" | "ncl_nucleoplasm_integrated_corrected" | "gfp_mean" | "gfp_median" | "gfp_integrated" | "gfp_mean_corrected" | "gfp_median_corrected" | "gfp_integrated_corrected" | "nucleus_area_px" | "nucleus_area_um2" | "nucleolar_area_px" | "nucleolar_area_um2" | "nucleoplasm_area_px" | "nucleoplasm_area_um2" | "nucleolar_count" | "nucleolar_area_fraction" | "ncl_nucleoplasm_over_nucleoli" | "ncl_log2_nucleoplasm_over_nucleoli" | "ncl_legacy_release");
            /** Channel */
            channel: string | null;
            /** Region */
            region?: ("nucleus" | "nucleoli" | "nucleoplasm" | "supplied") | null;
        };
        /** SavedDraftStatistics */
        SavedDraftStatistics: {
            /**
             * Kind
             * @enum {string}
             */
            kind: "descriptive" | "comparison" | "association";
            /** Test */
            test: ("welch-t" | "paired-t" | "mann-whitney-u" | "wilcoxon") | null;
            /** Omnibus */
            omnibus: ("welch-anova" | "kruskal-wallis") | null;
            /** Association */
            association: ("pearson" | "spearman") | null;
            x?: components["schemas"]["SavedDraftMetric"] | null;
            y?: components["schemas"]["SavedDraftMetric"] | null;
        };
        /** SavedNuclearProcessing */
        SavedNuclearProcessing: {
            /** Channel */
            channel: string;
            /** Detection Max Side Px */
            detection_max_side_px?: number | null;
            detector?: components["schemas"]["NuclearDetectorSpec"];
        };
        /** SavedNucleolarProcessing */
        SavedNucleolarProcessing: {
            /** Channel */
            channel: string;
            /** Detector */
            detector: components["schemas"]["NucleolarDetectorV11"] | components["schemas"]["NucleolarDetectorV20"] | components["schemas"]["NucleolarDetectorV21"] | components["schemas"]["NclObjectDetector"] | components["schemas"]["CellposeDetectorSpec"] | components["schemas"]["NclCellposeDetectorSpec"] | components["schemas"]["NclParentCellposeDetectorSpec"];
        };
        /** SavedProcessing */
        SavedProcessing: {
            /**
             * Version
             * @default 1.0.0
             * @constant
             */
            version: "1.0.0";
            nuclei: components["schemas"]["SavedNuclearProcessing"] | null;
            nucleoli: components["schemas"]["SavedNucleolarProcessing"] | null;
            signal: components["schemas"]["SavedSignalProcessing"] | null;
            cells?: components["schemas"]["SavedCellProcessing"] | null;
        };
        /** SavedSignalProcessing */
        SavedSignalProcessing: {
            /** Channel */
            channel: string;
            detector: components["schemas"]["SignalDetectorSpec"];
        };
        /** ScaledNuclearRecipe */
        ScaledNuclearRecipe: {
            /**
             * Id
             * @default region-2d
             * @constant
             */
            id: "region-2d";
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            version: "1.5.0";
            /** Region Set Id */
            region_set_id: string;
            /** Label */
            label: string;
            /**
             * Source
             * @default stardist_nuclear
             * @constant
             */
            source: "stardist_nuclear";
            /** Defining Channel Id */
            defining_channel_id: string;
            /**
             * Nuclear Role Source
             * @enum {string}
             */
            nuclear_role_source: "recorded_stain" | "user_selected_role";
            /** Detection Max Side Px */
            detection_max_side_px: number;
            detector?: components["schemas"]["NuclearDetectorSpec"];
        };
        /** SessionView */
        SessionView: {
            /** Authenticated */
            authenticated: boolean;
            /**
             * Retention Mode
             * @enum {string}
             */
            retention_mode: "ttl" | "manual";
            /** Retention Hours */
            retention_hours: number | null;
            /** Mode */
            mode?: "local" | null;
            /**
             * Corrections
             * @description Whether the screen sends a correction as one request (region-corrections)
             */
            corrections?: boolean;
        };
        /**
         * SetAside
         * @description A picture that was found and is not a field, because another one shows the same, or because it is none to measure. `instead`: it
         *     was added later and shows what others show that were there before; they leave when it is used.
         */
        SetAside: {
            /** Id */
            id: string;
            /** Path */
            path: string;
            /**
             * Picture
             * @description Its name in a file that holds several
             */
            picture: string | null;
            /**
             * Why
             * @enum {string}
             */
            why: "regions" | "overview" | "reduced" | "tiles" | "overlay" | "snapshot" | "projection" | "computed" | "repeats" | "reference" | "copy" | "instead";
            /**
             * Reason
             * @description In words, for the screen
             */
            reason: string;
            /**
             * Count
             * @description Pictures of the file that are set aside for this reason; for `instead`, how many would leave
             * @default 1
             */
            count: number;
            /**
             * Of
             * @description The picture that is used instead, or that it belongs to
             */
            of?: string | null;
            /**
             * Used
             * @description The researcher uses it all the same
             * @default false
             */
            used: boolean;
        };
        /**
         * SettingLeft
         * @description A recorded setting that differs between the images and that the brightness is not corrected for.
         */
        SettingLeft: {
            /**
             * Item
             * @enum {string}
             */
            item: "exposure_ms" | "gain" | "digital_gain" | "binning" | "detector" | "light_power" | "pinhole_um" | "scanned" | "objective_na" | "objective_magnification" | "storage" | "exported" | "stack" | "planes" | "step_um" | "depth_um";
            /** Values */
            values: components["schemas"]["SettingValue"][];
        };
        /** SettingValue */
        SettingValue: {
            /** Value */
            value: number | boolean | string;
            /** Field Ids */
            field_ids: string[];
        };
        /**
         * SettingsBefore
         * @description The four settings of a colour as they were read before 2026-12-25.
         */
        SettingsBefore: {
            /** Exposure Ms */
            exposure_ms?: number | null;
            /** Gain */
            gain?: number | null;
            /** Binning */
            binning?: string | null;
            /** Detector */
            detector?: string | null;
        };
        /**
         * ShownSummary
         * @description The summary the workspace shows above this result (its heading and points, RS-02, RS-03).
         */
        ShownSummary: {
            /** Heading */
            heading: string;
            /** Points */
            points?: string[];
        };
        /** SignalDetectorSpec */
        SignalDetectorSpec: {
            /**
             * Engine
             * @default fiji-positive-regions
             * @constant
             */
            engine: "fiji-positive-regions";
            /**
             * Protocol Version
             * @default 1.0.0
             * @constant
             */
            protocol_version: "1.0.0";
            /**
             * Threshold Method
             * @enum {string}
             */
            threshold_method: "otsu" | "manual";
            /** Threshold */
            threshold?: number | null;
            /**
             * Smoothing Sigma Px
             * @default 0
             */
            smoothing_sigma_px: number;
            /**
             * Minimum Area Px
             * @default 1
             */
            minimum_area_px: number;
            /**
             * Split Touching
             * @default false
             */
            split_touching: boolean;
        };
        /**
         * SizedNuclearRecipe
         * @description Nuclei detected at the size at which they explain the image, with up to three detections (nuclear-size/1.2.0).
         *
         *     A given ``nucleus_diameter_px`` (original pixels) takes the place of the estimate from the image.
         */
        SizedNuclearRecipe: {
            /**
             * Id
             * @default region-2d
             * @constant
             */
            id: "region-2d";
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            version: "1.9.0";
            /** Region Set Id */
            region_set_id: string;
            /** Label */
            label: string;
            /**
             * Source
             * @default stardist_nuclear
             * @constant
             */
            source: "stardist_nuclear";
            /** Defining Channel Id */
            defining_channel_id: string;
            /**
             * Nuclear Role Source
             * @enum {string}
             */
            nuclear_role_source: "recorded_stain" | "user_selected_role";
            /**
             * Detection Scale
             * @default nuclear-size/1.3.0
             * @enum {string}
             */
            detection_scale: "nuclear-size/1.2.0" | "nuclear-size/1.3.0";
            /** Nucleus Diameter Px */
            nucleus_diameter_px?: number | null;
            detector?: components["schemas"]["NuclearDetectorSpec"];
        };
        /**
         * StacksTaken
         * @description The stacks among the images: the numbers of their planes and the distances of these, where they are known.
         */
        StacksTaken: {
            /** Planes */
            planes: number[];
            /** Step Um */
            step_um: number[];
            /** Per Um */
            per_um: boolean;
        };
        /** StatisticsDraft */
        StatisticsDraft: {
            method?: components["schemas"]["SavedDraftStatistics"] | null;
            /**
             * Metric
             * @default area_px
             */
            metric: ("area_px" | "area_um2" | "mean" | "median" | "integrated" | "mean_corrected" | "median_corrected" | "integrated_corrected" | "solidity" | "axis_ratio" | "eccentricity" | "circularity") | ("ncl_nucleus_mean" | "ncl_nucleus_median" | "ncl_nucleus_integrated" | "ncl_nucleus_mean_corrected" | "ncl_nucleus_median_corrected" | "ncl_nucleus_integrated_corrected" | "ncl_nucleoli_mean" | "ncl_nucleoli_median" | "ncl_nucleoli_integrated" | "ncl_nucleoli_mean_corrected" | "ncl_nucleoli_median_corrected" | "ncl_nucleoli_integrated_corrected" | "ncl_nucleoplasm_mean" | "ncl_nucleoplasm_median" | "ncl_nucleoplasm_integrated" | "ncl_nucleoplasm_mean_corrected" | "ncl_nucleoplasm_median_corrected" | "ncl_nucleoplasm_integrated_corrected" | "gfp_mean" | "gfp_median" | "gfp_integrated" | "gfp_mean_corrected" | "gfp_median_corrected" | "gfp_integrated_corrected" | "nucleus_area_px" | "nucleus_area_um2" | "nucleolar_area_px" | "nucleolar_area_um2" | "nucleoplasm_area_px" | "nucleoplasm_area_um2" | "nucleolar_count" | "nucleolar_area_fraction" | "ncl_nucleoplasm_over_nucleoli" | "ncl_log2_nucleoplasm_over_nucleoli" | "ncl_legacy_release") | ("nucleus_count" | "nucleus_density_per_mm2" | "positive_count" | "positive_fraction") | ("nucleolar_area_px" | "nucleolar_area_um2" | "nucleolar_eccentricity" | "largest_nucleolus_fraction" | "nucleolar_circularity");
            /** Channel Id */
            channel_id?: string | null;
            /** X Metric */
            x_metric?: ("area_px" | "area_um2" | "mean" | "median" | "integrated" | "mean_corrected" | "median_corrected" | "integrated_corrected" | "solidity" | "axis_ratio" | "eccentricity" | "circularity") | null;
            /** X Channel Id */
            x_channel_id?: string | null;
            /** Design */
            design?: ("independent" | "paired") | null;
            /**
             * Unit Definition
             * @default
             */
            unit_definition: string;
            /**
             * Pairing Basis
             * @default
             */
            pairing_basis: string;
            /** Conditions */
            conditions?: string[];
            /** Comparisons */
            comparisons?: string[][];
            /** Field Metadata */
            field_metadata?: {
                [key: string]: components["schemas"]["RegionFieldMetadata"];
            };
        };
        /** StatisticsRequest */
        StatisticsRequest: {
            /**
             * Metric
             * @default ncl_log2_nucleoplasm_over_nucleoli
             * @enum {string}
             */
            metric: "ncl_nucleus_mean" | "ncl_nucleus_median" | "ncl_nucleus_integrated" | "ncl_nucleus_mean_corrected" | "ncl_nucleus_median_corrected" | "ncl_nucleus_integrated_corrected" | "ncl_nucleoli_mean" | "ncl_nucleoli_median" | "ncl_nucleoli_integrated" | "ncl_nucleoli_mean_corrected" | "ncl_nucleoli_median_corrected" | "ncl_nucleoli_integrated_corrected" | "ncl_nucleoplasm_mean" | "ncl_nucleoplasm_median" | "ncl_nucleoplasm_integrated" | "ncl_nucleoplasm_mean_corrected" | "ncl_nucleoplasm_median_corrected" | "ncl_nucleoplasm_integrated_corrected" | "gfp_mean" | "gfp_median" | "gfp_integrated" | "gfp_mean_corrected" | "gfp_median_corrected" | "gfp_integrated_corrected" | "nucleus_area_px" | "nucleus_area_um2" | "nucleolar_area_px" | "nucleolar_area_um2" | "nucleoplasm_area_px" | "nucleoplasm_area_um2" | "nucleolar_count" | "nucleolar_area_fraction" | "ncl_nucleoplasm_over_nucleoli" | "ncl_log2_nucleoplasm_over_nucleoli" | "ncl_legacy_release" | "value";
            /**
             * Mode
             * @default experimental-unit
             * @enum {string}
             */
            mode: "experimental-unit" | "exploratory";
            /** Baseline */
            baseline: string;
            /** Comparisons */
            comparisons: [
                string,
                string
            ][];
            /**
             * Paired
             * @default false
             */
            paired: boolean;
            /**
             * Independent Units Confirmed
             * @default false
             */
            independent_units_confirmed: boolean;
            /** Runs */
            runs?: ("separate" | "shared" | "unknown" | "not_stated") | null;
            plot?: components["schemas"]["PlotSpec"];
            /**
             * Comparison Family
             * @default all
             * @enum {string}
             */
            comparison_family: "baseline" | "repeat" | "all";
            /**
             * Gfp Transform
             * @default positive-log2
             * @enum {string}
             */
            gfp_transform: "positive-log2" | "legacy-log2p1";
            /** Sensitivity Gfp Thresholds */
            sensitivity_gfp_thresholds?: number[];
            /**
             * Sensitivity Complete Dates
             * @default false
             */
            sensitivity_complete_dates: boolean;
            /** Sensitivity Legacy High Regions */
            sensitivity_legacy_high_regions?: (5 | 10 | 20)[];
            /** Sensitivity Region Revision Ids */
            sensitivity_region_revision_ids?: string[];
        };
        /** StratifiedExperimentDesign */
        StratifiedExperimentDesign: {
            /**
             * Version
             * @constant
             */
            version: "1.1.0";
            /**
             * Layout
             * @enum {string}
             */
            layout: "single" | "pair";
            /** Groups */
            groups: components["schemas"]["ExperimentGroup"][];
            /** Control Group Id */
            control_group_id?: string | null;
            /** Runs */
            runs?: components["schemas"]["ExperimentRun"][];
            /**
             * Independence Confirmed
             * @default false
             */
            independence_confirmed: boolean;
            /**
             * Acquisition Confirmed
             * @default false
             */
            acquisition_confirmed: boolean;
            /** Run Preparation */
            run_preparation?: ("separate" | "shared" | "unknown") | null;
            /** Factors */
            factors: components["schemas"]["StratumFactor"][];
            /** Strata */
            strata: components["schemas"]["Stratum"][];
            /** Fields */
            fields?: {
                [key: string]: components["schemas"]["StratifiedFieldAssignment"];
            };
        };
        /** StratifiedFieldAssignment */
        StratifiedFieldAssignment: {
            /** Group Id */
            group_id: string;
            /** Run Id */
            run_id: string;
            /** Sample */
            sample?: string | null;
            /** Acquired On */
            acquired_on?: string | null;
            /** Stratum Id */
            stratum_id?: string | null;
        };
        /**
         * Stratum
         * @description One declared stratum: exactly one level of every factor.
         */
        Stratum: {
            /** Id */
            id: string;
            /** Label */
            label: string;
            /** Levels */
            levels: {
                [key: string]: string;
            };
        };
        /**
         * StratumFactor
         * @description A condition the researcher holds constant within each comparison (e.g. cell line).
         */
        StratumFactor: {
            /** Id */
            id: string;
            /** Label */
            label: string;
            /** Levels */
            levels: components["schemas"]["StratumLevel"][];
        };
        /** StratumLevel */
        StratumLevel: {
            /** Id */
            id: string;
            /** Label */
            label: string;
        };
        /** StratumLevelRecord */
        StratumLevelRecord: {
            /** Factor Id */
            factor_id: string;
            /** Factor */
            factor: string;
            /** Level Id */
            level_id: string;
            /** Level */
            level: string;
        };
        /**
         * StratumRecord
         * @description What a cohort, its results and their Methods keep about the selected stratum.
         *
         *     `field_ids` are every field the researcher assigned to the stratum; `analysed_field_ids`
         *     the fields the cohort holds; `excluded_fields` the assigned fields excluded before
         *     analysis, with the researcher's reason. Together they account for every assigned field.
         *     `declared_stratum_count` is how many strata the saved design declared: each stratum is
         *     analysed and tested on its own, so a reader can see how many such analyses were possible.
         */
        StratumRecord: {
            /**
             * Version
             * @default stratum-selection/1.0.0
             * @constant
             */
            version: "stratum-selection/1.0.0";
            /**
             * Design Version
             * @default 1.1.0
             * @constant
             */
            design_version: "1.1.0";
            /** Design Sha256 */
            design_sha256: string;
            /** Stratum Id */
            stratum_id: string;
            /** Label */
            label: string;
            /** Levels */
            levels: components["schemas"]["StratumLevelRecord"][];
            /** Declared Stratum Count */
            declared_stratum_count: number;
            /** Field Ids */
            field_ids: string[];
            /** Analysed Field Ids */
            analysed_field_ids: string[];
            /** Excluded Fields */
            excluded_fields: components["schemas"]["ExcludedStratumField"][];
        };
        /**
         * TableChannel
         * @description The recorded identity of one channel, so a saved table names the stain of every column.
         */
        TableChannel: {
            /** Channel Id */
            channel_id: string;
            /** Label */
            label: string;
            /** Stain */
            stain: string | null;
            /**
             * Role
             * @enum {string}
             */
            role: "nuclear_stain" | "measure";
        };
        /** TimesRead */
        TimesRead: {
            /** Count */
            count: number;
            /** Used */
            used: number;
            /** Step S */
            step_s?: number | null;
            /** Used S */
            used_s?: number | null;
        };
        /** ValidatedDiscussion */
        ValidatedDiscussion: {
            /**
             * Protocol
             * @default result-discussion/1.2.0
             * @enum {string}
             */
            protocol: "result-discussion/1.0.0" | "result-discussion/1.1.0" | "result-discussion/1.2.0";
            /**
             * Origin
             * @default model
             * @enum {string}
             */
            origin: "model" | "example";
            /** Context Sha256 */
            context_sha256: string;
            /**
             * Prompt Version
             * @default 2026-12-21.1
             */
            prompt_version: string;
            /** Model */
            model: string;
            draft: components["schemas"]["DiscussionDraft"];
        };
        /** ValidatedProposal */
        ValidatedProposal: {
            /**
             * Protocol
             * @default 1.1.0
             * @constant
             */
            protocol: "1.1.0";
            /**
             * Origin
             * @default llm-draft
             * @constant
             */
            origin: "llm-draft";
            /**
             * Requires Adoption
             * @default true
             * @constant
             */
            requires_adoption: true;
            draft: components["schemas"]["ProposalDraft"];
            /** Needs Confirmation */
            needs_confirmation: string[];
            /** Model */
            model: string;
            /** Prompt Version */
            prompt_version: string;
            /** Context Sha256 */
            context_sha256: string;
        };
        /** ValidationError */
        ValidationError: {
            /** Location */
            loc: (string | number)[];
            /** Message */
            msg: string;
            /** Error Type */
            type: string;
            /** Input */
            input?: unknown;
            /** Context */
            ctx?: Record<string, never>;
        };
        /**
         * ValueRange
         * @description The smallest and the largest number of a plane, and its background: the hundredth part of its pixels lies below it.
         */
        ValueRange: {
            /** Smallest */
            smallest: number;
            /** Background */
            background: number;
            /** Largest */
            largest: number;
        };
        /**
         * WaitingEdit
         * @description A correction of a field's outlines (`target`) that was accepted: its job, the revision it makes and the one it corrects. It is
         *     not measured yet (`waiting`: why it waits for more than its turn), or `kept`: measured and not adopted, because that would take away
         *     outlines that were adopted while it waited. `operation`, `ids` and `polygon`: what was corrected, as it was asked for.
         */
        WaitingEdit: {
            /** Job Id */
            job_id: string;
            /** Revision Id */
            revision_id: string;
            /** Corrected Revision Id */
            corrected_revision_id: string;
            /** Field Id */
            field_id: string;
            /** Target */
            target: string | null;
            /**
             * State
             * @enum {string}
             */
            state: "queued" | "running" | "kept";
            /** Waiting */
            waiting: string | null;
            /**
             * Operation
             * @enum {string}
             */
            operation: "add" | "replace" | "delete" | "merge" | "split" | "exclude";
            /** Ids */
            ids: number[];
            /** Polygon */
            polygon: [
                number,
                number
            ][];
        };
        /**
         * WithoutOtherSettings
         * @description What the wanted differences would be without the ``units`` whose groups were taken with other settings, or that were
         *     themselves taken in another way than most (``other_settings`` of a unit: drawn hollow). A difference that they leave no
         *     value for is absent.
         */
        WithoutOtherSettings: {
            /** Units */
            units: string[];
            /** Changes */
            changes: components["schemas"]["ComparedChange"][];
        };
        /**
         * WithoutPicture
         * @description Files that gave no picture, for one reason.
         */
        WithoutPicture: {
            /**
             * Why
             * @enum {string}
             */
            why: "not_an_image" | "format_not_read_yet" | "companions_missing" | "part_of_another" | "empty" | "cut_off" | "damaged" | "held" | "failed" | "memory" | "time" | "too_many_colours" | "too_large" | "password" | "archive" | "reader_missing" | "not_received" | "too_much_at_once" | "disk_full";
            /**
             * Reason
             * @description In words, for the screen
             */
            reason: string;
            /**
             * Next
             * @description What helps, in words; null where nothing is to be done
             */
            next: string | null;
            /** Files */
            files: string[];
            /**
             * Numbers
             * @description The files of the import that they are, to take one out or to choose it again. A file in a ZIP has the number of that
             */
            numbers: number[];
            /**
             * Needs
             * @description Names of the files or folders that belong to them and were not chosen
             */
            needs?: string[];
            /**
             * Kept
             * @description An image of them is there all the same: from an earlier reading, read in another way than the one that was chosen, or without the planes that could not be read now (`held`)
             * @default false
             */
            kept: boolean;
        };
        /** WorkspaceCalibration */
        WorkspaceCalibration: {
            /** Pixel Size X Um */
            pixel_size_x_um: number;
            /** Pixel Size Y Um */
            pixel_size_y_um: number;
            /** Field Ids */
            field_ids: string[];
        };
        /** WorkspaceCard */
        WorkspaceCard: {
            /** Id */
            id: string;
            /** Groups */
            groups: string[];
            /** Runs */
            runs: number;
            /** Animals */
            animals: boolean;
            /** Images */
            images: number;
            /** Jobs */
            jobs: components["schemas"]["CardJob"][];
            run: components["schemas"]["CardRun"] | null;
            /** Receiving */
            receiving: boolean;
        };
        /**
         * WorkspaceColour
         * @description A colour of all images together, with a channel ID that stands for it in a request.
         */
        WorkspaceColour: {
            /** Channel Id */
            channel_id: string;
            /** Label */
            label: string;
            /** Stain */
            stain: string | null;
            /** Nuclear */
            nuclear: boolean;
            /** Ids */
            ids: {
                [key: string]: string;
            };
        };
        /** WorkspaceInput */
        WorkspaceInput: {
            /**
             * Title
             * @default Untitled experiment
             */
            title: string;
            plan?: components["schemas"]["PlanInput"] | null;
            /** Plan Candidate Id */
            plan_candidate_id?: ("regions-manual" | "regions-imported" | "regions-nuclei" | "legacy-gfp-nuclear" | "legacy-ncl") | null;
        };
        /**
         * WorkspaceIntake
         * @description What the app knows about one attempted field: its files, how far it got and why it stopped.
         *
         *     Rows without a field (pending, rejected) are technical missing data: they are counted in the
         *     comparison's n breakdown, never asked for a reason, and never block a comparison (#284 decision 2).
         */
        WorkspaceIntake: {
            /** Names */
            names: string[];
            /**
             * State
             * @enum {string}
             */
            state: "pending" | "rejected" | "registered";
            /** Stage */
            stage?: ("inspect" | "register") | null;
            /** Code */
            code?: string | null;
            target?: components["schemas"]["IntakeTarget"] | null;
            /** Separate */
            separate?: true | null;
        };
        /** WorkspaceRunRequest */
        WorkspaceRunRequest: {
            /** Request Id */
            request_id: string;
            /** Spec Version */
            spec_version: number;
            /**
             * Target
             * @enum {string}
             */
            target: "nuclei" | "nucleoli" | "nucleoplasm" | "cell";
            /**
             * Purpose
             * @default measurement
             * @enum {string}
             */
            purpose: "preview" | "measurement";
            /** Field Ids */
            field_ids: string[];
            /** Nuclear Channels */
            nuclear_channels?: {
                [key: string]: string;
            };
        };
        /** WorkspaceSelection */
        WorkspaceSelection: {
            /** Version */
            version: number;
            /** Entries */
            entries: components["schemas"]["WorkspaceSelectionEntry"][];
        };
        /** WorkspaceSelectionEntry */
        WorkspaceSelectionEntry: {
            /** Id */
            id: string;
            /** Field Id */
            field_id?: string | null;
            /** Revision Id */
            revision_id?: string | null;
            /** Exclusion Reason */
            exclusion_reason?: string | null;
            /** Target Revisions */
            target_revisions?: {
                [key: string]: string;
            } | null;
            intake?: components["schemas"]["WorkspaceIntake"] | null;
        };
        /** WorkspaceView */
        WorkspaceView: {
            /** Id */
            id: string;
            /** Owner */
            owner: string;
            /** Title */
            title: string;
            /** Created */
            created: number;
            /** Expires */
            expires: number | null;
            /** Deleted */
            deleted: boolean;
            /** Active Revision */
            active_revision: string | null;
            /** Bytes */
            bytes: number;
            analysis_plan?: components["schemas"]["AdoptedPlan"] | null;
            /** Updated */
            updated?: number | null;
        };
        /**
         * OriginalRgbPreviewMetadata
         * @description Unscaled display-code samples, not recovered acquisition intensities.
         */
        OriginalRgbPreviewMetadata: {
            /**
             * Version
             * @default 2.0.0
             * @constant
             */
            version: "2.0.0";
            /** Field Id */
            field_id: string;
            /** Requested Channel */
            requested_channel: string;
            /**
             * Composite
             * @default false
             * @constant
             */
            composite: false;
            /**
             * Scope
             * @default whole-plane
             * @constant
             */
            scope: "whole-plane";
            /**
             * Mode
             * @default original-display-rgb
             * @constant
             */
            mode: "original-display-rgb";
            /**
             * Value Basis
             * @default display-rgb-code
             * @constant
             */
            value_basis: "display-rgb-code";
            /**
             * Dtype
             * @default uint8
             * @constant
             */
            dtype: "uint8";
            /**
             * Source Axes
             * @enum {string}
             */
            source_axes: "YXS" | "SYX";
            /** Source Shape */
            source_shape: [
                number,
                number,
                number
            ];
            /** Rendered Shape */
            rendered_shape: [
                number,
                number,
                number
            ];
            /**
             * Color Mode
             * @enum {string}
             */
            color_mode: "RGB" | "RGBA";
            /** Alpha Preserved */
            alpha_preserved: boolean;
            /**
             * Contrast Applied
             * @default false
             * @constant
             */
            contrast_applied: false;
            /**
             * Sample Values Unchanged
             * @default true
             * @constant
             */
            sample_values_unchanged: true;
            /** Source File Sha256 */
            source_file_sha256: string;
        };
        /** PreviewDisplayMetadata */
        PreviewDisplayMetadata: {
            /**
             * Version
             * @default 1.0.0
             * @constant
             */
            version: "1.0.0";
            /** Field Id */
            field_id: string;
            /** Requested Channel */
            requested_channel: string;
            /** Composite */
            composite: boolean;
            /**
             * Scope
             * @default whole-plane
             * @constant
             */
            scope: "whole-plane";
            /**
             * Mode
             * @default per-plane-percentile
             * @constant
             */
            mode: "per-plane-percentile";
            /** Low Percentile */
            low_percentile: number;
            /** High Percentile */
            high_percentile: number;
            /** Gain */
            gain: number;
            /** Planes */
            planes: components["schemas"]["PreviewPlaneDisplay"][];
        };
        /** PreviewPlaneDisplay */
        PreviewPlaneDisplay: {
            /** Channel Id */
            channel_id: string;
            /** Dtype */
            dtype: string;
            /**
             * Value Basis
             * @enum {string}
             */
            value_basis: "native-grayscale" | "legacy-imported";
            /** Source Min */
            source_min: number;
            /** Source Max */
            source_max: number;
            /** Percentile Low Value */
            percentile_low_value: number;
            /** Percentile High Value */
            percentile_high_value: number;
            /** Normalization Span */
            normalization_span: number;
            /** Display Black Value */
            display_black_value: number;
            /** Display White Value */
            display_white_value: number;
            /** Constant Plane */
            constant_plane: boolean;
            /** Pixels Per Picture Pixel */
            pixels_per_picture_pixel?: number | null;
        };
        /**
         * RegionPreviewDisplayMetadata
         * @description Generic previews distinguish scaled grayscale from original RGB display codes.
         */
        RegionPreviewDisplayMetadata: components["schemas"]["PreviewDisplayMetadata"] | components["schemas"]["OriginalRgbPreviewMetadata"];
        /** DescriptiveOutputFile */
        DescriptiveOutputFile: {
            /** Sha256 */
            sha256: string;
            /** Bytes */
            bytes: number;
        };
        /** DescriptivePage */
        DescriptivePage: {
            /** Page Index */
            page_index: number;
            files: components["schemas"]["DescriptivePageFiles"];
        };
        /** DescriptivePageFiles */
        DescriptivePageFiles: {
            /** Svg */
            svg: string;
            /** Pdf */
            pdf: string;
            /** Png */
            png: string;
        };
        /** DescriptivePagePlan */
        DescriptivePagePlan: {
            /** Page Index */
            page_index: number;
            /** Field Ids */
            field_ids: string[];
            /** Field Numbers */
            field_numbers: number[];
        };
        /** DescriptiveRenderError */
        DescriptiveRenderError: {
            /**
             * Code
             * @enum {string}
             */
            code: "figure_labels_overlap" | "figure_text_outside_canvas" | "japanese_font_not_installed" | "sans_serif_font_not_installed" | "figure_font_glyphs_unavailable";
            /** Page Index */
            page_index: number | null;
        };
        /** StatisticalMethodsTemplate */
        StatisticalMethodsTemplate: {
            /**
             * Id
             * @constant
             */
            id: "cytellect-statistical-methods";
            /**
             * Version
             * @enum {string}
             */
            version: "1.0.0" | "1.1.0";
        };
        /** PagedDescriptiveOutput */
        PagedDescriptiveOutput: {
            /**
             * Descriptive Figure Version
             * @constant
             */
            descriptive_figure_version: "2.0.0";
            /**
             * Status
             * @enum {string}
             */
            status: "ready" | "tables_only";
            error: components["schemas"]["DescriptiveRenderError"] | null;
            /** Field Order */
            field_order: string[];
            /** Page Plan */
            page_plan: components["schemas"]["DescriptivePagePlan"][];
            /** Pages */
            pages: components["schemas"]["DescriptivePage"][];
            /** Y Limits */
            y_limits: number[];
            /** Y Ticks */
            y_ticks: number[];
            /** Style */
            style: {
                [key: string]: unknown;
            };
            /** Font Metadata */
            font_metadata: {
                [key: string]: unknown;
            } | null;
            /** Source Result Sha256 */
            source_result_sha256: string;
            /** Source Files */
            source_files: string[];
            /** Files */
            files: {
                [key: string]: components["schemas"]["DescriptiveOutputFile"];
            };
            /** Methods Template */
            methods_template?: components["schemas"]["StatisticalMethodsTemplate"];
        };
        /**
         * MaskCorrectionField
         * @description Recorded hand edits of one measured field's mask (mask-corrections 1.0.0).
         */
        MaskCorrectionField: {
            /** Field Id */
            field_id: string;
            /**
             * Status
             * @enum {string}
             */
            status: "recorded" | "not_recorded";
            /** Mask Revision Id */
            mask_revision_id: string;
            /** Initial Source */
            initial_source: string | null;
            /** Initial Revision Id */
            initial_revision_id: string | null;
            /** Edit Revision Ids */
            edit_revision_ids: string[];
            /** Operations */
            operations: {
                [key: string]: number;
            };
            /** Initial Regions */
            initial_regions: number | null;
            /** Added Regions */
            added_regions: number;
            /** Redrawn Regions */
            redrawn_regions: number;
            /** Deleted Regions */
            deleted_regions: number;
            /** Split Regions */
            split_regions: number;
            /** Merged Regions */
            merged_regions: number;
            /** Final Regions */
            final_regions: number;
        };
        /**
         * MaskCorrectionSummary
         * @description Initial regions are reconstructed from the measured mask and the recorded edit operations.
         */
        MaskCorrectionSummary: {
            /**
             * Version
             * @constant
             */
            version: "1.0.0";
            /** Region Set Id */
            region_set_id: string | null;
            /** Source */
            source: string | null;
            /** Source Revision Ids */
            source_revision_ids: string[];
            /** Fields */
            fields: components["schemas"]["MaskCorrectionField"][];
            /** Edited Fields */
            edited_fields: number;
        };
        /** PagedDescriptiveResult */
        PagedDescriptiveResult: {
            /**
             * Analysis Kind
             * @default descriptive
             * @constant
             */
            analysis_kind: "descriptive";
            /**
             * Descriptive Version
             * @default 1.0.0
             * @constant
             */
            descriptive_version: "1.0.0";
            spec: components["schemas"]["PagedDescriptiveRequest"];
            /**
             * Source Kind
             * @enum {string}
             */
            source_kind: "legacy-image-measurements" | "region-2d" | "measured-numerical-assay";
            /**
             * Observation Kind
             * @enum {string}
             */
            observation_kind: "nuclei" | "regions" | "observations" | "fields";
            /** Metric */
            metric: string;
            /** Unit */
            unit: string;
            /** Metric Definition */
            metric_definition: string;
            /** Plot Data */
            plot_data: {
                [key: string]: unknown;
            }[];
            /** Field Summary */
            field_summary: {
                [key: string]: unknown;
            }[];
            /** Counts */
            counts: {
                [key: string]: unknown;
            };
            /** Selection */
            selection: {
                [key: string]: unknown;
            };
            /** Missingness */
            missingness: {
                [key: string]: unknown;
            }[];
            /** Source Fields */
            source_fields: {
                [key: string]: unknown;
            }[];
            /** Excluded Failed Fields */
            excluded_failed_fields?: {
                [key: string]: unknown;
            }[];
            /** Warnings */
            warnings: string[];
            /** Other Stains */
            other_stains?: components["schemas"]["OtherStain"][];
            /**
             * Independence Status
             * @default not_assessed_in_descriptive_analysis
             * @constant
             */
            independence_status: "not_assessed_in_descriptive_analysis";
            /**
             * Source Review
             * @default null
             */
            source_review: "automatic_unreviewed" | null;
            compartment_missing?: components["schemas"]["CompartmentMissingSummary"] | null;
            mask_corrections?: components["schemas"]["MaskCorrectionSummary"] | null;
            stratum?: components["schemas"]["StratumRecord"] | null;
        };
        /**
         * FileLink
         * @description Where a browser takes a ZIP of the Web service: from its storage, at an address that is good for a few minutes.
         */
        FileLink: {
            /** Url */
            url: string;
            /**
             * Expires
             * @description When the address ends, in seconds since 1970
             */
            expires: number;
        };
        /** AddressesRequest */
        AddressesRequest: {
            /**
             * Numbers
             * @description Files of an import, by their places in its list
             */
            numbers: number[];
        };
        /** PartAddress */
        PartAddress: {
            /** Offset */
            offset: number;
            /** Bytes */
            bytes: number;
            /**
             * Url
             * @description Where to PUT these bytes of the file
             */
            url: string;
            /**
             * Headers
             * @description What has to be sent with them, and nothing else
             */
            headers: {
                [key: string]: string;
            };
        };
        /**
         * FileAddresses
         * @description Where the browser sends what the object storage of the Web service lacks of a file (cloud/arrivals.py).
         */
        FileAddresses: {
            /** Number */
            number: number;
            /**
             * Received
             * @description Bytes that lie in the storage
             */
            received: number;
            /**
             * Url Expires
             * @description When the addresses end, in seconds since 1970
             */
            url_expires: number;
            /**
             * Parts
             * @description What has not come yet, some parts at a time: ask again when they are sent. Empty when all is there
             */
            parts: components["schemas"]["PartAddress"][];
        };
        /** ArrivedRequest */
        ArrivedRequest: {
            /**
             * Numbers
             * @description Files of an import, by their places in its list
             */
            numbers: number[];
            /**
             * Contents
             * @description What the browser has sent of each, in the order of `numbers`: by it the file is known when it is chosen again
             * @default []
             */
            contents: (string | null)[];
        };
    };
    responses: never;
    parameters: never;
    requestBodies: never;
    headers: never;
    pathItems: never;
}
export type $defs = Record<string, never>;
export interface operations {
    health_v1_health_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    redeem_v1_invitations_redeem_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["InviteInput"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    session_v1_session_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SessionView"];
                };
            };
        };
    };
    logout_v1_session_delete: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    list_workspaces_v1_workspaces_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["WorkspaceView"][];
                };
            };
        };
    };
    new_workspace_v1_workspaces_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["WorkspaceInput"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["WorkspaceView"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_workspace_v1_workspaces__wid__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["WorkspaceView"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    delete_workspace_v1_workspaces__wid__delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    keep_alive_v1_workspaces__wid__touch_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    warm_engine_v1_workspaces__wid__engine_warm_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_fields_v1_workspaces__wid__fields_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["FieldView"][];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    upload_field_v1_workspaces__wid__fields_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "multipart/form-data": components["schemas"]["Body_upload_field_v1_workspaces__wid__fields_post"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["FieldView"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    preview_v1_fields__fid__preview_get: {
        parameters: {
            query?: {
                channel?: string;
                low?: number;
                high?: number;
                gain?: number;
            };
            header?: never;
            path: {
                fid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    /** @description ASCII-escaped JSON for the exact rendered PNG; display only. */
                    "X-Cytellect-Preview-Display"?: {
                        "application/json": components["schemas"]["PreviewDisplayMetadata"];
                    };
                    [name: string]: unknown;
                };
                content: {
                    "image/png": string;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    start_analysis_v1_workspaces__wid__analyses_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AnalysisRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_revisions_v1_workspaces__wid__revisions_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RevisionView"][];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_revision_v1_revisions__rid__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                rid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RevisionView"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    measurements_v1_revisions__rid__measurements_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                rid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_masks_v1_revisions__rid__fields__fid__masks_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                rid: string;
                fid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["MasksView"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    edit_v1_revisions__rid__edits_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                rid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["MaskEdit"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    choose_revision_v1_workspaces__wid__current_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RevisionInput"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    compartment_ledger_view_v1_revisions__rid__compartment_ledger_get: {
        parameters: {
            query?: {
                field_id?: string | null;
            };
            header?: never;
            path: {
                rid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    review_v1_revisions__rid__review_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                rid: string;
            };
            cookie?: never;
        };
        requestBody?: {
            content: {
                "application/json": components["schemas"]["ReviewInput"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    statistics_v1_revisions__rid__statistics_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                rid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["StatisticsRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    export_v1_revisions__rid__export_post: {
        parameters: {
            query?: {
                include_raw?: boolean;
            };
            header?: never;
            path: {
                rid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    reconfigure_v1_revisions__rid__reconfigure_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                rid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AnalysisRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    resegment_v1_revisions__rid__resegment_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                rid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ResegmentInput"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    retry_v1_jobs__jid__retry_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                jid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_tables_v1_workspaces__wid__tables_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    import_table_v1_workspaces__wid__tables_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "multipart/form-data": components["schemas"]["Body_import_table_v1_workspaces__wid__tables_post"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    table_statistics_v1_tables__tid__statistics_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["StatisticsRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    table_descriptive_v1_tables__tid__descriptive_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["DescriptiveRequest"] | components["schemas"]["PagedDescriptiveRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_jobs_v1_workspaces__wid__jobs_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["JobView"][];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_job_v1_jobs__jid__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                jid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["JobView"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    cancel_v1_jobs__jid__cancel_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                jid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    job_result_v1_jobs__jid__result_get: {
        parameters: {
            query?: {
                observations?: boolean;
            };
            header?: never;
            path: {
                jid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    job_observations_v1_jobs__jid__observations_get: {
        parameters: {
            query?: {
                offset?: number;
                limit?: number;
                condition?: string | null;
                sample?: string | null;
                experimental_unit?: string | null;
            };
            header?: never;
            path: {
                jid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ObservationRows"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    job_file_v1_jobs__jid__files__name__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                jid: string;
                name: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    acquisition_v1_workspaces__wid__acquisition_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    field_calibration_v1_workspaces__wid__region_fields__fid__calibration_put: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
                fid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["CalibrationEntry"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RegionFieldView"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    workspace_calibration_v1_workspaces__wid__calibration_put: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["WorkspaceCalibration"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RegionFieldView"][];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    upload_ome_v1_workspaces__wid__region_fields_ome_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "multipart/form-data": components["schemas"]["Body_upload_ome_v1_workspaces__wid__region_fields_ome_post"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RegionFieldView"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_region_fields_v1_workspaces__wid__region_fields_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RegionFieldView"][];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    upload_region_field_v1_workspaces__wid__region_fields_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "multipart/form-data": components["schemas"]["Body_upload_region_field_v1_workspaces__wid__region_fields_post"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RegionFieldView"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    preview_v1_region_fields__fid__preview_get: {
        parameters: {
            query: {
                channel_id: string;
                low?: number;
                high?: number;
                gain?: number;
                size?: "full" | "reduced" | "small";
                plane?: "measured" | "outline";
            };
            header?: never;
            path: {
                fid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    /** @description Exact PNG display transform, including unscaled original RGB display codes. The pixels of a smaller picture are means of the pixels that this transform gives (docs/display.md). */
                    "X-Cytellect-Preview-Display"?: {
                        "application/json": components["schemas"]["RegionPreviewDisplayMetadata"];
                    };
                    [name: string]: unknown;
                };
                content: {
                    "image/png": string;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    start_v1_workspaces__wid__region_analyses_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RegionAnalysisRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    compartment_status_v1_revisions__rid__region_compartment_status_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                rid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    gfp_gate_v1_workspaces__wid__gfp_gate_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["GfpGateRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    compartment_summary_v1_revisions__rid__compartment_summary_get: {
        parameters: {
            query: {
                field_id: string;
            };
            header?: never;
            path: {
                rid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    measurements_v1_revisions__rid__region_measurements_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                rid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RegionReport"] | components["schemas"]["RegionReportV2"] | components["schemas"]["RegionReportV3"] | components["schemas"]["RegionReportV4"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    masks_v1_revisions__rid__region_masks_get: {
        parameters: {
            query: {
                field_id: string;
            };
            header?: never;
            path: {
                rid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    region_result_v1_revisions__rid__region_result_get: {
        parameters: {
            query: {
                field_id: string;
            };
            header?: never;
            path: {
                rid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    edit_v1_revisions__rid__region_edits_post: {
        parameters: {
            query?: {
                adopt?: boolean;
            };
            header?: never;
            path: {
                rid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RegionMaskEdit"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    reconfigure_v1_revisions__rid__region_reconfigure_post: {
        parameters: {
            query?: {
                adopt?: boolean;
            };
            header?: never;
            path: {
                rid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RegionAnalysisRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    waiting_edits_v1_workspaces__wid__waiting_edits_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["WaitingEdit"][];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    metadata_v1_revisions__rid__region_metadata_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                rid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RegionMetadataEdit"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    correct_regions_v1_revisions__rid__region_corrections_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                rid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RegionCorrection"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RegionCorrectionView"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    descriptive_preview_v1_revisions__rid__descriptive_preview_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                rid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["DescriptiveRequest"] | components["schemas"]["PagedDescriptiveRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    descriptive_v1_revisions__rid__descriptive_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                rid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["DescriptiveRequest"] | components["schemas"]["PagedDescriptiveRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    compare_v1_revisions__rid__region_comparisons_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                rid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RegionComparisonRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    result_v1_jobs__jid__region_comparison_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                jid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RegionComparisonView"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_nucleus_table_v1_revisions__rid__nucleus_table_get: {
        parameters: {
            query: {
                field_id: string;
                nucleolar_revision_id?: string | null;
            };
            header?: never;
            path: {
                rid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["NucleusTable"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    download_nucleus_table_v1_revisions__rid__nucleus_table_zip_get: {
        parameters: {
            query: {
                field_id: string;
                nucleolar_revision_id?: string | null;
            };
            header?: never;
            path: {
                rid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/zip": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_region_partition_v1_revisions__rid__region_partition_get: {
        parameters: {
            query: {
                field_id: string;
                target_revision_id: string;
                reference_revision_id: string;
                channel_id: string;
            };
            header?: never;
            path: {
                rid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RegionPartitionTable"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_region_partition_csv_v1_revisions__rid__region_partition_csv_get: {
        parameters: {
            query: {
                field_id: string;
                target_revision_id: string;
                reference_revision_id: string;
                channel_id: string;
            };
            header?: never;
            path: {
                rid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    classify_v1_workspaces__wid__channel_gate_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ChannelGateRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ChannelGateResult"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    calculate_v1_revisions__rid__common_statistics_post: {
        parameters: {
            query?: {
                figure?: "all" | "screen";
            };
            header?: never;
            path: {
                rid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RegionComparisonRequestV2"] | components["schemas"]["RegionComparisonRequestV3"] | components["schemas"]["RegionAssociationRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    result_v1_jobs__jid__common_statistics_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                jid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CommonComparisonView"] | components["schemas"]["ExperimentComparisonView"] | components["schemas"]["AssociationView"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    compare_v1_workspaces__wid__live_comparison_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["LiveComparisonRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["LiveComparisonAnswer"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    preview_plan_v1_plans_preview_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PlanInput"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PlanSnapshot"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    ai_status_v1_ai_status_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AiStatus"];
                };
            };
        };
    };
    ai_check_v1_ai_check_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AiCompatibility"];
                };
            };
        };
    };
    list_messages_v1_workspaces__wid__assistant_messages_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AssistantMessages"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    record_effect_v1_workspaces__wid__assistant_messages__mid__patch: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
                mid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AssistantEffect"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AssistantMessage"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    draft_proposal_v1_workspaces__wid__proposal_drafts_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ProposalDraftRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProposalDraftResponse"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    saved_discussion_v1_jobs__jid__discussion_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                jid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DiscussionView"] | null;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    draft_discussion_v1_jobs__jid__discussion_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                jid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["DiscussionRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DiscussionView"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    discussion_history_v1_jobs__jid__discussion_history_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                jid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DiscussionHistory"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_selection_v1_workspaces__wid__selection_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["WorkspaceSelection"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    save_selection_v1_workspaces__wid__selection_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["WorkspaceSelection"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["WorkspaceSelection"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_assignments_v1_workspaces__wid__channel_assignments_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ChannelAssignments"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    save_assignments_v1_workspaces__wid__channel_assignments_put: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ChannelAssignmentsWrite"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ChannelAssignments"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_colours_v1_workspaces__wid__colours_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["WorkspaceColour"][];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_spec_v1_workspaces__wid__analysis_spec_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AnalysisSpecView"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    save_spec_v1_workspaces__wid__analysis_spec_put: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AnalysisSpecWrite"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AnalysisSpecView"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    current_run_v1_workspaces__wid__runs_current_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_runs_v1_workspaces__wid__runs_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    start_run_v1_workspaces__wid__runs_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["WorkspaceRunRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_run_v1_workspaces__wid__runs__run_id__get: {
        parameters: {
            query?: {
                since?: number | null;
                results?: boolean;
            };
            header?: never;
            path: {
                wid: string;
                run_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    accept_run_v1_workspaces__wid__runs__run_id__accept_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
                run_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    cancel_run_v1_workspaces__wid__runs__run_id__cancel_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
                run_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    workspace_cards_v1_workspace_cards_get: {
        parameters: {
            query?: {
                ids?: string[] | null;
                newest?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["WorkspaceCard"][];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_links_v1_workspaces__wid__field_links_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    save_link_v1_workspaces__wid__field_links__fid__put: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
                fid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["FieldLinkWrite"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    adopted_results_v1_workspaces__wid__adopted_results_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["FieldResult"][];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    publication_package_v1_jobs__jid__publication_package_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                jid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PublicationPackageRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    rendered_v1_jobs__jid__figure_render_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                jid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    render_v1_jobs__jid__figure_render_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                jid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["FigureRenderRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    saved_selection_v1_revisions__rid__workspace_selection_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                rid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["WorkspaceSelection"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    assemble_v1_workspaces__wid__region_cohorts_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RegionCohortRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    inspect_intake_v1_intake_inspect_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "multipart/form-data": components["schemas"]["Body_inspect_intake_v1_intake_inspect_post"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["IntakeInspection"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_imports_v1_workspaces__wid__imports_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ImportView"][];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    add_import_v1_workspaces__wid__imports_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ImportRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ImportView"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_import_v1_workspaces__wid__imports__iid__get: {
        parameters: {
            query?: {
                /** @description Leaves out the first fields, which the screen has: `progress.fields` counts all */
                fields_from?: number;
            };
            header?: never;
            path: {
                wid: string;
                iid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ImportView"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    delete_import_v1_workspaces__wid__imports__iid__delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
                iid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_import_files_v1_workspaces__wid__imports__iid__files_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
                iid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ImportFileView"][];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    add_import_files_v1_workspaces__wid__imports__iid__files_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
                iid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["MoreFiles"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ImportFileView"][];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    find_known_files_v1_workspaces__wid__imports__iid__files_known_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
                iid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["KnownFiles"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": number[][];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    receive_file_v1_workspaces__wid__imports__iid__files__number__put: {
        parameters: {
            query?: {
                offset?: number;
            };
            header?: never;
            path: {
                wid: string;
                iid: string;
                number: number;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/octet-stream": string;
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ReceivedView"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    take_out_file_v1_workspaces__wid__imports__iid__files__number__delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
                iid: string;
                number: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ImportView"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    start_import_v1_workspaces__wid__imports__iid__start_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
                iid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ImportView"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    change_arrangement_v1_workspaces__wid__imports__iid__arrangement_put: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
                iid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ImportArrangement"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ImportView"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    change_reading_v1_workspaces__wid__reading_put: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                wid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ReadingChange"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ImportView"][];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
}
