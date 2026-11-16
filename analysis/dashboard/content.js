/* Display-only interpretation. Original records and downloadable evidence are never changed. */
(function(root){
  'use strict';
  const thinkingTypes=new Set(['reasoning','thinking','reasoning_text','summary_text','redacted_thinking','redacted_reasoning','encrypted_reasoning']);
  const bodyFields=new Set(['reasoning','thinking','reasoning_content','text','content','data']);
  const encryptedFields=new Set(['encrypted_content','encrypted_reasoning','reasoning_signature']);
  const marked=value=>value===true||value===1||value==='true';
  const hidden=()=>({kind:'hidden',text:'Thinking hidden'});
  function opaque(value){
    const s=String(value??'').trim();
    return !s||/^\[?redacted\]?$/i.test(s)||/^<redacted\s*\/?\s*>$/i.test(s)
      ||/^gAAAAA[A-Za-z0-9_=-]+$/.test(s)
      ||(s.length>=120&&!/\s/.test(s)&&/^[A-Za-z0-9+/_=-]+$/.test(s));
  }
  function plain(value){
    if(value==null)return '';
    if(typeof value==='string')return value;
    if(Array.isArray(value))return value.map(plain).filter(Boolean).join('\n');
    if(typeof value==='object')return plain(value.text??value.reasoning??value.thinking??value.content??'');
    return String(value);
  }
  function tagged(value){
    const pattern=/<(think|thinking|reasoning)\b([^>]*)>([\s\S]*?)<\/\1\s*>/gi;
    let match,start=0,result=[];
    while((match=pattern.exec(value))){
      if(match.index>start)result.push({kind:'text',text:value.slice(start,match.index)});
      const concealed=/\b(?:redacted|hidden|encrypted)\s*=\s*["']?(?:true|1)/i.test(match[2]);
      result.push(concealed||opaque(match[3])?hidden():{kind:'thinking',text:match[3]});
      start=pattern.lastIndex;
    }
    if(start<value.length)result.push({kind:'text',text:value.slice(start)});
    return result;
  }
  function parts(value,{parseTags=false}={}){
    if(value==null)return [];
    if(typeof value==='string')return parseTags?tagged(value):[{kind:'text',text:value}];
    if(Array.isArray(value))return value.flatMap(v=>parts(v,{parseTags}));
    if(typeof value!=='object')return [{kind:'text',text:String(value)}];
    if(thinkingTypes.has(value.type)){
      const concealed=marked(value.redacted)||marked(value.hidden)||/^(redacted|encrypted)_/.test(value.type);
      const body=plain(value.reasoning??value.thinking??value.text??value.content??value.data);
      const summary=plain(value.summary);
      const result=[];
      const hasBody=Boolean(body.trim()),encrypted=Boolean(value.encrypted_content);
      if(concealed||hasBody&&opaque(body)||!hasBody&&(!summary||encrypted))result.push(hidden());
      else if(hasBody)result.push({kind:'thinking',text:body});
      if(summary&&!opaque(summary)&&summary!==body)result.push({kind:'thinking',text:summary});
      return result;
    }
    if(value.text!=null)return parts(value.text,{parseTags});
    if(value.content!=null)return parts(value.content,{parseTags});
    if(value.reasoning!=null||value.thinking!=null||value.reasoning_content!=null){
      const body=plain(value.reasoning??value.thinking??value.reasoning_content);
      return marked(value.redacted)||marked(value.hidden)||opaque(body)?[hidden()]:[{kind:'thinking',text:body}];
    }
    if(value.type==='image')return [{kind:'text',text:'[Image content]'}];
    if(value.type==='audio')return [{kind:'text',text:'[Audio content]'}];
    return [{kind:'text',text:JSON.stringify(sanitize(value),null,2)}];
  }
  function text(value,options){
    return parts(value,options).map(p=>p.kind==='hidden'?'[Thinking hidden]':p.text).join('\n');
  }
  function sanitize(value){
    if(value==null||typeof value!=='object')return value;
    if(Array.isArray(value))return value.map(sanitize);
    const reasoning=thinkingTypes.has(value.type);
    const concealed=marked(value.redacted)||marked(value.hidden)||/^(redacted|encrypted)_/.test(value.type||'');
    const result={};
    for(const[key,item]of Object.entries(value)){
      if((encryptedFields.has(key)&&(key!=='encrypted_content'||reasoning))||(reasoning&&key==='signature'))result[key]='[Hidden thinking metadata]';
      else if((reasoning&&bodyFields.has(key)||['reasoning','thinking','reasoning_content'].includes(key))&&(concealed||typeof item==='string'&&opaque(item)))result[key]='[Thinking hidden]';
      else if(value.role==='assistant'&&key==='content'&&typeof item==='string')result[key]=text(item,{parseTags:true});
      else result[key]=sanitize(item);
    }
    return result;
  }
  const api={parts,text,sanitize};
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
  else root.ContentView=api;
})(globalThis);
