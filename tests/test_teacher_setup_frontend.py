"""Executable regression for the actual wizard with a synthetic DOM and no network."""
import shutil
import subprocess
from pathlib import Path

from frontend_sources import read_index_source


def test_teacher_setup_navigation_and_conflict():
    html = read_index_source()
    assert 'id="teacherSetup"' in html and 'id="setupKey" autocomplete="off"' in html
    source = (Path(__file__).resolve().parents[1] / 'static/js/workspace.js').read_text(encoding='utf-8')
    wizard = source[source.index('    function bindTeacherSetup()'):source.index("    document.addEventListener('DOMContentLoaded'")]
    script = r'''
const assert=require('node:assert/strict');
class Element {
  constructor(){this.children=[];this.classList={toggle(){}};this.value='';this.hidden=false;}
  setAttribute(k,v){this[k]=v;}removeAttribute(k){delete this[k];}
  focus(){}scrollIntoView(){}append(...nodes){this.children.push(...nodes);}
  replaceChildren(...nodes){this.children=nodes;this.value=nodes[0]?.value||'';}
  add(node){this.append(node);}get selectedOptions(){return this.children.filter(x=>x.value===this.value);}
  querySelectorAll(){return [new Element(),new Element(),new Element()];}
}
const Option=class {constructor(name,value){this.textContent=name;this.value=value;}};
const nodes={}, el=id=>nodes[id] ||= new Element();
const document={getElementById:el,createElement:()=>new Element(),querySelector:()=>null,body:{dataset:{workspace:'dashboard'}}};
const location={hash:''}, MathBankTimeouts={LOCAL_PROBE_MS:2000,QUERY_MS:2000};
const localStorage={values:{},getItem(k){return this.values[k];},setItem(k,v){this.values[k]=v;}};
let dirty=false, reloads=0, ai=0, posts=[], options;
const window={MathBankModal:{open(d,o){options=o;},close(){}},isEditorModified:()=>dirty};
const loadCategories=()=>reloads++,fetchConfigStatus=()=>ai++;
const setup={version:'A',revision:'one',curriculums:[{code:'A',name:'A'},{code:'B',name:'B'}],
 providers:[{code:'deepseek',name:'DeepSeek',configured:false,model:'preset',url:'https://example.invalid'}]};
let result={status:'success'},status=200;
async function fetch(url,init){assert.equal(url,'/api/setup');if(init.method==='POST')posts.push(JSON.parse(init.body));
 return {ok:status===200,status,json:async()=>init.method==='POST'?result:setup};}
const flush=()=>new Promise(resolve=>setImmediate(resolve));
''' + wizard + r'''
(async()=>{
 const dialog=el('teacherSetup'), open=el('teacherSetupOpen'), next=el('setupNext'), back=el('setupBack');
 dialog.hidden=true;setup.has_questions=true;bindTeacherSetup();await flush();assert.ok(dialog.hidden);
 setup.has_questions=false;bindTeacherSetup();await flush();assert.ok(!dialog.hidden);
 options.onEscape();assert.ok(dialog.hidden);assert.deepEqual(posts,[]);
 bindTeacherSetup();await flush();assert.ok(dialog.hidden);
 await open.onclick();el('setupBooks').children[1].children[0].onchange();next.onclick();
 const provider=el('setupProvider'),key=el('setupKey');provider.value='deepseek';provider.onchange();next.onclick();
 assert.ok(!el('setupError').hidden);key.value='synthetic-value';next.onclick();
 assert.ok(!el('setupReviewAi').textContent.includes(key.value));back.onclick();provider.value='keep';provider.onchange();
 assert.equal(key.value,'');next.onclick();dirty=true;await next.onclick();assert.equal(posts.length,0);
 dirty=false;setup.custom_curriculum=true;back.onclick();next.onclick();await next.onclick();assert.equal(posts.length,0);
 el('setupReplace').checked=true;const saving=next.onclick();next.onclick();options.onEscape();assert.ok(!dialog.hidden);await saving;
 assert.deepEqual(posts,[{version:'B',revision:'one',provider:'keep',key:''}]);assert.equal(reloads,1);assert.equal(ai,0);
 await open.onclick();next.onclick();provider.value='deepseek';provider.onchange();key.value='synthetic-value';next.onclick();
 status=409;result={message:'conflict'};await next.onclick();assert.ok(!dialog.hidden);assert.equal(key.value,'');
 assert.equal(next.textContent,'重新读取');assert.equal(posts.length,2);assert.equal(ai,0);
 status=200;setup.providers[0].configured=true;await next.onclick();next.onclick();provider.value='deepseek';provider.onchange();
 result={status:'success'};next.onclick();await next.onclick();assert.ok(dialog.hidden);assert.equal(ai,1);
 assert.equal(posts[2].key,'');assert.ok(!JSON.stringify(localStorage.values).includes('synthetic-value'));
})().catch(e=>{console.error(e);process.exitCode=1;});
'''
    subprocess.run([shutil.which('node'), '-'], input=script, encoding='utf-8', check=True, timeout=15)
