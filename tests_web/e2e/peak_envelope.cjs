const assert = require("node:assert/strict");
const fs = require("node:fs");
const {transformSync} = require("esbuild");
(async () => {
  const {code} = transformSync(fs.readFileSync(process.argv[2],"utf8"), {loader:"ts",format:"esm"});
  const {peakEnvelope} = await import("data:text/javascript;base64,"+Buffer.from(code).toString("base64"));
  const clock = Array.from({length:58001}, (_, i) => i * .001 + .000057);
  const waveform = clock.map((_, i) => 1 + Math.sin(i / 17));
  waveform[27001] = 8;
  waveform[27002] = -5;
  waveform[27003] = null;
  const frozen = waveform.slice();
  const selected = peakEnvelope(clock, waveform, 1360, [0, 58.001]);
  assert(selected[0].length <= 3 * 1360 + 2);
  assert.deepEqual([selected[0][0], selected[0].at(-1)], [clock[0],clock.at(-1)]);
  for (const i of [27001,27002,27003]) {
    const hit = selected[0].indexOf(clock[i]);
    assert(hit >= 0);
    assert.equal(selected[1][hit], waveform[i], "Each extreme or gap retains its actual conversion time");
  }
  assert(selected[0].every((t,i)=> i===0 || t > selected[0][i - 1]));
  const near = peakEnvelope(clock,waveform,100,[clock[26999],clock[27006]]);
  assert(near[0].includes(clock[26998]) && near[0].includes(clock[27007]),"Clip edges retain one adjacent point");
  for (let i=26999;i<=27006;i++) assert.equal(near[1][near[0].indexOf(clock[i])],waveform[i]);
  assert.deepEqual(waveform,frozen,"The exported/acquired samples are untouched");
  assert.deepEqual(peakEnvelope([],[],1360,[0,1]),[[],[]]);
})().catch(error => {console.error(error);process.exitCode=1;});
