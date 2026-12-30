/** Everything that is said of the sending holds in the Web service too, where the files go to the storage. */
import {describe} from "vitest";
import {sending} from "./import-world.fixture";

sending.by = "storage";
describe("to the storage", async () => {await import("./imports.test");await import("./import-orders.test");});
