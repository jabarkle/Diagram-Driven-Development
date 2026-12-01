// Reads an ELK JSON graph on stdin, writes the laid-out graph to stdout.
// Called by drawio.py. ELK is vendored in vendor/elk; runs under node or VS Code's runtime.
const path = require("path");
const ELK = require(path.join(__dirname, "vendor", "elk", "elk.bundled.js"));

let input = "";
process.stdin.on("data", (d) => (input += d));
process.stdin.on("end", async () => {
  try {
    const result = await new ELK().layout(JSON.parse(input));
    process.stdout.write(JSON.stringify(result));
  } catch (err) {
    process.stderr.write(String((err && err.stack) || err));
    process.exit(1);
  }
});
