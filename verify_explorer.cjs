// Executes the actual inline replay script against a small DOM test double.
// This checks controls/data consistency; it is not browser rendering validation.
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const path = require('node:path');
const root = __dirname;
const html = fs.readFileSync(path.join(root, 'KAIRO_EXPLORER.html'), 'utf8');
const script = html.match(/<script>([\s\S]*?)<\/script>/)[1];
function element() {
  return {children: [], value: '', textContent: '', hidden: false,
          append(...items) { this.children.push(...items); },
          replaceChildren(...items) { this.children = items; }};
}
const elements = Object.fromEntries([...html.matchAll(/\bid="([^"]+)"/g)].map(m => [m[1], element()]));
const document = {getElementById(id) { assert.ok(elements[id], `Unknown element: ${id}`); return elements[id]; },
                  createElement() { return element(); }};
vm.runInNewContext(script, {document}, {timeout: 1000});
assert.equal(Number(elements.worlds.textContent), 6);
assert.equal(elements.checks.textContent.replace(/,/g, ''), '1044');
assert.equal(Number(elements.false.textContent), 0);
let checkedSteps = 0;
for (let index = 0; index < 6; index++) {
  const id = `composed_${String(index + 1).padStart(2, '0')}`;
  const result = JSON.parse(fs.readFileSync(path.join(root, 'results', 'r6b', `${id}_growing.json`), 'utf8'));
  elements.case.value = String(index);
  elements.case.onchange();
  assert.equal(Number(elements.complexity.textContent), result.initial.minimum_complexity);
  assert.equal(elements.back.disabled, true);
  for (const step of result.trace) {
    elements.next.onclick();
    assert.equal(Number(elements.complexity.textContent), step.minimum_after);
    assert.equal(Number(elements.candidates.textContent), step.remaining);
    assert.deepEqual(JSON.parse(elements.observation.textContent), {experiment: step.experiment, observed: step.observation});
    checkedSteps++;
  }
  assert.equal(elements.resulttitle.textContent, '174/174 behavioral checks passed');
  assert.equal(elements.next.disabled, true);
  assert.equal(elements.syntax.hidden, false);
  assert.deepEqual(JSON.parse(elements.asts.textContent), result.surviving_executable_asts);
  elements.back.onclick();
  assert.equal(elements.next.disabled, false);
  elements.finish.onclick();
  assert.equal(elements.next.disabled, true);
}
const receipt = {passed: true, cases: 6, replay_steps_checked: checkedSteps,
                 checks: ['initial state', 'next', 'back', 'show result', 'case switch', 'observations', 'final ASTs'],
                 validation: 'actual inline JavaScript executed with a DOM test double',
                 browser_rendering_verified: false,
                 browser_limitation: 'Local-file preview denied by browser URL policy; no workaround attempted'};
fs.writeFileSync(path.join(root, 'verification', 'EXPLORER_CHECK.json'), JSON.stringify(receipt, null, 2) + '\n');
console.log(JSON.stringify(receipt, null, 2));
