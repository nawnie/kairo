"""Build an offline, source-backed replay of the measured growing investigations."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
rows = [json.loads(p.read_text()) for p in sorted((ROOT / 'results/r6b').glob('composed_*_growing.json'))]
if len(rows) != 6:
    raise RuntimeError('Run the complete R6b benchmark before building the explorer')
payload = json.dumps(rows).replace('<', '\\u003c')
html = r'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Kairo · An explanation that grows</title>
<style>
:root{color-scheme:light;--ink:#163338;--muted:#516a6e;--paper:#f4f7f4;--line:#d6e1db;--accent:#076b57}
*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);font:16px/1.6 system-ui,sans-serif}
main{max-width:1120px;margin:auto;padding:50px 28px}header{max-width:820px;margin-bottom:34px}
.eyebrow{font-size:12px;font-weight:750;letter-spacing:.18em;text-transform:uppercase;color:var(--accent)}
h1{font-size:clamp(32px,5vw,56px);letter-spacing:-.055em;line-height:1.1;margin:14px 0 18px}
h2{font-size:22px;letter-spacing:-.025em;margin:0 0 12px}p{margin:10px 0;color:var(--muted)}
.stats{display:grid;grid-template-columns:repeat(3,1fr);gap:14px;margin:25px 0}
.stat,.panel{background:white;border:1px solid var(--line);border-radius:16px;padding:22px}.stat strong{font-size:34px;display:block}
.stat span{color:var(--muted);font-size:13px}.toolbar{display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin:22px 0}
select,button{font:inherit;border:1px solid var(--line);padding:10px 14px;border-radius:9px;background:#fff;color:var(--ink)}
select{flex:1;min-width:240px}button{cursor:pointer}button.primary{background:var(--accent);color:white;border-color:var(--accent)}
button:disabled{opacity:.4;cursor:default}.grid{display:grid;grid-template-columns:1fr 1fr;gap:18px}
.badge{display:inline-block;background:#e7f4ed;color:var(--accent);font-size:12px;font-weight:700;padding:4px 9px;border-radius:20px}
.progress{display:flex;gap:8px;margin:20px 0}.dot{height:6px;flex:1;background:var(--line);border-radius:9px}.dot.on{background:var(--accent)}
.metric{display:flex;gap:25px;margin:18px 0}.metric strong{font-size:28px;display:block}.metric span{font-size:12px;color:var(--muted)}
pre{font:13px/1.55 ui-monospace,monospace;overflow:auto;white-space:pre-wrap;background:#f2f6f3;padding:14px;border-radius:10px}
.event{border-top:1px solid var(--line);padding:13px 0}.event strong{font-size:14px}.event p{font-size:14px;margin:3px 0}
.note{padding:17px 20px;border-left:3px solid #a4711c;background:#fff9eb;border-radius:0 10px 10px 0;margin-top:20px}
details{margin:18px 0}summary{cursor:pointer;font-weight:650}a{color:var(--accent)}footer{font-size:13px;color:var(--muted);margin:28px 0}
@media(max-width:720px){main{padding:28px 18px}.grid{grid-template-columns:1fr}.stats{gap:8px}.stat{padding:14px}.stat strong{font-size:28px}}
</style></head><body><main>
<header><div class="eyebrow">Kairo Discovery Lab · R6b · measured replay</div>
<h1>An explanation<br>that knows when to grow.</h1>
<p>Start with two observations. Watch Kairo challenge a simple story, construct larger executable explanations, and keep the alternatives the evidence cannot separate.</p></header>
<section class="stats" aria-label="Measured results"><div class="stat"><strong id="worlds"></strong><span>composed synthetic systems</span></div>
<div class="stat"><strong id="checks"></strong><span>behavioral checks passed</span></div><div class="stat"><strong id="false"></strong><span>falsely supported answers</span></div></section>
<div class="toolbar"><label for="case">Investigation</label><select id="case"></select>
<button id="back">Back</button><button id="next" class="primary">Next experiment →</button><button id="finish">Show result</button></div>
<div class="progress" id="progress" aria-hidden="true"></div>
<section class="grid" aria-live="polite"><div class="panel"><span class="badge" id="stage"></span>
<h2 id="headline" style="margin-top:14px"></h2><p id="interpretation"></p>
<div class="metric"><div><strong id="complexity"></strong><span>minimum explanation edits</span></div><div><strong id="candidates"></strong><span>consistent programs</span></div></div>
<pre id="observation"></pre><div id="warning"></div></div>
<div class="panel"><h2>How the language expanded</h2><p>These are actual compilation events. Earlier evidence is replayed each time the language grows.</p><div id="events"></div></div></section>
<section class="panel" style="margin-top:18px"><h2 id="resulttitle">Result not revealed yet</h2><p id="result"></p>
<details id="syntax"><summary>Inspect the surviving executable explanations</summary><pre id="asts"></pre></details></section>
<div class="note"><strong>What this establishes</strong><p>These are six deliberately constructed systems, with 174 checks each. The learner composes programs from supplied primitives inside an explicit three-edit limit. It does not invent the primitive language or establish general intelligence. A hard two-edit comparison still failed; its evidence is retained in the report.</p></div>
<footer>Offline replay of executed results, not a new live experiment. No external scripts, inference calls or data collection.<br>
<a href="R6B_REPORT.md">Full report</a> · <a href="verification/R6B_RECEIPT.json">Verification receipt</a> ·
<a href="https://drive.google.com/file/d/1J85nYA7mYIPQDfhf-ng656iyDg6aXpgb/view">Original R5 source report</a></footer>
</main><script>
const rows=__PAYLOAD__;
const el=id=>document.getElementById(id);let position=0;
const names=['Memory + sensor','Context + sensor','Memory + context','Memory + context + sensor','Memory + sensor + reset','Memory + context + reset'];
rows.forEach((r,i)=>{const o=document.createElement('option');o.value=i;o.textContent=`${r.dataset_id} · ${names[i]}`;el('case').append(o)});
el('case').value='3';
el('worlds').textContent=rows.length;el('checks').textContent=rows.reduce((a,r)=>a+r.supported_correct,0).toLocaleString();el('false').textContent=rows.reduce((a,r)=>a+r.false_supported,0);
function render(){const row=rows[Number(el('case').value)],done=position===row.trace.length,step=position?row.trace[position-1]:null;
el('stage').textContent=position?`Experiment ${position} of ${row.trace.length}`:'Starting evidence';
el('headline').textContent=position?(done?'A composed explanation survives.':step.minimum_after>step.minimum_before?'The earlier language was too small.':'Evidence narrows the alternatives.'):'A simple story fits so far.';
el('interpretation').textContent=position?'Kairo keeps every program consistent with the observations. A larger search can increase the candidate count while ruling out a simpler kind of explanation.':'Both starting observations fit “return the action.” Kairo labels this provisional and asks whether richer explanations would behave differently.';
el('complexity').textContent=step?step.minimum_after:row.initial.minimum_complexity;
el('candidates').textContent=step?step.remaining:row.initial.candidate_count;
el('observation').textContent=step?JSON.stringify({experiment:step.experiment,observed:step.observation},null,2):'Action 0 → observed 0\nAction 1 → observed 1';
el('warning').textContent=step&&step.refuted_unanimous_simple_prediction?'The observation contradicted every current simplest explanation.':'';
el('events').replaceChildren();const events=row.compile_events.filter(e=>position>0&&e.after_records<=position+2);
events.forEach(e=>{const d=document.createElement('div');d.className='event';const s=document.createElement('strong');s.textContent=`Edit bound ${e.previous_bound} → ${e.compiled_bound}`;const p=document.createElement('p');p.textContent=(e.reason.startsWith('audit')?'Agreement prompted a broader audit.':'A counterexample exhausted the previous language.')+` ${e.generated.toLocaleString()} programs compiled; ${e.consistent} fit the full evidence.`;d.append(s,p);el('events').append(d)});
el('progress').replaceChildren();for(let i=0;i<=row.trace.length;i++){const d=document.createElement('span');d.className='dot'+(i<=position?' on':'');el('progress').append(d)};
el('back').disabled=position===0;el('next').disabled=done;el('finish').disabled=done;
el('resulttitle').textContent=done?`${row.supported_correct}/${row.questions_total} behavioral checks passed`:'Result not revealed yet';
el('result').textContent=done?`Surviving structures: ${row.explanation.families.join(' or ')}. ${row.explanation.candidate_count} executable programs remain. Support is conditional on the supplied language; equivalent internal descriptions are retained.`:'Advance through the actual experiments to reveal the final executable explanations.';
el('syntax').hidden=!done;el('asts').textContent=done?JSON.stringify(row.surviving_executable_asts,null,2):'';
}
el('case').onchange=()=>{position=0;render()};el('back').onclick=()=>{position--;render()};el('next').onclick=()=>{position++;render()};el('finish').onclick=()=>{position=rows[Number(el('case').value)].trace.length;render()};render();
</script></body></html>'''
(ROOT / 'KAIRO_EXPLORER.html').write_text(html.replace('__PAYLOAD__', payload), encoding='utf-8')
print(ROOT / 'KAIRO_EXPLORER.html')
