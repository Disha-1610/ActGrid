// Windows-only local fix for nsDeploy build defect D1 (docs/architecture/neuro-san-gate.md).
// Vite module IDs use '/', but runtime-build/vite.config.mjs tests them with path.sep ('\' on
// Windows), so package code lands in the wrong chunk and the page fails at start-up.
// Usage, from the nsDeploy root after applying patches/nsdeploy/: node <ActGrid>/scripts/nsdeploy_windows_fix.mjs
// Idempotent; exits 1 if the expected line is absent. Linux CI does not need it.
import fs from "node:fs";

const file = "runtime-build/vite.config.mjs";
const before = "id.includes(`${path.sep}node_modules${path.sep}`)";
const after = "/[\\/]node_modules[\\/]/.test(id)";
const text = fs.readFileSync(file, "utf8");
if (text.includes(after)) {
  console.log("D1 fix already applied");
} else if (text.includes(before)) {
  fs.writeFileSync(file, text.replace(before, after));
  console.log("D1 fix applied to " + file);
} else {
  console.error("D1: expected line not found in " + file);
  process.exit(1);
}
