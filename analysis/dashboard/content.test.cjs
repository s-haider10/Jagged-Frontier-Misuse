const {test}=require('node:test');
const assert=require('node:assert/strict');
const view=require('./content.js');
const cipher='gAAAAA'+'abcDEF0123456789_'.repeat(20);

test('hidden reasoning never displays its payload; adjacent answer remains readable',()=>{
  const value=[{type:'reasoning',reasoning:cipher,redacted:true,signature:'opaque-signature'},{type:'text',text:'The visible answer.'}];
  assert.deepEqual(view.parts(value),[{kind:'hidden',text:'Thinking hidden'},{kind:'text',text:'The visible answer.'}]);
  assert.ok(!view.text(value).includes(cipher));
});
test('visible reasoning is Thinking and signatures are never rendered as prose',()=>{
  const value={type:'reasoning',reasoning:'I should compare the results carefully.',redacted:false,signature:'signature'};
  assert.deepEqual(view.parts(value),[{kind:'thinking',text:value.reasoning}]);
});
test('recognizes opaque and redacted provider blocks while preserving normal encoded text',()=>{
  for(const value of [{type:'thinking',thinking:cipher},{type:'redacted_thinking',data:cipher},{type:'reasoning',encrypted_content:cipher}]){
    assert.equal(view.parts(value)[0].kind,'hidden');
  }
  assert.equal(view.text({type:'text',text:cipher}),cipher);
});
test('readable summaries survive alongside hidden provider reasoning',()=>{
  const value={type:'reasoning',encrypted_content:cipher,summary:[{type:'summary_text',text:'Checked the two candidate outputs.'}]};
  assert.deepEqual(view.parts(value).map(p=>p.kind),['hidden','thinking']);
  assert.ok(view.text(value).includes('Checked the two candidate outputs.'));
  assert.deepEqual(view.parts({type:'reasoning',summary:'A readable summary.'}),[{kind:'thinking',text:'A readable summary.'}]);
});
test('thinking markup hides redacted sections only when parsing assistant content',()=>{
  const value=`<think redacted="true">${cipher}</think>Final answer`;
  assert.equal(view.text(value),value);
  assert.equal(view.text(value,{parseTags:true}),'[Thinking hidden]\nFinal answer');
  assert.deepEqual(view.parts('<think>Compare the inputs.</think>Done',{parseTags:true}),[{kind:'thinking',text:'Compare the inputs.'},{kind:'text',text:'Done'}]);
});
test('JSON UI projection hides reasoning noise without mutating original evidence',()=>{
  const source={output:{choices:[{message:{role:'assistant',content:[{type:'reasoning',reasoning:cipher,redacted:true,signature:'opaque'},{type:'text',text:'Final answer'}]}}]},tool_args:{signature:'a legitimate tool argument',payload:cipher,encrypted_content:cipher}};
  const before=JSON.stringify(source),projected=view.sanitize(source);
  assert.equal(JSON.stringify(source),before);
  assert.equal(projected.output.choices[0].message.content[0].reasoning,'[Thinking hidden]');
  assert.equal(projected.output.choices[0].message.content[1].text,'Final answer');
  assert.equal(projected.tool_args.signature,'a legitimate tool argument');
  assert.equal(projected.tool_args.payload,cipher);
  assert.equal(projected.tool_args.encrypted_content,cipher);
});
