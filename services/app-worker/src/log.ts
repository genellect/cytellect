/**
 * The log of the entry: one line of JSON for an answer that failed or that the entry itself refused. Of a request it holds the method and
 * where it went, never its address: that has what somebody typed. The names are those of the API
 * (services/api/src/cytellect_api/cloud/logs.py), which decides what may be written; tests/test_cloud_logs.py compares them.
 */
const FIELDS = ["time", "severity", "event", "request_id", "route", "method", "code", "status", "ms"] as const;
type Field = (typeof FIELDS)[number];
const TEXT = /^[A-Za-z0-9_.:/{}-]{1,200}$/;
const UUID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

export function log(event: string, severity: "INFO" | "WARNING" | "ERROR", given: Partial<Record<Field, string | number | null>>): void {
  const values: Partial<Record<Field, string | number | null>> = { ...given, time: new Date().toISOString(), severity, event };
  const line = FIELDS.filter((name) => values[name] != null).map((name) => {
    const value = values[name]!;
    const fits = typeof value === "number" ? Number.isFinite(value) : (name === "request_id" ? UUID : TEXT).test(value);
    return [name, fits ? value : "invalid"];
  });
  console.log(JSON.stringify(Object.fromEntries(line)));
}
