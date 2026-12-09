import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { csvImportEnabled } from "./inventory.ts";

const route = readFileSync(new URL("../app/api/bff/inventory/imports/[previewId]/propose-apply/route.ts", import.meta.url), "utf8");
const bff = readFileSync(new URL("bff.ts", import.meta.url), "utf8");

test("CSV import follows BIZPILOT_IMPORT_MODE and keeps the old flag", () => {
  assert.equal(csvImportEnabled({}), false);
  assert.equal(csvImportEnabled({ BIZPILOT_IMPORT_MODE: "off" }), false);
  assert.equal(csvImportEnabled({ BIZPILOT_IMPORT_MODE: " Validated " }), true);
  assert.equal(csvImportEnabled({ BIZPILOT_IMPORT_MODE: "clamav" }), true);
  assert.equal(csvImportEnabled({ BIZPILOT_IMPORT_MODE: "antivirus" }), false);
  assert.equal(csvImportEnabled({ BIZPILOT_IMPORT_PREVIEW_ENABLED: "true" }), true);
  assert.equal(csvImportEnabled({ BIZPILOT_IMPORT_MODE: "off", BIZPILOT_IMPORT_PREVIEW_ENABLED: "true" }), false);
});

test("request-apply route checks origin and the preview id before forwarding", () => {
  assert.match(route, /isTrustedMutationOrigin/);
  assert.match(route, /Request origin denied/);
  assert.match(route, /UUID_PATTERN\.test\(previewId\)/);
  assert.match(bff, /\/api\/v1\/inventory\/imports\/\$\{encodeURIComponent\(previewId\)\}\/propose-apply/);
});
