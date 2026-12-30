// Opens the results page the way a phone and a laptop do, in light and in dark.
// It fails on an error, on anything that is cut off or wider than the screen, and on text that is hard to read.
import { readFileSync } from "node:fs";
import { chromium } from "playwright-core";

const axe = readFileSync("node_modules/axe-core/axe.min.js", "utf8");
const browser = await chromium.launch(process.env.CHROME ? { executablePath: process.env.CHROME } : { channel: "chrome" });
const problems = [];
const screens = [
  { name: "a phone", viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true },
  { name: "a laptop", viewport: { width: 1280, height: 900 } },
];

function look(width) {
  const found = [];
  const root = document.documentElement;
  if (innerWidth !== width) found.push(`lays itself out for a screen of ${innerWidth} pixels instead of ${width}`);
  if (root.scrollWidth > root.clientWidth) found.push(`is ${root.scrollWidth - root.clientWidth} pixels wider than the screen`);
  for (const element of document.body.querySelectorAll("*")) {
    const { overflowX, overflowY, fontSize } = getComputedStyle(element);
    const says = element.textContent.trim().replace(/\s+/g, " ").slice(0, 60);
    const hidden = ["hidden", "clip"]; // a part that scrolls is fine
    const side = hidden.includes(overflowX) ? element.scrollWidth - element.clientWidth : 0;
    const bottom = hidden.includes(overflowY) ? element.scrollHeight - element.clientHeight : 0;
    if (side > 1 || bottom > 1) found.push(`cuts off ${Math.max(side, bottom)} pixels of "${says}..."`);
    const hasText = [...element.childNodes].some((node) => node.nodeType === Node.TEXT_NODE && node.data.trim());
    if (hasText && parseFloat(fontSize) < 11) found.push(`has text of only ${fontSize}: "${says}"`);
  }
  return found;
}

for (const { name, ...screen } of screens) {
  for (const colorScheme of ["light", "dark"]) {
    const page = await browser.newPage({ ...screen, colorScheme });
    const say = (problem) => problems.push(`On ${name}, in ${colorScheme}, the page ${problem}`);
    page.on("pageerror", (error) => say(`has an error: ${error}`));
    page.on("console", (message) => message.type() === "error" && say(`has an error: ${message.text()}`));
    page.on("requestfailed", (request) => say(`couldn't load ${request.url()}`));
    await page.goto(`file://${process.cwd()}/results/index.html`);
    for (const problem of await page.evaluate(look, screen.viewport.width)) say(problem);
    await page.evaluate(axe);
    const { violations } = await page.evaluate(() => window.axe.run(document, { runOnly: ["wcag2a", "wcag2aa"] }));
    for (const { id, help, nodes } of violations) say(`breaks a rule: ${help} (${id}), such as ${nodes[0].html.slice(0, 160)}`);
    await page.close();
  }
}
await browser.close();
console.log(problems.join("\n") || "The page fits, has no errors and is easy to read, on a phone and a laptop, in light and dark.");
process.exit(problems.length ? 1 : 0);
